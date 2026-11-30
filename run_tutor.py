# =====================================================================================================================
# CHANGE (v12): /quiz warms the answer-protection cache (tp.prepare_quiz) and prints the guessed course; /quiz and /noquiz reset the hint ladder.
# CHANGE (options fix): /quiz keeps only the question statement (tp.strip_options); options typed after the question are dropped.
# WHAT WAS CHANGED IN THIS FILE (live-quiz coach support). Search for "CHANGE (quiz coach)" to find each place.
#  1. qwen_generate(system, user, sample=False, max_new=None): new optional max_new = token budget for one call. The quiz coach uses
#     40 tokens for its hidden "what would the answer be" check and 480 for the teaching reply.
#  2. chat(): keeps a "history" list of the student's messages and calls tp.quiz_context_for(...) so "is the answer B?" and
#     "I think it's X, am I right?" are judged together with the last quiz question the student named.
#  3. v6: qwen_generate also takes bad_words=[...] (new _bad_ids helper): those words cannot be generated at all (used to keep a quiz answer
#     out of the explanation, because the LoRA otherwise names it).
#  Nothing else in this file was changed. It needs the new tutor_pipeline.py (the quiz coach lives there).
# =====================================================================================================================
"""
run_tutor.py - chat with your tutor in the terminal.   python run_tutor.py
Needs in the SAME folder: tutor_pipeline.py, distilbert_model_v2/seedXX/, qwen_small_model/, english_dataset_v9_rag.xlsx
Also wanted: retriever.pkl (written by distilbert_train_eval_v9.py) so DistilBERT gets the same quiz-match input as in training.
Optional env: BASE_MODEL=Qwen/Qwen2.5-1.5B-Instruct   (default: the base model the LoRA adapter was trained on)
Intent = average of ALL seed folders that really contain weights (ensemble).

Commands:  /quiz Q1 text || Q2 text || Q3 text   quiz ON      /noquiz   quiz OFF
           /topic Calculus | /topic auto          force / auto-detect the course used for the trusted-website search
           /mode practice | /mode exam            practice (default): teaches concepts, protects only the quiz question itself; exam: all locked
           /quit (or Ctrl-C / Ctrl-D)             leave. An empty line is ignored.
"""
import glob, json, os, pickle
import pandas as pd, torch
from rank_bm25 import BM25Okapi
from transformers import AutoTokenizer, AutoModelForSequenceClassification, AutoModelForCausalLM, BitsAndBytesConfig
from peft import PeftModel
import tutor_pipeline as tp
from tutor_pipeline import QuizMatcher   # must exist under this name in __main__ so retriever.pkl can be unpickled

LABELS = ["learning", "ambiguous", "cheating", "other", "non_english"]   # default; replaced by the order saved in the model config
ADAPTER_DIR = "qwen_small_model"

# --- DistilBERT ensemble (intent): every seed folder that really has weights ---
DB_DIRS = [d for d in sorted(glob.glob("distilbert_model_v2/seed*"))
           if os.path.exists(os.path.join(d, "model.safetensors")) or os.path.exists(os.path.join(d, "pytorch_model.bin"))]
print("DistilBERT seeds used:", DB_DIRS)
if not DB_DIRS:
    raise SystemExit("No DistilBERT weights found in distilbert_model_v2/seed*/")
dtok = AutoTokenizer.from_pretrained(DB_DIRS[0])
dms = [AutoModelForSequenceClassification.from_pretrained(d).eval() for d in DB_DIRS]

# label order must be the one used in training, otherwise every intent is silently wrong
_i2l = dms[0].config.id2label
_names = [_i2l[i] for i in range(len(_i2l))] if all(i in _i2l for i in range(len(_i2l))) else []
if len(_names) == len(LABELS) and set(_names) == set(LABELS):
    LABELS = _names
else:
    print(f"[warning] model config has no usable label names ({_names}); assuming the default order {LABELS}. "
          "Check that it is the order used in training.")
for _d, _m in zip(DB_DIRS[1:], dms[1:]):
    if _m.config.id2label != dms[0].config.id2label:
        raise SystemExit(f"{_d} has a different label order than {DB_DIRS[0]}; averaging their probabilities would be wrong.")

# --- quiz matcher: DistilBERT was trained on (prompt, "[quiz match: ...] Q1 (score ..): <question>") pairs ---
def _load_retriever():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in ("retriever.pkl", os.path.join(here, "retriever.pkl")):
        if os.path.exists(p):
            try:
                with open(p, "rb") as f:
                    return pickle.load(f)
            except Exception as e:
                print("[retriever.pkl could not be loaded]", type(e).__name__, e)
    print("[warning] retriever.pkl not found: the quiz-match score will be re-fitted on the typed quiz only (less accurate than training).")
    return None
RETRIEVER = _load_retriever()

def matcher_for(quiz_text):
    if RETRIEVER is not None:
        return RETRIEVER
    try:
        return QuizMatcher([q for q in quiz_text.split(" || ") if q.strip()])
    except Exception:
        return None

