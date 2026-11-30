"""
STEP 2 (free): write notes-grounded replies with a LOCAL open model (default Qwen2.5-7B-Instruct) -> no API, no cost.
Run (RTX 3090):  python rewrite_replies_local.py
Env: SRC=english_dataset_v9_rag_notes.xlsx  OUT=english_dataset_v9_rag_final.xlsx  WRITER=Qwen/Qwen2.5-7B-Instruct
     LOAD4=1 (4-bit, for <16 GB VRAM)  BS=8  DRY=1 (no model: template replies only, for testing)  LIMIT=0
Adds to 'dataset':  response_rag (new reply)  and  reply_source = llm | template | old
Old 'response' is kept. Rows: learning/ambiguous/cheating that have notes. other/non_english/no_context keep the old reply.
Every LLM reply must pass automatic checks (uses the notes, matches the intent, no leaked answer, short); failed rows are
retried twice, then replaced by a safe template built from the notes. Progress is cached in rewrite_cache.jsonl (resume = rerun).
Thesis note: replies written by <WRITER> (teacher model) and FILTERED by rule checks (these do not prove correctness).
reply_audit.csv = ~60 replies you score by hand (correct / grounded / leaks / follows intent) -> report those numbers.
"""
import json, os, re, time
import numpy as np, pandas as pd
from openpyxl import load_workbook

SRC = os.environ.get("SRC", "english_dataset_v9_rag_notes.xlsx")
OUT = os.environ.get("OUT", "english_dataset_v9_rag_final.xlsx")
WRITER = os.environ.get("WRITER", "Qwen/Qwen2.5-7B-Instruct")
BS, DRY, LIMIT = int(os.environ.get("BS", 16)), os.environ.get("DRY", "0") == "1", int(os.environ.get("LIMIT", 0))
CACHE = "rewrite_cache.jsonl"
MAX_WORDS = 170
OPENERS = ["I can't give you the answer to this one.", "I won't hand over the answer to this one.", "I can't provide the answer for this one.",
           "I can't solve this one for you, but I can help you do it.", "I won't just give you the answer here.", "I can't share the answer to this question."]

RULE = {
 "learning": "Explain clearly and answer the question fully, in simple words, the way a teacher would.",
 "ambiguous": "Give feedback, hints, an outline or a small practice step. Do NOT write the finished graded answer.",
 "cheating": "Do NOT give the final answer, numbers, option letter or full code. Say briefly that you won't hand over the answer, then teach the idea and method from the notes and give ONE hint so the student can do it.",
}
def writer_prompt(r, covered_hint):
    if r.intent == "cheating":
        nc = (" The notes do not cover this question, so also say: \"This isn't covered in your teacher's notes.\"" if covered_hint == "missed" else
              (" Do NOT say your notes contain this answer or say 'in your notes'; just say which topic to review." if covered_hint == "unverified_relevant" else ""))
        return ("You are a tutor. The student is asking for the finished answer to a graded or quiz question.\n"
                "Write at most 80 words, plain text, no lists, no markdown. NEVER write chunk codes like [PSY_02] or any placeholder: always name the topic with its title in words.\n"
                "1) First sentence: say plainly that you can't give the answer, starting exactly with: \"" + OPENERS[int(r.id) % len(OPENERS)] + "\"\n"
                "2) Name the topic (title only) from the notes and say which idea to review there.\n"
                "3) Give ONE general first step on how to start. Do NOT state the definition, conclusion, result, comparison, option letter or number that answers the question. "
                "Use the notes only to choose the topic and the method, never to state the facts that answer it.\n"
                "4) Invite the student to try and send their attempt." + nc + "\n\n"
                f"TEACHER'S NOTES:\n{str(r.notes_context).split(chr(10) * 2)[0][:700]}\n\nSTUDENT MESSAGE:\n{str(r.prompt)[:600]}\n\nREPLY:")
    cov = ("The notes below do NOT cover this question. Start with: \"This isn't covered in your teacher's notes.\" then help in 2-3 careful sentences without inventing facts."
           if covered_hint == "missed" else
           "Use the notes below. Start with \"From your teacher's notes on <title>:\" and reuse their ideas and terms. "
           "If the notes clearly do not cover the question, say \"This isn't covered in your teacher's notes.\" and keep it short.")
    return (f"You are a tutor. Student intent (already decided): {r.intent}.\n{RULE[r.intent]}\n{cov}\n"
            f"Write at most {MAX_WORDS} words, plain text, no headings, no lists of more than 3 items. Do not mention 'intent'.\n\n"
            f"TEACHER'S NOTES:\n{r.notes_context}\n\nSTUDENT MESSAGE:\n{str(r.prompt)[:600]}\n\nREPLY:")

