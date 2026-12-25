import json, urllib.request, re, sys
BASE='http://127.0.0.1:8002'
PHONE='+9627900000123'
def req(m,p,data=None):
    r=urllib.request.Request(BASE+p,data=json.dumps(data).encode() if data else None,method=m)
    r.add_header('Content-Type','application/json')
    try:
        with urllib.request.urlopen(r,timeout=30) as x: return x.status, json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b'{}')
        except Exception: return e.code, {}
s,b=req('POST','/auth/login',{'phone':PHONE,'password':'SofraE2E!2026pass'})
print('login',s,str(b)[:150])
if s==200: sys.exit(0)
s,b=req('POST','/auth/request-otp',{'phone':PHONE,'purpose':'register'})
print('req-otp',s,str(b)[:200])
log=open('.freebuff/qa/backend8002.log',encoding='utf-8',errors='ignore').read()
codes=re.findall(r'(?:code|otp|OTP)[^\d]{0,25}(\d{6})',log)
print('codes',codes[-3:] if codes else codes)
code=codes[-1] if codes else '000000'
s,b=req('POST','/auth/verify-otp',{'phone':PHONE,'code':code,'purpose':'register'})
print('verify',s,str(b)[:250])
