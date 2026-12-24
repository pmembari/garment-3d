import json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file
BASE=Path.home()/'.colab/config'
app=Flask(__name__)
from jobs import Jobs
os.umask(0o077)
jobs=Jobs(BASE)
token=secrets.token_urlsafe(32)
lock=threading.RLock()
pool=ThreadPoolExecutor(4)
onboarding={}; states={}; events=[]; busy=set(); auto=False; next_refresh=0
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
            expiry=re.search(r'^Expires in:\s*(.+)$',out,re.M)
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
                s['status']='Connected (email unverified)'
                fields=re.sub(r'\x1b\[[0-9;]*m','',out).split()
                for i,field in enumerate(fields):
                    if field.upper()=='GPU' and len(fields)>i+3:
                        try:
                            used,remaining,total=[float(x.lower().removesuffix('h')) for x in fields[i+1:i+4]]
                        except ValueError:
                            continue
                        s['remaining_hours']=remaining
                        s['quota']=f"{remaining:.2f} / {total:.2f} h"
                        break
                if s['remaining_hours'] is None:s['quota']='See quota details'
            else:
                s['status']='Authentication/API unavailable'
            rc,out=run(p,v,['kernels','list','--mine'])
            s['sessions']='Notebook history (not active sessions):\n'+out.strip()[:4000] if rc==0 else 'Unavailable'

        log(p,v+' check: '+s['status'])
    except Exception as e: log(p,'Check failed: '+type(e).__name__)
    finally:
        with lock: states[p+':'+v]=s; busy.discard(p+':'+v)
def connect_kaggle(p):
    k=p+':kaggle'
    try:
        onboarding[p]={'phase':'authorizing'}
        log(p,'Opening official Kaggle authorization')
        r=subprocess.run([str(BASE/'bin/gpu-account'),p,'kaggle','auth','login'],
                         stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=600)
        m=re.search(r'logged in as \[([\w.-]+)\]',r.stdout+'\n'+r.stderr,re.I)
        if r.returncode!=0:
            onboarding[p]={'phase':'failed'}
            return
        onboarding[p]={'phase':'checking','username':m[1] if m else ''}
        check(p,'kaggle')
        ok=states.get(k,{}).get('status','').startswith('Connected')
        onboarding[p]={'phase':'done' if ok else 'failed','username':m[1] if m else ''}
    except Exception:
        onboarding[p]={'phase':'failed'}
    finally:
        with lock: busy.discard(k)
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
    with lock:return jsonify(profiles=profiles(),states=states,events=events,busy=list(busy),auto=auto,next_refresh=next_refresh,onboarding=onboarding)
maintenance={'status':'Idle','message':''}
ROOT=Path(__file__).resolve().parent.parent
def maintenance_task(action):
    try:
        env={**os.environ,'GIT_TERMINAL_PROMPT':'0'}
        def run_local(args, timeout=180):
            r=subprocess.run(args,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout)
            if r.returncode:raise RuntimeError('Operation failed: '+args[0]+' '+args[1])
            return r.stdout.strip()
        if action=='repair':
            for executable,package in [('colab','google-colab-cli'),('kaggle','kaggle')]:
                if not shutil.which(executable):
                    run_local(['uv','tool','install',package],600)
            maintenance.update(status='Completed',message='CLI installation finished. Refresh system health.')
        else:
            if run_local(['git','branch','--show-current'])!='main':
                raise RuntimeError('Updates require the main branch.')
            if run_local(['git','status','--porcelain','--untracked-files=no']):
                raise RuntimeError('Local tracked changes exist; update stopped without overwriting them.')
            run_local(['git','fetch','https://github.com/pmembari/garment-3d.git','main'])
            run_local(['git','merge','--ff-only','FETCH_HEAD'])
            run_local(['uv','pip','install','--python',sys.executable,'-r',str(ROOT/'mouher-dashboard/requirements.txt')],600)
            maintenance.update(status='Restarting',message='Update installed; reconnecting.')
            time.sleep(2)
            os.execv(sys.executable,[sys.executable,str(ROOT/'mouher-dashboard/app.py')])
    except Exception as e:
        maintenance.update(status='Failed',message=str(e))
@app.get('/api/maintenance')
def maintenance_status():
    return jsonify(maintenance)
@app.post('/api/maintenance')
def maintenance_start():
    action=(request.get_json() or {}).get('action')
    if action not in ('repair','update'):abort(400)
    with lock:
        if maintenance['status'] in ('Running','Restarting') or busy or jobs.active or runtime_build['status']=='Running':
            return jsonify(error='Wait for active jobs and account checks to finish.'),409
        maintenance.update(status='Running',message='Working…')
        pool.submit(maintenance_task,action)
    return jsonify(ok=True),202
