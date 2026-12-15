import {useCallback, useEffect, useRef, useState} from 'react';
import {chatId, restoreHistory, updateHistory} from './history.js';

function parseHistoryError(err) {
  const raw = err?.message?.replace(/^Error invoking remote method .*?: Error: /, '') || 'Unable to load saved chat history.';
  const codeMatch = raw.match(/\[([A-Z0-9_]+)\]/);
  const recMatch = raw.match(/recoverable=(\d+)/);
  const code = codeMatch?.[1] || 'NOVA_HISTORY_ERROR';
  const recoverableSessions = recMatch ? Number(recMatch[1]) : 0;
  const cleanMessage = raw.replace(/\[[A-Z0-9_]+\]\s*/, '').replace(/\s*recoverable=\d+\s*/, '').trim();
  return {
    code,
    recoverableSessions,
    message: cleanMessage || 'Unable to load saved chat history.',
  };
}

export function useChatHistory() {
  const current = useRef(null);
  const temporaryRef = useRef(false);
  const [data,setData] = useState(null);
  const [error,setError] = useState('');
  const [failed,setFailed] = useState(false);
  const [failureInfo,setFailureInfo] = useState(null);
  const [recovering,setRecovering] = useState(false);
  const [temporaryMode,setTemporaryMode] = useState(false);
  const [attempt,retry] = useState(0);

  const apply = useCallback(action => {
    const previous = current.current;
    if (!previous) return;
    const next = updateHistory(previous,action);
    if (next === previous) return;
    current.current = next;
    setData(next);
    const account = window.novaDesktop?.account;
    if (!account) return;
    if (next.activeId !== previous.activeId) {
      account('conversation',{sessionId:next.activeId}).catch(()=>setError('Voice sync unavailable'));
    }
    // Temporary chat mode must NEVER overwrite existing encrypted history on disk.
    if (temporaryRef.current) return;
    account('historySave',next).then(()=>{
      if (current.current===next) setError(e => e==='History not saved' ? '' : e);
    }).catch(()=>setError('History not saved'));
  },[]);

  useEffect(()=>{
    let mounted = true;
    temporaryRef.current = false;
    setTemporaryMode(false);
    async function load() {
      try {
        const account = window.novaDesktop?.account;
        const saved = await account?.('historyLoad');
        if (!mounted) return;
        const next = restoreHistory(saved);
        if (account) {
          await account('conversation',{sessionId:next.activeId});
          if (!saved && mounted) await account('historySave',next);
        }
        if (!mounted) return;
        current.current = next;
        setFailed(false);
        setFailureInfo(null);
        setData(next);
      } catch (err) {
        if (mounted) {
          setFailureInfo(parseHistoryError(err));
          setFailed(true);
        }
      }
    }
    load();
    const unsubscribe = window.novaDesktop?.onConversationTurn?.(({sessionId,user,assistant})=>{
      if (!user?.trim()) return;
      const items = [{role:'user',text:user,id:crypto.randomUUID()}];
      if (assistant?.trim()) items.push({role:'nova',text:assistant,id:crypto.randomUUID()});
      apply({type:'append',id:sessionId,items});
    });
    return ()=>{mounted=false; current.current=null; unsubscribe?.();};
  },[apply,attempt]);

  const recoverFromDb = useCallback(async () => {
    const account = window.novaDesktop?.account;
    if (!account || recovering) return;
    setRecovering(true);
    setError('');
    try {
      const result = await account('historyRecover');
      const next = restoreHistory(result?.data);
      await account('conversation',{sessionId:next.activeId});
      temporaryRef.current = false;
      setTemporaryMode(false);
      current.current = next;
      setFailed(false);
      setFailureInfo(null);
      setData(next);
    } catch (err) {
      setFailureInfo(parseHistoryError(err));
      setFailed(true);
    } finally {
      setRecovering(false);
    }
  }, [recovering]);

  const enterTemporaryMode = useCallback(() => {
    const tempChatId = chatId();
    const tempState = {
      version: 1,
      activeId: tempChatId,
      conversations: [{
        id: tempChatId,
        title: 'Temporary chat',
        messages: [],
        updatedAt: Date.now(),
        pinned: false,
        archived: false,
      }],
    };
    temporaryRef.current = true;
    setTemporaryMode(true);
    setFailed(false);
    setFailureInfo(null);
    setError('');
    current.current = tempState;
    setData(tempState);
    window.novaDesktop?.account?.('conversation', { sessionId: 'TEMP_' + tempChatId.slice(5) }).catch(() => {});
  }, []);

  return {
    data,
    current,
    apply,
    error,
    failed,
    failureInfo,
    recovering,
    temporaryMode,
    reload:()=>{setFailed(false);setFailureInfo(null);retry(n=>n+1);},
    recoverFromDb,
    enterTemporaryMode,
  };
}
