import { useMemo, useState, useDeferredValue } from 'react';
import { chatId, groupChats } from '../services/history.js';
import { clearMemory } from '../services/brain.js';
import './history.css';

export default function HistorySidebar({history, onOpen, open, setOpen}) {
  const {data,apply,error,temporaryMode} = history;

  const [archived,setArchived] = useState(false);
  const [query,setQuery] = useState('');
  const [menu,setMenu] = useState({});
  const [warning,setWarning] = useState('');
  const search = useDeferredValue(query);
  const groups = useMemo(()=>open ? groupChats(data.conversations,search,archived) : [],[data,search,archived,open]);

  function choose(id) {
    apply(id ? {type:'select',id} : {type:'new',id:chatId()});
    if(innerWidth<960) setOpen(false);
    setMenu({});
    onOpen();
  }
  function edit(id,changes) {
    apply({type:'edit',id,changes,nextId:chatId()});
    setMenu({});
  }
  async function remove(id) {
    setMenu({});
    const cleared = await clearMemory(id);
    if (!cleared) {
      setWarning('Could not clear chat memory. Please retry.');
      return;
    }
    setWarning('');
    apply({type:'delete',id,nextId:chatId()});
  }
  if (!open) return error ? <div className="nh-error" role="alert">{error}</div> : null;
  return <div className="nv-history" onKeyDown={e=>{
    if(e.key==='Escape') {if(menu.id) setMenu({}); else setOpen(false);}
  }}>
    <button className="nh-toggle" title="Collapse sidebar" aria-expanded={open} onClick={()=>setOpen(!open)}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/></svg>
      Chats
    </button>
    {error && <div role="alert">{error}</div>}
    {open && <aside aria-label="Chat history">
      <button className="nh-new" onClick={()=>choose()}><svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2v12M2 8h12" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/></svg>New chat</button>
      <input autoFocus type="search" aria-label="Search chat history" placeholder="Search chats" value={query} onChange={e=>setQuery(e.target.value)}/>
      <div className="nh-tabs">
        <button aria-pressed={!archived} onClick={()=>setArchived(false)}>Recent</button>
        <button aria-pressed={archived} onClick={()=>setArchived(true)}>Archived</button>
      </div>
      {warning && <div role="alert">{warning}</div>}
      {temporaryMode && <div role="status" style={{background:'#221d11',color:'#fbbf24',padding:'6px 10px',borderRadius:8,fontSize:12}}>Temporary session active · Saved disk history will not be overwritten.</div>}
      <div className="nh-list">
        {!groups.length && <p>{query ? 'No matches' : archived ? 'No archived chats' : 'Your chats will appear here.'}</p>}
        {groups.map(([label,chats])=><section key={label}>
          <h3>{label}</h3>
          {chats.map(c=><div key={c.id} className="nh-card">
            <div className="nh-row" data-selected={c.id===data.activeId}>
              <button title={c.title} aria-current={c.id===data.activeId} onClick={()=>choose(c.id)}>{c.title}</button>
              <button aria-label={'Options for '+c.title} aria-expanded={menu.id===c.id} onClick={()=>setMenu(menu.id===c.id?{}:{id:c.id})}>•••</button>
            </div>
            {menu.id===c.id && (menu.mode==='rename' ?
              <form onSubmit={e=>{e.preventDefault();const title=e.currentTarget.elements.title.value.trim(); if(title) edit(c.id,{title});}}>
                <input aria-label="Chat title" autoFocus name="title" maxLength={110} defaultValue={c.title} required/><button>Save</button>
              </form> : menu.mode==='delete' ?
              <div className="nh-options"><span>Delete this chat?</span><button onClick={()=>setMenu({})}>Cancel</button><button className="nh-danger" onClick={()=>remove(c.id)}>Delete</button></div> :
              <div className="nh-options">
                <button onClick={()=>setMenu({id:c.id,mode:'rename'})}>Rename</button>
                <button onClick={()=>edit(c.id,{pinned:!c.pinned})}>{c.pinned?'Unpin':'Pin'}</button>
                <button onClick={()=>edit(c.id,{archived:!c.archived})}>{c.archived?'Restore':'Archive'}</button>
                <button className="nh-danger" onClick={()=>setMenu({id:c.id,mode:'delete'})}>Delete</button>
              </div>)}
          </div>)}
        </section>)}
      </div>
    </aside>}
  </div>;
}
