import json, urllib.request, time
BASE='http://127.0.0.1:8002'
PHONE='+9627900000123'; PW='SofraE2E!2026pass'
def req(m,p,data=None,tok=None,timeout=120):
    r=urllib.request.Request(BASE+p,data=json.dumps(data).encode() if data else None,method=m)
    r.add_header('Content-Type','application/json')
    if tok: r.add_header('Authorization','Bearer '+tok)
    try:
        with urllib.request.urlopen(r,timeout=timeout) as x: return x.status,json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code,json.loads(e.read() or b'{}')
        except: return e.code,{}
s,b=req('POST','/auth/login',{'phone':PHONE,'password':PW})
print('login',s, str(b)[:150])
tok=b.get('access_token') or b.get('token')
assert tok, 'login failed'
cases=["بدي بيتزا","بدي شاورما دجاج","بدي حلويات","معي ٥ ليرات بدي وجبة","وين طلبي؟ طلبي رقم 00000000-0000-0000-0000-000000000001","لا، بدي شاورما بدالها"]
hist=[]; out=[]
for c in cases:
    t=time.time()
    s,b=req('POST','/assistant/chat',{'message':c,'history':hist},tok)
    dt=round(time.time()-t,1)
    ans=(b.get('answer') or b.get('detail') or '')[:500]
    print(f"\n== {c!r} status={s} {dt}s src={b.get('answer_source')} tools={b.get('tools_used')}\n{ans}",flush=True)
    out.append({'case':c,'status':s,'secs':dt,'src':b.get('answer_source'),'tools':b.get('tools_used'),'answer':ans})
    hist.append({'role':'user','content':c}); hist.append({'role':'assistant','content':b.get('answer','')})
open('.freebuff/qa/probes-final2.jsonl','w',encoding='utf-8').write('\n'.join(json.dumps(x,ensure_ascii=False) for x in out))
print("\nDONE")
