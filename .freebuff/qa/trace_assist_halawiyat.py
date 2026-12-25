import sys, os
sys.path.insert(0, "C:/dev/SOFRA/backend")
os.environ.setdefault("SOFRA_TESTING", "1")
from app.services.assistant_runtime import _query_terms, _normalized_words
from app.services.assistant_nlu import analyze_message

for m in ["شو عندكم من حلويات؟", "عندكم كنافة؟", "بدي حلو", "شو عندكم؟"]:
    print(m, "| terms:", _query_terms(m), "| nlu:", analyze_message(m).intent)