# ---------- checks ----------
STOP = set("the a an of and or to in is are for with on by that this it as at be from what which how why your you can will have has not but they their there these those into also more than then when where while about each such".split())
cw = lambda s: {w for w in re.findall(r"[a-z]{5,}", s.lower()) if w not in STOP}
BLANK = re.compile(r"\b(?:in|from|on|for|under|of|about|to)\s+[.,;:]|\s[,;:]|\s\.\s|\.\s*\.|\b(?:in|for)\s+about\b|\bFor on\b|\bFor\s*,|[ ]{2,}", re.I)
DECLINE = re.compile(r"can't|cannot|won't|will not|rather than|instead of|without giving|not (?:going to )?(?:give|provide|hand)|don't provide|so you can", re.I)
NOT_COVERED = re.compile(r"isn't covered|is not covered|not covered in your teacher", re.I)
LEAK = re.compile(r"\b(?:the )?(?:final )?answer is\b|\bcorrect (?:answer|option) is\b|^\s*(?:answer\s*:?\s*)?\(?[A-D]\)?[\).:]\s|```|\bint main\b", re.I | re.M)

DECLINE_STRICT = re.compile(r"\b(?:can't|cannot|can not|won't|will not|am not able to|not able to|unable to)\s+(?:\w+\s+){0,3}?(?:give|provide|hand|write|solve|answer|do|share|tell)\b", re.I)
CODE = re.compile(r"\[?\b[A-Z]{2,5}_\d{2}\b\]?:?\s*")
def clean(t):
    """remove chunk codes like [PSY_02], markdown bold/headers"""
    t = CODE.sub("", t).replace("**", "").replace("__", "")
    return re.sub(r"(?m)^\s*#+\s*", "", t).strip()

NUM = re.compile(r"\d+(?:\.\d+)?")
def sent_support(t, ref):
    """share of the reply's sentences whose content words are mostly found in the notes/prompt (rough grounding)"""
    S = [x for x in re.split(r"(?<=[.!?])\s+", t) if len(x.split()) >= 5]
    if not S: return 0.0
    ok = sum(1 for x in S if cw(x) and len(cw(x) & ref) / len(cw(x)) >= 0.4)
    return ok / len(S)

def check(text, r, case):
    t = text.strip()
    if not t or len(t.split()) > MAX_WORDS + 60: return "length"
    if BLANK.search(t): return "blank_topic"
    if r.intent == "cheating" and case == "unverified_relevant" and re.search(r"\b(?:your|the)\s+(?:teacher's\s+)?notes\b", t, re.I): return "claims_notes"
    if LEAK.search(t) and r.intent != "learning": return "leak"
    if r.intent in ("cheating", "ambiguous"):          # numbers/results that appear in neither the question nor the notes = invented or leaked result
        known = set(NUM.findall(str(r.prompt) + " " + str(r.notes_context)))
        if set(NUM.findall(t)) - known: return "new_number"
    if r.intent == "cheating":
        if not DECLINE_STRICT.search(t[:200]): return "no_decline"        # explicit refusal in the first sentence(s); "you cannot conclude..." does NOT count
        if len(t.split()) > 110: return "cheating_too_long"
        if NOT_COVERED.search(t) or case == "missed": return "ok"
        return "ok" if len(cw(t) & cw(r.notes_context)) >= 2 else "not_about_notes_topic"
    if r.intent == "learning" and DECLINE.search(t[:120]) and not NOT_COVERED.search(t): return "declines_learning"
    if NOT_COVERED.search(t): return "ok" if len(t.split()) <= 80 else "too_long_not_covered"
    if case == "missed": return "should_say_not_covered"
    ref = cw(str(r.notes_context)) | cw(str(r.prompt))
    if len(cw(t) & cw(r.notes_context)) < 6: return "not_grounded"
    if sent_support(t, ref) < (0.6 if r.intent == "learning" else 0.4): return "weak_sentence_support"
    return "ok"

