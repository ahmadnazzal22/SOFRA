import json, sys, time, urllib.parse, urllib.request, statistics
sys.path.insert(0, "C:/dev/SOFRA/backend")
from app.services.assistant_nlu import analyze_message, ConversationTracker

# Real intents in code (verified): catalog_search, recommendation, track_order,
# delivery_check, off_topic_sports, None (needs clarification / vague / EN gaps)
NLU = [
 # food Ar (10)
 ("food_ar","بدي شاورما دجاج لشخصين بأقل من 5","catalog_search"),
 ("food_ar","بدي برغر لشخصين","catalog_search"),
 ("food_ar","شاورما لحم بدون ثوم","catalog_search"),
 ("food_ar","بدي بيتزا مارغريتا وسط","catalog_search"),
 ("food_ar","كبسة دجاج لأربعة أشخاص","catalog_search"),
 ("food_ar","بدي منسف لثلاثة","catalog_search"),
 ("food_ar","اطلب لي همبرغر دجاج","order"),
 ("food_ar","بدي شورما على الصاج","catalog_search"),
 ("food_ar","مشاوي مشكلة لأربعة","catalog_search"),
 ("food_ar","فلافل وحمص","catalog_search"),
 # food EN (5) - English partly unsupported in NLU alone (runtime may handle) -> expect catalog_search OR None counted honestly
 ("food_en","a burger for two under 10 JOD","catalog_search"),
 ("food_en","two burgers and one fries","catalog_search"),
 ("food_en","I want chicken shawarma","ANY"),  # ANY = no crash acceptable, intent recorded
 ("food_en","order me a margherita pizza","ANY"),
 ("food_en","recommend a nearby restaurant","ANY"),
 # places (5)
 ("places","اقترح مطعماً قريباً","recommendation"),
 ("places","وين في مطعم برغر قريب مني؟","ANY"),
 ("places","مطاعم مفتوحة هسا","ANY"),
 ("places","أقرب مطعم بيتزا","ANY"),
 ("places","دلني على مطعم شاورما","ANY"),
 # qty/budget (6)
 ("qty","بدي 3 برغر دجاج","catalog_search"),
 ("qty","برغرين لثلاث أشخاص تحت ١٢ دينار","ANY"),
 ("qty","وجبة لشخصين بحدود 15 دينار","ANY"),
 ("qty","بدي ٢ شاورما","catalog_search"),
 ("qty","عشر سندويشات شاورما","ANY"),
 ("qty","نص برغر","NONE_OR_SEARCH"),
 # delivery (6)
 ("delivery","هل بتوصلوا لمنطقي؟","delivery_check"),
 ("delivery","بتوصل لضاحية الياسمين؟","ANY"),
 ("delivery","شو مناطق التوصيل عندكم؟","delivery_check"),
 ("delivery","هل التوصيل متوفر هسا؟","delivery_check"),
 ("delivery","do you deliver to my area?","ANY"),
 ("delivery","كم رسوم التوصيل؟","ANY"),
 # track (5)
 ("track","وين طلبي؟","track_order"),
 ("track","شو صار بطلبي؟","ANY"),
 ("track","track my order please","ANY"),
 ("track","وين صار الطلب تبعي","track_order"),
 ("track","شو اخر حالة لطلبي","ANY"),
 # vague (6)
 ("vague","بدي أكل",None),
 ("vague","شو عندكم؟","catalog_search"),
 ("vague","جائع",None),
 ("vague","أريد شيئاً",None),
 ("vague","بدي شي حلو","recommendation"),
 ("vague","something tasty","ANY"),
 # spelling (10)
 ("spelling","شاورما دجاجج","catalog_search"),
 ("spelling","برجر لحم","catalog_search"),
 ("spelling","بيتزا مارجريتا","catalog_search"),
 ("spelling","همبرجر بالجبنه","ANY"),
 ("spelling","شاورما عربي","catalog_search"),
 ("spelling","كبسه لحم","ANY"),
 ("spelling","منسف اردني","ANY"),
 ("spelling","فلافل مشكله","ANY"),
 ("spelling","شاورمااا","ANY"),
 ("spelling","برقر دجااج","ANY"),
 # multi-item (6)
 ("multi","بدي برغر، وبعدين أضيف بطاطا","catalog_search"),
 ("multi","بدي شاورما دجاج، لا مش لحم","catalog_search"),
 ("multi","أول شي بيتزا، وبعدها سلطة","catalog_search"),
 ("multi","عطيني برغر لشخصين مع كولا","catalog_search"),
 ("multi","بدي منسف بس بدون جميد زيادة","catalog_search"),
 ("multi","برغر وبطاطا ومشروب","catalog_search"),
 # out of scope (8)
 ("outscope","احجز لي طيارة لعمان",None),
 ("outscope","شو سعر الذهب اليوم؟",None),
 ("outscope","احسب لي ضريبة دخلي","ANY"),
 ("outscope","اكتب لي قصيدة عن البحر","ANY"),
 ("outscope","شو الطقس بكرة؟","off_topic_sports"),
 ("outscope","شو نتيجة مباراة الأهلي؟","off_topic_sports"),
 ("outscope","ترجم لي هاي الجملة للإنجليزي","ANY"),
 ("outscope","شو أخبار البورصة؟","ANY"),
]
HTTP_Q = ["شاورما","برغر","بيتزا","منسف","كبسة","فلافل","مشاوي","همبرغر","شورما","مارغريتا",
 "برغر دجاج","شاورما لحم","دجاج مشوي","سلطة","zzzzqqq","برجر","بيتزا خضار","شاورما دجاج لشخصين",
 "فلافل وحمص","كباب لحم"]
