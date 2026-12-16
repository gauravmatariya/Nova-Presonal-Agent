import { useEffect, useRef, useState } from 'react'
import './AccountGate.css'
import { DeviceAccess } from './services/deviceAccess.js'

const desktop = window.novaDesktop
const secondary = new URLSearchParams(location.search).get('mode') === 'wake-overlay'
const request = (action, payload = {}) => desktop.account(action, payload)
const message = e => e.message?.replace(/^Error invoking remote method .*?: Error: /, '') || 'Could not access your account. Try again.'

const capabilities = [
  ['microphone', 'Microphone', 'Listen for voice commands and “Hey Nova”.'],
  ['cloudSpeech', 'Online command transcription', 'Send recorded commands to Nova and its speech service. Wake-word detection stays on this PC. Optional.'],
  ['background', 'Background mode', 'Keep Nova available when the window is hidden.'],
  ['startup', 'Launch at sign-in', 'Start Nova when you sign in to Windows.'],
  ['files', 'Files and folders', 'Find, read and change files for your tasks.'],
  ['screen', 'Screen access', 'Read visible content for on-screen help.'],
  ['automation', 'Desktop control', 'Control apps, keyboard, mouse, Bluetooth and Wi-Fi.'],
  ['notifications', 'Notifications', 'Show alerts and task updates.'],
]

function Welcome({ children }) {
  return <main className="na na-page">
    <div className="na-split">
      <div aria-hidden="true" className="na-art">
        <svg viewBox="0 0 420 350" fill="none">
          <defs>
            <linearGradient id="na-ray"><stop stopColor="#75f8ff"/><stop offset=".48" stopColor="#528eff"/><stop offset="1" stopColor="#db8bff"/></linearGradient>
          </defs>
          <g transform="translate(210 175)">
            <circle r="158" stroke="#83edff40" strokeDasharray="1 6" />
            <circle r="130" stroke="#98baf625" />
            <g className="na-orbit">
              {Array.from({length: 28}, (_, i) => <ellipse key={i} rx={142 - i * 1.6} ry={46 + i * 1.3} transform={'rotate(' + (i * 5 - 80) + ')'} stroke="url(#na-ray)" strokeOpacity={.37 + i / 48} />)}
            </g>
            <path d="M0-35Q3-3 35 0Q3 3 0 35Q-3 3-35 0Q-3-3 0-35" fill="white"/>
          </g>
        </svg>
        <h2>Your personal assistant</h2>
        <p>Speak, type or pick up an earlier conversation.</p>
      </div>
      <section className="na-content">{children}</section>
    </div>
  </main>
}

function SignIn({ onUser }) {
  const [mode, setMode] = useState('login')
  const [recovery, setRecovery] = useState(null)
  const [show, setShow] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const signup = mode === 'signup'
  const reset = mode === 'reset'
  const change = next => { setMode(next); setShow(false); setError('') }

  async function submit(e) {
    e.preventDefault()
    if (busy) return
    const payload = Object.fromEntries(new FormData(e.currentTarget))
    payload.remember = payload.remember === 'on'
    payload.login = payload.login.trim()
    setBusy(true)
    setError('')
    try {
      const result = await request(mode, payload)
      if (result.recoveryCode) setRecovery(result)
      else onUser(result)
    } catch (err) { setError(message(err)) }
    finally { setBusy(false) }
  }

  if (recovery) return <>
    <small>ACCOUNT RECOVERY</small>
    <h1>Save your recovery code</h1>
    <p>Keep this code in a safe place. You’ll need it to reset your password on this PC. It’s shown only once.</p>
    <code>{recovery.recoveryCode}</code>
    <button className="na-primary" onClick={() => {
      const user = { ...recovery }
      delete user.recoveryCode
      setRecovery(null)
      if (reset) change('login')
      else onUser(user)
    }}>I saved the code · Continue</button>
  </>

  return <form key={mode} onSubmit={submit}>
    <small>LOCAL ACCOUNT</small>
    <h1>{signup ? 'Create your account' : reset ? 'Reset password' : 'Sign in to Nova'}</h1>
    <p>{signup ? 'Your profile and chat history stay separate on this PC.' : reset ? 'Use the recovery code you saved on this PC.' : 'Use your Nova account for this PC.'}</p>
    <fieldset disabled={busy}>
      {signup && <label>Name<input name="name" autoComplete="name" maxLength={60} required /></label>}
      <label>Email or phone number<input name="login" autoComplete="username" required maxLength={254} /></label>
      {reset && <label>Recovery code<input name="recoveryCode" autoComplete="off" required /></label>}
      <label>{reset ? 'New password' : 'Password'}
        <span className="na-secret"><input name="password" type={show ? 'text' : 'password'} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} minLength={mode === 'login' ? 1 : 10} maxLength={128} required placeholder={mode !== 'login' ? 'At least 10 characters' : ''} />
          <button type="button" aria-pressed={show} onClick={() => setShow(!show)}>{show ? 'Hide' : 'Show'}</button>
        </span>
      </label>
      {!reset && <div className="na-row">
        <label><input type="checkbox" name="remember" /> Stay signed in</label>
        {!signup && <button type="button" onClick={() => change('reset')}>Forgot password?</button>}
      </div>}
      {error && <p role="alert">{error}</p>}
      <button className="na-primary">{busy ? 'Please wait…' : signup ? 'Create account' : reset ? 'Reset password' : 'Sign in'}</button>
      <div className="na-switch">{mode === 'login' ? 'New to Nova?' : 'Already registered?'} <button type="button" onClick={() => change(mode === 'login' ? 'signup' : 'login')}>{mode === 'login' ? 'Create account' : 'Sign in'}</button></div>
    </fieldset>
  </form>
}

