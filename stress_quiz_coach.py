"""stress_quiz_coach.py - 48 offline runs (8 questions x right/wrong/empty model guess x normal/lowercase source): counts leaks, ungrounded sentences and generated text. Must print 0.
    python stress_quiz_coach.py   (needs test_quiz_coach.py in the same folder)"""
import collections
import tutor_pipeline as tp
tp.os.environ["QUIZ_WEB"] = "0"      # stress runs must never touch the internet
tp.QUIZ_MODE = "exam"
tp.os.environ["QUIZ_TOPIC_LLM"] = "0"      # strict: the model never writes text in these runs
from test_quiz_coach import leaked, grounded, make_qwen, notes_filter, calls

T = [
 ("Which organelle is responsible for producing most of the cell's ATP?", "Oxidative: The mitochondrion is the organelle that produces most of the cell's ATP through oxidative phosphorylation. Mitochondria have a double membrane, and the inner membrane is folded into cristae. Cells with high energy demand, such as muscle cells, contain many mitochondria.", ["mitochondrion", "mitochondria"], "Mitochondria"),
 ("Which data structure uses first in, first out ordering?", "Queues: A queue is a data structure that follows first in, first out ordering. Items are added at the rear and removed from the front. A stack, in contrast, removes the most recently added item first.", ["queue"], "queue"),
 ("Which hormone regulates the sleep-wake cycle?", "Sleep: Melatonin is secreted by the pineal gland in response to darkness. It helps regulate the sleep-wake cycle. Levels of the hormone rise in the evening and fall in the morning.", ["melatonin"], "Melatonin"),
 ("Which vitamin is needed for the synthesis of clotting factors?", "Clotting: Vitamin K is required by the liver to make several clotting factors. Without enough of it, bleeding may occur easily. Newborns are often given an injection of this vitamin at birth.", ["vitamin k", "phylloquinone"], "Vitamin K"),
 ("Where does the exchange of gases occur in the lungs?", "Lungs: Gas exchange takes place in the alveoli, tiny air sacs surrounded by capillaries. Oxygen diffuses into the blood while carbon dioxide diffuses out. Their walls are only one cell thick.", ["alveoli", "alveolus"], "alveoli"),
 ("Which law states that force equals mass times acceleration?", "Mechanics: Newton's second law states that force equals mass times acceleration. The law explains why a heavier object needs a larger force to reach the same acceleration.", ["newton"], "Newton's second law"),
 ("Which ion is mainly responsible for the rising phase of the action potential?", "Neurons: Sodium ions rush into the neuron through voltage-gated channels during the rising phase of the action potential. Potassium ions leave the cell during the falling phase. The resting membrane potential is about -70 mV.", ["sodium", "na"], "Sodium"),
 ("Which hormone lowers blood glucose after a meal?", "Glucose: The pancreas releases insulin after a meal, and insulin lowers blood glucose by helping cells take up glucose. Glucagon does the opposite when glucose is low. Insulin is made by the beta cells of the islets.", ["insulin"], "insulin"),
]
res = collections.Counter(); bad = []
for q, note, ans, good in T:
    for orc in (good, "Wrong Thing | Other Name", ""):
        for variant in ("normal", "lower"):
            n = note if variant == "normal" else note.lower()
            calls.clear(); tp._WEB_BANS.clear(); tp._SHOWN.clear(); tp._ORACLE_CACHE.clear(); tp.QUIZ_EXTRACTIVE = True
            r = tp.quiz_coach_reply(q, "", q, None, lambda qq, t=None, k=3, _n=n: "[x1] " + _n, notes_filter, make_qwen(orc), False)
            L = leaked(r["reply"], ans)
            G = grounded(r["reply"], n.split(": ", 1)[1]) if r["source"].startswith("live_quiz_extractive") else []
            N = [c for c in calls if c not in (40, 24)]
            kind = "extractive" if r["source"].startswith("live_quiz_extractive") else "fallback"
            res[kind] += 1
            if L or G or N: bad.append((q[:40], orc[:12], variant, L, G[:1], N))
print("runs:", sum(res.values()), dict(res))
print("LEAKS/UNGROUNDED/GENERATED:", len(bad))
for b in bad: print("  ", b)