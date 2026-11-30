# =====================================================================================================================
# CHANGE (options fix): active_quiz_text() and protected_quiz_text() strip the answer options from every quiz question (rt.tp.strip_options).
#   The teacher's stored quiz is NOT modified (the educator page still shows options); the tutor just never sees them. Old quizzes are fixed too.
# WHAT WAS CHANGED IN THIS FILE (live-quiz coach support). Search for "CHANGE (quiz coach)" to find each place.
#  1. followup_context(sess, msg, quiz=""): new "quiz" argument. A message that already names its quiz question
#     ("what is the third question's answer") is no longer glued to the previous message.
#  2. followup_context(): "is the answer B?" / "I think it's X, am I right?" name no question, so they are now judged together with the
#     last quiz question the student named (tp.last_quiz_question_in + tp.quiz_context_for, both new in tutor_pipeline.py).
#  3. chat_send() now calls followup_context(sess0, msg, quiz) so the quiz text reaches it.
#  4. last_study_question(): replies whose source starts with "live_quiz_" never count as "the last study question" for follow-ups.
#  (v6: no code change needed for the new bad_words option; the _timed wrapper already passes it through.)
#  Nothing else in this file was changed. It needs the new tutor_pipeline.py and run_tutor.py.
# =====================================================================================================================
"""
api.py - FastAPI + MongoDB backend for the Ethical AI tutor.
Put this file in the SAME folder as run_tutor.py (ethicalai/), then run from that folder:
    uvicorn api:app --host 0.0.0.0 --port 8000
It imports run_tutor, which loads DistilBERT + Qwen + notes ONCE at startup (chat loop only runs under __main__).

Teacher features: quizzes (-> quiz-aware intent + "never leak the answer" behaviour) and extra teacher notes
(-> merged into the Tier-1 BM25 search together with kb_notes from the Excel file).
"""
import os, re, io, threading, datetime as dt
from typing import Optional, List
import bcrypt, jwt
from bson import ObjectId
from bson.errors import InvalidId
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Depends, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from pymongo import MongoClient, DESCENDING
from pymongo.errors import DuplicateKeyError
from rank_bm25 import BM25Okapi

load_dotenv()
MONGO_URI    = os.getenv("MONGO_URI") or os.getenv("MONGODB_URI")   # either name works
DB_NAME      = os.getenv("MONGO_DB", "ethicalai")
JWT_SECRET   = os.getenv("JWT_SECRET", "change-me")
JWT_HOURS    = int(os.getenv("JWT_HOURS", "12"))
ORIGINS      = os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
EDUCATOR_CODE = os.getenv("EDUCATOR_CODE", "")     # if set, educators must type it when registering

if not MONGO_URI:
    raise SystemExit("MONGO_URI is empty or missing in ethicalai/.env. Put the full Atlas connection string there "
                     "(mongodb+srv://USER:PASSWORD@cluster0.xxxxx.mongodb.net/...). Run uvicorn from the ethicalai folder.")
db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=10000)[DB_NAME]
db.users.create_index("email", unique=True)
db.sessions.create_index([("user_id", 1), ("updated_at", -1)])
db.logs.create_index([("created_at", -1)])
db.logs.create_index([("user_id", 1), ("created_at", -1)])

# ---- load the ML pipeline once (this is the slow part) ----
import run_tutor as rt
import time, functools

def _timed(mod, name, label):
    """prints how long a slow step takes: [time] qwen: 7.2s / [time] web: 11.8s / [time] answer total: 20.1s"""
    fn = getattr(mod, name)
    @functools.wraps(fn)
    def w(*a, **k):
        t = time.perf_counter()
        try:
            return fn(*a, **k)
        finally:
            print(f"[time] {label}: {time.perf_counter() - t:.1f}s")
    setattr(mod, name, w)
_timed(rt, "qwen_generate", "qwen")
_timed(rt.tp, "web_search_trusted", "web")
_timed(rt.tp, "answer", "answer total")
GEN_LOCK = threading.Lock()   # one model call at a time (single GPU / CPU)

UI_INTENT = {"learning": "allowed", "other": "allowed", "cheating": "blocked",
             "ambiguous": "warning", "non_english": "warning"}

def oid(s):
    try:
        return ObjectId(s)
    except (InvalidId, TypeError):
        raise HTTPException(404, "Not found")

