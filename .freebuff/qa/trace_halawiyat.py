import sys
sys.path.insert(0, "C:/dev/SOFRA/backend")
from app.services.assistant_nlu import analyze_message

msgs = ["شو عندكم من حلويات؟", "عندكم كنافة؟", "بدي حلو", "شو عندكم؟", "بدي حلو شرقي"]
for m in msgs:
    a = analyze_message(m)
    st = getattr(a, "state", None)
    print("MSG:", m)
    print(" intent:", getattr(a, "intent", None), "| state.intent:", getattr(st, "intent", None), "| type:", getattr(a, "type", None), "| items:", getattr(a, "items", None))
    print(" clarify:", getattr(st, "needs_clarification", None), "| store:", getattr(a, "store", None), "| prefs:", getattr(a, "preferences", None), "| excl:", getattr(a, "exclusions", None), "| budget:", getattr(a, "budget", None))