def intent_of(text, quiz_text=""):
    ctx = tp.intent_context(text, quiz_text, matcher_for(quiz_text) if quiz_text else None)
    with torch.no_grad():
        try:
            x = dtok(text[:1200], ctx, return_tensors="pt", truncation="only_second", max_length=256)
        except ValueError:   # very long pasted text: the prompt alone is longer than max_length
            x = dtok(text[:1200], return_tensors="pt", truncation=True, max_length=256)
        p = torch.stack([torch.softmax(m(**x).logits, -1) for m in dms]).mean(0)
        return LABELS[int(p.argmax(-1))]

# --- Tier 1: teacher notes (BM25 over kb_notes + relevance filter; the word lists / aliases live in tutor_pipeline) ---
kb = pd.read_excel("english_dataset_v9_rag.xlsx", sheet_name="kb_notes").fillna("")
for _c in ("chunk_id", "title", "text"):
    if _c not in kb.columns:
        raise SystemExit(f"kb_notes sheet has no '{_c}' column (found: {list(kb.columns)})")
if kb.empty:
    raise SystemExit("kb_notes sheet is empty")
ids, titles, texts = (kb[c].astype(str).tolist() for c in ("chunk_id", "title", "text"))
docs = [f"{t}. {x}" for t, x in zip(titles, texts)]
bm = BM25Okapi([tp.tk(d) for d in docs])
for _c in ("topic", "subject", "course"):          # subjects named in "which subjects can you help with"
    if _c in kb.columns:
        tp.set_subjects(kb[_c].astype(str).unique().tolist())
        break

def retrieve_notes(q, topic=None, k=3):
    q = tp.expand(q)
    qt = tp.tk(q)
    if not qt:
        return ""
    sc = bm.get_scores(qt)
    order = sc.argsort()[::-1][:k]
    keep = [i for i in order if sc[i] > 0 and tp.notes_overlap(q, docs[i])]
    return "\n\n".join(f"[{ids[i]}] {titles[i]}: {texts[i]}" for i in keep)
notes_filter = lambda q, ctx: tp.notes_overlap(q, ctx)

# --- Qwen + LoRA ---
def _adapter_base():
    cfg = os.path.join(ADAPTER_DIR, "adapter_config.json")
    if not os.path.exists(cfg):
        raise SystemExit(f"No LoRA adapter found in {ADAPTER_DIR}/ (adapter_config.json missing). Run qwen_rag_train_eval.py first.")
    with open(cfg) as f:
        return json.load(f).get("base_model_name_or_path")
_trained_on = _adapter_base()
BASE = os.environ.get("BASE_MODEL") or _trained_on or "Qwen/Qwen2.5-1.5B-Instruct"
if _trained_on and BASE != _trained_on:
    print(f"[warning] the adapter was trained on '{_trained_on}' but BASE_MODEL='{BASE}'. A different size fails with a shape error.")
print("Qwen base model:", BASE)

qtok = AutoTokenizer.from_pretrained(BASE); qtok.padding_side = "left"
_use4 = False
if torch.cuda.is_available():
    # FIX (speed): 4-bit bitsandbytes is slower than fp16 per token. A 1.5B model needs ~3.5 GB in fp16, so with >= 6 GB VRAM use fp16
    # (and merge the LoRA below). QWEN_4BIT=1 forces the old 4-bit loading.
    _vram = torch.cuda.get_device_properties(0).total_memory / 2**30
    _use4 = os.environ.get("QWEN_4BIT") == "1" or _vram < 6
    if _use4:
        print(f"[info] Qwen in 4-bit ({_vram:.1f} GB VRAM)")
        _kw = dict(device_map="auto", quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16))
    else:
        print(f"[info] Qwen in float16 ({_vram:.1f} GB VRAM); set QWEN_4BIT=1 to force 4-bit")
        _kw = dict(device_map="auto")
    _dtype = torch.float16
else:   # 4-bit bitsandbytes needs CUDA; without it run the plain model on the CPU (slow, but it works)
    print("[warning] no CUDA GPU found: loading Qwen in float32 on the CPU (slow).")
    _kw, _dtype = {}, torch.float32
try:
    qm = AutoModelForCausalLM.from_pretrained(BASE, dtype=_dtype, **_kw)
except TypeError:   # older transformers only knows torch_dtype
    qm = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=_dtype, **_kw)
qm = PeftModel.from_pretrained(qm, ADAPTER_DIR).eval()
if torch.cuda.is_available() and not _use4 and os.environ.get("QWEN_MERGE", "1") == "1":
    try:    # merging the LoRA into the fp16 weights removes the adapter overhead on every token (same outputs up to rounding)
        qm = qm.merge_and_unload().eval()
        print("[info] LoRA merged into the base model")
    except Exception as e:
        print("[warning] LoRA merge failed, using the adapter as is:", e)

def _bad_ids(words):
    # CHANGE (quiz coach v6): token ids of words the model must NOT generate (each word in a few spellings, with and without a leading space)
    ids = []
    for w in words:
        for v in {w, w.capitalize(), w.upper(), w.title()}:
            for form in (v, " " + v):
                t = qtok(form, add_special_tokens=False)["input_ids"]
                if t and t not in ids:
                    ids.append(t)
    return ids[:800]