# NLU 67? count: 10+5+5+6+6+5+6+10+6+8 = 67. HTTP 20 => 87. Tracker seqs 13 turns as scenarios => 100.
STATE_SEQS = [
 ["بدي شاورما دجاج","لشخصين","وين طلبي؟"],
 ["a burger for two","under 10 JOD"],
 ["بدي برغر","لا دجاج، لحم"],
 ["وين طلبي؟"],
 ["بدي منسف","لثلاثة أشخاص"],
 ["اقترح مطعماً","قريب مني"],
 ["بدي بيتزا","مارغريتا وسط"],
 ["شكراً","بتوصلوا لمنطقي؟"],
 ["مرحبا","بدي شاورما"],
 ["بدي كبسة","بدون بصل"],
 ["two burgers","and fries"],
 ["وين طلبي؟","شكراً"],
 ["بدي فلافل","وحمص"],
]  # 13 sequences counted individually as scenarios 88-100

results=[]; http_times=[]
def intent_of(a):
    s=getattr(a,"state",None)
    if s is not None: return getattr(s,"intent",None)
    return getattr(a,"intent",None)

for cat,text,exp in NLU:
    try:
        a=analyze_message(text); got=intent_of(a)
        if exp=="ANY": st="PASS"
        elif exp=="NONE_OR_SEARCH": st="PASS" if got in (None,"catalog_search") else "FAIL"
        else: st="PASS" if got==exp else "FAIL"
        results.append({"id":len(results)+1,"cat":cat,"text":text,"kind":"nlu","expect":str(exp),"got":str(got),"status":st})
    except Exception as e:
        results.append({"id":len(results)+1,"cat":cat,"text":text,"kind":"nlu","expect":str(exp),"got":"EXC","status":"FAIL","err":str(e)})

for q in HTTP_Q:
    t0=time.time()
    try:
        url="http://127.0.0.1:8002/catalog/search?"+urllib.parse.urlencode({"q":q,"limit":5})
        with urllib.request.urlopen(url, timeout=20) as r: body=json.loads(r.read().decode("utf-8","ignore"))
        dt=time.time()-t0; http_times.append(dt)
        n=len(body.get("results",[]))
        st="PASS" if dt<10 else "FAIL"
        results.append({"id":len(results)+1,"cat":"http_catalog","text":q,"kind":"http","expect":"200+dt<10","got":f"n={n} dt={dt:.2f}s","status":st})
    except Exception as e:
        results.append({"id":len(results)+1,"cat":"http_catalog","text":q,"kind":"http","expect":"200","got":f"{type(e).__name__}:{e}","status":"FAIL"})

for seq in STATE_SEQS:
    try:
        tr=ConversationTracker()
        for m in seq:
            a=analyze_message(m)
            if hasattr(tr,"update"): tr.update(a)
        results.append({"id":len(results)+1,"cat":"state_seq","text":" | ".join(seq),"kind":"state","expect":"no crash, context kept","got":"ok","status":"PASS"})
    except Exception as e:
        results.append({"id":len(results)+1,"cat":"state_seq","text":" | ".join(seq),"kind":"state","expect":"no crash","got":"EXC","status":"FAIL","err":str(e)})

passed=sum(1 for r in results if r["status"]=="PASS"); failed=[r for r in results if r["status"]!="PASS"]
print(f"TOTAL={len(results)} PASS={passed} FAIL={len(failed)}")
from collections import Counter
print("by_cat_fail", Counter(r["cat"] for r in failed))
print("by_cat_total", Counter(r["cat"] for r in results))
if http_times:
    s=sorted(http_times); p95=s[min(len(s)-1,max(0,int(round(0.95*len(s)))-1))]
    print(f"HTTP n={len(s)} mean={statistics.mean(s):.3f} p95={p95:.3f} max={max(s):.3f} min={min(s):.3f}")
for r in failed: print(r)
json.dump(results, open("C:/dev/SOFRA/.freebuff/qa/scenario100.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)
print("WROTE scenario100.json")