function Permissions({ user, save, busy }) {
  const [selected, setSelected] = useState(user.permissions || {})
  const wake = selected.microphone && selected.background
  const tasks = selected.automation && selected.screen && selected.files
  return <form onSubmit={e => {
    e.preventDefault()
    const fields = new FormData(e.currentTarget)
    save(Object.fromEntries(capabilities.map(([key]) => [key, fields.has(key) && (key !== 'cloudSpeech' || fields.has('microphone'))])))
  }}>
    <small>DEVICE ACCESS</small>
    <h1>Choose permissions</h1>
    <p>Hey Nova needs Microphone and Background mode. Desktop tasks require Files, Screen and Desktop control together. Otherwise Nova runs in chat-only mode.</p>
    <p aria-live="polite">{wake ? 'Hey Nova available when minimized' : 'Hey Nova off'} · {tasks ? 'Desktop tasks enabled' : 'Chat only'}</p>
    <fieldset disabled={busy}>
      <button className="na-mini-btn" type="button" onClick={() => setSelected({...selected, microphone:true, background:true, files:true, automation:true, screen:true})}>Select voice &amp; desktop permissions</button>
      {capabilities.map(([key, label, hint]) => <label className="na-toggle" key={key}>
        <span>{label}<span>{hint}</span></span>
        <input type="checkbox" name={key} disabled={key==='cloudSpeech' && !selected.microphone} checked={selected[key] === true && (key !== 'cloudSpeech' || !!selected.microphone)} onChange={e => setSelected({...selected, [key]:e.target.checked})} />
      </label>)}
      <button className="na-primary">{busy ? 'Saving…' : user.permissions ? 'Save changes' : 'Continue to Nova'}</button>
    </fieldset>
  </form>
}