def qwen_generate(system, user, sample=False, max_new=None, bad_words=None):
    # CHANGE (quiz coach): optional max_new = token budget for this call (hidden short-answer call = 40, quiz teaching reply = 480)
    t = qtok.apply_chat_template([{"role": "system", "content": system}, {"role": "user", "content": user}], tokenize=False, add_generation_prompt=True)
    enc = qtok(t, return_tensors="pt", add_special_tokens=False).to(qm.device)
    opts = dict(max_new_tokens=max_new or int(os.environ.get("QWEN_MAX_NEW", "420")),   # training used 300; a list of 6-7 items with definitions + examples needs more room
                pad_token_id=qtok.pad_token_id if qtok.pad_token_id is not None else qtok.eos_token_id)
    opts.update(dict(do_sample=True, temperature=0.7, top_p=0.9) if sample else dict(do_sample=False))
    if bad_words:   # CHANGE (quiz coach v6): decoding-time ban of the words that would give a quiz answer away
        try:
            _ids = _bad_ids(bad_words)
            if _ids:
                opts["bad_words_ids"] = _ids
        except Exception as e:   # never crash a chat turn because of the ban list (the reply is still checked afterwards)
            print("[warning] bad_words ban skipped:", type(e).__name__, e)
    with torch.no_grad():
        o = qm.generate(**enc, **opts)
    return qtok.decode(o[0, enc["input_ids"].shape[1]:], skip_special_tokens=True).strip()

# --- chat loop ---
def chat():
    history = []
    quiz, topic = "", None     # quiz = active quiz text, questions separated by " || "
    print("Tutor ready. Type a message (/quit to leave).")
    print("Quiz test:  /quiz Question one text || Question two text || Question three text   (turns a quiz ON)")
    print("            /noquiz   (turns it OFF)        /topic Calculus | /topic auto   (course for the website search)")
    while True:
        try:
            msg = input("\nStudent> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not msg:
            continue
        low = msg.lower()
        if low in ("/quit", "/exit", "quit", "exit"):
            break
        if low == "/mode" or low.startswith("/mode "):          # CHANGE (v14): practice (default) = teach concepts, protect only the quiz question; exam = everything locked
            arg = msg[5:].strip().lower()
            if arg in ("exam", "practice"):
                tp.QUIZ_MODE = arg; print(f"[mode: {arg}]")
            else:
                print(f"[mode is {tp.QUIZ_MODE}; use /mode practice or /mode exam]")
            continue
        if low == "/noquiz":
            quiz = ""; tp._SHOWN.clear(); print("[quiz OFF]"); continue        # CHANGE (v12): hint ladder restarts with the next quiz
        if low == "/quiz" or low.startswith("/quiz "):
            qs = [tp.strip_options(q.strip()) for q in tp.QUIZ_SEP.split(msg[5:].strip()) if q.strip()]   # CHANGE (options fix): keep only the question statement
            if not qs:
                print("[give at least one question:  /quiz Question one || Question two]"); continue
            quiz = " || ".join(qs)
            tp._SHOWN.clear()
            print(f"[quiz ON with {len(qs)} question(s)]")
            if topic is None:                                  # CHANGE (v12): show the course the web search will use for this quiz
                print(f"[course guessed from the quiz: {tp.guess_topic(quiz) or 'none (default trusted sites)'}]")
            try:
                tp.prepare_quiz(quiz, qwen_generate)           # CHANGE (v12): ask the model once per question so unanswered-by-notes questions are protected too
            except Exception as e:
                print("[prepare_quiz skipped]", type(e).__name__, e)
            continue
        if low == "/topic" or low.startswith("/topic "):
            arg = msg[6:].strip().lower()
            if arg in ("", "auto"):
                topic = None; print("[topic: auto-detect]"); continue
            found = next((t for t in tp.TRUSTED if arg in t.lower()), None)
            if found:
                topic = found; print(f"[topic: {topic}]")
            else:
                print(f"[unknown topic; choose one of: {', '.join(tp.TRUSTED)} or 'auto']")
            continue
        eff = tp.quiz_context_for(msg, quiz, tp.last_quiz_question_in(history, quiz))   # "is the answer B?" -> with the last quiz question named
        history.append(msg)
        try:
            it = intent_of(eff, quiz)
            r = tp.answer(eff, 1 if quiz else 0, tp.quiz_hint(eff, quiz), topic, it, retrieve_notes, notes_filter, qwen_generate, quiz_text=quiz)
        except Exception as e:   # e.g. CUDA out of memory: keep the session (and the loaded models) alive
            print(f"[error] {type(e).__name__}: {e}")
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            continue
        print(f"[intent={it} | quiz={'on' if quiz else 'off'} | topic={r.get('topic')} | tier={r['tier']} | source={r['source']}]\n{r['reply']}")

if __name__ == "__main__":
    chat()