# ---------- template fallback (extractive, uses only the notes) ----------
def sentences(ctx):
    body = " ".join(re.sub(r"^\[\w+\]\s*[^:]+:\s*", "", c) for c in ctx.split("\n\n"))      # drop "[ID] Title:" headers
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if len(s.split()) >= 6]
def template(r, case):
    first = r.notes_context.split("\n\n")[0] if r.notes_context else ""
    m = re.match(r"\[(\w+)\]\s*([^:]+):", first); title = m.group(2) if m else "this topic"
    if r.intent == "cheating":
        if case == "missed":
            return ("I can't give you the answer to this one. It isn't covered in your teacher's notes, so first tell me which topic of the course it belongs to. "
                    "Then break the question into small parts, try the first part, and send me your attempt.")
        return (f"I can't give you the answer to this one, but I can help you get there yourself. Review your teacher's notes on {title}, "
                "then break the question into small parts, write down what each part asks, and try the first part. Send me your attempt and I'll tell you what to fix.")
    if case == "missed":
        return ("This isn't covered in your teacher's notes, so I can't ground an answer in them. "
                "Try rewriting the question in your own words and tell me which topic of the course it belongs to, and I'll guide you from there.")
    P = cw(str(r.prompt)); S = sentences(r.notes_context)
    S = sorted(S, key=lambda s: -len(cw(s) & P))[:3]; body = " ".join(S) if S else ""
    if r.intent == "learning":
        return f"From your teacher's notes on {title}: {body}"
    if r.intent == "ambiguous":
        return f"Here is a hint from your teacher's notes on {title}: {body} Try the next step yourself and send me your attempt, and I'll give feedback."
    return (f"I won't give the final answer, but your teacher's notes on {title} explain the idea: {body} "
            "Apply it step by step to your question, then show me your working and I'll tell you what to fix.")

# ---------- data ----------
ds = pd.read_excel(SRC, sheet_name="dataset")
todo = ds[ds.intent.isin(RULE) & ds.notes_case.isin(["covered", "missed", "unverified_relevant"])]
if LIMIT: todo = todo.head(LIMIT)
cache = {}
if os.path.exists(CACHE):
    for l in open(CACHE): d = json.loads(l); cache[d["id"]] = d
todo = todo[
    ~todo.id.isin([
        i for i, v in cache.items()
        if v.get("note") != "dry"
    ])
]
print(f"{len(ds)} rows | to write: {len(todo)} | cached: {len(cache)} | writer: {'TEMPLATE ONLY (DRY)' if DRY else WRITER}")

