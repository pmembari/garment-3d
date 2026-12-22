import json, os, re, secrets, subprocess, threading, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort
BASE=Path.home()/'.colab/config'
app=Flask(__name__)
token=secrets.token_urlsafe(32)
lock=threading.RLock()
pool=ThreadPoolExecutor(4)
states={}; events=[]; busy=set(); auto=False; next_refresh=0
def profiles():
    return json.loads((BASE/'accounts.json').read_text())['profiles']
def log(p,msg):
    with lock:
        record=dict(time=time.strftime('%H:%M:%S'),profile=p,message=msg)
        events.append(record); del events[:-200]
        (BASE/'logs').mkdir(parents=True,exist_ok=True)
        with os.fdopen(os.open(BASE/'logs/dashboard.jsonl',os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600),'a') as f:
            f.write(json.dumps(record)+'\n')
def run(p,v,args):
    r=subprocess.run([str(BASE/'bin/gpu-account'),p,v,*args],stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=90)
    return r.returncode,r.stdout
def number(text, pattern):
    m=re.search(pattern,text,re.I|re.M)
    return float(m[1]) if m else None

def check(p,v,refresh=False):
    expected=profiles()[p]['email']
    s=dict(status='Unverified',email=expected,actual='',sessions='Not checked',quota='—',id='—',gpu='—',remaining_hours=None,runtime_remaining='Unavailable',vram='Unavailable',utilization='Unavailable',oauth_expiry='—',checked_at=time.strftime('%H:%M:%S'),quota_detail='')
    try:
        if v=='colab':
            rc,out=run(p,v,['whoami'])
            m=re.search(r'^Email:\s*(\S+)',out,re.M)
            expiry=re.search(r'^Expires in:\s*(.+)=m[1]; s['status']='Verified' if m[1].lower()==expected.lower() else 'Identity mismatch'
            if s['status']=='Verified':
                if refresh:
                    rc,_=run(p,v,['refresh'])
                    log(p,'Refresh succeeded' if rc==0 else 'Refresh failed')
                path=BASE/'logs'/f'{p}.identity.json'
                if path.exists():
                    d=json.loads(path.read_text())
                    if d.get('email','').lower()==expected.lower(): s['id']=d.get('google_id','—')
                rc,out=run(p,v,['usage'])
                m=re.search(r'Current balance:\s*([\d.]+)',out)
                s['quota']=m[1] if rc==0 and m else '—'
                balance=number(out,r'Current balance:\s*([\d.]+)')
                rate=number(out,r'Usage rate:\s*([\d.]+)')
                if balance is not None and rate is not None and rate>0:
                    s['remaining_hours']=round(balance/rate,2)
                s['quota_detail']=out.strip()[:2000]
                rc,out=run(p,v,['sessions'])
                s['sessions']=out.strip()[:4000] if rc==0 else 'Unavailable'
                if rc==0:
                    models=re.findall(r'\b(?:NVIDIA\s+)?(?:Tesla\s+)?(?:T4|L4|A100|H100|V100|P100|L40S|A10G)\b',out,re.I)
                    if models:s['gpu']=', '.join(dict.fromkeys(models))
        else:
            s['status']='Identity unverified'
            rc,out=run(p,v,['quota'])
            s['quota_detail']=out.strip()[:2000] if rc==0 else 'Unavailable'
            s['quota']='Unavailable'
            if rc==0:
                for line in out.splitlines():
                    if 'gpu' in line.lower():
                        m=re.search(r'(?:remaining|available)\s*[:=]?\s*([\d.]+)\s*(?:h|hours)\b',line,re.I) or re.search(r'([\d.]+)\s*(?:h|hours)\s*(?:remaining|available)',line,re.I)
                        if m:s['remaining_hours']=float(m[1]);s['quota']=m[1]+' h';break
                if s['remaining_hours'] is None:s['quota']='See quota details'
            rc,out=run(p,v,['kernels','list','--mine']); s['sessions']=out.strip()[:4000] if rc==0 else 'Unavailable'
        log(p,v+' check: '+s['status'])
    except Exception as e: log(p,'Check failed: '+type(e).__name__)
    finally:
        with lock: states[p+':'+v]=s; busy.discard(p+':'+v)
def submit(p,v,refresh=False):
    k=p+':'+v
    with lock:
        if k in busy:return
        busy.add(k)
    pool.submit(check,p,v,refresh)
@app.before_request
def guard():
    if request.host not in ('127.0.0.1:8765','localhost:8765'):abort(403)
    if request.method=='POST' and request.headers.get('X-Control-Token')!=token:abort(403)
@app.get('/')
def index():return render_template('index.html',token=token)
@app.get('/api/state')
def state():
    with lock:return jsonify(profiles=profiles(),states=states,events=events,busy=list(busy),auto=auto,next_refresh=next_refresh)
@app.post('/api/action')
def action():
    global auto,next_refresh
    d=request.get_json(); p=d.get('profile'); v=d.get('provider'); a=d.get('action')
    if v not in ('colab','kaggle') or p not in profiles():abort(400)
    if a in ('check','refresh'):submit(p,v,a=='refresh' and v=='colab')
    elif a=='auto':auto=bool(d.get('enabled')); next_refresh=time.time()+2700 if auto else 0
    elif a=='all':
        for p in profiles():submit(p,v)
    else:abort(400)
    return jsonify(ok=True)
def worker():
    global next_refresh
    while True:
        time.sleep(2)
        if auto and time.time()>=next_refresh:
            next_refresh=time.time()+2700
            for p in profiles():
                if states.get(p+':colab',{}).get('status')=='Verified':submit(p,'colab',True)
if __name__=='__main__':
    os.umask(0o077)
    threading.Thread(target=worker,daemon=True).start()
    app.run(host='127.0.0.1',port=8765,debug=False)
,out,re.M)
            if expiry:s['oauth_expiry']=expiry[1]
            if rc==0 and m:
                s['actual']=m[1]; s['status']='Verified' if m[1].lower()==expected.lower() else 'Identity mismatch'
            if s['status']=='Verified':
                if refresh:
                    rc,_=run(p,v,['refresh'])
                    log(p,'Refresh succeeded' if rc==0 else 'Refresh failed')
                path=BASE/'logs'/f'{p}.identity.json'
                if path.exists():
                    d=json.loads(path.read_text())
                    if d.get('email','').lower()==expected.lower(): s['id']=d.get('google_id','—')
                rc,out=run(p,v,['usage'])
                m=re.search(r'Current balance:\s*([\d.]+)',out)
                s['quota']=m[1] if rc==0 and m else '—'
                rc,out=run(p,v,['sessions'])
                s['sessions']=out.strip()[:4000] if rc==0 else 'Unavailable'
        else:
            s['status']='Identity unverified'
            rc,out=run(p,v,['quota']); s['quota']=out.strip()[:2000] if rc==0 else 'Unavailable'
            rc,out=run(p,v,['kernels','list','--mine']); s['sessions']=out.strip()[:4000] if rc==0 else 'Unavailable'
        log(p,v+' check: '+s['status'])
    except Exception as e: log(p,'Check failed: '+type(e).__name__)
    finally:
        with lock: states[p+':'+v]=s; busy.discard(p+':'+v)
