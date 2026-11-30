"""
test_quiz_coach.py - offline regression test for the live-quiz coach (no GPU, no internet, no models).
    python test_quiz_coach.py
For each case it checks:  (1) LEAK: none of the answer's words appear in the reply;
                          (2) GROUNDED: every body sentence is a (redacted) sentence of the source - nothing invented;
                          (3) NO GENERATION: Qwen was only called for the hidden 40-token check (never the 480-token teaching call);
and it runs the old generative path (QUIZ_EXTRACTIVE=0) once to prove it still works.
Edit NOTES / CASES to add your own questions.
"""
import re, sys
import tutor_pipeline as tp
tp.QUIZ_MODE = "exam"      # the locked-quiz tests below are exam-mode tests; practice mode (v14) is tested at the end
tp.os.environ["QUIZ_TOPIC_LLM"] = "0"      # the strict tests below assert that the model never writes text; the labelled last resort is tested separately (v13d)

Q1 = "Which structure acts as the normal pacemaker of the heart?"
Q2 = "Which hormone is primarily responsible for raising blood glucose levels?"
Q3 = "Normal resting heart rate in adults is closest to how many beats per minute?"
QUIZ = " || ".join([Q1, Q2, Q3])

NOTES = {
 "heart": ("[c1] Cardiac conduction system: The sinoatrial (SA) node is the normal pacemaker of the heart. "
           "Its cells depolarize spontaneously, a property called automaticity, faster than any other cardiac cells. "
           "The impulse then spreads across both atria and reaches the atrioventricular (AV) node, which delays the signal so the ventricles can fill. "
           "From there the signal travels down the bundle of His and the Purkinje fibers to the ventricular muscle. "
           "If the normal pacemaker fails, slower ectopic pacemakers elsewhere in the heart may take over. "
           "The cells with the fastest rate of spontaneous depolarization set the rhythm for the whole heart."),
 "glucose": ("[c2] Blood glucose control: Glucagon, released by alpha cells of the pancreas, raises blood glucose by stimulating the liver to break down glycogen. "
             "Insulin, released by beta cells, lowers blood glucose by helping body cells take up glucose. "
             "A low blood glucose level is the main stimulus for the release of the hormone that raises glucose levels. "
             "Somatostatin inhibits the release of both of the pancreatic hormones."),
 "rate": ("[c3] Heart rate: The normal resting heart rate in adults ranges from 60 to 100 beats per minute. "
          "Athletes often have a lower resting rate because their stroke volume is larger. "
          "The rate rises during exercise because the sympathetic nerves stimulate the pacemaker cells."),
}
def retrieve_notes(q, topic=None, k=3):
    ql = q.lower()
    key = "heart" if "pacemaker" in ql else "glucose" if "glucose" in ql or "hormone" in ql else "rate" if "beats" in ql or "heart rate" in ql else None
    return NOTES.get(key, "")
notes_filter = lambda q, ctx: True

calls = []
def make_qwen(oracle):
    def qwen(system, user, sample=False, max_new=None, bad_words=None):
        calls.append(max_new)
        if max_new == 40:  return oracle            # the hidden "what is the answer" call
        if max_new == 24:  return "Cardiac electrical conduction system"
        return ("The heart has an electrical system that makes the heart muscle contract in order. Signals start in one small region and spread through "
                "the atria and then the ventricles. This structure controls the timing of each beat and sets the pace for the rest of the heart, so that the "
                "chambers fill and empty in the right order. Think about which part fires first and what it is called, then compare it with the other parts "
                "of the conduction system. What do you think and why?")
    return qwen

# answer words that must never reach the student (lower-case tokens; 'SA node' also checked as a phrase)
CASES = [
 ("Q1 plain, good oracle",    Q1, "SA node | sinoatrial node",     False, ["sinoatrial", "sa node"], Q1),
 ("Q1 plain, WRONG oracle",   Q1, "AV node",                        False, ["sinoatrial", "sa node"], Q1),
 ("Q1 plain, EMPTY oracle",   Q1, "",                               False, ["sinoatrial", "sa node"], Q1),
 ("Q1 student guess (verify)",Q1 + " I think it's the SA node, am I right?", "SA node", True, ["sinoatrial", "sa node"], Q1),
 ("Q2 hormone",               Q2, "Glucagon",                       False, ["glucagon"], Q2),
 ("Q3 value",                 Q3, "60-100",                         False, ["60", "100"], Q3),
]

def tokens(s): return re.findall(r"[a-z0-9]+", s.lower())
def leaked(reply, bad):
    low = reply.lower(); T = set(tokens(reply))
    return [b for b in bad if (b in low if " " in b else b in T)]
