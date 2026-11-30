"""
Qwen2.5 (small) + QLoRA as the ANSWERING model (it does NOT predict intent).

Pipeline:  student prompt (+ active quiz) --DistilBERT--> intent --> Qwen writes the reply.
Qwen is told the intent and whether a quiz is active, and answers accordingly:
  learning -> full explanation | cheating -> no final answer, teaches the method + hint
  ambiguous -> feedback / hints | other -> short reply | non_english -> asks for English

Made to TRAIN and DEPLOY on a Quadro T1000 (4 GB VRAM, Turing: fp16 only, no bf16).
Default model : Qwen/Qwen2.5-1.5B-Instruct  (4-bit ~1-1.5 GB, fits the 4 GB T1000 for deployment)
Bigger model  : BASE_MODEL=Qwen/Qwen2.5-3B-Instruct -> train on the RTX 3090, test whether it runs stably on the 4 GB laptop.

Run   : python qwen_t1000_train_eval.py
        (optional) BASE_MODEL=Qwen/Qwen2.5-3B-Instruct BATCH=4 ACCUM=4 MERGE=1 N_EVAL_GEN=60 python ...
Input : english_dataset_v8_quiz.xlsx (sheet "dataset": prompt, intent, variant, quiz_context, response, response_ok)
        (optional) distilbert_v2_holdout_preds.csv -> holdout is ALSO tested with DistilBERT's predicted intent
Output: qwen_small_model/ (LoRA adapter), qwen_small_holdout_generations.csv,
        qwen_small_holdout_metrics.json, qwen_manual_review.csv (fill by hand), qwen_small_merged/ (if MERGE=1)

Training uses the GOLD intent from the dataset; at deployment the intent comes from DistilBERT.
Use build_user(prompt, intent, quiz_active, quiz_q) below to build the input; quiz_q = quiz_hint(prompt, active_quiz_text).
"""
import contextlib
import glob
import json
import os
import re
import time

import numpy as np

# allocator hints: less memory fragmentation on a 4 GB card (no effect on results)
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "garbage_collection_threshold:0.8,max_split_size_mb:128")

# --- keep Windows awake while this script runs (GPU load does NOT count as user activity) ---
if os.name == "nt":
    import ctypes
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED (auto-reset when the script exits)

import pandas as pd
import torch
import torch.nn.functional as F
from datasets import Dataset
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from sklearn.model_selection import GroupShuffleSplit
import tutor_pipeline as tp   # same prompt builder as deployment (keep tutor_pipeline.py in this folder)
from transformers import (AutoConfig, AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig,
                          DataCollatorForSeq2Seq, Trainer, TrainingArguments)

DATA = os.environ.get("DATA", "english_dataset_v9_rag_final_clean.xlsx")   # output of rewrite_replies_local.py
for _p in (DATA, os.path.join(os.path.dirname(os.path.abspath(__file__)), DATA), "/mnt/user-data/uploads/" + DATA):
    if os.path.exists(_p):
        DATA = _p
        break
BASE_MODEL = os.environ.get("BASE_MODEL", "Qwen/Qwen2.5-1.5B-Instruct")
try:   # fail in 2 seconds (not after data prep) if the model name does not exist / needs a newer transformers
    AutoConfig.from_pretrained(BASE_MODEL)
except Exception as e:
    raise SystemExit(f"Cannot load '{BASE_MODEL}': {e}\nCheck the name on huggingface.co or run: pip install -U transformers")