def submit(p,v,refresh=False):
    k=p+':'+v
    with lock:
        if k in busy:return
        busy.add(k)
    pool.submit(check,p,v,refresh)
@app.before_request
def guard():
    if request.host not in ('127.0.0.1:8765','localhost:8765'):abort(403)
    if request.method=='POST' and request.headers.get('X-Control-Token')!=token:abort(403)
@app.get('/')
def index():return render_template('index.html',token=token)
@app.get('/api/state')
def state():
    with lock:return jsonify(profiles=profiles(),states=states,events=events,busy=list(busy),auto=auto,next_refresh=next_refresh)
@app.post('/api/action')
def action():
    global auto,next_refresh
    d=request.get_json(); p=d.get('profile'); v=d.get('provider'); a=d.get('action')
    if v not in ('colab','kaggle') or p not in profiles():abort(400)
    if a in ('check','refresh'):submit(p,v,a=='refresh' and v=='colab')
    elif a=='auto':auto=bool(d.get('enabled')); next_refresh=time.time()+2700 if auto else 0
    elif a=='all':
        for p in profiles():submit(p,v)
    else:abort(400)
    return jsonify(ok=True)
def worker():
    global next_refresh
    while True:
        time.sleep(2)
        if auto and time.time()>=next_refresh:
            next_refresh=time.time()+2700
            for p in profiles():
                if states.get(p+':colab',{}).get('status')=='Verified':submit(p,'colab',True)
if __name__=='__main__':
    os.umask(0o077)
    threading.Thread(target=worker,daemon=True).start()
    app.run(host='127.0.0.1',port=8765,debug=False)