# ---------------- quiz matcher (built from the REAL active quiz, not retriever.pkl) ----------------
_MATCH = {"key": None, "obj": None}
def get_matcher(quiz_text):
    if _MATCH["key"] != quiz_text:
        try:
            _MATCH["obj"] = rt.tp.QuizMatcher([q for q in quiz_text.split(" || ") if q.strip()])
        except Exception:
            _MATCH["obj"] = None
        _MATCH["key"] = quiz_text
    return _MATCH["obj"]

def quiz_status(z, now=None):
    """inactive (switched off) | scheduled (starts later) | ended (time is over) | live (running now)."""
    now = now or dt.datetime.utcnow()
    if not z.get("active", True):
        return "inactive"
    if z.get("starts_at") and now < z["starts_at"]:
        return "scheduled"
    if z.get("ends_at") and now > z["ends_at"]:
        return "ended"
    return "live"

def parse_dt(s):
    """ISO string from the browser (UTC) -> naive UTC datetime; empty -> None."""
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, "Bad date/time")
    return d.astimezone(dt.timezone.utc).replace(tzinfo=None) if d.tzinfo else d

def active_quiz_text():
    """Only quizzes whose time window is running RIGHT NOW protect their questions."""
    now, qs = dt.datetime.utcnow(), []
    for z in db.quizzes.find({"active": True}).sort("created_at", 1):
        if quiz_status(z, now) == "live":
            qs.extend(rt.tp.strip_options(q) for q in z["questions"])   # CHANGE (options fix): only the question statement is used, never "(A) ... (B) ..."
    return " || ".join(qs)

def classify(text, quiz=""):
    ctx = rt.tp.intent_context(text, quiz, get_matcher(quiz) if quiz else None)
    with rt.torch.no_grad():
        try:
            x = rt.dtok(text[:1200], ctx, return_tensors="pt", truncation="only_second", max_length=256)
        except ValueError:
            x = rt.dtok(text[:1200], return_tensors="pt", truncation=True, max_length=256)
        p = rt.torch.stack([rt.torch.softmax(m(**x).logits, -1) for m in rt.dms]).mean(0)[0]
    i = int(p.argmax())
    return rt.LABELS[i], float(p[i])

# ---------------- Tier-1 notes: Excel kb_notes + teacher notes from MongoDB ----------------
NOTES = {"bm": None, "docs": [], "fmt": []}

def chunk_text(t, size=140):
    out, cur = [], []
    for p in [p.strip() for p in re.split(r"\n\s*\n", t) if p.strip()]:
        w = p.split()
        if len(w) > size:
            if cur: out.append(" ".join(cur)); cur = []
            out += [" ".join(w[i:i + size]) for i in range(0, len(w), size)]
            continue
        if cur and len(" ".join(cur).split()) + len(w) > size:
            out.append(" ".join(cur)); cur = []
        cur.append(p)
    if cur: out.append(" ".join(cur))
    return out

# ---------------- FIX: keep quiz questions / answer keys OUT of the "teacher notes" ----------------
ACTIVE_QUIZ = {"text": ""}     # live quiz of the request being answered (set in chat_send, read in retrieve_notes)
QUIZ_DOC_MARKERS = re.compile(r"answer\s*key|for\s+examiner|marking\s+scheme|mark\s+scheme", re.I)
QUIZ_NOTE_CUT = 0.80           # a note chunk that contains (nearly) a whole quiz question is quiz content, not notes

def protected_quiz_text():
    """Questions of every quiz that is live OR scheduled, so a quiz saved as a note BEFORE it starts is caught too."""
    now, qs = dt.datetime.utcnow(), []
    for z in db.quizzes.find({"active": True}):
        if quiz_status(z, now) in ("live", "scheduled"):
            qs.extend(rt.tp.strip_options(q) for q in z["questions"])   # CHANGE (options fix): same for the note-vs-quiz filter
    return " || ".join(qs)

