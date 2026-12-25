import json, urllib.request, urllib.error, time
BASE='http://127.0.0.1:8002'
def call(m,p,data=None,tok=None):
    r=urllib.request.Request(BASE+p,data=json.dumps(data).encode() if data else None,method=m)
    r.add_header('Content-Type','application/json')
    if tok: r.add_header('Authorization','Bearer '+tok)
    try:
        with urllib.request.urlopen(r,timeout=180) as x: return x.status, json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b'{}')
        except Exception: return e.code, {}
s,b=call('POST','/auth/login',{'phone':'+9627900000123','password':'SofraE2E!2026pass'})
tok=b.get('access_token'); print('login',s)
for msg in ['مرحبا','شو عندكم من حلويات؟']:
    t=time.time(); s,b=call('POST','/assistant/chat',{'message':msg},tok)
    print(msg, s, round(time.time()-t,1), json.dumps(b,ensure_ascii=False)[:700])