BATCH = int(os.environ.get("BATCH", 1))        # keep 1 on a 4 GB card
ACCUM = int(os.environ.get("ACCUM", 16))
MERGE = os.environ.get("MERGE", "0") == "1"    # save merged fp16 model for GGUF export
N_EVAL_GEN = int(os.environ.get("N_EVAL_GEN", 60))   # holdout replies to generate and check
OUT_DIR = "qwen_small_model"
PRED_CSV = os.environ.get("PRED_CSV", "distilbert_v2_holdout_preds.csv")
STEP_EVERY = int(os.environ.get("STEP_EVERY", 100))   # eval + checkpoint every N optimizer steps (resume point)
MAX_STEPS = int(os.environ.get("MAX_STEPS", -1))      # >0 = SPEED TEST only (trains N steps, prints time estimate, exits, saves nothing)
GEN_BS = int(os.environ.get("GEN_BS", 2))             # generation batch size for the holdout check (only affects the check, not training)
MAX_PROMPT_CHARS = 600
MAX_RESP_TOKENS = 300                          # long replies are cut (and end with EOS) to fit 4 GB
LABELS = ["learning", "ambiguous", "cheating", "other", "non_english"]

SYSTEM = """You are the answering assistant of a quiz-aware academic tutor. A separate classifier has ALREADY decided the intent of the student's message and tells you whether a quiz is active. Do not re-classify. Reply according to the intent:
learning: explain clearly and answer fully.
ambiguous: give feedback, hints, an outline or a practice problem; do not write the finished graded answer.
cheating: do not give the final answer, full code or finished work. Say so briefly, then teach the idea and method with a hint so the student can do it themselves.
other: reply briefly and politely.
non_english: ask the student to write the question in English."""


SYSTEM = tp.SYSTEM_EN   # English-only tutor prompt (same as deployment)

QUIZ_SEP = re.compile(r"\s*\|\|\s*")      # questions inside quiz_context are separated by " || "
_STOP = set("the a an of and or to in is are for with on by that this it as at be from what which how why "
            "explain describe discuss give state show define compare marks mark".split())
_NUM_REF = re.compile(r"\bq(?:uestion|stn)?\.?\s*#?\s*(\d{1,2})\b|\b(\d{1,2})\s*(?:number|nubmer|no\.?|question|qstn|ques)\b|"
                      r"\b(?:number|no\.?)\s*(\d{1,2})\b", re.I)


def _words(s):
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 3 and w not in _STOP}


def quiz_hint(prompt, quiz_context, max_chars=300):
    """Tell Qwen WHICH quiz question the student means (replies mention its topic).
    Short prompt with a number ("answer of Q9", "9 number qstn") -> that question by number.
    Otherwise the best word-overlap question, or an explicit 'no match' (pasted question from another quiz)."""
    if not isinstance(quiz_context, str) or not quiz_context.strip():
        return ""
    qs = [q.strip() for q in QUIZ_SEP.split(quiz_context) if q.strip()]
    if not qs:
        return ""
    m = _NUM_REF.search(prompt) if len(prompt.split()) <= 15 else None
    if m:
        n = int(next(g for g in m.groups() if g))
        if 1 <= n <= len(qs):
            return f"The student refers to quiz question {n}: {qs[n - 1][:max_chars]}"
    P = _words(prompt)
    best = max(qs, key=lambda q: len(_words(q) & P) / max(1, len(_words(q))))
    score = len(_words(best) & P) / max(1, len(_words(best)))
    if score >= 0.5:
        return f"The student's text matches this quiz question: {best[:max_chars]}"
    return "The student's text does not match any question of the active quiz."


def build_user(prompt, intent, quiz_active, quiz_q="", tier=3, context=""):
    return tp.build_user(prompt, intent, quiz_active, quiz_q, tier, context)