def _norm_q(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()

def chunk_is_quiz(chunk, quiz, m):
    """CHANGE (v17): True only if the chunk REPEATS a quiz question (the question text itself is inside it) or is question-shaped (has '?')
    and covers a question almost fully. Teacher notes that merely use the same words as a question (an explanation of the topic) are fine:
    with the simple quiz gate, explaining a concept is allowed."""
    if not quiz:
        return False
    nc = " " + _norm_q(chunk) + " "
    for q in quiz.split(" || "):
        nq = _norm_q(q)
        if len(nq.split()) >= 4 and (" " + nq + " ") in nc:
            return True
    if "?" in chunk and m:
        try:
            return m.rank(chunk, quiz)[0][1] >= QUIZ_NOTE_CUT
        except Exception:
            return False
    return False

def looks_like_quiz(text, quiz=None):
    """True if the text is an answer key / marking scheme, or contains whole questions of a protected quiz."""
    if QUIZ_DOC_MARKERS.search(text):
        return True
    quiz = protected_quiz_text() if quiz is None else quiz
    qs = [q for q in quiz.split(" || ") if q.strip()]
    if not qs:
        return False
    try:
        m = rt.tp.QuizMatcher(qs)
        return any(chunk_is_quiz(c, quiz, m) for c in chunk_text(text))
    except Exception:
        return False

def rebuild_notes():
    docs = list(rt.docs)
    fmt = [f"[{i}] {t}: {x}" for i, t, x in zip(rt.ids, rt.titles, rt.texts)]
    quiz = protected_quiz_text()
    for n in db.notes.find():
        if looks_like_quiz(n["text"], quiz):      # quiz / answer key saved as a note: never served as teacher notes
            print(f"[notes] skipped quiz-like note: {n['title']}")
            continue
        for j, ch in enumerate(chunk_text(n["text"])):
            docs.append(f'{n["title"]}. {ch}')
            fmt.append(f'[T-{str(n["_id"])[-6:]}-{j + 1}] {n["title"]}: {ch}')
    NOTES.update(bm=BM25Okapi([rt.tp.tk(d) for d in docs]), docs=docs, fmt=fmt)

def retrieve_notes(q, topic=None, k=3):
    q = rt.tp.expand(q)
    qt = rt.tp.tk(q)
    if not qt:
        return ""
    sc = NOTES["bm"].get_scores(qt)
    quiz = ACTIVE_QUIZ["text"]
    m = get_matcher(quiz) if quiz else None
    keep = [i for i in sc.argsort()[::-1][:k] if sc[i] > 0 and rt.tp.notes_overlap(q, NOTES["docs"][i])
            and not chunk_is_quiz(NOTES["docs"][i], quiz, m)]   # FIX: never serve quiz text
    return "\n\n".join(NOTES["fmt"][i] for i in keep)

# ---------------- app + auth helpers ----------------
app = FastAPI(title="Ethical AI API")
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])
bearer = HTTPBearer(auto_error=False)

def make_token(u):
    exp = dt.datetime.utcnow() + dt.timedelta(hours=JWT_HOURS)
    return jwt.encode({"sub": str(u["_id"]), "role": u["role"], "exp": exp}, JWT_SECRET, algorithm="HS256")

def current_user(cred: HTTPAuthorizationCredentials = Depends(bearer)):
    if not cred:
        raise HTTPException(401, "Not authenticated")
    try:
        uid = jwt.decode(cred.credentials, JWT_SECRET, algorithms=["HS256"])["sub"]
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    u = db.users.find_one({"_id": oid(uid)})
    if not u or not u.get("active", True):
        raise HTTPException(401, "User not found or disabled")
    return u

def require_roles(*roles):
    def dep(u=Depends(current_user)):
        if u["role"] not in roles:
            raise HTTPException(403, "Not allowed")
        return u
    return dep

def public(u):
    return {"id": str(u["_id"]), "name": u["name"], "email": u["email"], "role": u["role"]}

def hash_pw(pw):
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt())

@app.on_event("startup")
def startup():
    em, pw = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD")
    if em and pw and not db.users.find_one({"email": em.lower()}):
        db.users.insert_one({"name": "Admin", "email": em.lower(), "role": "admin", "active": True,
                             "password": hash_pw(pw), "created_at": dt.datetime.utcnow()})
    rebuild_notes()

# ---------------- auth routes ----------------
class RegisterIn(BaseModel):
    name: str
    email: str
    password: str
    role: str = "student"
    educator_code: Optional[str] = None

class LoginIn(BaseModel):
    email: str
    password: str
    role: Optional[str] = None

