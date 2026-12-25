import json, urllib.request, re
BASE='http://127.0.0.1:8002'
def req(m,p,data=None):
    r=urllib.request.Request(BASE+p,data=json.dumps(data).encode() if data else None,method=m)
    r.add_header('Content-Type','application/json')
    try:
        with urllib.request.urlopen(r,timeout=30) as x: return x.status, json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b'{}')
        except Exception: return e.code, {}
log=open('.freebuff/qa/backend8002.log',encoding='utf-8',errors='ignore').read()
codes=re.findall(r'\[DEV OTP\].*code=(\d{6})',log)
print('dev-otp codes',codes[-2:] if codes else codes)
code=codes[-1]
for path,data in [('/auth/verify-phone',{'phone':'+9627900000123','code':code}),('/auth/login',{'phone':'+9627900000123','password':'SofraE2E!2026pass'})]:
    s,b=req('POST',path,data); print(path,s,str(b)[:250])
