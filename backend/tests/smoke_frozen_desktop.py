"""Offline fixture for the frozen backend. Run with python backend/tests/smoke_frozen_desktop.py."""
import base64, http.client, io, json, os, secrets, socket, subprocess, sys, tempfile, time, wave
from pathlib import Path

ship = Path(__file__).resolve().parents[2] / "scratch" / "ship"
exe = (Path(sys.argv[1]) if len(sys.argv)>1 else ship/'dist/nova_core/nova_core.exe').resolve()
assert json.loads((exe.parent/'_internal/nova.config.json').read_text(encoding='utf-8-sig'))['voice']['tts']['provider']=='kokoro-local'
base = Path(tempfile.mkdtemp(dir=ship,prefix='smoke-'))
print(base,flush=True)
errors=[]
marker=secrets.token_hex(12)
for n in ['profile1','profile2']:
    home=base/n
    home.mkdir()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    token=secrets.token_hex(32)
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','PATH','SYSTEMDRIVE','COMSPEC','PATHEXT','PROGRAMFILES','PROGRAMFILES(X86)','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE')}
    env.update({k:str(home) for k in ['NOVA_USER_DATA','TMP','TEMP','USERPROFILE','HOME','APPDATA','LOCALAPPDATA']})
    env.update(NOVA_PORT=str(port),NOVA_SESSION_TOKEN=token,NOVA_PERMISSIONS=json.dumps(dict.fromkeys(['microphone','files','automation','screen'],True)),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',HTTP_PROXY='http://127.0.0.1:1',HTTPS_PROXY='http://127.0.0.1:1',NO_PROXY='127.0.0.1,localhost')
    def call(path,body=None,auth=True):
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=45)
        headers={'Content-Type':'application/json'}
        if auth: headers['X-Nova-Session']=token
        try:
            conn.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),headers)
            response=conn.getresponse()
            content=response.read()
            if response.status!=(200 if auth else 403): raise RuntimeError((path,response.status,content[:250]))
            if content.startswith(b'RIFF'): return content
            return json.loads(content)
        finally: conn.close()
    with (base/(n+'.log')).open('wb') as log:
        proc=subprocess.Popen([str(exe)],cwd=home,env=env,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            start=time.monotonic()
            while proc.poll() is None and time.monotonic()-start<90:
                try:
                    if call('/health')['status']=='ok': break
                except OSError: time.sleep(.3)
            else: raise RuntimeError(('startup',proc.poll()))
            print(n,'health',round(time.monotonic()-start,1),'s',flush=True)
            for step in ['unauth','memory','wake','agents','stt','tts']:
                try:
                    if step=='unauth': call('/health',auth=False)
                    if step=='memory':
                        key='smoke_fixture'
                        result=call('/api/user-memory/'+key)
                        assert result['status']=='not_found'
                        if n=='profile1':
                            assert call('/api/user-memory',{'key':key,'value':marker})['status']=='success'
                            assert call('/api/user-memory/'+key)['value']==marker
                            assert marker in (home/'nova_user_memory.json').read_text(encoding='utf-8')
                    if step=='wake':
                        result=call('/api/wake/diagnostics')
                        assert result['wakeEngineReady']=='READY',result['wakeEngineReady']
                    if step=='agents':
                        result=call('/api/master/agents')
                        print(len(result['agents']),result['workflow'],flush=True)
                        assert result['agents'] and result['workflow']['nodes']
                    if step=='stt':
                        buf=io.BytesIO()
                        with wave.open(buf,'wb') as wav:
                            wav.setparams((1,2,16000,0,'NONE',''));wav.writeframes(bytes(32000))
                        result=call('/api/voice/stt',{'filename':'silent.wav','audio_base64':base64.b64encode(buf.getvalue()).decode()})
                        assert result.get('provider')=='vosk' and result.get('success') and not result.get('text'),result
                    if step=='tts':
                        raw=call('/api/tts',{'text':'Namaste, I am Nova.'})
                        with wave.open(io.BytesIO(raw),'rb') as wav:
                            assert wav.getnframes()>1000 and any(wav.readframes(wav.getnframes()))
                    print(n,step,'OK',flush=True)
                except Exception as err:
                    errors.append((n,step,repr(err)))
                    print('FAIL',errors[-1],flush=True)
        finally:
            if proc.poll() is None: proc.terminate()
            proc.wait(15)
print('Failures:',errors)
sys.exit(bool(errors))