function MemoryPanel() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const [newKey, setNewKey] = useState('')
  const [newVal, setNewVal] = useState('')
  async function load() {
    setBusy(true); setError('')
    return fetchPanel()
  }
  async function fetchPanel() {
    try {
      const r = await fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/memory/manage`)
      if (!r.ok) throw Error('Memory service unavailable (' + r.status + ')')
      setData(await r.json())
    } catch (e) { setError(e.message || 'Could not load personal memory.') }
    finally { setBusy(false) }
  }
  useEffect(() => { fetchPanel() }, [])
  async function toggleSetting(field, val) {
    setBusy(true); setError('')
    try {
      const r = await fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/memory/settings`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ [field]: val }),
      })
      if (!r.ok) throw Error('Could not update memory settings.')
      const updated = await r.json()
      setData(prev => prev ? { ...prev, settings: { memory_enabled: updated.memory_enabled, temporary_mode: updated.temporary_mode } } : prev)
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  async function saveFact(e) {
    e.preventDefault()
    if (!newKey.trim() || !newVal.trim()) return
    setBusy(true); setError('')
    try {
      const r = await fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/memory/fact`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key: newKey.trim(), value: newVal.trim(), data_type: 'user' }),
      })
      if (!r.ok) throw Error('Could not save memory fact.')
      setNewKey(''); setNewVal('')
      await load()
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  async function deleteFact(k) {
    setBusy(true); setError('')
    try {
      await fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/memory/fact/${encodeURIComponent(k)}`, { method: 'DELETE' })
      await load()
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  async function exportData() {
    setBusy(true); setError('')
    try {
      const r = await fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/memory/export`)
      if (!r.ok) throw Error('Could not export memory.')
      const blob = new Blob([JSON.stringify(await r.json(), null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url; a.download = `nova-memory-export-${new Date().toISOString().slice(0, 10)}.json`
      a.click(); URL.revokeObjectURL(url)
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  return <>
    <div className="na-row"><h1>Personal Memory</h1><button type="button" disabled={busy} onClick={load}>Refresh</button></div>
    <p>Inspect, edit or pause what Nova remembers across chats and days.</p>
    {error && <p role="alert">{error}</p>}
    {data && <>
      <label className="na-toggle">
        <span>Memory enabled<span>Save facts and project continuity automatically.</span></span>
        <input type="checkbox" disabled={busy} checked={Boolean(data.settings?.memory_enabled)}
          onChange={e => toggleSetting('memory_enabled', e.target.checked)} />
      </label>
      <label className="na-toggle">
        <span>Temporary chat mode<span>Do not store new turns in persistent memory.</span></span>
        <input type="checkbox" disabled={busy} checked={Boolean(data.settings?.temporary_mode)}
          onChange={e => toggleSetting('temporary_mode', e.target.checked)} />
      </label>
      <form className="na-inline-form" onSubmit={saveFact}>
        <input placeholder="Key (e.g. role)" value={newKey} onChange={e => setNewKey(e.target.value)} maxLength={60} />
        <input placeholder="Value" value={newVal} onChange={e => setNewVal(e.target.value)} maxLength={240} />
        <button disabled={busy} className="na-mini-btn">Save</button>
      </form>
      <div className="na-list-scroll">
        {(data.facts || []).map(item => <div key={item.key} className="na-member na-row">
          <div><strong>{item.key}</strong><div className="na-muted-sm">{item.value}</div></div>
          <div className="na-row">
            <button type="button" disabled={busy} onClick={() => { setNewKey(item.key); setNewVal(item.value) }}>Edit</button>
            <button type="button" className="na-clear-btn" disabled={busy} onClick={() => deleteFact(item.key)}>Delete</button>
          </div>
        </div>)}
        {!(data.facts || []).length && <p className="na-muted-sm">No personal facts stored yet.</p>}
      </div>
      {!!(data.projects || []).length && <p className="na-muted-sm">Tracked projects: {data.projects.length}</p>}
      <button type="button" disabled={busy} className="na-primary" onClick={exportData}>Export Personal Data (JSON)</button>
    </>}
  </>
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return ''
  const mb = bytes / (1024 * 1024)
  return mb >= 1024 ? (mb / 1024).toFixed(2) + ' GB' : mb.toFixed(1) + ' MB'
}

function UpdateBanner() {
  const [state, setState] = useState(null)
  const [busyWarn, setBusyWarn] = useState(false)
  useEffect(() => {
    if (secondary || !desktop?.updates || !desktop?.onUpdateState) return
    let live = true
    const off = desktop.onUpdateState(next => {
      if (live) { setState(next); setBusyWarn(false) }
    })
    desktop.updates('status').then(s => { if (live) setState(s) }).catch(() => {})
    const onOnline = () => { desktop.updates('online').catch(() => {}) }
    window.addEventListener('online', onOnline)
    return () => { live = false; off?.(); window.removeEventListener('online', onOnline) }
  }, [])
  if (secondary || !state || state.dismissed) return null
  if (!['downloading', 'ready', 'space', 'error', 'invalid'].includes(state.phase)) return null
  if (['error', 'invalid'].includes(state.phase) && !state.next && !state.pendingPrompt) return null

  const sizeLabel = formatBytes(state.size)
  const heading = state.phase === 'ready'
    ? `Nova ${state.next} is ready to install`
    : state.phase === 'downloading'
      ? `Nova ${state.next} update available`
      : state.phase === 'space'
        ? `Free storage needed for Nova ${state.next || ''}`.trim()
        : state.phase === 'invalid'
          ? 'Update verification failed'
          : 'Update check interrupted'
  const detail = state.phase === 'downloading'
    ? `Current v${state.version} -> v${state.next}${sizeLabel ? ' · ' + sizeLabel : ''} · Downloading (${state.progress ?? 0}%)`
    : state.phase === 'ready'
      ? (busyWarn
          ? 'An active Nova task is still running. Finish it first, then click Restart and install.'
          : `Current v${state.version} -> v${state.next}${sizeLabel ? ' · ' + sizeLabel : ''}. Restart now or install when you exit Nova.`)
      : (state.error || 'Could not update automatically right now.')

  return (
    <aside className="na na-update-banner" role="region" aria-label="Nova update notification">
      <div className="na-row">
        <strong>{heading}</strong>
        {state.next && <span className="na-badge-ok">v{state.next}</span>}
      </div>
      <p>{detail}</p>
      {state.phase === 'downloading' && (
        <progress className="na-update-progress" max={100} value={state.progress ?? 0} aria-label="Update download progress" />
      )}
      <div className="na-row na-update-actions">
        {state.phase === 'ready' && (
          <button type="button" className="na-mini-btn na-update-primary" onClick={async () => {
            try {
              const res = await desktop.updates('install')
              if (res?.deferredBusy) setBusyWarn(true)
            } catch {}
          }}>Restart and install</button>
        )}
        {['error', 'space', 'invalid'].includes(state.phase) && (
          <>
            <button type="button" className="na-mini-btn na-update-primary" onClick={() => {
              desktop.updates('check').catch(() => {})
            }}>Retry</button>
            <button type="button" className="na-mini-btn" onClick={() => {
              desktop.updates('open-manual').catch(() => {})
            }}>Manual download</button>
          </>
        )}
        <button type="button" className="na-clear-btn" onClick={() => {
          desktop.updates('dismiss').catch(() => {})
          setState(prev => prev ? { ...prev, dismissed: true } : prev)
        }}>Later</button>
      </div>
    </aside>
  )
}

function SoftwareUpdates() {
  const [state, setState] = useState(null)
  const [busyWarn, setBusyWarn] = useState(false)
  useEffect(() => {
    if (!desktop?.updates) return
    let live = true
    const off = desktop.onUpdateState(next => { if (live) { setState(next); setBusyWarn(false) } })
    desktop.updates('status').then(s => { if (live) setState(s) })
      .catch(() => { if (live) setState({phase:'disabled'}) })
    return () => { live = false; off() }
  }, [])
  if (!state) return null
  const sizeLabel = formatBytes(state.size)
  const labels = {
    disabled: 'Automatic updates unavailable in this build.',
    idle: 'Updates download automatically and install when you exit Nova.',
    checking: 'Checking for updates\u2026',
    current: 'Nova is up to date.',
    downloading: `Downloading Nova ${state.next || ''} (${sizeLabel ? sizeLabel + ' · ' : ''}${state.progress ?? 0}%)`,
    ready: busyWarn ? 'Finish active task before restarting, or close Nova cleanly when done.' :
      state.automatic === false ? 'Previous installation did not finish. Save your work and retry.' :
      'Version ' + state.next + (sizeLabel ? ' (' + sizeLabel + ')' : '') + ' is ready. Restart now or exit Nova to install it.',
    installing: 'Restarting Nova to install the update…',
    invalid: state.error || 'Update could not be verified. Nothing was installed.',
    space: state.error || 'Not enough storage. Free space and check again.',
    error: state.error || 'Update service unavailable. Nova will retry automatically.'
  }
  return <section className="na-updates" aria-label="Software updates">
    <div className="na-row"><strong>Nova {state.version}</strong>
      {state.phase === 'ready' && <button type="button" className="na-mini-btn"
        onClick={async () => {
          try {
            const res = await desktop.updates('install')
            if (res?.deferredBusy) setBusyWarn(true)
          } catch { setState({...state,phase:'error'}) }
        }}>Install update…</button>}
      {!['ready','disabled','installing'].includes(state.phase) && <button type="button" className="na-mini-btn"
        disabled={['checking','downloading'].includes(state.phase)}
        onClick={() => desktop.updates('check').catch(() => setState({...state,phase:'error'}))}>{['error','space','invalid'].includes(state.phase) ? 'Retry' : 'Check for updates'}</button>}
    </div>
    <p role="status">{labels[state.phase]}</p>
    {state.phase === 'downloading' && <progress className="na-update-progress" max={100} value={state.progress ?? 0} />}
    {['error','space','invalid'].includes(state.phase) && <div className="na-row">
      <button type="button" className="na-clear-btn" onClick={() => desktop.updates('open-manual').catch(() => {})}>Manual update link</button>
    </div>}
    {state.gpu !== undefined && <span>Display - {state.gpu ? 'GPU accelerated' : 'Software rendering'}</span>}
  </section>
}

function DeviceCheck({ permissions: p }) {
  const [result,setResult] = useState(null)
  const [checking,setChecking] = useState(false)
  async function check() {
    setChecking(true)
    try {
      const [local, info] = await Promise.all([desktop.repairService(),desktop.deviceCheck()])
      let wake = 'Enable Microphone and Background mode in Permissions'
      if (p.microphone && p.background) {
        if (!local) wake = 'Waiting for local service'
        else if (!info.wakeEnabled) wake = 'Turn on Wake Word in the Nova tray menu'
        else if (['denied','restricted'].includes(info.mic)) wake = 'Allow desktop microphone access in Windows Settings'
        else {
          const state = await fetch(`http://127.0.0.1:${desktop.localPort}/api/wake/diagnostics`,{signal:AbortSignal.timeout(6000)}).then(r=>r.json()).catch(()=>null)
          wake = state?.wakeEngineReady === 'READY' ? 'Model ready. Minimize Nova before saying “Hey Nova”.' : 'Model unavailable. Check the installation.'
        }
      }
      const fingerprint = local
        ? await fetch(`http://127.0.0.1:${desktop.localPort}/api/system/resource-mode`,{signal:AbortSignal.timeout(4000)})
            .then(r=>r.ok ? r.json() : null).then(data=>data?.gateway_device).catch(()=>null) : null
      const device = typeof fingerprint === 'string' && /^[0-9a-f]{32}$/i.test(fingerprint) ? fingerprint : null
      setResult({local, ...info, wake, device})
    } catch { setResult({local:false,gateway:'Check unavailable',wake:'Reopen Nova and try again.'}) }
    finally {setChecking(false)}
  }
  return <section>
    <div className="na-row"><strong>Device check</strong><button type="button" disabled={checking} className="na-mini-btn" onClick={check}>{checking?'Checking…':'Check & reconnect'}</button></div>
    {result && <div role="status">
      <p>Nova {result.version} · {result.local?'Local service ready':'Local service offline. Check Windows Security for a blocked nova_core.exe.'} · Cloud AI · {result.gateway}</p>
      <p>Wake · {result.wake}</p>
      {result.device && <p>Device ID for Nova support · <code>{result.device}</code></p>}
      <p>{p.files && p.screen && p.automation ? 'Desktop permissions enabled' : 'For desktop tasks, enable Files and folders, Screen access and Desktop control in Permissions.'}</p>
    </div>}
  </section>
}

