import sys, re
sys.path.insert(0,"C:/dev/SOFRA/backend")
from app.services.assistant_runtime import _query_terms, _normalized_words, _is_recommendation_request, _SEARCH_STOP_WORDS
for m in ["شو عندكم من حلويات؟","عندكم كنافة؟","بدي حلو","شو عندكم؟","بدي حلو شرقي"]:
    words=_normalized_words(m)
    terms=_query_terms(m)
    rec=_is_recommendation_request(m)
    print(m)
    print(" words:",words)
    print(" terms:",terms," rec:",rec)
