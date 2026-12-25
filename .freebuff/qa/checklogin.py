import json, urllib.request, urllib.error
def req(m,p,data=None,tok=None):
    r=urllib.request.Request('http://127.0.0.1:8002'+p,data=json.dumps(data).encode() if data else None,method=m)
    r.add_header('Content-Type','application/json')
    if tok: r.add_header('Authorization','Bearer '+tok)
    try:
        with urllib.request.urlopen(r,timeout=40) as x: return x.status, json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b'{}')
        except Exception: return e.code, {}
s,b=req('POST','/auth/login',{'phone':'+9627900000123','password':'SofraE2E!2026pass'})
print('login',s, str(b)[:180])
tok=b.get('access_token') if isinstance(b,dict) else None
if tok:
    for p in ['/me','/orders','/orders?limit=5','/users/me','/orders/my']:
        ss,bb=req('GET',p,tok=tok)
        print(p,ss,str(bb)[:400])
