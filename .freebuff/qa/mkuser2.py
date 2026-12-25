import json,urllib.request,time,re,os
BASE='http://127.0.0.1:8002'
def req(m,p,data=None,tok=None):
    r=urllib.request.Request(BASE+p,data=json.dumps(data).encode() if data else None,method=m)
    r.add_header('Content-Type','application/json')
    if tok: r.add_header('Authorization','Bearer '+tok)
    try:
        with urllib.request.urlopen(r,timeout=30) as x: return x.status,json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code,json.loads(e.read() or b'{}')
        except: return e.code,{}
phone='+9627900000999'; pw='SofraE2E!2026pass'
s,b=req('POST','/auth/request-otp',{'phone':phone,'purpose':'register'})
print('req',s,b)
# read code from log
log=open('.freebuff/qa/backend8002.log',encoding='utf-8',errors='ignore').read()
codes=re.findall(r'(?:code|otp|OTP)[^\d]{0,20}(\d{6})',log)
print('codes found',codes[-3:])
code=codes[-1] if codes else '000000'
s,b=req('POST','/auth/verify-otp',{'phone':phone,'code':code,'purpose':'register'})
print('verify',s,str(b)[:200])
