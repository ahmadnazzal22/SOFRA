import json, urllib.request, time
BASE='http://127.0.0.1:8002'
def req(m,p,data=None,tok=None,timeout=120):
    r=urllib.request.Request(BASE+p,data=json.dumps(data).encode() if data else None,method=m)
    r.add_header('Content-Type','application/json')
    if tok: r.add_header('Authorization','Bearer '+tok)
    try:
        with urllib.request.urlopen(r,timeout=timeout) as x: return x.status,json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code,json.loads(e.read() or b'{}')
        except: return e.code,{}
s,b=req('POST','/auth/login',{'phone':'+9627900000123','password':'SofraE2E!2026pass'})
tok=b.get('access_token'); print('login',s)
def chat(c,hist):
    t=time.time(); s,b=req('POST','/assistant/chat',{'message':c,'history':hist},tok)
    print(f"\n== {c!r} {s} {round(time.time()-t,1)}s src={b.get('answer_source')} tools={b.get('tools_used')}\n{(b.get('answer') or str(b.get('detail')))[:500]}",flush=True)
    return b
b=chat("معي ٥ ليرات بدي وجبة",[])
hist=[{'role':'user','content':"بدي بيتزا"},{'role':'assistant','content':"بيتزا ألفريدو 4 دنانير"}]
b=chat("لا، بدي شاورما بدالها",hist)
print("DONE2")