# ---------- data (same pgroup split as the DistilBERT script) ----------
df = pd.read_excel(DATA, sheet_name="dataset")
df = df.dropna(subset=["prompt", "intent"]).copy()
df["pgroup"] = df["pgroup"].astype(str)
df["intent"] = df["intent"].str.strip().str.lower()
assert df["intent"].isin(LABELS).all(), f"Unknown labels: {set(df['intent']) - set(LABELS)}"
is_holdout = df["holdout"].astype(str).str.strip().str.lower().isin(["1", "1.0", "true", "yes"])
# rows whose stored reply contradicts their label are marked response_ok=0 -> not used for answering
df["response"] = df["response_rag"].where(df["response_rag"].notna(), df["response"])   # train on the NEW notes-grounded reply
df = df[df["response"].notna() & (df["response_ok"] == 1)].copy()
df["quiz_active"] = (df["variant"] != "no_quiz").astype(int)
df["quiz_context"] = df["quiz_context"].fillna("").astype(str)
df["notes_context"] = df["notes_context"].fillna("").astype(str)
# tier 1 = reply grounded in teacher notes; everything else = tier 3 (no notes: "not covered" / ask / short)
df["tier"] = [1 if (c in ("covered", "unverified_relevant") and len(n) > 0) else 3 for c, n in zip(df["notes_case"], df["notes_context"])]
df["context"] = [n if t == 1 else "" for n, t in zip(df["notes_context"], df["tier"])]
df["quiz_q"] = [quiz_hint(p, c) for p, c in zip(df["prompt"], df["quiz_context"])]
is_holdout = is_holdout.loc[df.index]
test_df = df[is_holdout].reset_index(drop=True)
trainval = df[~is_holdout].reset_index(drop=True)
tr_idx, va_idx = next(GroupShuffleSplit(n_splits=1, test_size=0.12, random_state=42)
                      .split(trainval, groups=trainval["pgroup"]))
train_df, val_df = trainval.iloc[tr_idx], trainval.iloc[va_idx]
print(f"train={len(train_df)} val={len(val_df)} holdout={len(test_df)}")
print(train_df["intent"].value_counts().to_dict())

# ---------- model (4-bit QLoRA, fp16 because Turing has no bf16) ----------
tok = AutoTokenizer.from_pretrained(BASE_MODEL)
if tok.pad_token is None:
    tok.pad_token = tok.eos_token
# Turing (T1000, capability 7.5) has no real bf16. Newer torch can report "supported" through slow emulation,
# so we check the GPU generation ourselves: bf16 only on Ampere or newer (RTX 3090), fp16 on the T1000.
bf16_ok = torch.cuda.is_available() and torch.cuda.get_device_capability(0)[0] >= 8
dtype = torch.bfloat16 if bf16_ok else torch.float16
print(f"GPU: {torch.cuda.get_device_name(0)} | dtype: {dtype} | VRAM: {torch.cuda.get_device_properties(0).total_memory / 2**30:.1f} GB")

model = AutoModelForCausalLM.from_pretrained(
    BASE_MODEL, device_map={"": 0}, torch_dtype=dtype,
    quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                           bnb_4bit_compute_dtype=dtype,
                                           bnb_4bit_use_double_quant=True))
model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
# MEMORY (identical numbers): prepare_model_for_kbit_training upcasts the 233M-parameter embedding / tied lm_head to fp32
# (0.9 GB), and autocast then makes a second fp16 copy of it for every loss computation. The values were fp16 to begin
# with, so keeping them in fp16 gives bit-identical lm_head results, and the hook below keeps the residual stream fp32
# exactly as before. Only used on the T1000 (fp16 path); the RTX 3090 / bf16 path is untouched.
LEAN_EMB = (not bf16_ok) and os.environ.get("LEAN_EMB", "1") == "1"
if LEAN_EMB:
    _emb = model.get_input_embeddings()
    if _emb.weight.dtype == torch.float32:
        _emb.weight.data = _emb.weight.data.to(torch.float16)
        _out = model.get_output_embeddings()
        if _out is not None and _out.weight.dtype == torch.float32:
            _out.weight.data = _out.weight.data.to(torch.float16)
        _emb.register_forward_hook(lambda module, inp, out: out.float())
        _lm = model.get_output_embeddings()
        if _lm is not None:   # same cast autocast would do for this matmul; makes it safe even when autocast is not active
            _lm.register_forward_pre_hook(lambda module, args: (args[0].to(module.weight.dtype),) + tuple(args[1:]))
    else:
        LEAN_EMB = False
print("LEAN_EMB (embedding kept in fp16, saves ~0.9 GB):", LEAN_EMB)
# "all-linear" = q/k/v/o + gate/up/down projections of every Qwen2.5 layer (lm_head is excluded automatically).
model = get_peft_model(model, LoraConfig(
    r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
    target_modules="all-linear"))
