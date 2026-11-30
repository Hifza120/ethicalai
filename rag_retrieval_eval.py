"""
Step 2: retrieval over kb_notes + recall@k.   Run: python rag_retrieval_eval.py
Compares BM25, bge-small (dense, FAISS) and a hybrid (rank fusion), with and without topic filter.
Needs: pip install faiss-cpu sentence-transformers rank_bm25 pandas openpyxl
If sentence-transformers/bge cannot load, only BM25 runs.
Output: retrieval_metrics.json  +  prints a table.  Use the winner as retrieve(query, topic=None, k=3) in Step 3.
"""
import json, os, re
import numpy as np, pandas as pd
from rank_bm25 import BM25Okapi

F = next(p for p in ("english_dataset_v9_rag.xlsx", "/mnt/user-data/uploads/english_dataset_v9_rag.xlsx") if os.path.exists(p))
x = pd.ExcelFile(F)
kb, qz, ds = x.parse("kb_notes"), x.parse("quizzes"), x.parse("dataset")
ids, tops = kb.chunk_id.values, kb.topic.values
docs = (kb.title + ". " + kb.text).tolist()
tok = lambda s: re.findall(r"[a-z0-9]+", s.lower())
bm = BM25Okapi([tok(d) for d in docs])

# ---- dense index (bge-small + FAISS, cosine via inner product on normalized vectors) ----
dense = None
try:
    import faiss
    from sentence_transformers import SentenceTransformer
    enc = SentenceTransformer("BAAI/bge-small-en-v1.5")
    E = enc.encode(docs, normalize_embeddings=True).astype("float32")
    index = faiss.IndexFlatIP(E.shape[1]); index.add(E)
    QP = "Represent this sentence for searching relevant passages: "     # bge query prefix
    def dense(q):
        v = enc.encode([QP + q], normalize_embeddings=True).astype("float32")
        s, i = index.search(v, len(docs))
        out = np.zeros(len(docs)); out[i[0]] = s[0]; return out
except Exception as e:
    print("[dense skipped]", e)

def rrf(*score_lists, c=60):                       # reciprocal rank fusion
    tot = np.zeros(len(docs))
    for s in score_lists:
        rank = np.empty(len(docs)); rank[np.argsort(-s)] = np.arange(len(docs))
        tot += 1.0 / (c + rank)
    return tot

def retrieve(query, topic=None, k=3, method="hybrid"):
    s_bm = bm.get_scores(tok(query))
    s = rrf(s_bm, dense(query)) if (method == "hybrid" and dense) else (dense(query) if method == "dense" and dense else s_bm)
    s = s.copy()
    if topic: s[tops != topic] = -1e9              # topic known only when a quiz is active
    return [ids[i] for i in np.argsort(-s)[:k]]

# ---- gold sets ----
rows = []
for r in qz.itertuples():
    for i, (q, c) in enumerate(zip([q.strip() for q in r.questions.split("||")],
                                   [c.strip() for c in r.question_chunk_ids.split("|")]), 1):
        rows.append((r.quiz_id, i, r.topic, q, c))
Q = pd.DataFrame(rows, columns=["quiz_id", "qno", "topic", "q", "gold"])

qtopic = dict(zip(qz.quiz_id, qz.topic)); gold = {(a, b): c for a, b, c in zip(Q.quiz_id, Q.qno, Q.gold)}
qa = {r.quiz_id: [q.strip() for q in r.questions.split("||")] for r in qz.itertuples()}
W = lambda s: {w for w in tok(s) if len(w) > 3}
P = []
for r in ds[ds.topic != "General"].itertuples():     # prompts that paste a question of THEIR topic's quizzes
    pw, best, bs = W(str(r.prompt)), None, 0
    for qid, qs in qa.items():
        if qtopic[qid] != r.topic: continue
        for i, q in enumerate(qs, 1):
            qw = W(q)
            if qw and len(qw & pw) / len(qw) > bs: bs, best = len(qw & pw) / len(qw), (qid, i)
    if bs >= 0.8 and len(pw) >= 6: P.append((r.topic, r.variant, str(r.prompt), gold[best]))
P = pd.DataFrame(P, columns=["topic", "variant", "q", "gold"])

def recall(df, method, filt, ks=(1, 3, 5)):
    h = dict.fromkeys(ks, 0)
    for r in df.itertuples():
        top = retrieve(r.q, r.topic if filt(r) else None, max(ks), method)
        for k in ks: h[k] += r.gold in top[:k]
    return {f"recall@{k}": round(v / len(df), 3) for k, v in h.items()}

res = {}
for m in ["bm25"] + (["dense", "hybrid"] if dense else []):
    res[m] = {"quiz_questions_global": recall(Q, m, lambda r: False),
              "quiz_questions_topic_filter": recall(Q, m, lambda r: True),
              "student_prompts_global": recall(P, m, lambda r: False),
              "student_prompts_filter_if_quiz_active": recall(P, m, lambda r: r.variant != "no_quiz")}
    print(m, json.dumps(res[m], indent=1))
json.dump(res, open("retrieval_metrics.json", "w"), indent=2)