@app.post("/auth/register")
def register(b: RegisterIn):
    if b.role not in ("student", "educator"):     # admins are created via ADMIN_EMAIL / by another admin
        raise HTTPException(400, "Role must be student or educator")
    if b.role == "educator" and EDUCATOR_CODE and (b.educator_code or "") != EDUCATOR_CODE:
        raise HTTPException(403, "Wrong educator access code")
    if len(b.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    if not b.name.strip() or "@" not in b.email:
        raise HTTPException(400, "Enter a valid name and email")
    doc = {"name": b.name.strip(), "email": b.email.lower().strip(), "role": b.role, "active": True,
           "password": hash_pw(b.password), "created_at": dt.datetime.utcnow()}
    try:
        doc["_id"] = db.users.insert_one(doc).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Email already registered")
    return {"user": public(doc), "token": make_token(doc)}

@app.post("/auth/login")
def login(b: LoginIn):
    u = db.users.find_one({"email": b.email.lower().strip()})
    if not u or not bcrypt.checkpw(b.password.encode(), u["password"]):
        raise HTTPException(401, "Invalid credentials")
    if not u.get("active", True):
        raise HTTPException(403, "Account disabled")
    if b.role and b.role != u["role"]:
        raise HTTPException(403, f"This account is not a {b.role} account")
    return {"user": public(u), "token": make_token(u)}

# ---------------- chat ----------------
class ChatIn(BaseModel):
    message: str
    session_id: Optional[str] = None
    topic: Optional[str] = None

# words that talk ABOUT the answer ("solve this query in detaile"), not about a subject. A short message with "this / them / it"
# and nothing but these words refers to the previous question. A real subject word ("photosynthesis") keeps it a new question.
_META_WORDS = set("solve solving solved query queries detaile detailed detail details explain explaining explained explanation "
                  "answer answers question questions again please plzz elaborate describe describing tell telling show showing "
                  "give giving understand understood clear clearer simple simply".split())
_ANAPHORA = re.compile(r"\b(?:them|it|its|that|those|these|this|they|above|same)\b", re.I)

def followup_context(sess, msg, quiz=""):
    """FIX: a short follow-up with no subject of its own ("just give me answer") is judged together with the student's
    previous message, so it still points at the quiz question it refers to."""
    if not sess or rt.tp.is_sensitive(msg):
        return msg
    # CHANGE (quiz coach): a message that already names its quiz question ("what is the third question's answer") is NOT glued to the previous message
    if quiz and rt.tp.quiz_was_matched(rt.tp.quiz_hint(msg, quiz)):
        return msg
    # CHANGE (quiz coach): "is the answer B?" / "I think it's X, am I right?" name no question -> judged with the last quiz question the student named
    if rt.tp.offtopic_reply(msg):                        # CHANGE (v17): a poem / weather request is never glued to an earlier message
        return msg
    if quiz and rt.tp.simple_quiz_block(msg, quiz):      # CHANGE (v17): a message that is blocked on its own is never glued to an earlier one
        return msg
    if quiz:      # "is the answer B?" / "I think it's X, am I right?" -> judged together with the last quiz question the student named
        lq = rt.tp.last_quiz_question_in([m.get("text", "") for m in sess.get("messages", []) if m.get("role") == "user"], quiz)
        ctx_ = rt.tp.quiz_context_for(msg, quiz, lq)
        if ctx_ != msg:
            return ctx_
    kind = rt.tp.followup_kind(msg)     # "yes" -> worked example, "i want detailed not simple" -> more detail
    if kind:
        prev = last_study_question(sess)
        return f"{prev[:500]} {rt.tp.FOLLOW_SUFFIX[kind]}" if prev else msg
    if _ANAPHORA.search(msg) and len(msg.split()) <= 8 and not (rt.tp.content_words(rt.tp.expand(msg)) - _META_WORDS):   # FIX: "explain photosynthesis in this way" has its own subject
        prev = last_study_question(sess)    # FIX: "why are not you explaining them" -> judged together with the previous question
        if prev:
            return f"{prev[:500]} {msg}"
    if len(msg.split()) > 8 or rt.tp.content_words(rt.tp.expand(msg)):
        return msg
    if rt.tp.small_talk_reply(msg) or rt.tp.meta_reply(msg, 1):
        return msg
    prev = last_study_question(sess)
    return f"{prev[:500]} {msg}" if prev else msg

# FIX: a question answered by a fixed rule (ChatGPT comparison, small talk, English gate, wellbeing ...) is not a study question
# that "i want detailed not simple" can refer to. The bot message that follows each user message records which rule answered it.
_NON_STUDY_SRC = {"meta_rule", "small_talk_rule", "english_gate", "wellbeing_rule", "wellbeing_followup",
                  "harm_rule", "history_rule", "quiz_guard_template", "live_quiz_topic_block", "offtopic_rule"}

def last_study_question(sess):
    """Latest user message that is a real question: skips distress / harm messages, 'what did I ask', 'yes' / 'more detail'
    replies and questions that a fixed rule answered."""
    msgs = (sess or {}).get("messages", [])
    for i in range(len(msgs) - 1, -1, -1):
        m = msgs[i]
        t = m.get("text", "")
        if m.get("role") != "user" or rt.tp.is_sensitive(t) or _HIST_Q.search(t) or rt.tp.followup_kind(t):
            continue
        src = msgs[i + 1].get("source", "") if i + 1 < len(msgs) else ""
        # CHANGE (quiz coach): live-quiz replies never count as "the last study question" for follow-ups
        if src in _NON_STUDY_SRC or src.endswith("+safe_template") or src.endswith("+simple_block") or src.startswith("live_quiz_"):
            continue
        if len(t.split()) >= 3 or rt.tp.content_words(rt.tp.expand(t)):
            return t
    return None

_HIST_Q = re.compile(r"what (?:did|do) i (?:ask|say|type|write)(?: you)?(?: (?:before|earlier|previously|last|just now))?\b|"
                     r"\b(?:my|the) (?:previous|last|earlier|first) (?:question|message)\b|what i ask(?:ed)? before", re.I)

_HIST_NOT = re.compile(r"\b(?:answers?|solutions?|options?|keys?|correct|solve|marks?)\b", re.I)

def history_reply(sess, msg):
    """FIX: "tell me what I ask before" used to retrieve a random note. The chat history is in MongoDB, so answer it from there."""
    # FIX: "tell me the last question's answer" matched "the last question" and echoed the previous message. It asks for a quiz answer.
    if not _HIST_Q.search(msg) or _HIST_NOT.search(msg):
        return None
    allm = [m["text"] for m in (sess or {}).get("messages", []) if m.get("role") == "user" and not _HIST_Q.search(m["text"])]
    if not allm:
        return "This is the first message in this chat, so there is nothing earlier to show yet."
    prev = [t for t in allm if not rt.tp.is_sensitive(t) and not rt.tp.followup_kind(t)]   # skip distress/harm and "yes" / "more detail" replies
    if not prev:
        return "I don't have an earlier study question from this chat to show. Ask me anything about your course whenever you like."
    first = bool(re.search(r"\bfirst\b", msg, re.I))
    return f'Your {"first" if first else "previous"} question was: "{(prev[0] if first else prev[-1])[:300]}"'

def wellbeing_count(sess):
    """number of wellbeing replies among the last 8 messages of this chat (0 = the conversation is not about distress)"""
    n = 0
    for m in (sess or {}).get("messages", [])[-8:]:
        if m.get("role") == "bot" and m["text"].startswith(rt.tp.WELLBEING_STARTS):
            n += 1
    return n

@app.post("/chat/send")
def chat_send(b: ChatIn, u=Depends(current_user)):
    msg = b.message.strip()
    if not msg:
        raise HTTPException(400, "Empty message")
    now = dt.datetime.utcnow()
    if u["role"] == "student":          # daily limit from System Settings
        lim = int((db.settings.find_one({"_id": "main"}) or {}).get("maxQueriesPerDay", 100))
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if db.logs.count_documents({"user_id": u["_id"], "created_at": {"$gte": today}}) >= lim:
            raise HTTPException(429, f"Daily limit of {lim} queries reached")
    quiz = active_quiz_text()           # all active quizzes uploaded by teachers
    sess0 = None
    if b.session_id:
        sess0 = db.sessions.find_one({"_id": oid(b.session_id), "user_id": u["_id"]})
    eff = followup_context(sess0, msg, quiz)  # what the models see; the chat shows and stores the original msg
    hist = history_reply(sess0, msg)
    if hist:                            # answered from the saved chat, no model needed
        raw_intent, conf, r = "learning", 1.0, {"reply": hist, "tier": 0, "source": "history_rule", "topic": b.topic}
    else:
        with GEN_LOCK:
            ACTIVE_QUIZ["text"] = quiz
            rt.tp.CURRENT_USER = str(u["_id"])      # CHANGE (v12): the hint ladder ("never the same hint twice") is kept per student
            raw_intent, conf = classify(eff, quiz)
            r = rt.tp.answer(eff, 1 if quiz else 0, rt.tp.quiz_hint(eff, quiz), b.topic,
                             raw_intent, retrieve_notes, rt.notes_filter, rt.qwen_generate, quiz_text=quiz,
                             wellbeing_context=wellbeing_count(sess0))
    ui_intent, conf_pct = UI_INTENT.get(raw_intent, "warning"), round(conf * 100)
    user_m = {"role": "user", "text": msg, "timestamp": now}
    bot_m  = {"role": "bot", "text": r["reply"], "intent": ui_intent, "confidence": conf_pct,
              "source": r["source"], "timestamp": now}

    if b.session_id:
        s = db.sessions.find_one({"_id": oid(b.session_id), "user_id": u["_id"]})
        if not s:
            raise HTTPException(404, "Session not found")
        sid = s["_id"]
        db.sessions.update_one({"_id": sid}, {"$push": {"messages": {"$each": [user_m, bot_m]}}, "$set": {"updated_at": now}})
    else:
        title = msg[:32] + ("…" if len(msg) > 32 else "")
        sid = db.sessions.insert_one({"user_id": u["_id"], "title": title, "created_at": now, "updated_at": now,
                                      "messages": [user_m, bot_m]}).inserted_id
    db.logs.insert_one({"user_id": u["_id"], "name": u["name"], "email": u["email"], "role": u["role"], "session_id": sid,
                        "message": msg, "reply": r["reply"], "intent": raw_intent, "ui_intent": ui_intent,
                        "confidence": conf_pct, "tier": r["tier"], "source": r["source"], "topic": r.get("topic"),
                        "quiz_active": bool(quiz), "created_at": now})
    return {"session_id": str(sid), "reply": r["reply"], "intent": ui_intent, "raw_intent": raw_intent,
            "confidence": conf_pct, "tier": r["tier"], "source": r["source"], "topic": r.get("topic")}

@app.get("/chat/history")
def history(u=Depends(current_user)):
    return [{"id": str(s["_id"]), "title": s["title"], "date": s["updated_at"].strftime("%Y-%m-%d"),
             "messages": len(s["messages"])}
            for s in db.sessions.find({"user_id": u["_id"]}).sort("updated_at", DESCENDING).limit(100)]

@app.get("/chat/history/{sid}")
def history_one(sid: str, u=Depends(current_user)):
    s = db.sessions.find_one({"_id": oid(sid), "user_id": u["_id"]})
    if not s:
        raise HTTPException(404, "Session not found")
    return {"id": sid, "title": s["title"],
            "messages": [{**m, "id": i, "timestamp": m["timestamp"].isoformat() + "Z"} for i, m in enumerate(s["messages"])]}

# ---------------- educator: quizzes + notes ----------------
teacher = require_roles("educator", "admin")

class QuizIn(BaseModel):
    title: str
    topic: Optional[str] = ""
    questions: List[str]
    active: bool = True
    starts_at: Optional[str] = None      # when the quiz starts (ISO, UTC). empty = immediately
    ends_at: Optional[str] = None        # when the quiz ends. empty = until switched off

class ActivePatch(BaseModel):
    active: bool

class SchedulePatch(BaseModel):
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None

class NoteIn(BaseModel):
    title: str
    topic: Optional[str] = ""
    text: str

def owned(coll, id_, u):
    d = db[coll].find_one({"_id": oid(id_)})
    if not d or (u["role"] != "admin" and d["owner_id"] != u["_id"]):
        raise HTTPException(404, "Not found")
    return d

def owner_filter(u):
    return {} if u["role"] == "admin" else {"owner_id": u["_id"]}

@app.post("/educator/quizzes")
def quiz_create(b: QuizIn, u=Depends(teacher)):
    qs = [q.strip()[:600] for q in b.questions if q.strip()]
    if not b.title.strip() or not qs:
        raise HTTPException(400, "A title and at least one question are required")
    if len(qs) > 60:
        raise HTTPException(400, "Maximum 60 questions per quiz")
    st, en = parse_dt(b.starts_at), parse_dt(b.ends_at)
    if st and en and en <= st:
        raise HTTPException(400, "The end time must be after the start time")
    d = {"owner_id": u["_id"], "owner": u["email"], "title": b.title.strip(), "topic": (b.topic or "").strip(),
         "questions": qs, "active": b.active, "starts_at": st, "ends_at": en, "created_at": dt.datetime.utcnow()}
    d["_id"] = db.quizzes.insert_one(d).inserted_id
    rebuild_notes()                   # FIX: notes that match the new quiz are hidden right away
    return {"id": str(d["_id"])}

@app.get("/educator/quizzes")
def quiz_list(u=Depends(teacher)):
    return [{"id": str(z["_id"]), "title": z["title"], "topic": z.get("topic", ""), "questions": z["questions"],
             "active": z["active"], "status": quiz_status(z), "owner": z.get("owner"),
             "starts_at": z["starts_at"].isoformat() + "Z" if z.get("starts_at") else None,
             "ends_at": z["ends_at"].isoformat() + "Z" if z.get("ends_at") else None,
             "created": z["created_at"].strftime("%b %d, %Y")}
            for z in db.quizzes.find(owner_filter(u)).sort("created_at", DESCENDING)]

@app.patch("/educator/quizzes/{qid}")
def quiz_toggle(qid: str, b: ActivePatch, u=Depends(teacher)):
    owned("quizzes", qid, u)
    db.quizzes.update_one({"_id": oid(qid)}, {"$set": {"active": b.active}})
    rebuild_notes()
    return {"ok": True}

@app.patch("/educator/quizzes/{qid}/schedule")
def quiz_schedule(qid: str, b: SchedulePatch, u=Depends(teacher)):
    owned("quizzes", qid, u)
    st, en = parse_dt(b.starts_at), parse_dt(b.ends_at)
    if st and en and en <= st:
        raise HTTPException(400, "The end time must be after the start time")
    db.quizzes.update_one({"_id": oid(qid)}, {"$set": {"starts_at": st, "ends_at": en}})
    return {"ok": True}

@app.delete("/educator/quizzes/{qid}")
def quiz_delete(qid: str, u=Depends(teacher)):
    owned("quizzes", qid, u)
    db.quizzes.delete_one({"_id": oid(qid)})
    rebuild_notes()
    return {"ok": True}

@app.post("/educator/notes")
def note_create(b: NoteIn, u=Depends(teacher)):
    if not b.title.strip() or len(b.text.split()) < 10:
        raise HTTPException(400, "A title and at least 10 words of notes are required")
    if looks_like_quiz(b.text):       # FIX: quiz questions / answer keys must not become "teacher notes"
        raise HTTPException(400, "This looks like a quiz or an answer key, not teacher notes. Add quizzes in the Quizzes "
                                 "section; notes must not contain quiz questions or answers.")
    d = {"owner_id": u["_id"], "owner": u["email"], "title": b.title.strip(), "topic": (b.topic or "").strip(),
         "text": b.text.strip()[:60000], "created_at": dt.datetime.utcnow()}
    d["_id"] = db.notes.insert_one(d).inserted_id
    rebuild_notes()
    return {"id": str(d["_id"])}

@app.get("/educator/notes")
def note_list(u=Depends(teacher)):
    return [{"id": str(n["_id"]), "title": n["title"], "topic": n.get("topic", ""), "words": len(n["text"].split()),
             "preview": n["text"][:160], "owner": n.get("owner"), "created": n["created_at"].strftime("%b %d, %Y")}
            for n in db.notes.find(owner_filter(u)).sort("created_at", DESCENDING)]

@app.delete("/educator/notes/{nid}")
def note_delete(nid: str, u=Depends(teacher)):
    owned("notes", nid, u)
    db.notes.delete_one({"_id": oid(nid)})
    rebuild_notes()
    return {"ok": True}

@app.post("/educator/extract")
def extract_text(file: UploadFile = File(...), u=Depends(teacher)):
    """Reads a .pdf / .docx / .txt / .md / .csv and returns its text so the teacher can review it before saving."""
    data = file.file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "File too large (max 10 MB)")
    name = (file.filename or "").lower()
    try:
        if name.endswith(".pdf"):
            from pypdf import PdfReader
            r = PdfReader(io.BytesIO(data))
            if r.is_encrypted:
                r.decrypt("")
            text = "\n\n".join((pg.extract_text() or "") for pg in r.pages)
        elif name.endswith(".docx"):
            import docx
            d = docx.Document(io.BytesIO(data))
            text = "\n\n".join(p.text for p in d.paragraphs if p.text.strip())
        elif name.endswith((".txt", ".md", ".csv")):
            text = data.decode("utf-8", errors="ignore")
        else:
            raise HTTPException(400, "Unsupported file type. Use PDF, DOCX, TXT, MD or CSV.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "Could not read this file. Is it damaged or password-protected?")
    text = re.sub(r"[ \t]+\n", "\n", text).strip()
    if len(text) < 20:
        raise HTTPException(422, "No readable text found. Scanned PDFs (pictures of pages) are not supported.")
    return {"text": text[:60000], "chars": len(text)}

@app.get("/educator/stats")
def stats(u=Depends(teacher)):
    now = dt.datetime.utcnow()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - dt.timedelta(days=6)
    weekly = {(start + dt.timedelta(days=i)).date(): {"day": (start + dt.timedelta(days=i)).strftime("%a"),
                                                       "allowed": 0, "blocked": 0, "warning": 0} for i in range(7)}
    stu = {"role": "student"}
    for l in db.logs.find({**stu, "created_at": {"$gte": start}}, {"ui_intent": 1, "created_at": 1}):
        k = l["created_at"].date()
        if k in weekly and l.get("ui_intent") in ("allowed", "blocked", "warning"):
            weekly[k][l["ui_intent"]] += 1
    tot = {d["_id"]: d["n"] for d in db.logs.aggregate([{"$match": stu}, {"$group": {"_id": "$ui_intent", "n": {"$sum": 1}}}])}
    avg = list(db.logs.aggregate([{"$match": stu}, {"$group": {"_id": None, "a": {"$avg": "$confidence"}}}]))
    return {"students": db.users.count_documents({"role": "student"}),
            "queries_today": db.logs.count_documents({**stu, "created_at": {"$gte": today}}),
            "blocked_today": db.logs.count_documents({**stu, "ui_intent": "blocked", "created_at": {"$gte": today}}),
            "avg_confidence": round(avg[0]["a"]) if avg else 0,
            "weekly": list(weekly.values()),
            "totals": {k: tot.get(k, 0) for k in ("allowed", "blocked", "warning")}}

# ---------------- admin / educator ----------------
@app.get("/admin/logs")
def logs(limit: int = 200, u=Depends(teacher)):
    return [{"id": str(l["_id"]), "name": l.get("name"), "email": l["email"], "message": l["message"],
             "intent": l["intent"], "ui_intent": l["ui_intent"], "confidence": l["confidence"], "tier": l["tier"],
             "source": l["source"], "topic": l.get("topic"), "date": l["created_at"].isoformat() + "Z"}
            for l in db.logs.find().sort("created_at", DESCENDING).limit(min(limit, 1000))]

@app.get("/admin/users")
def users(u=Depends(require_roles("admin"))):
    counts = {d["_id"]: d["n"] for d in db.logs.aggregate([{"$group": {"_id": "$user_id", "n": {"$sum": 1}}}])}
    return [{**public(x), "active": x.get("active", True),
             "joined": x.get("created_at", dt.datetime.utcnow()).strftime("%b %d, %Y"),
             "queries": counts.get(x["_id"], 0)} for x in db.users.find().sort("created_at", DESCENDING)]

class AdminCreate(BaseModel):
    name: str
    email: str
    password: str
    role: str = "student"

@app.post("/admin/users")
def admin_create_user(b: AdminCreate, u=Depends(require_roles("admin"))):
    if b.role not in ("student", "educator", "admin") or len(b.password) < 8 or not b.name.strip() or "@" not in b.email:
        raise HTTPException(400, "Invalid name, email, role, or password (min 8 characters)")
    try:
        db.users.insert_one({"name": b.name.strip(), "email": b.email.lower().strip(), "role": b.role, "active": True,
                             "password": hash_pw(b.password), "created_at": dt.datetime.utcnow()})
    except DuplicateKeyError:
        raise HTTPException(409, "Email already registered")
    return {"ok": True}

class UserPatch(BaseModel):
    active: Optional[bool] = None
    role: Optional[str] = None

@app.patch("/admin/users/{uid}")
def patch_user(uid: str, b: UserPatch, u=Depends(require_roles("admin"))):
    upd = {k: v for k, v in b.dict().items() if v is not None}
    if "role" in upd and upd["role"] not in ("student", "educator", "admin"):
        raise HTTPException(400, "Bad role")
    if uid == str(u["_id"]):
        raise HTTPException(400, "You cannot change your own account here")
    db.users.update_one({"_id": oid(uid)}, {"$set": upd})
    return {"ok": True}

@app.delete("/admin/users/{uid}")
def delete_user(uid: str, u=Depends(require_roles("admin"))):
    if uid == str(u["_id"]):
        raise HTTPException(400, "You cannot delete your own account")
    db.users.delete_one({"_id": oid(uid)})
    db.sessions.delete_many({"user_id": oid(uid)})     # chat logs are kept for auditing
    return {"ok": True}

class SettingsIn(BaseModel):
    blockThreshold: int = 85
    warningThreshold: int = 60
    blockedMessage: str = ""
    warningMessage: str = ""
    allowedMessage: str = ""
    maxQueriesPerDay: int = 100
    sessionTimeout: int = 30
    modelName: str = ""

@app.get("/admin/settings")
def get_settings(u=Depends(require_roles("admin"))):
    d = db.settings.find_one({"_id": "main"}) or {}
    d.pop("_id", None)
    return d

@app.put("/admin/settings")
def put_settings(b: SettingsIn, u=Depends(require_roles("admin"))):
    db.settings.replace_one({"_id": "main"}, {"_id": "main", **b.dict()}, upsert=True)
    return {"ok": True}

@app.get("/health")
def health():
    return {"ok": True}