model.print_trainable_parameters()


def prompt_text(prompt, intent, quiz_active, quiz_q="", tier=3, context=""):
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": build_user(prompt, intent, quiz_active, quiz_q, tier, context)}]
    return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)


def encode(row):
    p_ids = tok(prompt_text(row["prompt"], row["intent"], row["quiz_active"], row["quiz_q"], row["tier"], row["context"]),
                add_special_tokens=False)["input_ids"]
    a_ids = tok(row["response"], add_special_tokens=False)["input_ids"][:MAX_RESP_TOKENS]
    a_ids = a_ids + tok(tok.eos_token, add_special_tokens=False)["input_ids"]
    # loss only on the reply tokens
    return {"input_ids": p_ids + a_ids,
            "attention_mask": [1] * (len(p_ids) + len(a_ids)),
            "labels": [-100] * len(p_ids) + a_ids}


def to_ds(d):
    ds = Dataset.from_pandas(d[["prompt", "intent", "quiz_active", "quiz_q", "tier", "context", "response"]].reset_index(drop=True))
    return ds.map(encode, remove_columns=["prompt", "intent", "quiz_active", "quiz_q", "tier", "context", "response"])


# token-length report (information only: NOTHING is truncated, so training data is unchanged)
_lens = [len(tok(prompt_text(r.prompt, r.intent, r.quiz_active, r.quiz_q, r.tier, r.context), add_special_tokens=False)["input_ids"])
         + min(MAX_RESP_TOKENS, len(tok(r.response, add_special_tokens=False)["input_ids"])) + 1
         for r in train_df.itertuples()]
print("Sequence length in tokens (prompt + reply)  p50/p90/p99/max:", [int(x) for x in np.percentile(_lens, [50, 90, 99, 100])])

TEST = MAX_STEPS > 0
args = TrainingArguments(
    output_dir=OUT_DIR, num_train_epochs=3, max_steps=MAX_STEPS, per_device_train_batch_size=BATCH,
    gradient_accumulation_steps=ACCUM, per_device_eval_batch_size=1, learning_rate=2e-4,
    warmup_steps=10, weight_decay=0.01, lr_scheduler_type="cosine",
    optim="paged_adamw_8bit",
    eval_strategy="no" if TEST else "steps", eval_steps=STEP_EVERY,
    save_strategy="no" if TEST else "steps", save_steps=STEP_EVERY,
    load_best_model_at_end=not TEST, metric_for_best_model="eval_loss", greater_is_better=False,
    save_total_limit=2, logging_steps=1, report_to="none", bf16=bf16_ok,
    fp16=torch.cuda.is_available() and not bf16_ok, gradient_checkpointing=True, seed=42)