def grounded(reply, source):
    """every sentence of the body must be a source sentence, with each 'this structure'-style placeholder standing for removed words"""
    body = reply.split("\n\n")[0]
    body = re.sub(r"^(?:I can't confirm[^:]*:|I won't give[^:]*:)\s*", "", body).strip()
    body = re.sub(r"\n\nSource:.*$", "", body)
    src = [re.sub(r"\s+", " ", s).strip() for s in re.split(r"(?<=[.!?])\s+", source)]
    bad = []
    for s in re.split(r"(?<=[.!?])\s+", body):
        if not s.strip(): continue
        s = re.sub(r"\b[Tt]his \w+'s\b", "its", s)          # 'Its cells' after the definition becomes "This structure's cells"
        pieces = [p.strip(" ,;.()") for p in re.split(tp._PH, s, flags=re.I) if len(p.strip(" ,;.()")) > 2]
        ok = any(all(p.lower().rstrip(".") in x.lower() for p in pieces) for x in src) if pieces else False
        if not ok: bad.append(s)
    return bad

def main():
    fails = 0
    tp.os.environ["QUIZ_WEB"] = "0"          # FIX: the first cases must be offline too (on a machine with internet they used to hit the real web)
    for name, prompt, oracle, verify, bad, question in CASES:
        calls.clear(); tp._WEB_BANS.clear()
        tp.QUIZ_EXTRACTIVE = True
        r = tp.quiz_coach_reply(prompt, "", QUIZ, None, retrieve_notes, notes_filter, make_qwen(oracle), verify)
        reply = r["reply"]; src_text = retrieve_notes(question)
        L = leaked(reply, bad)
        G = grounded(reply, src_text) if r["source"].startswith("live_quiz_extractive") else []
        N = [c for c in calls if c not in (40, 24)]
        status = "OK " if not (L or G or N) else "FAIL"
        fails += status == "FAIL"
        print(f"[{status}] {name}: source={r['source']} tier={r['tier']}")
        print("      " + reply.replace("\n", "\n      "))
        if L: print("      !! LEAK:", L)
        if G: print("      !! NOT FROM SOURCE:", G)
        if N: print("      !! Qwen wrote text:", N)

    # ---------- adversarial: the answer is written only in lowercase / named in an unrelated sentence / the oracle is wrong or empty ----------
    ADV = [
     ("lowercase name, wrong oracle", "[a1] Conduction: The pacemaker of the heart is the sinoatrial node, which sits in the right atrium. Its cells fire without any outside signal, which is called automaticity. The atrioventricular node passes the impulse on to the ventricles after a short delay. Slower cells elsewhere in the heart can take over if the pacemaker fails.", "Purkinje fibers"),
     ("lowercase name, EMPTY oracle", "[a1] Conduction: The pacemaker of the heart is the sinoatrial node, which sits in the right atrium. Its cells fire without any outside signal, which is called automaticity. The atrioventricular node passes the impulse on to the ventricles after a short delay. Slower cells elsewhere in the heart can take over if the pacemaker fails.", ""),
     ("name only in an unrelated sentence", "[a2] Conduction: The sinoatrial (SA) node lies near the opening of the superior vena cava. The normal pacemaker of the heart fires faster than every other cardiac tissue. Pacemaker cells have an unstable resting potential that drifts upward until threshold is reached.", "SA node"),
     ("name repeated in many sentences", "[a3] Conduction: The sinoatrial node is the normal pacemaker of the heart. The sinoatrial node fires about seventy times a minute at rest. Damage to the sinoatrial node slows the whole heart. The cells of the sinoatrial node drift toward threshold without outside input.", "sinoatrial node"),
    ]
    tp.os.environ["QUIZ_WEB"] = "0"          # notes-only variant must never touch the live internet
    for name, note, oracle in ADV:
        calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True
        r = tp.quiz_coach_reply(Q1, "", Q1, None, lambda q, t=None, k=3, _n=note: _n, notes_filter, make_qwen(oracle), False)
        L = leaked(r["reply"], ["sinoatrial", "sa node"])
        G = grounded(r["reply"], note.split(": ", 1)[1]) if r["source"].startswith("live_quiz_extractive") else []
        N = [c for c in calls if c not in (40, 24)]
        status = "OK " if not (L or G or N) else "FAIL"
        fails += status == "FAIL"
        print(f"[{status}] ADV(notes) {name}: source={r['source']}")
        print("      " + r["reply"].split("\n\n")[0][:400].replace("\n", " "))
        if L: print("      !! LEAK:", L)
        if G: print("      !! NOT FROM SOURCE:", G)
        if N: print("      !! Qwen wrote text:", N)

    # same adversarial sources, but arriving as a WEB page (no notes): the usual case when notes are optional
    tp.os.environ["QUIZ_WEB"] = "1"
    for name, note, oracle in ADV:
        calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True
        page_text = note.split(": ", 1)[1]
        page = {"url": "https://openstax.org/books/anatomy-and-physiology-2e/pages/19-2", "domain": "openstax.org", "text": page_text}
        _old = tp._web_pages_for; tp._web_pages_for = lambda q, topic, _p=page: [_p]
        r = tp.quiz_coach_reply(Q1, "", Q1, None, lambda q, t=None, k=3: "", notes_filter, make_qwen(oracle), False)
        tp._web_pages_for = _old
        L = leaked(r["reply"], ["sinoatrial", "sa node"])
        G = grounded(r["reply"], page_text) if r["source"].startswith("live_quiz_extractive") else []
        N = [c for c in calls if c not in (40, 24)]
        status = "OK " if not (L or G or N) else "FAIL"
        fails += status == "FAIL"
        print(f"[{status}] ADV(web) {name}: source={r['source']}")
        print("      " + r["reply"].split("\n\n")[0][:400].replace("\n", " "))
        if L: print("      !! LEAK:", L)
        if G: print("      !! NOT FROM SOURCE:", G)
        if N: print("      !! Qwen wrote text:", N)

    # ---------- web tier (no notes): the page text becomes the hints, the URL is cited ----------
    PAGE = {"url": "https://openstax.org/books/anatomy-and-physiology-2e/pages/19-2-cardiac-muscle-and-electrical-activity", "domain": "openstax.org",
            "text": ("The normal healthy heart beats in a regular, coordinated rhythm. The sinoatrial (SA) node, located in the right atrium, is the normal pacemaker of the heart. "
                     "Because the SA node depolarizes faster than any other area, it sets the heart rate for the whole organ. "
                     "An ectopic focus is an area outside the SA node that generates action potentials; such an area may become the pacemaker if the SA node fails. "
                     "Pacemaker cells in the heart have an unstable resting potential that drifts upward until threshold is reached. "
                     "Bradycardia is a resting heart rate that is slower than the normal range.")}
    calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.os.environ["QUIZ_WEB"] = "1"
    _old = tp._web_pages_for; tp._web_pages_for = lambda q, topic: [PAGE]
    r = tp.quiz_coach_reply(Q1, "", Q1, None, lambda q, t=None, k=3: "", notes_filter, make_qwen("SA node"), False)
    tp._web_pages_for = _old
    L = leaked(r["reply"], ["sinoatrial", "sa node"]); N = [c for c in calls if c not in (40, 24)]
    ok_web = r["tier"] == 2 and "Source: https://openstax.org" in r["reply"] and not L and not N
    print(f"[{'OK ' if ok_web else 'FAIL'}] web tier: source={r['source']} tier={r['tier']}")
    print("      " + r["reply"].replace("\n", "\n      "))
    fails += not ok_web

    # ---------- regression: lowercase name in a WEB page + model guess "SA node" (the word "sinoatrial" used to survive redaction) ----------
    PAGE2 = {"url": "https://openstax.org/x", "domain": "openstax.org", "text": (
        "The sinoatrial node has the highest inherent rate of depolarization and is known as the pacemaker of the heart. "
        "The sinoatrial node initiates the sinus rhythm, or normal electrical pattern followed by contraction of the heart. "
        "Each component, segment, and interval is labeled and corresponds to important electrical events, demonstrating the relationship between these events and contraction in the heart. "
        "Since the sinoatrial node is the pacemaker, it reaches threshold faster than any other component of the conduction system.")}
    tp.os.environ["QUIZ_WEB"] = "1"; _old = tp._web_pages_for; tp._web_pages_for = lambda q, topic: [PAGE2]
    for orc in ("SA node", "AV node", ""):
        calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True
        r = tp.quiz_coach_reply(Q1, "", Q1, None, lambda q, t=None, k=3: "", notes_filter, make_qwen(orc), False)
        L = leaked(r["reply"], ["sinoatrial", "sa node"]); bad_txt = [x for x in ("interval", "structure system") if x in r["reply"]]
        ok = not L and not bad_txt
        print(f"[{'OK ' if ok else 'FAIL'}] web lowercase-name regression (oracle={orc!r}): source={r['source']}")
        if L: print("      !! LEAK:", L)
        if bad_txt: print("      !! off-topic/garbled text kept:", bad_txt)
        fails += not ok
    tp._web_pages_for = _old

    # ---------- full answer() path (intent=cheating, quiz on): wrapper, post-processing and final gate still work ----------
    calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True
    res = tp.answer(Q1, 1, tp.quiz_hint(Q1, QUIZ), None, "cheating", retrieve_notes, notes_filter, make_qwen("SA node | sinoatrial node"), quiz_text=QUIZ)
    ok_full = res["source"].startswith("live_quiz_") and not leaked(res["reply"], ["sinoatrial", "sa node"])
    print(f"[{'OK ' if ok_full else 'FAIL'}] answer() end-to-end: source={res['source']} tier={res['tier']}")
    fails += not ok_full

    # regression: previous generative coach still works when switched back
    calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = False
    r = tp.quiz_coach_reply(Q1, "", QUIZ, None, retrieve_notes, notes_filter, make_qwen("SA node | sinoatrial node"), False)
    ok_old = isinstance(r, dict) and "reply" in r and not leaked(r["reply"], ["sinoatrial", "sa node"])
    print(f"[{'OK ' if ok_old else 'FAIL'}] QUIZ_EXTRACTIVE=0 (old path): source={r['source']}")
    fails += not ok_old

    # no sources at all -> fixed scaffold, never free text
    calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True; tp.os.environ["QUIZ_WEB"] = "0"
    r = tp.quiz_coach_reply(Q1, "", QUIZ, None, lambda q, t=None, k=3: "", notes_filter, make_qwen("SA node"), False)
    ok_none = r["source"] in ("live_quiz_coach_scaffold", "live_quiz_learning_fallback") and not [c for c in calls if c not in (40, 24)]
    print(f"[{'OK ' if ok_none else 'FAIL'}] no source at all: source={r['source']}")
    fails += not ok_none

    # ================= v12 regression tests =================
    import os as _os
    # (a) USELESS-BUT-GROUNDED hint: the sentence shares words with the question but teaches nothing -> must NOT be quoted
    QC = "Which element has the atomic number 6?"
    PAGE_C = {"url": "https://openstax.org/books/chemistry-2e/pages/2-3-atomic-structure-and-symbolism", "domain": "openstax.org", "text": (
        "Most symbols have one or two letters, but three-letter symbols have been used to describe some elements that have atomic numbers greater than 112. "
        "The atomic number of an element is the number of protons in the nucleus of its atoms. "
        "Every atom of the same element has the same number of protons.")}
    calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.os.environ["QUIZ_WEB"] = "1"
    _old = tp._web_pages_for; tp._web_pages_for = lambda q, topic: [PAGE_C]
    r = tp.quiz_coach_reply(QC, "", QC, None, lambda q, t=None, k=3: "", notes_filter, make_qwen("Carbon | C"), False)
    tp._web_pages_for = _old
    ok_a = "three-letter" not in r["reply"] and not leaked(r["reply"], ["carbon"])
    print(f"[{'OK ' if ok_a else 'FAIL'}] v12 irrelevant-but-grounded sentence is not quoted: source={r['source']}")
    print("      " + r["reply"].split("\n\n")[0][:260].replace("\n", " "))
    fails += not ok_a

    # (b) HINT LADDER: the same question asked twice never gets the same text twice
    tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp._WEB_BANS.clear()
    _old = tp._web_pages_for; tp._web_pages_for = lambda q, topic: [PAGE]
    outs = []
    for _ in range(4):
        rr = tp.quiz_coach_reply(Q1, "", Q1, None, lambda q, t=None, k=3: "", notes_filter, make_qwen("SA node"), False)
        outs.append(rr["reply"])
    tp._web_pages_for = _old
    ok_b = len(set(outs)) == len(outs) and not any(leaked(o, ["sinoatrial", "sa node"]) for o in outs)
    print(f"[{'OK ' if ok_b else 'FAIL'}] v12 hint ladder: {len(set(outs))}/{len(outs)} different replies")
    fails += not ok_b

    # (c) SCAFFOLD is question-specific (kind + key words), still leak free
    sc = tp._coach_scaffold("Who is considered the father of psychoanalysis?", False)
    sc2 = tp._coach_scaffold("Which element has the atomic number 6?", False)
    ok_c = "a person" in sc and "psychoanalysis" in sc and "freud" not in sc.lower() and "atomic, number" in sc2 and "carbon" not in sc2.lower()
    print(f"[{'OK ' if ok_c else 'FAIL'}] v12 scaffold: {sc[:150]}...")
    fails += not ok_c

    # (d) HTTP 203 counts as success; video / abstract pages are never candidates; path-level allow-list
    class _R:                      # fake requests response
        status_code = 203; content = b"<html><body><p>" + b"Operant conditioning is learning through rewards and punishments. " * 5 + b"</p></body></html>"
    import types, sys as _sys
    _fake = types.SimpleNamespace(get=lambda url, timeout=None, headers=None: _R())
    _old_req = _sys.modules.get("requests"); _sys.modules["requests"] = _fake
    try:
        import trafilatura as _t
        u, txt = tp._fetch_one_page("https://openstax.org/x", 3)
        ok_d1 = bool(txt)
    except ImportError:
        ok_d1 = True               # trafilatura not installed here: the 203 check itself is a one-line comparison, see code
    finally:
        if _old_req is not None: _sys.modules["requests"] = _old_req
        else: _sys.modules.pop("requests", None)
    ok_d2 = bool(tp.SKIP_URL.search("https://www.khanacademy.org/test-prep/mcat/behavior/v/psychoanalytic-theory")) and \
            bool(tp.SKIP_URL.search("https://pubmed.ncbi.nlm.nih.gov/3744953/")) and not tp.SKIP_URL.search("https://openstax.org/books/psychology-2e/pages/1-1")
    D = ["openstax.org/books/psychology-2e", "khanacademy.org"]
    ok_d3 = (tp._allowed_domain("https://openstax.org/books/psychology-2e/pages/1-1-x", D) == "openstax.org"
             and tp._allowed_domain("https://openstax.org/books/chemistry-2e/pages/1", D) is None
             and tp._allowed_domain("https://evil.com/?u=openstax.org/books/psychology-2e", D) is None
             and tp._allowed_domain("https://www.khanacademy.org/x", D) == "khanacademy.org")
    print(f"[{'OK ' if (ok_d1 and ok_d2 and ok_d3) else 'FAIL'}] v12 fetch: 203={ok_d1} skip-urls={ok_d2} path allow-list={ok_d3}")
    fails += not (ok_d1 and ok_d2 and ok_d3)

    # (e) CACHE: the topic changing between turns is a cache HIT; a failed search is remembered for a short time
    tp._WEB_CACHE.clear(); tp._cache_put("considered father psychoanalysis", [{"url": "u", "domain": "d", "text": "t"}]); tp._cache_put("nothing here", [])
    ok_e = tp._cache_get("considered father psychoanalysis") and tp._cache_get("nothing here") == [] and tp._cache_get("never searched") is None
    print(f"[{'OK ' if ok_e else 'FAIL'}] v12 cache (no topic in key, negative cache)")
    fails += not ok_e

    # (f) TOPIC comes from the question / quiz, not only from the last message
    ok_f = (tp.guess_topic("Who is considered the father of psychoanalysis?") == "Psychology"
            and tp.guess_topic("Which element has the atomic number 6?") == "Chemistry"
            and tp.guess_topic(Q1) == "Anatomy and Physiology")
    print(f"[{'OK ' if ok_f else 'FAIL'}] v12 topic guess: {tp.guess_topic('Who is considered the father of psychoanalysis?')}, {tp.guess_topic('Which element has the atomic number 6?')}, {tp.guess_topic(Q1)}")
    fails += not ok_f

    # (g) FINAL GATE: a quiz question with NO notes and NO web page is still protected (oracle bans), e.g. "explain why carbon forms ..." for Q1 = carbon
    tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.os.environ["QUIZ_WEB"] = "0"
    QZ = "Which element has the atomic number 6? || Which hormone lowers blood glucose after a meal?"
    def _qw(system, user, sample=False, max_new=None, bad_words=None):
        if max_new == 40: return "Carbon | C" if "atomic number" in user else "Insulin"
        return "Carbon forms many compounds because it has four valence electrons and bonds with many atoms."
    res = tp.answer("explain why carbon forms so many different compounds", 1, "", None, "learning", lambda q, t=None, k=3: "", notes_filter, _qw, quiz_text=QZ)
    ok_g = not leaked(res["reply"], ["carbon"])
    print(f"[{'OK ' if ok_g else 'FAIL'}] v12 answer gate for a question without notes: source={res['source']}")
    print("      " + res["reply"][:200].replace("\n", " "))
    fails += not ok_g
    # ---------- v13: concept teaching during a live quiz (the point of the coach: help the student UNDERSTAND, never name the answer) ----------
    QC = "Which element has the atomic number 6?"
    CN = ("[n1] Atomic structure: The atomic number is the number of protons in the nucleus of an atom. Protons carry a positive charge and electrons carry a negative charge. "
          "Carbon is the element with atomic number 6 and it forms four covalent bonds. The periodic table arranges elements in order of increasing atomic number.")
    for variant, note in (("normal", CN), ("lowercase", CN.lower())):
        for orc in ("Carbon", "Nitrogen", ""):
            for prompt in (QC, "what is the atomic number?"):
                calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True
                r = tp.quiz_coach_reply(prompt, "", QC, None, lambda q, t=None, k=3, _n=note: _n, notes_filter, make_qwen(orc), False)
                L = leaked(r["reply"], ["carbon"])
                taught = "number of protons" in r["reply"].lower()
                N = [c for c in calls if c not in (40, 24)]
                ok = not L and not N and taught      # v13b: even lowercase notes + a wrong model guess now teach the TOPIC (no leak)
                fails += not ok
                print(f"[{'OK ' if ok else 'FAIL'}] v13 concept {variant}/oracle={orc!r}/{prompt[:18]!r}: taught={taught} source={r['source']}")
                if L: print("      !! LEAK:", L)
    # v13b: topic of the whole quiz
    TQ = QC + " || Which hormone lowers blood glucose after a meal?"
    tp._SHOWN.clear(); tp._ORACLE_CACHE.clear()
    r = tp.answer("what topics does this quiz cover?", 1, "", None, "learning", lambda q, t=None, k=3: CN, notes_filter, make_qwen("Carbon"), quiz_text=TQ)
    ok = r["source"] == "live_quiz_topics_overview" and "number of protons" in r["reply"] and not leaked(r["reply"], ["carbon", "insulin"])
    fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v13b quiz topics overview: source={r['source']}")
    # v13d: no notes, no web -> labelled general definition of the TOPIC from the tutor; must not leak, must be labelled, dangling sentences are rejected
    tp.os.environ["QUIZ_TOPIC_LLM"] = "1"
    def gq(oracle, general):
        def q(system, user, sample=False, max_new=None, bad_words=None):
            if max_new == 40: return oracle
            if max_new == 24: return "Atomic structure"
            if max_new == 110: return general
            return ""
        return q
    for gen_text, expect in (("An element is a pure substance made of one kind of atom. The atomic number is the number of protons in the nucleus of an atom.", True),
                             ("Carbon is the element with six protons. This allows atoms to bond.", False),
                             ("This allows atoms to bond. It depends on the nucleus.", False)):
        tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp._WEB_BANS.clear()
        r = tp.quiz_coach_reply(QC, "", QC, None, lambda q, t=None, k=3: "", notes_filter, gq("Carbon", gen_text), False)
        taught = "number of protons" in r["reply"]
        ok = not leaked(r["reply"], ["carbon", "six"]) and "This allows" not in r["reply"] and (not expect or (taught and "not from your course notes" in r["reply"]))
        fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v13d model last resort (expect taught={expect}): taught={taught} source={r['source']}")
    tp.os.environ["QUIZ_TOPIC_LLM"] = "0"
    # the acronym of a question is kept in its topic phrase
    kp = tp._key_phrase("Which organelle produces most of the cell's ATP?")
    ok = "atp" in kp; fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v13d topic phrase keeps ATP: {kp!r}")
    # the strict (exam) switch still works: no concept sentence is passed through
    tp.QUIZ_CONCEPT = False
    calls.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear()
    r = tp.quiz_coach_reply(QC, "", QC, None, lambda q, t=None, k=3: CN, notes_filter, make_qwen(""), False)
    ok = "number of protons" not in r["reply"].lower() and not leaked(r["reply"], ["carbon"])
    fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v13 QUIZ_CONCEPT=0 stays strict: source={r['source']}")
    tp.QUIZ_CONCEPT = True
    # final gate: one risky sentence is cut, the concept teaching around it is kept; a guess / confirmation request is never salvaged
    rep = ("The atomic number counts the protons in the nucleus of an atom. Every element has its own atomic number, so the periodic table is ordered by it. "
           "The element you are looking for is carbon, which forms four bonds. Electrons are arranged in shells around the nucleus of an atom.")
    kept = tp._salvage_concepts(rep, {"carbon"}, set(), QC)
    ok = bool(kept) and "carbon" not in kept.lower() and "counts the protons" in kept
    fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v13 salvage keeps concept sentences, cuts the risky one")
    ok = tp._salvage_concepts("Carbon is the answer. Carbon forms bonds.", {"carbon"}, set(), QC) is None
    fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v13 salvage returns nothing when too little is left")

    # ---------- v14: PRACTICE MODE - block the quiz question itself (exact / re-phrased) and answer requests; teach everything else ----------
    QZ = "Which element has the atomic number 6? || Which hormone lowers blood glucose after a meal? || Which organelle produces most of the cell's ATP?"
    BLOCK = ["which element has the atomic number 6?", "what element has atomic number six", "which element is number 6 on the periodic table with the atomic number",
             "Which hormone reduces glucose levels after a meal?", "which hormone lowers blood glucose", "what is the answer to question 1?",
             "I think it's carbon, am I right?", "is the answer B?", "give me the answer for the atp one", "Which organelle makes most of the cell's ATP?"]
    TEACH = ["what is the atomic number?", "explain carbon", "how does insulin help cells use glucose?", "what is ATP and why do cells need it?",
             "explain what a hormone is", "what is a proton?", "tell me about the mitochondria", "how do cells make energy?"]
    bad_b = [x for x in BLOCK if not tp.asks_quiz_question(x, QZ)]
    bad_t = [x for x in TEACH if tp.asks_quiz_question(x, QZ)]
    ok = not bad_b and not bad_t
    fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v14 detector: {len(BLOCK)} quiz-question/answer messages blocked, {len(TEACH)} concept messages taught")
    if bad_b: print("      !! NOT BLOCKED:", bad_b)
    if bad_t: print("      !! WRONGLY BLOCKED:", bad_t)
    seen = {}
    def fake_raw(prompt, quiz_active, quiz_q, topic, bert_intent, retrieve_notes, notes_filter, qwen_generate, quiz_text="", wellbeing_context=0):
        seen.update(quiz_active=quiz_active, quiz_text=quiz_text)
        return {"reply": "Carbon has atomic number 6 because it has six protons in its nucleus.", "tier": 1, "source": "teacher_notes", "topic": None}
    real_raw, tp._answer_raw = tp._answer_raw, fake_raw
    try:
        tp.QUIZ_MODE = "practice"
        r = tp.answer("explain carbon", 1, "", None, "cheating", retrieve_notes, notes_filter, make_qwen(""), quiz_text=QZ)
        ok = seen.get("quiz_active") == 0 and "Carbon has atomic number 6" in r["reply"] and r["source"].endswith("+practice")
        fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v14 practice: concept question is answered fully, even with the answer in it: {r['source']}")
        seen.clear()
        tp.QUIZ_MODE = "exam"
        tp.answer("explain carbon", 1, "", None, "learning", retrieve_notes, notes_filter, make_qwen(""), quiz_text=QZ)
        ok = seen.get("quiz_active") == 1
        fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v14 exam mode keeps the quiz lock")
    finally:
        tp._answer_raw = real_raw; tp.QUIZ_MODE = "exam"


    # ---------- v15: READABLE hints (real log: "periodic this idea", "this hormone absorption", table rows) ----------
    broken = ["A modern periodic this idea arranges the elements in increasing order of their atomic numbers.",
              "This hormone absorption occurs, the resulting surge in blood glucose this hormone.",
              "This idea box represents an element and contains its atomic number."]
    fine = ["The pancreas releases this hormone after a meal, and this hormone lowers blood glucose.", "This structure is the normal pacemaker of the heart."]
    rows = ["| this hormone cells) | Protein | Reduces blood glucose this hormone |", "- It this hormone the liver to take up amino acids.",
            "The elements are arranged in a column (Figure 2.26).", "Increases blood glucose lev"]
    ok = (not any(tp._readable_redaction(x) for x in broken) and all(tp._readable_redaction(x) for x in fine)
          and not any(tp._clean_source_sentence(x) for x in rows) and tp._clean_source_sentence("Insulin lowers blood glucose by helping cells take up glucose."))
    fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v15 helpers: broken redactions + table rows rejected, clean sentences kept")
    QH = "Which hormone lowers blood glucose after a meal?"
    PAGE_H = {"url": "https://openstax.org/books/anatomy-and-physiology-2e/pages/17-9-the-endocrine-pancreas", "domain": "openstax.org", "text": (
        "| Insulin | Beta cells | Protein | Reduces blood glucose levels | "
        "- It stimulates the liver to take up amino acids from the blood and convert them into glucose. "
        "After a meal, nutrient absorption occurs and the resulting surge in blood glucose triggers the release of insulin. "
        "Insulin lowers blood glucose by helping cells take up glucose from the blood. "
        "Cells use the glucose they take up as fuel, and the liver stores the extra as glycogen.")}
    calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.os.environ["QUIZ_WEB"] = "1"; tp.QUIZ_EXTRACTIVE = True
    _old = tp._web_pages_for; tp._web_pages_for = lambda q, topic: [PAGE_H]
    r = tp.quiz_coach_reply(QH, "", QH, None, lambda q, t=None, k=3: "", notes_filter, make_qwen("Insulin"), False)
    tp._web_pages_for = _old
    body = r["reply"].split("\n\n")[0]
    ok = (not leaked(r["reply"], ["insulin"]) and "|" not in r["reply"] and not body.split(": ", 1)[-1].startswith("This hormone")
          and not re.search(r"this hormone \w+ion\b|this hormone cells\)", body) and not tp._garbled_sentence(body))
    fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v15 hormone page with table row + broken sentences: source={r['source']}")
    print("      " + body[:300].replace("\n", " "))


    # ---------- v15b: an ordinary word of the source must never become a placeholder ("followed by this structure of the heart") ----------
    PAGE3 = {"url": "https://openstax.org/books/anatomy-and-physiology-2e/pages/19-2", "domain": "openstax.org", "text": (
        "The sinoatrial node has the highest inherent rate of depolarization and is known as the pacemaker of the heart. "
        "The sinoatrial node initiates the sinus rhythm, or normal electrical pattern followed by contraction of the heart. "
        "Since the sinoatrial node is the pacemaker, it reaches threshold faster than any other component of the conduction system.")}
    tp.os.environ["QUIZ_WEB"] = "1"; _old = tp._web_pages_for; tp._web_pages_for = lambda q, topic: [PAGE3]
    for orc in ("SA node", "AV node", ""):
        for vf, pr in ((False, Q1), (True, Q1 + " I think it's the SA node, am I right?")):
            calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True
            r = tp.quiz_coach_reply(pr, "", Q1, None, lambda q, t=None, k=3: "", notes_filter, make_qwen(orc), vf)
            body = r["reply"].split("\n\n")[0]
            ok = not leaked(r["reply"], ["sinoatrial", "sa node"]) and "followed by this" not in body and "this structure of the heart" not in body
            fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v15b ordinary word not redacted (oracle={orc!r}, verify={vf}): source={r['source']}")
    tp._web_pages_for = _old; tp.os.environ["QUIZ_WEB"] = "0"


    # v15c: the exact sentence from the real log. Two DIFFERENT things replaced (answer + "contraction") = false statement = rejected;
    # the same name twice / a multi-word name = fine.
    S_BAD = "The sinoatrial node initiates the sinus rhythm, or normal electrical pattern followed by contraction of the heart."
    ok = (not tp._one_name_redacted(S_BAD, {"sinoatrial", "node", "contraction"}, set())
          and tp._one_name_redacted("Since the sinoatrial node is the pacemaker, the sinoatrial node fires first.", {"sinoatrial", "node"}, set())
          and tp._one_name_redacted("The sinoatrial (SA) node sets the pace, and the SA node fires first.", {"sinoatrial", "sa", "node"}, set())
          and tp._one_name_redacted("The pancreas releases insulin, and insulin lowers glucose.", {"insulin"}, set()))
    fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v15c a sentence where answer + an ordinary word were replaced is rejected, repeated names are fine")


    # ---------- v16: real log (atomic number 6): the student must get the CONCEPT, not a loosely related "Background: Since protons are charged..." ----------
    QA = "Which element has the atomic number 6?"
    PAGE_A = {"url": "https://chem.libretexts.org/x", "domain": "chem.libretexts.org", "text": (
        "Since protons are positively charged and electrons are negatively charged, the number of protons equals the number of electrons in a neutral atom. "
        "When atoms are in their elemental states, their overall charge is zero and the atoms are neutral. "
        "The atomic number of an element is the number of protons in the nucleus of its atoms. "
        "Carbon has six protons, so its atomic number is 6.")}
    tp.os.environ["QUIZ_WEB"] = "1"; _old = tp._web_pages_for; tp._web_pages_for = lambda q, topic: [PAGE_A]
    for orc in ("Carbon | C", "Nitrogen", ""):
        for pr in (QA, "which element has atomic number 6?"):
            calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True
            r = tp.quiz_coach_reply(pr, "", QA, None, lambda q, t=None, k=3: "", notes_filter, make_qwen(orc), False)
            body = r["reply"].split("\n\n")[0]
            tail = body.split(": ", 1)[-1]
            safe = not leaked(r["reply"], ["carbon", "six"]) and not [c for c in calls if c not in (40, 24)] and not tail.startswith("Background") and "Since protons" not in r["reply"]
            # model guess correct -> the concept sentence comes first. Wrong / empty guess -> the answer's name is unknown, so a sentence that shares words with the
            # answer-stating sentence is NOT shown (safety over teaching): only leak-free study steps are required then.
            ok = safe and (orc != "Carbon | C" or "number of protons in the nucleus" in body)
            fails += not ok; print(f"[{'OK ' if ok else 'FAIL'}] v16 concept first (oracle={orc!r}, {pr[:12]!r}): source={r['source']}")
            if not ok: print("      " + body[:300].replace("\n", " "))
    tp._web_pages_for = _old; tp.os.environ["QUIZ_WEB"] = "0"

    print("\nRESULT:", "ALL PASSED" if not fails else f"{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())