@app.get('/api/health')
def health():
    checks = [{'name': name, 'ready': bool(shutil.which(name))} for name in ('ssh-keygen','ssh','git','uv','colab','kaggle')]
    checks.append({'name':'Account controller','ready':os.access(BASE/'bin/gpu-account',os.X_OK)})
    checks.append({'name':'Account configuration','ready':(BASE/'accounts.json').is_file()})
    return jsonify(checks=checks, disk_free_gb=round(shutil.disk_usage(Path.home()).free/1024**3,1))

@app.post('/api/directories')
def directories():
    d=request.get_json() or {}
    home=Path.home().resolve()
    try:
        root=Path(d.get('path') or home).expanduser().resolve()
        if not root.is_relative_to(home) or not root.is_dir():
            raise ValueError('Choose an existing directory inside your home folder.')
        children=sorted((p for p in root.iterdir() if not p.name.startswith('.') and not p.is_symlink() and p.is_dir()),key=lambda p:p.name.casefold())
        return jsonify(path=str(root),parent=str(root.parent) if root!=home else None,children=[{'name':p.name,'path':str(p)} for p in children[:1000]])
    except (OSError,ValueError,TypeError) as e:
        return jsonify(error=str(e)),400

@app.get('/viewer')
def viewer():
    return render_template('viewer.html',token=token)

def model_artifacts():
    for job in jobs.snapshot():
        if not job.get('output_directory'):
            continue
        try:
            root = Path(job['output_directory']).resolve(strict=True)
            if not root.is_dir():
                continue
        except (OSError, ValueError):
            continue
        for i, artifact in enumerate(job.get('artifacts', [])):
            try:
                path = Path(artifact['path']).resolve(strict=True)
                if path.suffix.lower() != '.ply' or not path.is_relative_to(root) or not path.is_file():
                    continue
                yield job, i, path, path.stat().st_size
            except (OSError, ValueError, KeyError):
                continue

@app.get('/api/models')
def models():
    return jsonify(models=[dict(job=j['id'], name=p.name, relative=str(p.relative_to(Path(j['output_directory']).resolve())), index=i, bytes=n) for j,i,p,n in model_artifacts()])

@app.get('/api/models/<job_id>/<int:index>/frame')
def model_frame(job_id,index):
    import numpy as np
    from plyfile import PlyData
    for job,i,path,size in model_artifacts():
        if job['id']==job_id and i==index:
            if size>512*1024*1024:return jsonify(error='Model exceeds framing size limit'),400
            try:
                data=PlyData.read(path)
                v=data['vertex'].data
                xyz=np.column_stack([v[k] for k in ('x','y','z')])
                xyz=xyz[np.isfinite(xyz).all(axis=1)]
                if not len(xyz):raise ValueError('No valid points')
                lo,hi=np.quantile(xyz,[.02,.98],axis=0)
                return jsonify(center=((lo+hi)/2).tolist(),radius=float(max(np.linalg.norm(hi-lo)/2,.001)),up=[0,0,1] if any('Vertical Axis: z' in c for c in data.comments) else [0,-1,0])
            except Exception as e:return jsonify(error=str(e)),400
    abort(404)

@app.get('/api/models/<job_id>/<int:index>')
def model_file(job_id, index):
    from flask import send_file
    for job, i, path, size in model_artifacts():
        if job['id'] == job_id and i == index:
            response = send_file(path, mimetype='application/octet-stream', as_attachment=True, conditional=True)
            response.headers['X-Content-Type-Options'] = 'nosniff'
            response.headers['Cache-Control'] = 'no-store'
            return response
    abort(404)

# Separate local CPU task; no remote account or GPU allocation.
clean_state={'status':'Idle','message':''}
clean_lock=threading.Lock()

def clean_worker(job, path, ratio, min_views, quantile, anisotropy, cluster):
    import uuid
    import hashlib
    try:
        sys.path.insert(0,str(ROOT/'scripts'))
        from clean_human_gaussian import clean
        root=Path(job['output_directory']).resolve()
        product=root/'human_gaussian'
        if not path.is_relative_to(product/'09_web_export'):
            raise ValueError('Choose an original Human Gaussian export')
        out=product/'cleaned'/uuid.uuid4().hex/'splat_clean.ply'
        def progress(msg):
            with clean_lock: clean_state['message']=msg
        report=clean(path,product,out,ratio,min_views,quantile,progress,anisotropy=anisotropy,cluster=cluster)
        (out.parent/'report.json').write_text(json.dumps(report,indent=2))
        with out.open('rb') as stream:
            digest=hashlib.file_digest(stream,'sha256').hexdigest()
        # Persist new artifact alongside original, never overwrite original.
        current=next(j for j in jobs.snapshot() if j['id']==job['id'])
        artifacts=current['artifacts']+[dict(path=str(out),bytes=out.stat().st_size,sha256=digest)]
        jobs.update(job['id'],artifacts=artifacts)
        with clean_lock: clean_state.update(status='Completed',message=json.dumps(report),report=report)
    except Exception as e:
        with clean_lock: clean_state.update(status='Failed',message=str(e))