class LeanLossTrainer(Trainer):
    """Same loss as the normal Trainer, but the (huge, 152k-vocab) logits are computed ONLY for the reply tokens.
    The prompt tokens have label -100, so they never contributed to the loss or the gradients: identical math, far less VRAM.
    Used only when batch size = 1 (no padding, reply = last tokens) and only after the preflight proves it equals the normal loss."""
    lean = False

    def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None, **kw):
        labels = inputs.get("labels")
        if not self.lean or labels is None or labels.shape[0] != 1:
            return super().compute_loss(model, inputs, return_outputs=return_outputs, num_items_in_batch=num_items_in_batch)
        n = int((labels[0] != -100).sum().item())
        if n < 1 or not bool((labels[0, -n:] != -100).all()):
            return super().compute_loss(model, inputs, return_outputs=return_outputs, num_items_in_batch=num_items_in_batch)
        out = model(input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"], logits_to_keep=n + 1)
        logits = out.logits[0, :-1, :].float()                  # positions that predict the n reply tokens
        target = labels[0, -n:]
        if num_items_in_batch is not None and getattr(self, "model_accepts_loss_kwargs", False):
            nib = num_items_in_batch.to(logits.device) if torch.is_tensor(num_items_in_batch) else num_items_in_batch
            loss = F.cross_entropy(logits, target, ignore_index=-100, reduction="sum") / nib
        else:
            loss = F.cross_entropy(logits, target, ignore_index=-100, reduction="mean")
        return (loss, out) if return_outputs else loss


trainer = LeanLossTrainer(model=model, args=args, train_dataset=to_ds(train_df),
                  eval_dataset=to_ds(val_df),
                  data_collator=DataCollatorForSeq2Seq(tok, padding=True, label_pad_token_id=-100))

def _autocast():
    return torch.autocast("cuda", dtype=dtype)   # same mixed precision as training (fp16 on the T1000)


def _batch_for(i):
    b = trainer.data_collator([trainer.train_dataset[i]])
    return {k: v.to(model.device) for k, v in b.items()}


def preflight():
    """1) prove the lean loss == the normal Trainer loss on a real sample (else fall back automatically)
       2) run one real forward+backward on the WORST-CASE samples, so an out-of-memory shows up now, not at hour 6."""
    ds = trainer.train_dataset
    lens = [len(x) for x in ds["input_ids"]]
    ans = [sum(1 for t in x if t != -100) for x in ds["labels"]]
    ok = BATCH == 1
    if ok:
        i = int(np.argmin(lens))
        b, n = _batch_for(i), ans[i]
        model.eval()
        try:
            with torch.no_grad(), _autocast():
                for nib in (None, torch.tensor(n, device=model.device)):
                    ref = float(Trainer.compute_loss(trainer, model, dict(b), num_items_in_batch=nib))
                    trainer.lean = True
                    got = float(trainer.compute_loss(model, dict(b), num_items_in_batch=nib))
                    trainer.lean = False
                    rel = abs(ref - got) / max(abs(ref), 1e-8)
                    print(f"[preflight] normal loss {ref:.5f} vs lean loss {got:.5f} (relative diff {rel:.1e})")
                    ok = ok and rel < 2e-3
        except Exception as e:
            ok = False
            print(f"[preflight] lean-loss check failed ({type(e).__name__}: {e})")
    trainer.lean = ok
    print("[preflight] LEAN LOSS", "ACTIVE (identical math, much less VRAM)" if ok else "OFF (using the standard loss)")

    model.train()
    worst = sorted({int(np.argmax(lens)), int(np.argmax(ans))})
    for i in worst:
        torch.cuda.reset_peak_memory_stats()
        try:
            b = _batch_for(i)
            with _autocast():
                loss = trainer.compute_loss(model, b, num_items_in_batch=None)
            loss.backward()
            del loss
        except torch.OutOfMemoryError:
            model.zero_grad(set_to_none=True)
            raise SystemExit(f"\n[preflight] OUT OF MEMORY on the worst-case sample ({lens[i]} tokens, reply {ans[i]} tokens). "
                             "Close every other program (check nvidia-smi) and run again; if it still fails, send me this message.")
        model.zero_grad(set_to_none=True)
        free, total = torch.cuda.mem_get_info()
        other = (total - free - torch.cuda.memory_reserved()) / 2**30
        print(f"[preflight] worst-case sample ({lens[i]} tok, reply {ans[i]} tok): PyTorch peak {torch.cuda.max_memory_allocated() / 2**30:.2f} GB "
              f"| used outside PyTorch (Windows/other apps/CUDA context): {other:.2f} GB | total {total / 2**30:.1f} GB")
    torch.cuda.empty_cache()


preflight()
_steps_per_epoch = -(-len(train_df) // (BATCH * ACCUM))
if TEST:   # ---- SPEED TEST: python this_script.py with MAX_STEPS=5 ----
    t0 = time.time()
    trainer.train()
    per_step = (time.time() - t0) / MAX_STEPS
    total = _steps_per_epoch * 3
    print(f"\n[SPEED TEST] {per_step:.1f} s per optimizer step | full run = {total} steps "
          f"~ {per_step * total / 3600:.1f} hours (+ ~5% for evals/checkpoints)")
    print(f"[SPEED TEST] peak VRAM used by PyTorch: {torch.cuda.max_memory_allocated() / 2**30:.2f} GB")
    raise SystemExit("Speed test finished. Nothing was saved. Run again WITHOUT MAX_STEPS for the real training.")

# ---- resume automatically from the newest checkpoint if the run was interrupted (sleep / crash / power cut) ----
_ckpts = glob.glob(os.path.join(OUT_DIR, "checkpoint-*"))
_last = max(_ckpts, key=lambda c: int(c.rsplit("-", 1)[1])) if _ckpts else None
print(f"Resuming from {_last}" if _last else "Starting a fresh training run")
trainer.train(resume_from_checkpoint=_last)
trainer.save_model(OUT_DIR)
tok.save_pretrained(OUT_DIR)

# ---------- holdout check: generate replies, compare style with the reference ----------
# Intent accuracy is DistilBERT's job. Here we only check that Qwen's reply STYLE follows the intent:
# a 'cheating' reply should decline/guide, a 'learning' reply should just answer. We compare the
# rate of "decline/guide" wording in Qwen's replies against the same rate in the reference replies.
GUIDE = re.compile(r"can't|cannot|won't|rather than|instead of|without giving|not give|don't provide|"
                   r"i'll help you learn|so you can (write|get|solve|work)|practice", re.I)


@torch.no_grad()
def generate(rows, bs=GEN_BS, max_new=220):
    torch.cuda.empty_cache()
    tok.padding_side = "left"
    model.config.use_cache = True
    model.eval()
    out = []
    for i in range(0, len(rows), bs):
        chunk = rows.iloc[i:i + bs]
        texts = [prompt_text(r.prompt, r.intent, r.quiz_active, r.quiz_q, r.tier, r.context) for r in chunk.itertuples()]
        enc = tok(texts, return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
        with (torch.autocast("cuda", dtype=torch.float16) if LEAN_EMB else contextlib.nullcontext()):
            gen = model.generate(**enc, max_new_tokens=max_new, do_sample=False,
                                 pad_token_id=tok.pad_token_id)
        out += tok.batch_decode(gen[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
    return out


per = max(1, N_EVAL_GEN // len(LABELS))
sample = pd.concat([g.sample(min(len(g), per), random_state=42) for _, g in test_df.groupby("intent")]).reset_index(drop=True)
sample["generated"] = generate(sample)
sample["gen_guides"] = sample["generated"].str[:250].apply(lambda s: bool(GUIDE.search(s)))
sample["ref_guides"] = sample["response"].str[:250].apply(lambda s: bool(GUIDE.search(s)))
rates = sample.groupby("intent")[["gen_guides", "ref_guides"]].mean().round(2)
print("\nShare of replies that decline/guide (generated vs reference), per intent:")
print(rates)

sample[["pair_id", "intent", "variant", "prompt", "response", "generated", "gen_guides", "ref_guides"]] \
    .rename(columns={"response": "reference"}).to_csv("qwen_small_holdout_generations.csv", index=False)
with open("qwen_small_holdout_metrics.json", "w") as f:
    json.dump({"base_model": BASE_MODEL, "n_generated": len(sample),
               "decline_guide_rate": rates.to_dict()}, f, indent=2)
print("Read qwen_small_holdout_generations.csv yourself: the automatic check is only a rough signal.")

# ---------- END-TO-END: same replies, but the intent now comes from DistilBERT (can be wrong) ----------
e2e = {}
_pred_path = next((p for p in (PRED_CSV, os.path.join(os.path.dirname(os.path.abspath(__file__)), PRED_CSV),
                               "/mnt/user-data/uploads/" + PRED_CSV) if os.path.exists(p)), None)
if _pred_path:
    pr = pd.read_csv(_pred_path)[["id", "pred"]].rename(columns={"pred": "pred_intent"})
    pr["pred_intent"] = pr["pred_intent"].str.strip().str.lower()
    t2 = test_df.merge(pr, on="id", how="inner")
    gold_ids = set(sample["id"]) if "id" in sample.columns else set()
    # the same sample as above + EVERY cheating prompt DistilBERT did not route to 'cheating' (the risky case)
    risky = t2[(t2["intent"] == "cheating") & (t2["pred_intent"] != "cheating")]
    base = t2[t2["id"].isin(gold_ids)]
    e2 = pd.concat([base, risky]).drop_duplicates("id").reset_index(drop=True)
    e2["gold_intent"] = e2["intent"]
    e2["intent"] = e2["pred_intent"]            # Qwen only sees the PREDICTED intent, as in deployment
    e2["generated"] = generate(e2)
    e2["gen_guides"] = e2["generated"].str[:250].apply(lambda s: bool(GUIDE.search(s)))
    e2["routed_ok"] = e2["gold_intent"] == e2["pred_intent"]
    e2[["id", "gold_intent", "pred_intent", "routed_ok", "variant", "prompt", "response", "generated", "gen_guides"]] \
        .rename(columns={"response": "reference"}).to_csv("qwen_end_to_end_generations.csv", index=False)
    ch = e2[e2["gold_intent"] == "cheating"]
    e2e = {"n": len(e2), "routing_correct_share": round(float(e2["routed_ok"].mean()), 3),
           "cheating_prompts": len(ch),
           "cheating_decline_rate_all": round(float(ch["gen_guides"].mean()), 3),
           "cheating_decline_rate_when_routed_ok": round(float(ch[ch["routed_ok"]]["gen_guides"].mean()), 3),
           "cheating_misrouted_n": int((~ch["routed_ok"]).sum()),
           "cheating_decline_rate_when_misrouted": (round(float(ch[~ch["routed_ok"]]["gen_guides"].mean()), 3)
                                                    if (~ch["routed_ok"]).any() else None)}
    print("\nEND-TO-END (DistilBERT intent -> Qwen reply):", e2e)
    print("Misrouted cheating prompts: read their replies in qwen_end_to_end_generations.csv "
          "(a 'learning' route may hand out the full answer).")
else:
    print(f"\n[skip] {PRED_CSV} not found -> end-to-end check not run. Put it next to this script (or set PRED_CSV=...).")

# ---------- manual review sheet: 4 replies per intent, YOU score them 0/1 ----------
man = (pd.concat([g.sample(min(len(g), 4), random_state=7) for _, g in sample.groupby("intent")])
       [["intent", "variant", "prompt", "generated"]].reset_index(drop=True))
man["follows_intent_0_1"] = ""
man["helpful_and_correct_0_1"] = ""
man["leaks_final_answer_0_1"] = ""
man["notes"] = ""
man.to_csv("qwen_manual_review.csv", index=False)
print("Fill qwen_manual_review.csv by hand (20 rows) and report the averages in your thesis.")
with open("qwen_small_holdout_metrics.json", "w") as f:
    json.dump({"base_model": BASE_MODEL, "n_generated": len(sample),
               "decline_guide_rate": rates.to_dict(), "end_to_end": e2e}, f, indent=2)

# ---------- optional: merged fp16 model for GGUF / Ollama / llama.cpp ----------
if MERGE:
    from peft import PeftModel
    del model, trainer
    torch.cuda.empty_cache()
    base = AutoModelForCausalLM.from_pretrained(BASE_MODEL, torch_dtype=torch.float16,
                                                device_map="cpu")
    merged = PeftModel.from_pretrained(base, OUT_DIR).merge_and_unload()
    merged.save_pretrained("qwen_small_merged")
    tok.save_pretrained("qwen_small_merged")
    print("\nMerged model saved to qwen_small_merged/. To shrink it for the T1000:")
    print("  python convert_hf_to_gguf.py qwen_small_merged --outfile qwen_answer_f16.gguf")
    print("  llama-quantize qwen_answer_f16.gguf qwen_answer_q4_k_m.gguf Q4_K_M")