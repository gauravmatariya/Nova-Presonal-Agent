import {
  useState, useEffect, useRef, useCallback,
} from 'react';
import './workspace.css';
import NovaHUD from './components/NovaHUD.jsx';
import ErrorBoundary from './ErrorBoundary.jsx';
import HologramView from './components/HologramView.jsx';
import WakeOverlay from './components/WakeOverlay.jsx';
import HistorySidebar from './components/HistorySidebar.jsx';
import { useChatHistory } from './services/useChatHistory.js';
import { askBrainStream, abortBrainRequest } from './services/brain.js';
import { taskProgress, taskOutcome } from './services/taskStatus.js';
import { TaskActivity, TaskOutcome } from './components/TaskStatus.jsx';
import { createWakeWordEngine, WAKE_PHASE } from './services/wakeWord.js';
import voiceController, { verifyMicrophoneAccess } from './services/desktopVoice.js';

// ── Constants ──────────────────────────────────────────────────────
const BACKEND = `http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}`;
const isDesktop = typeof window !== 'undefined' && !!window.novaDesktop;

function HistoryRecoveryScreen({ history }) {
  const { failureInfo, recovering, reload, recoverFromDb, enterTemporaryMode } = history;
  const recoverable = failureInfo?.recoverableSessions || 0;
  return (
    <div
      role="region"
      aria-label="Chat history recovery"
      style={{
        position: 'fixed',
        inset: 0,
        padding: '64px 24px 32px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'radial-gradient(circle at 50% 35%, rgba(0,229,255,0.08), #030712 68%)',
        color: '#e8f4ff',
        fontFamily: "'Space Grotesk', 'Segoe UI', sans-serif",
      }}
    >
      <div style={{
        width: 'min(520px, 92vw)',
        padding: '28px 26px',
        borderRadius: 22,
        background: 'rgba(8, 18, 36, 0.92)',
        border: '1px solid rgba(0, 229, 255, 0.25)',
        boxShadow: '0 24px 70px rgba(0, 0, 0, 0.7)',
      }}>
        <div style={{
          fontFamily: 'Orbitron, sans-serif',
          fontSize: '0.7rem',
          letterSpacing: '0.24em',
          color: '#00e5ff',
          marginBottom: 8,
        }}>
          HISTORY RECOVERY
        </div>
        <h1 style={{ fontSize: '1.35rem', fontWeight: 600, margin: '0 0 10px' }}>
          Chat history unavailable
        </h1>
        <p style={{ color: '#9bb3cc', fontSize: '0.92rem', lineHeight: 1.55, margin: '0 0 16px' }}>
          {failureInfo?.message || 'Your saved chat history could not be unlocked right now.'}
        </p>
        <p style={{ color: '#7a9fcc', fontSize: '0.82rem', lineHeight: 1.5, margin: '0 0 20px' }}>
          Your encrypted history file has not been modified or overwritten.
          {recoverable > 0 ? ` Found ${recoverable} saved conversation(s) in your local memory database.` : ''}
        </p>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {recoverable > 0 && (
            <button
              type="button"
              disabled={recovering}
              onClick={recoverFromDb}
              style={{
                padding: '12px 16px',
                borderRadius: 11,
                border: 'none',
                background: '#78eee2',
                color: '#071825',
                fontWeight: 700,
                cursor: recovering ? 'progress' : 'pointer',
              }}
            >
              {recovering ? 'Recovering conversations…' : `Recover ${recoverable} chats from local database`}
            </button>
          )}
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <button
              type="button"
              disabled={recovering}
              onClick={reload}
              style={{
                flex: '1 1 140px',
                padding: '11px 16px',
                borderRadius: 11,
                border: '1px solid rgba(0, 229, 255, 0.35)',
                background: 'rgba(0, 229, 255, 0.1)',
                color: '#e8f4ff',
                fontWeight: 600,
                cursor: recovering ? 'progress' : 'pointer',
              }}
            >
              Retry
            </button>
            <button
              type="button"
              disabled={recovering}
              onClick={enterTemporaryMode}
              style={{
                flex: '1 1 180px',
                padding: '11px 16px',
                borderRadius: 11,
                border: '1px solid rgba(255, 255, 255, 0.18)',
                background: 'rgba(255, 255, 255, 0.05)',
                color: '#cfe3f7',
                fontWeight: 600,
                cursor: recovering ? 'progress' : 'pointer',
              }}
            >
              Start Temporary Chat
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function NovaMainApp() {
  const history = useChatHistory();
  if (!history.data) {
    if (history.failed) return <HistoryRecoveryScreen history={history} />;
    return (
      <div
        role="status"
        style={{
          padding: '64px 24px 32px',
          color: '#def',
          background: '#030712',
          height: '100vh',
          display: 'grid',
          placeItems: 'center',
          fontFamily: "'Space Grotesk', 'Segoe UI', sans-serif",
        }}
      >
        Loading chats…
      </div>
    );
  }
  return <NovaWorkspace history={history} />;
}

function NovaWorkspace({history}) {
  const composer = useRef(null);
  const [sidebar,setSidebar] = useState(()=>window.innerWidth>=960);
  useEffect(()=>{
    const wide=window.matchMedia('(min-width:960px)');
    const resize=()=>setSidebar(wide.matches);
    wide.addEventListener('change',resize);
    return ()=>wide.removeEventListener('change',resize);
  },[]);
  const chatEndRef   = useRef(null);  // auto-scroll
  const engineRef    = useRef(null);  // wakeWord engine singleton

  const [status,        setStatus]        = useState('idle');
  const {current,apply,data} = history;
  const activeChat = data.conversations.find(c => c.id === data.activeId) || data.conversations[0];
  const messages = activeChat?.messages || [];
  const [subtitle,      setSubtitle]      = useState('');
  const [showSubtitle,  setShowSubtitle]  = useState(false);
  
  // Floating Mode State
  const [isFloatingMode, setIsFloatingMode] = useState(false);
  const [isHoveringNova, setIsHoveringNova] = useState(false);
  const [isChatOpen,    setIsChatOpen]    = useState(false);
  const [inputText,     setInputText]     = useState('');
  const [backendOnline, setBackendOnline] = useState(false);
  const [isMicAvail,    setIsMicAvail]    = useState(false);
  const [isLiveMode,    setIsLiveMode]    = useState(false);
  // Partial streaming text shown before full response is ready
  const [streaming, setStream] = useState(null);
  const turn = streaming?.sessionId === data.activeId ? streaming : null;
  const streamingText = turn?.text || '';
  const activeTurn = useRef(null);
  const cancelTurn = useCallback(() => {
    activeTurn.current = null;
    abortBrainRequest();
    setStream(null);
    setStatus('idle');
  }, []);
  useEffect(() => () => {
    activeTurn.current = null;
    abortBrainRequest();
  }, []);
  
  // Hologram State (Step 9 Authoritative Floating VRM)
  const [hologramVisible, setHologramVisible] = useState(false);

  // First Run Setup State


  // ── Step 9: Hologram Lifecycle Synchronization ─────────────────────
  useEffect(() => {
    if (window.novaDesktop?.getHologramState) {
      window.novaDesktop.getHologramState().then(res => {
        if (res && typeof res.visible === 'boolean') {
          setHologramVisible(res.visible);
        }
      });
    }
    if (window.novaDesktop?.onHologramStateChanged) {
      window.novaDesktop.onHologramStateChanged((visible) => {
        setHologramVisible(visible);
      });
    }
  }, []);

  const toggleHologram = async () => {
    if (window.novaDesktop?.toggleHologram) {
      const res = await window.novaDesktop.toggleHologram();
      setHologramVisible(res);
    }
  };

  // ── Avatar state forwarding ─────────────────
  useEffect(() => {
    if (window.novaDesktop?.sendAvatarState) {
      window.novaDesktop.sendAvatarState(status);
    }
  }, [status]);

  // ── Backend ping ──────────────────────────────────────────────────
  useEffect(() => {
    const check = async () => {
      try {
        const r = await fetch(`${BACKEND}/health`, { signal: AbortSignal.timeout(4000) });
        setBackendOnline(r.ok);
      } catch {
        setBackendOnline(false);
      }
    };
    check();
    const initial = setTimeout(check, 4200);
    const iv = setInterval(check, 15000);
    return () => {clearTimeout(initial); clearInterval(iv);};
  }, []);

  // ── Mic availability & Hardware Device Detection ──────────────────
  useEffect(() => {
    const checkMic = async () => {
      const session = await window.novaDesktop?.account?.('session')
      if (session && !session.permissions?.microphone) return { available:false }
      return verifyMicrophoneAccess()
    };
    checkMic().then(({ available }) => {
      setIsMicAvail(available);
      if (!available) {
        console.warn('[VOICE_INIT] Microphone access unavailable or denied');
      }
    }).catch(err => {
      console.error('[VOICE_INIT] Mic verification threw:', err);
      setIsMicAvail(false);
    });
  }, []);

  // ── Auto-scroll chat ─────────────────────────────────────────────
  useEffect(() => {
    if (isChatOpen) {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, isChatOpen, streamingText]);

  // ── Show subtitle helper ───────────────────────────────────────────
  const showSub = useCallback((text) => {
    setSubtitle(text);
    setShowSubtitle(true);
  }, []);

  const hideSub = useCallback(() => {
    setShowSubtitle(false);
    setTimeout(() => setSubtitle(''), 500);
  }, []);

  // ── Handle Hover for Pointer Passthrough in Floating Mode ──────────
  useEffect(() => {
    if (isFloatingMode) {
      if (window.novaDesktop?.setIgnoreMouseEvents) {
        // If hovered, don't ignore (so user can drag/interact). If not, ignore (click through).
        window.novaDesktop.setIgnoreMouseEvents(!isHoveringNova, { forward: true });
      }
    } else {
      // Normal mode: always catch mouse events
      if (window.novaDesktop?.setIgnoreMouseEvents) {
        window.novaDesktop.setIgnoreMouseEvents(false);
      }
    }
  }, [isFloatingMode, isHoveringNova]);

  // Main chat always replies in text, including microphone input and errors.
  // Only the separate wake overlay owns speech playback.
  const sendMessage = useCallback(async (userText) => {
    if (!userText?.trim() || !current.current) return;
    const trimmed = userText.trim();

    const sessionId = current.current.activeId;
    const append = message => apply({type:'append',id:sessionId,items:[message]});
    const userMsg = { role: 'user', text: trimmed, id: crypto.randomUUID() };
    const currentTurn = () => activeTurn.current === userMsg.id;
    activeTurn.current = userMsg.id;
    append(userMsg);
    setInputText('');
    setIsChatOpen(true);
    hideSub();

    const lower = trimmed.toLowerCase();
    const chatIntents = ['open chat', 'show chat', 'open chatbot', 'let me talk to you', 'chat kholo', 'chat open karo', 'show nova', 'open nova', 'nova kholo', 'show me what you', 'show me', 'nova software kholo', 'nova software open karo', 'open nova software'];
    if (chatIntents.some(intent => lower.includes(intent))) {
      if (window.novaDesktop?.wakeUp) {
        window.novaDesktop.wakeUp();
      }
      if (window.novaDesktop?.openMainWindow) {
        window.novaDesktop.openMainWindow();
      }
    }

    // Explicit exit command
    if (lower === 'nova exit' || lower === 'exit nova' || lower === 'quit nova') {
      if (window.novaDesktop?.exitApp) {
        window.novaDesktop.exitApp();
        return;
      }
    }

    // Explicit stop listening command
    if (lower === 'nova stop listening' || lower === 'stop listening') {
      cancelTurn();
      if (isDesktop) {
        voiceController.setLiveMode(false);
        window.novaDesktop?.enableWake?.();
      } else {
        engineRef.current?.stop();
      }
      setStatus('idle');
      showSub('Listening Paused');
      setTimeout(() => hideSub(), 1500);
      return;
    }

    setStatus('thinking');
    setStream({sessionId, id:userMsg.id, text:'', start:performance.now()});
    let accumulatedText = '';
    let emotion = 'neutral';

    let resultSources = [];
    let finished = false;
    try {
      const success = await askBrainStream(trimmed, {
        onProgress: (message, counts) => {
          setStream(prev => {
            if (prev?.id !== userMsg.id) return prev;
            const progress = taskProgress(prev.progress, message, counts);
            return progress === prev.progress ? prev : {...prev, progress};
          });
        },
        onSentence: (text) => {
          if (!currentTurn() || !text) return;
          accumulatedText += (accumulatedText ? ' ' : '') + text;
          const partial = accumulatedText;
          setStream(prev => prev?.id === userMsg.id ? {...prev, text:partial} : prev);
        },
        onResultCard: (items) => {
          if (Array.isArray(items) && items.length) resultSources = items;
        },
        onEmotion: (e) => { emotion = e; },
        onDone: (receivedFullText, meta = {}) => {
          if (!currentTurn()) return;
          const finalFullText = receivedFullText || accumulatedText;
          if (!finalFullText) return;
          const sources = (meta?.sources && meta.sources.length) ? meta.sources : resultSources;
          setStream(null);
          const outcome = taskOutcome(meta);
          const novaMsg = { role: 'nova', text: finalFullText, emotion, sources, outcome, id: crypto.randomUUID() };
          append(novaMsg);
          finished = true;
        },
      }, sessionId);

      if (!success || !finished) throw Error('Incomplete stream');
    } catch {
      if (!currentTurn() || finished) return;
      const errMsg = backendOnline || accumulatedText
        ? 'I lost the reply before I could confirm the result. Check what finished before retrying.'
        : 'Nova could not start its local service. Open Account > System and run Device check.';
      setStream(null);
      if (current.current?.activeId === sessionId) setIsChatOpen(true);
      append({ role:'nova', text:[accumulatedText, errMsg].filter(Boolean).join('\n\n'),
        outcome:taskOutcome({success:false}), emotion:'sad', id:crypto.randomUUID() });
    } finally {
      if (currentTurn()) {
        activeTurn.current = null;
        setStatus(voiceController.isLiveMode() ? 'listening' : 'idle');
        engineRef.current?.notifyProcessingDone();
        voiceController.notifyProcessingDone();
      }
    }
  }, [backendOnline, showSub, hideSub, current, apply, cancelTurn]);

  // ── Desktop Voice Engine Lifecycle (Nova.exe / Desktop Software) ───
  // Keep wake_background as primary microphone owner unless user explicitly enables main-window Live Mode.
  useEffect(() => {
    if (!isDesktop || !isMicAvail) return;
    return () => {
      voiceController.setLiveMode(false);
    };
  }, [isMicAvail]);

  // ── Website Wake Word Engine (Preserved for Browser / Localhost) ───
  useEffect(() => {
    // DO NOT run wakeWord engine on Desktop (prevents duplicate mic streams and network errors)
    if (isDesktop || !isMicAvail || engineRef.current) return;

    const engine = createWakeWordEngine({
      onWake: () => {
        setStatus('waking');
      },
      onCommand: (text) => {
        console.log('[Nova Engine] Command:', text);
        sendMessage(text);
      },
      onPhaseChange: (phase) => {
        switch (phase) {
          case WAKE_PHASE.PASSIVE:
            if (!engineRef.current?.isSpeaking()) setStatus('idle');
            break;
          case WAKE_PHASE.WAKING:
            setStatus('waking');
            break;
          case WAKE_PHASE.LISTENING:
            setStatus('listening');
            break;
          case WAKE_PHASE.LIVE_LISTENING:
            setStatus('listening');
            break;
          case WAKE_PHASE.LIVE_IDLE:
            if (!engineRef.current?.isSpeaking()) setStatus('live');
            break;
          case WAKE_PHASE.EXECUTING:
            setStatus('thinking');
            break;
          case WAKE_PHASE.OFF:
            setStatus('idle');
            setIsLiveMode(false);
            break;
        }
      },
      onInterim: (text) => {
        if (text?.trim()) showSub('🎤 ' + text);
      },
      onLiveModeChange: (active) => {
        setIsLiveMode(active);
        if (!active) {
          setStatus('idle');
          hideSub();
        }
      },
      onError: (err) => {
        console.warn('[Nova Engine] Error:', err);
        if (err === 'not-allowed') {
          setStatus('error');
        }
      },
      onMicPermission: (granted) => {
        if (!granted) setStatus('error');
      },
      onInterrupt: () => {
        console.log('[Nova] Voice interaction interrupted by user');
        cancelTurn();
        hideSub();
        setTimeout(() => {
          engineRef.current?.handleInterruptComplete();
        }, 50);
      },
      onSpeechAPIFailed: () => {
        console.log('[Nova Engine] Speech API unavailable');
      },
    });

    engineRef.current = engine;
    engine.start();
    console.log('[Nova Engine] Wake word engine started (passive mode)');

    return () => {
      engine.stop();
      engineRef.current = null;
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isMicAvail]);

  // ── Keyboard submit ────────────────────────────────────────────────
  const handleKeyDown = useCallback((e) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!streaming && status !== 'thinking') sendMessage(inputText);
    }
  }, [sendMessage, inputText, status, streaming]);

  // Register the same microphone callbacks on first use from the button or tray.
  const setDesktopLive = useCallback(async enabled => {
    if (enabled && !isMicAvail) return;
    const nowLive = await voiceController.setLiveMode(enabled, {
      onCommand: (text) => {
        if (text?.trim()) sendMessage(text);
      },
      onInterim: (partial) => {
        if (partial?.trim()) showSub(partial);
      },
      onStatusChange: (s) => {
        setStatus(s);
        if (s === 'idle') hideSub();
      },
      onStateChange: () => {
        const liveActive = voiceController.isLiveMode();
        setIsLiveMode(liveActive);
      },
      onInterrupt: () => {
        cancelTurn();
        hideSub();
      },
      onError: () => {
        setStatus('idle');
        hideSub();
      },
    });
    setIsLiveMode(nowLive);
    if (nowLive) {
      window.novaDesktop?.disableWake?.();
      setStatus('listening');
      showSub('Listening · Text replies');
    } else {
      window.novaDesktop?.enableWake?.();
      setStatus('idle');
      showSub('Live Mode Paused');
    }
    setTimeout(hideSub, 2000);
  }, [sendMessage, showSub, hideSub, cancelTurn, isMicAvail]);

  const toggleLiveMode = useCallback(() => {
    if (isDesktop) {
      setDesktopLive(!voiceController.isLiveMode());
      return;
    }

    // ── Website path: wakeWord.js engine (webkitSpeechRecognition) ────
    const engine = engineRef.current;
    if (engine && engine.isStarted()) {
      const nowLive = engine.toggleLiveMode();
      setIsLiveMode(nowLive);
      if (!nowLive) { hideSub(); setStatus('idle'); }
      console.log(`[Nova Web] Live mode ${nowLive ? 'ON' : 'OFF'} via wakeWord engine`);
      return;
    }
  }, [setDesktopLive, hideSub]);

  // ── Sync with Electron IPC for Floating Mode & Voice Pause ─────────
  useEffect(() => {
    const cleanups = [];

    if (window.novaDesktop?.onFloatingModeChanged) {
      cleanups.push(window.novaDesktop.onFloatingModeChanged((isFloating) => {
        setIsFloatingMode(isFloating);
      }));
    }

    if (window.novaDesktop?.onVoicePause) {
      cleanups.push(window.novaDesktop.onVoicePause((isPaused) => {
        if (isPaused) {
          if (isDesktop) {
            setDesktopLive(false);
          } else {
            engineRef.current?.stop();
          }
          setStatus('idle');
        } else {
          if (isDesktop) {
            setDesktopLive(true);
          } else {
            engineRef.current?.start();
          }
        }
      }));
    }

    if (window.novaDesktop?.onOpenChat) {
      cleanups.push(window.novaDesktop.onOpenChat(() => {
        setIsChatOpen(true);
        composer.current?.focus();
        if (window.novaDesktop?.wakeUp) {
          window.novaDesktop.wakeUp();
        }
      }));
    }

    if (window.novaDesktop?.onStartLiveVoice) {
      cleanups.push(window.novaDesktop.onStartLiveVoice(() => {
        if (isDesktop) return setDesktopLive(true);
        engineRef.current?.start();
        setStatus('listening');
        showSub('🟢 Live Mode Active');
        setTimeout(() => hideSub(), 2000);
      }));
    }

    if (window.novaDesktop?.onStopLiveVoice) {
      cleanups.push(window.novaDesktop.onStopLiveVoice(() => {
        if (isDesktop) return setDesktopLive(false);
        engineRef.current?.stop();
        setStatus('idle');
        showSub('Live Mode Paused');
        setTimeout(() => hideSub(), 1500);
      }));
    }

    if (window.novaDesktop?.onRestartVoiceEngine) {
      cleanups.push(window.novaDesktop.onRestartVoiceEngine(() => {
        if (isDesktop) {
          setDesktopLive(false);
          const restart = setTimeout(() => setDesktopLive(true), 400);
          cleanups.push(() => clearTimeout(restart));
        }
        showSub('Voice Engine Restarted');
        setTimeout(() => hideSub(), 1500);
      }));
    }

    if (window.novaDesktop?.onTriggerWake) {
      cleanups.push(window.novaDesktop.onTriggerWake(() => {
        if (isDesktop) {
          setDesktopLive(true);
        }
      }));
    }

    return () => {
      cleanups.forEach((fn) => {
        if (typeof fn === 'function') {
          try { fn(); } catch (_) {}
        }
      });
    };
  }, [showSub, hideSub, setDesktopLive]);


  const interrupt = useCallback(() => {
    cancelTurn();
    hideSub();
    if (isDesktop) voiceController.notifyProcessingDone();
    else engineRef.current?.handleInterruptComplete();
  }, [hideSub, cancelTurn]);

  const busy = !!streaming || status === 'thinking';
  const label = {idle:'Ready',thinking:'Thinking',waking:'Listening',listening:'Listening',live:'Live',error:'Needs attention'}[status] || status;
  const thread = isChatOpen && messages.length>0;
  const orb = <ErrorBoundary><NovaHUD compactMode state={status}
    isListening={status==='listening'||status==='waking'} isLive={isLiveMode}/></ErrorBoundary>;
  if(isFloatingMode) return <div onMouseEnter={()=>setIsHoveringNova(true)} onMouseLeave={()=>setIsHoveringNova(false)}>{orb}</div>;
  const submit=()=>{
    if(!inputText.trim()||busy) return;
    sendMessage(inputText);
  };
  return <div className="nw" data-sidebar={sidebar} onKeyDown={e=>{
    if(e.key==='Escape' && innerWidth<960) setSidebar(false);
  }}>
    <HistorySidebar history={history} open={sidebar} setOpen={setSidebar} onOpen={()=>{
      setInputText('');setIsChatOpen(true);composer.current?.focus();
    }}/>
    {sidebar && <button className="nw-shade" aria-label="Dismiss history" onClick={()=>setSidebar(false)}/>}
    <main className="nw-main">
      <header className="nw-toolbar">
        {!sidebar && <button className="nw-sidebar-btn" title="Show chats" aria-label="Show chats" onClick={()=>setSidebar(true)}>
          <Icon name="sidebar"/></button>}
        <strong title={thread?activeChat.title:'Nova'}>{thread?activeChat.title:'Assistant'}</strong>
        <span className="nw-online" data-online={backendOnline}><i/>{backendOnline?'Online':'Offline'}</span>
        <div className="nw-spacer"/>
        {messages.length>0 && <button onClick={()=>setIsChatOpen(!isChatOpen)} title={thread?'Return to orb':'Show conversation'}>
          <Icon name={thread?'orb':'chat'}/><span>{thread?'Orb':'Chat'}</span></button>}
        {isDesktop && <button id="nova-btn-hologram-toggle" aria-pressed={hologramVisible} title="Toggle desktop hologram" onClick={toggleHologram}>
          <Icon name="box"/><span>{hologramVisible?'Hide hologram':'Hologram'}</span></button>}
      </header>
      <section className="nw-stage" data-thread={thread}>
        <div className="nw-orbit">{orb}</div>
        {thread && <div className="nw-thread" role="log" aria-label="Conversation">
          <div className="nw-flow">
            {messages.map(m=><article key={m.id} data-user={m.role==='user'}>
              <TaskOutcome outcome={m.outcome}/>
              <div>{m.text}</div>
              {Array.isArray(m.sources) && m.sources.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-2 text-xs opacity-85">
                  {m.sources.filter(s => s?.url).slice(0, 5).map((s, idx) => (
                    <a key={idx} href={s.url} target="_blank" rel="noopener noreferrer" className="underline">
                      {s.title || s.domain || s.url}
                    </a>
                  ))}
                </div>
              )}
            </article>)}
            {streamingText && <article>{streamingText}</article>}
            <div ref={chatEndRef}/>
          </div>
        </div>}
      </section>
      <footer className="nw-bottom">
        {!thread && showSubtitle && subtitle && <div className="nw-caption" role="status">{subtitle}</div>}
        {turn && <TaskActivity key={turn.id} turn={turn}/>}
        <div className="nw-composer">
          <textarea ref={composer} aria-label="Message Nova" rows={1} value={inputText} onChange={e=>setInputText(e.target.value)}
            placeholder={status==='listening'?'Listening…':'Ask Nova anything or give a command…'} onKeyDown={handleKeyDown}/>
          <div className="nw-actions">
            <button aria-label="Live voice" title={isMicAvail?'Use microphone for voice input. Replies stay in chat.':'Enable microphone in Account → Permissions'} disabled={!isMicAvail}
              aria-pressed={isLiveMode} onClick={toggleLiveMode}><Icon name="wave"/>{isLiveMode?'End live':'Live voice'}</button>
            <span role="status">{history.temporaryMode?'Temporary chat · ':''}{streaming && !turn ? 'Working in another chat' : turn ? '' : label}</span>
            <div className="nw-spacer"/>
            {busy?<button className="nw-send" title="Stop" aria-label="Stop" onClick={interrupt}><Icon name="stop"/></button>:
              <button className="nw-send" disabled={!inputText.trim()} title="Send message" aria-label="Send message" onClick={submit}><Icon name="send"/></button>}
          </div>
        </div>
      </footer>
    </main>
  </div>;
}

const paths={
 sidebar:'M4 4h16v16H4zM10 4v16',
 chat:'M4 5h16v12H9l-5 4zM8 9h8M8 13h5',
 box:'M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 12v10M8 4.5l9 5',
 orb:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
 wave:'M3 10v4M7.5 6v12M12 3v18M16.5 7v10M21 10v4',
 send:'M12 20V4M5 11l7-7 7 7',stop:'M6 6h12v12H6z'
};
function Icon({name}){
 return <svg width="18" height="18" viewBox="0 0 24 24" fill={name==='stop'?'currentColor':'none'} stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]}/></svg>;
}

export default function App() {
  const params = typeof window !== 'undefined'
    ? new URLSearchParams(window.location.search)
    : new URLSearchParams('');
  const mode = params.get('mode');

  if (mode === 'hologram') {
    return <HologramView />;
  }

  if (mode === 'wake-overlay') {
    // Cinematic wake overlay — compact transparent window, no full Nova UI
    return (
      <ErrorBoundary>
        <WakeOverlay />
      </ErrorBoundary>
    );
  }

  // Full Nova application
  return <NovaMainApp />;
}