@app.get('/api/clean')
def clean_status():
    with clean_lock:return jsonify(clean_state)

@app.post('/api/clean')
def clean_start():
    d=request.get_json() or {}
    try:
        ratio=float(d.get('ratio',.6)); minimum=int(d.get('min_views',5)); quantile=float(d.get('scale_quantile',.99))
        anisotropy=float(d.get('anisotropy',0)); cluster=float(d.get('cluster',0))
        if not .1<=ratio<=1 or not 1<=minimum<=100 or not .9<=quantile<=1 or not (anisotropy==0 or 2<=anisotropy<=1000) or not (cluster==0 or 1<=cluster<=20):raise ValueError()
    except (ValueError,TypeError):return jsonify(error='Invalid thresholds'),400
    for job,i,path,size in model_artifacts():
        if job['id']==d.get('job') and i==d.get('index') and job['status']=='Completed':
            with clean_lock:
                if clean_state['status']=='Running':return jsonify(error='Cleanup already running'),409
                if not path.is_relative_to(Path(job['output_directory']).resolve()/'human_gaussian/09_web_export'):
                    return jsonify(error='Select an original Human Gaussian model'),400
                clean_state.clear()
                clean_state.update(status='Running',message='Preparing CPU filter')
                pool.submit(clean_worker,job,path,ratio,minimum,quantile,anisotropy,cluster)
            return jsonify(ok=True),202
    return jsonify(error='Model not found'),404

@app.get('/api/jobs')
def job_list():
    return jsonify(jobs=jobs.snapshot())
from runtime_registry import runtime_bundle, disk_preflight, SETUP as RUNTIME_SETUP
RUNTIME_LOG=BASE/'logs/runtime-build.log'
RUNTIME_STATE=BASE/'logs/runtime-build.json'
def load_runtime_build():
    try:
        saved=json.loads(RUNTIME_STATE.read_text())
        if saved.get('status')=='Running':saved.update(status='Interrupted',message='Dashboard restarted; Docker may still be active. Check daemon before retrying.')
        saved['log']=RUNTIME_LOG.read_text(errors='replace')[-100000:] if RUNTIME_LOG.exists() else ''
        return saved
    except (OSError,ValueError):return {'status':'Idle','log':''}
runtime_build=load_runtime_build()
def persist_runtime_build():
    RUNTIME_STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=RUNTIME_STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps({k:v for k,v in runtime_build.items() if k!='log'}))
    tmp.replace(RUNTIME_STATE)