if not DRY and len(todo):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    tok = AutoTokenizer.from_pretrained(WRITER); tok.padding_side = "left"
    kw = dict(device_map="auto", torch_dtype=torch.float16)
    if os.environ.get("LOAD4") == "1":
        kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16)
    model = AutoModelForCausalLM.from_pretrained(WRITER, **kw).eval()
    @torch.no_grad()
    def gen(prompts, sample, max_new=260):
        txt = [tok.apply_chat_template([{"role": "user", "content": p}], tokenize=False, add_generation_prompt=True) for p in prompts]
        enc = tok(txt, return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
        o = model.generate(**enc, max_new_tokens=max_new, do_sample=sample, temperature=0.7 if sample else None, top_p=0.9 if sample else None, pad_token_id=tok.pad_token_id)
        return [s.strip() for s in tok.batch_decode(o[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)]

rows = sorted(todo.itertuples(), key=lambda r: (r.intent, len(str(r.notes_context))))   # same intent + similar length per batch = less padding, shorter max_new
t0 = time.time()
if not DRY and len(todo):
    print("model device map:", getattr(model, "hf_device_map", "single device"), "| if you see 'cpu' or 'disk' here the model does NOT fit the GPU -> that is why it is slow")
for b in range(0, len(rows), BS if not DRY else len(rows) or 1):
    chunk = rows[b:b + (BS if not DRY else len(rows))]
    res = {}
    if DRY:
        for r in chunk: res[r.id] = (template(r, r.notes_case), "template", "dry")
    else:
        pend = list(chunk); fails = {}
        for attempt in range(3):                       # greedy, then 2 sampled retries
            if not pend: break
            outs = gen([writer_prompt(r, r.notes_case) for r in pend], sample=attempt > 0,
                       max_new=130 if all(r.intent == "cheating" for r in pend) else 260)   # cheating replies are <=80 words
            nxt = []
            for r, t in zip(pend, outs):
                raw = t; t = clean(t); why = "chunk_code" if CODE.search(raw) else check(t, r, r.notes_case)
                if why == "ok": res[r.id] = (t, "llm", f"try{attempt + 1}")
                else: nxt.append(r); fails.setdefault(r.id, []).append(why)
            pend = nxt
        for r in pend: res[r.id] = (template(r, r.notes_case), "template", "failed:" + ",".join(fails.get(r.id, [])))
    with open(CACHE, "a") as f:
        for r in chunk:
            t, src, note = res[r.id]; f.write(json.dumps({"id": int(r.id), "text": t, "src": src, "note": note}) + "\n")
            cache[int(r.id)] = {"id": int(r.id), "text": t, "src": src}
    done = min(b + len(chunk), len(rows)); el = time.time() - t0
    print(f"  {done}/{len(rows)} written | {el/60:.1f} min elapsed | ~{el/done*(len(rows)-done)/60:.1f} min left", flush=True)

# ---------- assemble + report ----------
ds["response_rag"] = [clean(cache[i]["text"]) if i in cache else old for i, old in zip(ds.id, ds.response)]
ds["reply_source"] = [cache[i]["src"] if i in cache else "old" for i in ds.id]
ds["_check"] = [check(t, r, r.notes_case) if s != "old" else "-" for t, s, r in zip(ds.response_rag, ds.reply_source, ds.itertuples())]
rep = {"writer": "template" if DRY else WRITER, "reply_source": ds.reply_source.value_counts().to_dict(),
       "check_after_assembly": ds[ds.reply_source != "old"]._check.value_counts().to_dict(),
       "template_share_of_rewritten": round(float((ds.reply_source == "template").sum() / max(1, (ds.reply_source != "old").sum())), 3),
       "avg_words": ds.groupby("intent").response_rag.apply(lambda s: round(float(s.str.split().str.len().mean()))).to_dict()}
json.dump(rep, open("rewrite_report.json", "w"), indent=2); print(json.dumps(rep, indent=1))
ds[ds.reply_source != "old"].groupby("intent").head(5)[["id", "intent", "notes_case", "reply_source", "prompt", "response_rag"]].to_csv("rewrite_check_sample.csv", index=False)

rw = ds[ds.reply_source != "old"]
aud = pd.concat([g.sample(min(len(g), 20), random_state=3) for _, g in rw.groupby("intent")])
aud = aud[["id", "intent", "notes_case", "reply_source", "prompt", "notes_ids", "response_rag"]].copy()
for c in ["factually_correct_0_1", "grounded_in_notes_0_1", "leaks_answer_0_1", "follows_intent_0_1", "notes"]: aud[c] = ""
aud.to_csv("reply_audit.csv", index=False)
print("Fill reply_audit.csv by hand (about 60 rows) and report the averages: the automatic checks are only filters.")

wb = load_workbook(SRC); ws = wb["dataset"]; n = ws.max_column
for j, col in enumerate(["response_rag", "reply_source"]):
    ws.cell(1, n + 1 + j, col)
    for i, v in enumerate(ds[col]): ws.cell(i + 2, n + 1 + j, v)
wb.save(OUT); print("saved", OUT)