function SystemPreferencesPanel({permissions}) {
  const [folders, setFolders] = useState([])
  const [folderDraft, setFolderDraft] = useState('')
  const [resInfo, setResInfo] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  async function load() {
    setBusy(true); setError('')
    return fetchPanel()
  }
  async function fetchPanel() {
    try {
      const [sf, rm] = await Promise.all([
        fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/plugins/search-folders`),
        fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/system/resource-mode`),
      ])
      if (sf.ok) setFolders((await sf.json()).folders || [])
      else if (sf.status === 403) setError('Enable "Files and folders" in Permissions to configure search folders.')
      if (rm.ok) setResInfo(await rm.json())
    } catch (e) { setError(e.message || 'Backend unavailable.') }
    finally { setBusy(false) }
  }
  useEffect(() => { fetchPanel() }, [])
  async function saveFolders(nextFolders) {
    setBusy(true); setError('')
    try {
      const r = await fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/plugins/search-folders`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ folders: nextFolders }),
      })
      if (!r.ok) throw Error('Could not update allowed folders (' + r.status + ')')
      setFolders((await r.json()).folders || [])
      setFolderDraft('')
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  async function selectMode(mode) {
    setBusy(true); setError('')
    try {
      const r = await fetch(`http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}/api/system/resource-mode`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode }),
      })
      if (!r.ok) throw Error('Could not switch resource mode.')
      await load()
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  return <>
    <h1>System & Search</h1>
    <DeviceCheck permissions={permissions}/>
    <SoftwareUpdates />
    {error && <p role="alert">{error}</p>}
    {resInfo && <>
      <strong>Performance profile</strong>
      {resInfo.local_compute && <p>
        {resInfo.local_compute.profile_free_mb != null && 'Local drive - ' + (resInfo.local_compute.profile_free_mb/1024).toFixed(1) + ' GB free'}
        {Object.entries(resInfo.local_compute.active_models || {}).map(([model,provider]) =>
          <span key={model}> | {model} {provider === 'CPUExecutionProvider' ? 'CPU' :
            ['DmlExecutionProvider','CUDAExecutionProvider','ROCMExecutionProvider'].includes(provider) ? 'GPU' : 'Local'}</span>)}
      </p>}
      <div className="na-mode-row">
        {['eco', 'balanced', 'performance'].map(m => <button key={m} type="button" disabled={busy}
          className={resInfo.mode === m ? 'na-mode-active' : 'na-mode-btn'} onClick={() => selectMode(m)}>
          {m[0].toUpperCase() + m.slice(1)}
        </button>)}
      </div>
      <p className="na-muted-sm">Backend RAM: {resInfo.process?.memory_mb ?? '—'} MB · Threads: {resInfo.process?.threads ?? '—'} · Target FPS: {resInfo.animation_fps}</p>
    </>}
    <strong>Authorized search folders</strong>
    <form className="na-inline-form" onSubmit={e => { e.preventDefault(); if (folderDraft.trim()) saveFolders([...folders, folderDraft.trim()]) }}>
      <input placeholder="e.g. C:\Users\you\Documents" value={folderDraft} onChange={e => setFolderDraft(e.target.value)} />
      <button disabled={busy} className="na-mini-btn">Add</button>
    </form>
    <div className="na-list-scroll">
      {folders.map(f => <div key={f} className="na-member na-row">
        <span className="na-muted-sm">{f}</span>
        <button type="button" className="na-clear-btn" disabled={busy} onClick={() => saveFolders(folders.filter(x => x !== f))}>Remove</button>
      </div>)}
      {!folders.length && <p className="na-muted-sm">No local search folders configured yet.</p>}
    </div>
  </>
}

function Dashboard() {
  const [confirmId, setConfirmId] = useState(null)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function refresh(target) {
    setBusy(true)
    setError('')
    try {
      setData(target ? await request('suspend', { id: target.id, suspended: !target.suspended }) : await request('admin'))
    } catch (err) { setError(message(err)) }
    finally { setBusy(false) }
  }
  useEffect(() => {
    let active = true
    request('admin').then(result => { if (active) setData(result) }).catch(err => { if (active) setError(message(err)) })
    return () => { active = false }
  }, [])
  const peak = Math.max(1, ...(data?.growth || []).map(day => day.count))
  return <>
    <div className="na-row"><h1>Overview</h1><button disabled={busy} onClick={() => refresh()}>Refresh</button></div>
    <p>Accounts on this PC only</p>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Loading activity…</p>}
    {data && <>
      <div className="na-stats">
        {[['Users', data.total], ['Online', data.online], ['New today', data.newToday], ['Active today', data.daily], ['7 days', data.weekly], ['30 days', data.monthly]].map(([label, value]) =>
          <div key={label}>{label}<b>{value}</b></div>)}
      </div>
      <div className="na-row"><strong>New accounts</strong><span>{data.growth[0]?.date} – {data.growth.at(-1)?.date}</span></div>
      <div className="na-chart">{data.growth.map(day => <div key={day.date} title={day.date + ' · ' + day.count} style={{height: (day.count / peak * 100) + '%'}}/>)}</div>
      <p>{data.installations} installation(s) · {(data.storageBytes / 1048576).toFixed(2)} MB stored</p>
      <strong>Account access</strong>
      {data.accounts.map(account => <div className="na-row na-member" key={account.id}>
        <span>{account.role === 'owner' ? 'Owner' : 'User'} · {account.id.slice(0, 8)}</span>
        <span>{account.suspended ? 'Suspended' : 'Joined ' + new Date(account.createdAt).toLocaleDateString()}</span>
        {account.role !== 'owner' && (confirmId === account.id ?
          <><button disabled={busy} onClick={() => { setConfirmId(null); refresh(account) }}>Confirm suspension</button>
            <button onClick={() => setConfirmId(null)}>Cancel</button></> :
          <button disabled={busy} onClick={() => account.suspended ? refresh(account) : setConfirmId(account.id)}>
            {account.suspended ? 'Restore' : 'Suspend'}
          </button>)}
      </div>)}
    </>}
  </>
}

const settingsIcons = {
  profile:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2a6 6 0 0 1 6-5h4a6 6 0 0 1 6 5v2',
  permissions:'M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM8 12l3 3 5-6',
  memory:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',

  preferences:'M3 4h18v13H3zM8 21h8M12 17v4',
  dashboard:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  password:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3',
  exit:'M10 3H4v18h6M9 12h12M16 7l5 5-5 5',
  close:'M6 6l12 12M6 18 18 6', next:'M9 6l6 6-6 6'
}
function SettingsIcon({name}) {
  return <svg width="18" height="18" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" fill="none" aria-hidden="true"><path d={settingsIcons[name]}/></svg>
}

function Account({ user, children, onUser }) {
  const dialog = useRef(null)
  const [page, setPage] = useState('profile')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [code, setCode] = useState('')
  async function changePassword(event) {
    event.preventDefault()
    if (busy) return
    const form = event.currentTarget
    const { currentPassword, newPassword, repeat } = Object.fromEntries(new FormData(form))
    if (newPassword !== repeat) return setError('The new passwords do not match.')
    setBusy(true)
    setError('')
    try {
      const result = await request('changePassword', { currentPassword, newPassword })
      form.reset()
      setCode(result.recoveryCode)
    } catch (err) { setError(message(err)) }
    finally { setBusy(false) }
  }
  async function update(permissions) {
    setBusy(true)
    setError('')
    try {
      if (permissions) onUser(await request('permissions', { permissions }))
      else { await request('logout'); onUser(null) }
      dialog.current?.close()
    } catch (err) { setError(message(err)) }
    finally { setBusy(false) }
  }
  const choices = <Permissions user={user} save={update} busy={busy} />
  const footer = <>
    {error && <p role="alert">{error}</p>}
    <button disabled={busy} className="na-out" onClick={() => update(null)}>Sign out</button>
  </>
  if (secondary) return user.permissions ? children : null
  if (!user.permissions) return <Welcome>{choices}{footer}</Welcome>
  return <>
      <DeviceAccess.Provider value={user.permissions}>{children}</DeviceAccess.Provider>
    <button className="na-avatar" aria-label="Account" title="Account" onClick={() => {
      setPage('profile')
      dialog.current.showModal()
    }}>{user.name?.[0]?.toUpperCase() || 'N'}</button>
    <dialog className="na na-dialog" ref={dialog} aria-label="Account"
      onCancel={event => { if (busy || code) event.preventDefault() }}
      onClose={() => { setPage('profile'); setError('') }}>
      {code ? <section className="na-recovery">
        <small>PASSWORD CHANGED</small>
        <h1>Save your new recovery code</h1>
        <p>Keep this code somewhere safe. It replaces any previous code and will only be shown once.</p>
        <code>{code}</code>
        <button className="na-primary" onClick={() => { setCode(''); setPage('profile') }}>I saved the code</button>
      </section> : <>
      <header className="na-settings-head">
        <strong>Settings</strong>
        <button disabled={busy} aria-label="Close" title="Close settings" onClick={() => dialog.current.close()}><SettingsIcon name="close"/></button>
      </header>
      <nav aria-label="Settings sections">
        {[['profile', 'Account'], ['permissions', 'Permissions'], ['memory', 'Memory'], ['preferences', 'System'], ...(user.role === 'owner' ? [['dashboard', 'Dashboard']] : [])].map(([key, title]) =>
          <button key={key} disabled={busy} aria-pressed={page === key || (key==='profile' && ['password','delete'].includes(page))} onClick={() => { setError(''); setPage(key) }}>
            <SettingsIcon name={key}/>{title}
          </button>)}
        <button className="na-logout na-out" disabled={busy} onClick={() => update(null)}><SettingsIcon name="exit"/>Sign out</button>
      </nav>
      <section className="na-pane" key={page}>
      {page === 'permissions' ? choices : page === 'memory' ? <MemoryPanel /> : page === 'preferences' ? <SystemPreferencesPanel permissions={user.permissions} /> : page === 'dashboard' ? <Dashboard /> : page === 'delete' ?
        <form onSubmit={async e => {
          e.preventDefault()
          if (busy) return
          const { currentPassword } = Object.fromEntries(new FormData(e.currentTarget))
          setBusy(true); setError('')
          try {
            await request('deleteAccount', { currentPassword })
            dialog.current?.close()
            onUser(null)
          } catch (err) { setError(message(err)) }
          finally { setBusy(false) }
        }}>
          <h1>Delete account</h1>
          <p>This permanently deletes your local account, history and personal memory on this PC.</p>
          <fieldset disabled={busy}>
            <label>Confirm password<input name="currentPassword" type="password" autoComplete="current-password" required /></label>
            <button className="na-primary">Permanently delete account</button>
            <button type="button" className="na-out" onClick={() => { setError(''); setPage('profile') }}>Cancel</button>
          </fieldset>
        </form> : page === 'password' ?
        <form onSubmit={changePassword}>
          <h1>Change password</h1>
          <p>Choose a unique password with at least 10 characters.</p>
          <fieldset disabled={busy}>
            <label>Current password<input name="currentPassword" type="password" autoComplete="current-password" maxLength={128} required /></label>
            <label>New password<input name="newPassword" type="password" autoComplete="new-password" minLength={10} maxLength={128} required /></label>
            <label>Repeat new password<input name="repeat" type="password" autoComplete="new-password" minLength={10} maxLength={128} required /></label>
            <button className="na-primary">{busy ? 'Saving…' : 'Save password'}</button>
          </fieldset>
        </form> : <>
        <h1>Account</h1>
        <div className="na-identity">
          <span aria-hidden="true">{user.name?.[0]?.toUpperCase() || 'N'}</span>
          <div><strong>{user.name}</strong><div className="na-role">{user.role === 'owner' ? 'Owner' : 'Local account'}</div></div>
        </div>
        <h2>Security</h2>
        <button className="na-setting-row" disabled={busy} onClick={() => { setError(''); setPage('password') }}>
          <SettingsIcon name="password"/>Change password<SettingsIcon name="next"/>
        </button>
        <p>Signed in on this PC. Sign out before sharing your device.</p>
        {user.role !== 'owner' && <button disabled={busy} className="na-clear-btn" onClick={() => { setError(''); setPage('delete') }}>Delete account</button>}
      </>}
      {error && <p role="alert">{error}</p>}
      </section>
      </>}
    </dialog>
  </>
}

export default function AccountGate({ children }) {
  const [user, setUser] = useState(undefined)
  const [failed, setFailed] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!desktop?.account) return
    let active = true
    request('session').then(result => { if (active) setUser(result) })
      .catch(err => { if (active) setFailed(message(err)) })
    return () => { active = false }
  }, [attempt])
  if (!desktop?.account) return children
  if (secondary && !user) return null
  if (failed) return <><UpdateBanner /><Welcome><p role="alert">{failed}</p><button className="na-primary" onClick={() => { setFailed(''); setAttempt(attempt + 1) }}>Try again</button></Welcome></>
  if (user === undefined) return <div className="na-loading" role="status">Opening Nova…</div>
  if (!user) return <><UpdateBanner /><Welcome><SignIn onUser={setUser}/></Welcome></>
  return <><UpdateBanner /><Account user={user} onUser={setUser}>{children}</Account></>
}