def build_local_runtime():
    try:
        RUNTIME_LOG.parent.mkdir(parents=True,exist_ok=True)
        with RUNTIME_LOG.open('w') as logfile, subprocess.Popen(['bash',str(ROOT/'scripts/build_runtime.sh')],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',stdin=subprocess.DEVNULL) as proc:
            for line in proc.stdout:
                logfile.write(line); logfile.flush()
                runtime_build['log']=(runtime_build['log']+line)[-100000:]
            if proc.wait():raise RuntimeError('Local build failed; see log')
        runtime_bundle()
        runtime_build['status']='Completed'
    except Exception as e:
        runtime_build.update(status='Failed',log=runtime_build['log']+'\n'+str(e))
        with RUNTIME_LOG.open('a') as logfile:logfile.write('\n'+str(e))
    finally:
        runtime_build['finished_at']=time.time()
        persist_runtime_build()

@app.get('/api/docker/inventory')
def docker_inventory():
    from docker_inventory import inventory
    return jsonify(inventory())

@app.post('/api/docker/remove')
def docker_remove():
    from docker_inventory import remove_resource
    d=request.get_json() or {}
    kind,ident=d.get('kind'),d.get('id')
    if not isinstance(ident,str) or not isinstance(kind,str) or d.get('confirm')!=ident:return jsonify(error='Exact confirmation required'),400
    with lock:
        if runtime_build['status'] in ('Running','Interrupted') or jobs.active or maintenance['status'] in ('Running','Restarting'):
            return jsonify(error='Stop active work and verify interrupted builds first'),409
        try:
            result=remove_resource(kind,ident)
            return jsonify(message=result or 'Docker operation completed')
        except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as e:return jsonify(error=str(e)),400

@app.get('/api/storage')
def storage_inventory():
    from runtime_registry import ROOT as runtime_root
    mounts=[]
    for path in (Path('/'),Path.home(),runtime_root):
        if path.exists():
            usage=shutil.disk_usage(path)
            mounts.append(dict(path=str(path),total=usage.total,used=usage.used,free=usage.free))
    bundles=[]
    if runtime_root.exists():
        for p in runtime_root.glob('*.tar.zst'):
            if p.is_file() and not p.is_symlink():bundles.append(dict(name=p.name,bytes=p.stat().st_size))
    return jsonify(mounts=mounts,bundles=bundles)

@app.post('/api/storage/bundle/remove')
def bundle_remove():
    from runtime_registry import ROOT as runtime_root
    d=request.get_json() or {}
    name=d.get('name')
    if not isinstance(name,str) or not re.fullmatch(r'[0-9a-f]{64}\.tar\.zst',name) or d.get('confirm')!=name:return jsonify(error='Exact bundle confirmation required'),400
    with lock:
        if jobs.active or runtime_build['status'] in ('Running','Interrupted') or maintenance['status'] in ('Running','Restarting'):return jsonify(error='Active or interrupted work'),409
        p=runtime_root/name
        if not p.is_file() or p.is_symlink():return jsonify(error='Bundle not found'),404
        try:
            manifest=runtime_root/'manifest.json'
            if manifest.exists() and json.loads(manifest.read_text()).get('sha256')==name.split('.')[0]:manifest.unlink()
            p.unlink()
            return jsonify(ok=True)
        except (OSError,ValueError) as e:return jsonify(error=str(e)),400

@app.get('/runtimes')
def runtimes_page():
    return render_template('runtimes.html',token=token)

@app.get('/api/runtimes')
def runtime_status():
    try:
        _,meta=runtime_bundle(False)
    except ValueError:
        meta=None
    return jsonify(build=runtime_build,manifest=meta,docker=bool(shutil.which('docker')),disk=disk_preflight())

@app.post('/api/runtimes/build')
def runtime_build_start():
    with lock:
        if runtime_build['status']=='Running' or jobs.active or maintenance['status'] in ('Running','Restarting'):
            return jsonify(error='Another build, job or maintenance operation is active'),409
        disk=disk_preflight()
        if not disk['ready']:
            try:runtime_bundle(False)
            except ValueError:return jsonify(error=disk['reason']),400
        runtime_build.update(status='Running',log='',started_at=time.time(),message='')
        persist_runtime_build()
        pool.submit(build_local_runtime)
    return jsonify(ok=True),202

capture_tasks={}

@app.get('/capture')
def capture_page():
    return render_template('capture.html',token=token)

capture_qa_lock=threading.Lock()
from dataset_storage import records as dataset_records, record_path, paths_for, write_record, copy as dataset_copy, migrate as migrate_dataset, summary as dataset_summary

def eco_path(session):
    if not isinstance(session,str) or not re.fullmatch(r'[a-f0-9-]{36}',session):
        raise ValueError('Invalid session')
    return Path.home()/'mouher/captures/eco'/session


@app.post('/api/capture/annotation-regions')
def annotation_regions():
    try:
        if request.content_length is None or request.content_length>20*1024*1024:
            return jsonify(error='Image request too large'),413
        import cv2, numpy as np, base64
        from studio import regions_for
        image=cv2.imdecode(np.frombuffer(request.files['image'].read(),np.uint8),cv2.IMREAD_COLOR)
        if image is None or image.shape[0]*image.shape[1]>20000000:
            raise ValueError('Invalid or oversized image')
        labels=regions_for(image)
        ok,png=cv2.imencode('.png',labels)
        if not ok:raise ValueError('Region encoding failed')
        return jsonify(labels=base64.b64encode(png).decode('ascii'))
    except Exception as e:return jsonify(error=str(e)),400

@app.post('/api/capture/subject-quality')
def capture_subject_quality():
    if request.content_length is None or request.content_length > 20*1024*1024:
        return jsonify(error='Image request too large'),413
    if not capture_qa_lock.acquire(blocking=False):
        return jsonify(error='Another image is being analyzed'),409
    try:
        from subject_quality import analyze
        image=request.files['image'].read()
        box=json.loads(request.form['box'])
        if request.form.get('eco')!='1':
            if request.form.get('setup_preview')=='1':
                q=analyze(image,box,compact=True,regions=json.loads(request.form.get('regions','[]')),manual=request.form.get('manual')=='1',seed=json.loads(request.form.get('seed','null')),prompts=json.loads(request.form.get('prompts','[]')),strokes=json.loads(request.form.get('strokes','[]')),selected=json.loads(request.form.get('selected','null')),mobile_mask=request.files['mobile_mask'].read() if 'mobile_mask' in request.files else None,mobile_model=request.form.get('mobile_model'),mobile_roi=json.loads(request.form.get('mobile_roi','null')),semantic_raw=request.files['semantic_mask'].read() if 'semantic_mask' in request.files else None,mobile_classes=json.loads(request.form.get('mobile_classes','null')),capture_target=request.form.get('capture_target'))
                q.pop('sidecars',None)
                mask=q.pop('mask')
                return jsonify(report=q,mask=mask,attempt=None)
            return jsonify(analyze(image,box))
        import base64
        root=eco_path(request.form['session'])
        migrate_dataset(root)
        attempt=secrets.token_hex(16)
        q=analyze(image,box,compact=True,regions=json.loads(request.form.get('regions','[]')),manual=request.form.get('manual')=='1',seed=json.loads(request.form.get('seed','null')),prompts=json.loads(request.form.get('prompts','[]')),strokes=json.loads(request.form.get('strokes','[]')),selected=json.loads(request.form.get('selected','null')),mobile_mask=request.files['mobile_mask'].read() if 'mobile_mask' in request.files else None,mobile_model=request.form.get('mobile_model'),mobile_roi=json.loads(request.form.get('mobile_roi','null')),semantic_raw=request.files['semantic_mask'].read() if 'semantic_mask' in request.files else None,mobile_classes=json.loads(request.form.get('mobile_classes','null')),capture_target=request.form.get('capture_target'))
        from scene_metadata import validate_scene
        q['sceneObjects']=validate_scene(json.loads(request.form.get('scene_objects','[]')))
        sidecars=q.pop('sidecars',{})
        mask=base64.b64decode(q.pop('mask'))
        step=request.form.get('step','')
        if not re.fullmatch(r'(middle|upper|lower)_photo_[0-9]{3}',step):
            raise ValueError('Invalid photo step')
        if q['passed']:
            from capture_geometry import evaluate
            q['geometry']=evaluate(root,step,image,mask,base64.b64decode(sidecars['semantic']) if q.get('capture_target')=='head' and 'semantic' in sidecars else None)
            if not q['geometry']['passed']:
                if q['geometry'].get('duplicate_suspected') is False:
                    q.setdefault('warnings',[]).append('geometry')
                else:
                    q['passed']=False
        if q['passed']:
            q['step']=step
            folder=root/'attempts'/attempt
            folder.mkdir(parents=True,exist_ok=False)
            (folder/'original.jpg').write_bytes(image)
            (folder/'mask.png').write_bytes(mask)
            for name,data in sidecars.items():
                (folder/(name+'.png')).write_bytes(base64.b64decode(data))
            (folder/'quality.json').write_text(json.dumps(q))
        return jsonify(report=q,attempt=attempt if q['passed'] else None,mask=base64.b64encode(mask).decode('ascii'))
    except Exception as e:
        return jsonify(error=str(e)),400
    finally:
        capture_qa_lock.release()

@app.post('/api/capture/eco/accept')
def eco_accept():
    import base64
    d=request.get_json() or {}
    try:
        root=eco_path(d.get('session'))
        step=d.get('step','')
        attempt=d.get('attempt','')
        if not re.fullmatch(r'[a-z0-9_]{1,60}',step):raise ValueError('Invalid step')
        root.mkdir(parents=True,exist_ok=True)
        with capture_qa_lock:
            migrate_dataset(root)
            if step in ('calibration','environment'):
                record={'step':step,'state':'accepted','kind':'setup'}
            else:
                if not re.fullmatch(r'[a-f0-9]{32}',attempt):raise ValueError('No valid analyzed capture')
                folder=root/'attempts'/attempt
                q=json.loads((folder/'quality.json').read_text())
                if not q['passed'] or q.get('step')!=step:
                    raise ValueError('Photo or geometric quality failed; capture this view again')
                deferred=d.get('deferReview') is True
                if d.get('manualApproved') is not True and d.get('autoApproved') is not True and not deferred:
                    raise ValueError('Final manual approval required')
                from capture_geometry import evaluate, prior_steps
                # Re-evaluate against current references under the same lock.
                image=(folder/'original.jpg').read_bytes()
                mask=(folder/'mask.png').read_bytes()
                q['geometry']=evaluate(root,step,image,mask,(folder/'semantic.png').read_bytes() if q.get('capture_target')=='head' and (folder/'semantic.png').exists() else None)
                if not q['geometry']['passed']:
                    if q['geometry'].get('duplicate_suspected') is not False:
                        raise ValueError('Duplicate or unverified geometry; retake this view')
                    if 'geometry' not in q.setdefault('warnings',[]):q['warnings'].append('geometry')
                if d.get('autoApproved') is True and (q.get('warnings') or not q.get('geometry',{}).get('passed') or q.get('mask_schema')!='roi-v2'):
                    raise ValueError('Automatic acceptance requires clean semantic QA and geometry')
                if deferred and (not q.get('warnings') or d.get('autoApproved') or d.get('manualApproved')):
                    raise ValueError('Deferred review requires unresolved warnings')
                if q.get('warnings') and d.get('warningsApproved') is not True and not deferred:
                    raise ValueError('Explicit warning approval required')
                q['warningsApproved']=bool(q.get('warnings') and d.get('warningsApproved'))
                old_path=record_path(root,step)
                old=json.loads(old_path.read_text()) if old_path.exists() else None
                record={'step':step,'state':'review_pending' if deferred else 'accepted','kind':'photo','group':'static_subject','quality':q,'file':step+'.jpg','mask':step+'.jpg.png','targetAngle':d.get('targetAngle'),'elevation':d.get('elevation'),'manualApproved':d.get('manualApproved') is True,'autoApproved':d.get('autoApproved') is True}
                record['maskLayers']={name:step+'.'+name+'.png' for name in ('semantic','ignore','trimap','alpha') if (folder/(name+'.png')).is_file()}
                pose=d.get('estimatedPose')
                if isinstance(pose,dict) and pose.get('profile') in ('relaxed','balanced','precision') and all(type(pose.get(k)) in (int,float) and -180<=pose[k]<=180 for k in ('yaw','pitch','roll')):
                    record['estimatedPose']={k:pose[k] for k in ('yaw','pitch','roll','profile')}
                    record['estimatedPose']['source']='browser_face_landmarker'
                if isinstance(pose,dict) and pose.get('source')=='calibrated_turntable_pointer' and type(pose.get('yaw')) in (int,float) and -180<=pose['yaw']<=180 and pose.get('profile') in ('relaxed','balanced','precision'):
                    record['estimatedPose']={'yaw':pose['yaw'],'pitch':None,'roll':None,'profile':pose['profile'],'source':'calibrated_turntable_pointer'}
                record=paths_for(record)
                # Stage a candidate using a temporary copy of metadata and hard links.
                # Validate the two dependent views before touching the accepted files.
                import tempfile
                order={'middle':0,'upper':1,'lower':2}
                def key(s):
                    h,_,i=s.split('_')
                    return order[h],int(i)
                updates=[]
                with tempfile.TemporaryDirectory(dir=root) as td:
                    stage=Path(td)
                    rows=[r for r in dataset_records(root) if r.get('kind')=='photo']
                    for r in rows:
                        if r['step']==step:continue
                        for name in (r['file'],r['mask'],*r.get('maskLayers',{}).values()):
                            (stage/name).parent.mkdir(parents=True,exist_ok=True)
                            (stage/name).hardlink_to(root/name)
                        write_record(stage,r)
                    dataset_copy(folder/'original.jpg',stage/record['file'])
                    dataset_copy(folder/'mask.png',stage/record['mask'])
                    for name,dest in record['maskLayers'].items():dataset_copy(folder/(name+'.png'),stage/dest)
                    write_record(stage,record)
                    following=sorted((r for r in rows if key(r['step'])>key(step)),key=lambda r:key(r['step']))[:2]
                    for r in following:
                        sem=r.get('maskLayers',{}).get('semantic')
                        g=evaluate(stage,r['step'],(stage/r['file']).read_bytes(),(stage/r['mask']).read_bytes(),(stage/sem).read_bytes() if sem and r.get('quality',{}).get('capture_target')=='head' else None)
                        if not g['passed'] and (r.get('state')!='review_pending' or g.get('duplicate_suspected') is not False):
                            raise ValueError('Replacement conflicts with '+r['step']+'; original capture preserved. Try a closer matching view.')
                        r['quality']['geometry']=g
                        updates.append(r)
                if old:
                    backup=root/'history'/step/attempt
                    backup.mkdir(parents=True,exist_ok=False)
                    for name in (old['file'],old['mask'],str(old_path.relative_to(root)),*old.get('maskLayers',{}).values()):
                        dataset_copy(root/name,backup/name)
                dataset_copy(folder/'original.jpg',root/record['file'])
                dataset_copy(folder/'mask.png',root/record['mask'])
                for name,dest in record['maskLayers'].items():
                    dataset_copy(folder/(name+'.png'),root/dest)
                for r in updates:
                    write_record(root,r)
                shutil.rmtree(folder)
                (root/'manifest.json').unlink(missing_ok=True)
            write_record(root,record)
        return jsonify(record=record,path=str(root))
    except Exception as e:return jsonify(error=str(e)),400

@app.post('/api/capture/eco/review')
def eco_review():
    import base64
    d=request.get_json() or {}
    try:
        root=eco_path(d.get('session'))
        step=d.get('step','')
        if not re.fullmatch(r'(middle|upper|lower)_photo_[0-9]{3}',step):
            raise ValueError('Invalid photo step')
        with capture_qa_lock:
            migrate_dataset(root)
            row=json.loads(record_path(root,step).read_text())
            return jsonify(record=row,image=base64.b64encode((root/row['file']).read_bytes()).decode('ascii'),mask=base64.b64encode((root/row['mask']).read_bytes()).decode('ascii'))
    except Exception as e:return jsonify(error=str(e)),400

@app.post('/api/capture/eco/approve-review')
def eco_approve_review():
    d=request.get_json() or {}
    try:
        root=eco_path(d.get('session'))
        with capture_qa_lock:
            row=json.loads(record_path(root,d.get('step','')).read_text())
            if row.get('state')!='review_pending' or d.get('manualApproved') is not True or d.get('warningsApproved') is not True:
                raise ValueError('Explicit review approval required')
            row['state']='accepted'
            row['manualApproved']=True
            row['quality']['warningsApproved']=True
            write_record(root,row)
            (root/'manifest.json').unlink(missing_ok=True)
        return jsonify(record=row)
    except Exception as e:return jsonify(error=str(e)),400

@app.post('/api/capture/eco/discard')
def eco_discard():
    d=request.get_json() or {}
    try:
        root=eco_path(d.get('session'))
        attempt=d.get('attempt','')
        if not re.fullmatch(r'[a-f0-9]{32}',attempt):raise ValueError('Invalid attempt')
        with capture_qa_lock:
            folder=root/'attempts'/attempt
            if folder.is_dir():shutil.rmtree(folder)
        return jsonify(ok=True)
    except Exception as e:return jsonify(error=str(e)),400

@app.post('/api/capture/eco/session')
def eco_session():
    try:
        root=eco_path((request.get_json() or {}).get('session'))
        with capture_qa_lock:
            migrate_dataset(root)
            return jsonify(records=dataset_records(root),path=str(root))
    except Exception as e:return jsonify(error=str(e)),400

@app.post('/api/capture/eco/manifest')
def eco_manifest():
    d=request.get_json() or {}
    try:
        root=eco_path(d.get('session'))
        root.mkdir(parents=True,exist_ok=True)
        with capture_qa_lock:
            migrate_dataset(root)
            d['steps']=dataset_records(root)
            if any(r.get('state')=='review_pending' for r in d['steps']):raise ValueError('Resolve all deferred reviews before exporting')
            d['storageVersion']=2
            (root/'manifest.json').write_text(json.dumps(d,indent=2))
        return jsonify(path=str(root/'manifest.json'))
    except Exception as e:return jsonify(error=str(e)),400

@app.get('/api/capture/datasets')
def capture_datasets():
    base=Path.home()/'mouher/captures/eco'
    with capture_qa_lock:
        return jsonify(datasets=[dataset_summary(p) for p in sorted(base.glob('*')) if p.is_dir() and not p.is_symlink() and re.fullmatch(r'[a-f0-9-]{36}',p.name)])

@app.post('/api/capture/files')
def capture_files():
    try:
        home=Path.home().resolve()
        p=Path((request.get_json() or {}).get('path') or home).expanduser().resolve(strict=True)
        if not p.is_relative_to(home) or not p.is_dir():raise ValueError('Choose a directory inside home')
        children=[dict(name=x.name,path=str(x),directory=x.is_dir()) for x in sorted(p.iterdir(),key=lambda x:x.name.casefold()) if not x.name.startswith('.') and not x.is_symlink() and (x.is_dir() or x.is_file() and x.suffix.lower() in ('.mp4','.mov','.m4v','.webm','.avi'))]
        return jsonify(path=str(p),parent=str(p.parent) if p!=home else None,children=children[:1000])
    except (OSError,ValueError,TypeError) as e:return jsonify(error=str(e)),400

def capture_worker(ident,source,mode,checks,maximum):
    try:
        from capture_quality import process
        def progress(message):
            with lock:capture_tasks[ident]['message']=message
        report=process(source,Path.home()/'mouher/captures'/ident,mode,checks,maximum,progress)
        with lock:capture_tasks[ident].update(status='Completed' if report['accepted'] else 'Review required',report=report)
    except Exception as e:
        with lock:capture_tasks[ident].update(status='Failed',message=str(e))

@app.post('/api/capture')
def capture_start():
    import uuid
    d=request.get_json() or {}
    try:
        source=Path(d.get('source','')).expanduser().resolve(strict=True)
        if not source.is_file() or not source.is_relative_to(Path.home().resolve()) or source.suffix.lower() not in ('.mp4','.mov','.m4v','.webm','.avi'):raise ValueError('Select a local video inside home')
        checks=d.get('checks',{})
        mode=d.get('mode','human')
        maximum=int(d.get('maximum',152))
        if not isinstance(checks,dict) or mode not in ('human','mannequin','product','motion') or not 3<=maximum<=300:raise ValueError('Invalid capture settings')
    except (ValueError,OSError,TypeError) as e:return jsonify(error=str(e)),400
    with lock:
        if any(t['status']=='Running' for t in capture_tasks.values()):return jsonify(error='Capture analysis already running'),409
        ident=uuid.uuid4().hex
        capture_tasks[ident]={'status':'Running','message':'Checking video'}
        pool.submit(capture_worker,ident,str(source),mode,checks,maximum)
    return jsonify(id=ident),202

@app.get('/api/capture/<ident>')
def capture_status(ident):
    with lock:
        if ident not in capture_tasks:abort(404)
        return jsonify(capture_tasks[ident])

@app.post('/api/jobs')
def job_launch():
    if maintenance['status'] in ('Running','Restarting'):return jsonify(error='Maintenance in progress.'),409
    d=request.get_json() or {}
    p=d.get('profile')
    if p not in profiles() or d.get('provider') not in ('colab','kaggle'):abort(400)
    try:
        if runtime_build['status']=='Running':raise ValueError('Local runtime build is active')
        if 'scripts/train_v9.py' in (d.get('command') or ''):
            if d.get('setup')!=RUNTIME_SETUP or d.get('provider')!='colab' or d.get('gpu')!='T4':
                raise ValueError('V9 requires the prebuilt Colab T4 runtime')
            runtime_bundle(False)
        ident=jobs.launch(p,profiles()[p]['email'],None,d.get('gpu'),provider=d['provider'],directory=d.get('directory'),command=d.get('command'),hours=d.get('hours',2),username=onboarding.get(p,{}).get('username'),dataset=d.get('dataset'),setup=d.get('setup'),output=d.get('output'))
    except (ValueError,SyntaxError,OSError) as e:
        return jsonify(error=str(e)),400
    return jsonify(id=ident),202
@app.post('/api/action')
def action():
    global auto,next_refresh
    if maintenance['status'] in ('Running','Restarting'):return jsonify(error='Maintenance in progress.'),409
    d=request.get_json(); p=d.get('profile'); v=d.get('provider'); a=d.get('action')
    if v not in ('colab','kaggle') or p not in profiles():abort(400)
    if a=='connect' and v=='kaggle':
        with lock:
            if any(x.endswith(':kaggle') for x in busy):return jsonify(ok=False),409
            busy.add(p+':kaggle')
            onboarding[p]={'phase':'authorizing'}
        pool.submit(connect_kaggle,p)
    elif a in ('check','refresh'):submit(p,v,a=='refresh' and v=='colab')
    elif a=='auto':auto=bool(d.get('enabled')); next_refresh=time.time()+2700 if auto else 0
    elif a=='all':
        for p in profiles():submit(p,v)
    else:abort(400)
    return jsonify(ok=True)
def worker():
    global next_refresh
    while True:
        time.sleep(2)
        if auto and maintenance['status'] not in ('Running','Restarting') and time.time()>=next_refresh:
            next_refresh=time.time()+2700
            for p in profiles():
                if states.get(p+':colab',{}).get('status')=='Verified':submit(p,'colab',True)
from studio import register as register_studio
register_studio(app, token)

if __name__=='__main__':
    os.umask(0o077)
    threading.Thread(target=worker,daemon=True).start()
    app.run(host='127.0.0.1',port=8765,debug=False)
