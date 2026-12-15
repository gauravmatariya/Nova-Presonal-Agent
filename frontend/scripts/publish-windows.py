"""Publish a signed Windows build to the public binary-only GitHub repository."""
import os, subprocess, sys, json, hashlib, hmac
from pathlib import Path
import requests

root = Path(__file__).resolve().parents[1]
pkg = json.loads((root/'package.json').read_text())
version = pkg['version']
tag = 'v'+version
repo = 'gauravmatariya/nova-releases'
feed = pkg['build']['publish'][0]
assert feed['owner']+'/'+feed['repo'] == repo
base = 'https://api.github.com'
endpoint = '/repos/'+repo
def token():
    if os.getenv('GH_TOKEN'):
        return os.environ['GH_TOKEN']
    result = subprocess.run(['git','credential','fill'],input='protocol=https\nhost=github.com\nusername=gauravmatariya\n\n',
        env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GCM_INTERACTIVE':'never'},capture_output=True,text=True,check=True)
    return next(s.partition('=')[2] for s in result.stdout.splitlines() if s.startswith('password='))
auth = {'Authorization':'Bearer '+token(),'Accept':'application/vnd.github+json'}
def api(path, data=None, allowed=(200,201)):
    res = requests.request('GET' if data is None else 'POST',base+path,json=data,headers=auth,timeout=30,allow_redirects=False)
    if res.status_code not in allowed:
        sys.exit(f'GitHub request failed {path} {res.status_code}')
    return res.json() if res.status_code!=404 else None

if api('/user')['login'].lower() != 'gauravmatariya':
    sys.exit('Wrong GitHub account')
project = api(endpoint,allowed=(200,404))
if not project and '--create' in sys.argv:
    project = api('/user/repos',{'name':'nova-releases','description':'Nova for Windows | Official installers and update metadata','private':False,'auto_init':True,'has_wiki':False})
print('Public release repository:',project and project['html_url'],flush=True)
if not project or project['private'] or project['full_name'].lower()!=repo:
    sys.exit('Public release repository unavailable')
if '--publish' not in sys.argv:
    sys.exit(0)
subprocess.run(['node','scripts/sign-release.cjs'],cwd=root,check=True)
installer = 'Nova-Setup-'+version+'.exe'
files = [root/'dist_electron'/name for name in [installer,installer+'.blockmap','latest.yml']]
if '--online' in sys.argv:
    # Keep the per-user offline installer as the sole latest.yml target.
    subprocess.run(['node','scripts/online-starter.cjs','--verify'],cwd=root,check=True)
    online_dir = root.parent/'scratch'/'ship'/'online'/tag
    files.extend(online_dir/('Nova-Online-'+version+ext) for ext in ('.exe','.json'))
digests = {}
for f in files:
    if f.is_symlink() or not f.is_file(): sys.exit('Invalid artifact')
    with f.open('rb') as src:
        digests[f.name]=hashlib.file_digest(src,'sha256').hexdigest()
releases = api(endpoint+'/releases')
release = next((r for r in releases if r['tag_name']==tag),None)
if release is None:
    # GitHub can assign a temporary tag to an interrupted draft. Match both
    # the display name and exact installer checksum before reusing that draft.
    matches = [r for r in releases if r['draft'] and r['tag_name'].startswith('untagged-')
               and r['name']=='Nova '+version+' for Windows x64'
               and ('SHA256: '+digests[installer]) in (r.get('body') or '')]
    if len(matches)>1: sys.exit('Ambiguous draft release')
    if matches: release=matches[0]
if release and not release['draft']: sys.exit('Version is already public')
if not release:
    release=api(endpoint+'/releases',{'tag_name':tag,'name':'Nova '+version+' for Windows x64','draft':True,
      'body':'Install once over your existing Nova installation. Exit Nova before setup.\n\n- Server-managed Cloud AI: no personal API keys required; removed legacy provider key entry UI and filtered inherited environment secrets.\n- Per-profile Ed25519 device request signing with DPAPI key protection, replay defense, and opt-in Whisper cloud command transcription while keeping offline Vosk wake on device.\n- Silent main-window text chat while keeping compact voice overlay TTS responses; fixed same-breath wake command duplicate dispatch race.\n- Immediate startup/resume update checks, reliable quit-to-install shutdown timing, and optional lightweight Nova-Online setup launcher.\n\nWindows installer is not Authenticode signed. Update metadata uses Ed25519.\n\nSHA256: '+digests[installer]})
rid=release['id']
if release['draft'] and not release['assets'] and ('SHA256: '+digests[installer]) not in release.get('body',''):
    body = release['body'].split('\n\nSHA256:')[0]
    body += '\n\n- Keeps profile questions local and handles combined device status checks.\n\nSHA256: '+digests[installer]
    updated = requests.patch(base+endpoint+'/releases/'+str(rid), headers=auth, json={'body':body},
                             timeout=30, allow_redirects=False)
    updated.raise_for_status()
if any(a['name'] not in digests for a in release['assets']): sys.exit('Unexpected release assets')
for f in files:
    existing = next((a for a in release['assets'] if a['name']==f.name),None)
    if existing:
        if existing.get('digest')!='sha256:'+digests[f.name]: sys.exit('Different draft asset: '+f.name)
        continue
    print('Uploading',f.name,f.stat().st_size,flush=True)
    with f.open('rb') as src:
        class Upload:
            def __init__(self):
                self.last_logged = 0
            def __len__(self):
                return f.stat().st_size
            def read(self, count):
                chunk = src.read(count)
                if src.tell() - self.last_logged >= 20*1024*1024:
                    self.last_logged = src.tell()
                    print(f'{f.name} sent {self.last_logged}/{len(self)}',flush=True)
                return chunk
        response=requests.post(f'https://uploads.github.com{endpoint}/releases/{rid}/assets',params={'name':f.name},data=Upload(),
            headers={**auth,'Content-Type':'application/octet-stream'},allow_redirects=False,timeout=1200)
    if response.status_code!=201: sys.exit(f'Upload failed {response.status_code}')
    if response.json()['size']!=f.stat().st_size: sys.exit('Incomplete upload')
assets=api(endpoint+'/releases/'+str(rid))['assets']
if len(assets)!=len(files) or {a['name'] for a in assets}!=set(digests) or any(not hmac.compare_digest(a.get('digest') or '', 'sha256:'+digests[a['name']]) for a in assets):
    sys.exit('Release checksum verification failed')
res=requests.patch(base+endpoint+'/releases/'+str(rid),headers=auth,json={'tag_name':tag,'draft':False,'make_latest':'true'},timeout=30,allow_redirects=False)
res.raise_for_status()
print(res.json()['html_url'])
