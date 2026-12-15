export const chatId = () => 'CHAT_' + crypto.randomUUID();
const blank = id => ({id, title:'New chat', messages:[], updatedAt:Date.now(), pinned:false, archived:false});
export function restoreHistory(value) {
  if (value == null) {
    const id = chatId();
    return {version:1, activeId:id, conversations:[blank(id)]};
  }
  if (value.version !== 1 || !Array.isArray(value.conversations) ||
      !value.conversations.every(c => /^CHAT_[a-f0-9-]{36}$/i.test(c.id) && typeof c.title === 'string' &&
        Array.isArray(c.messages) && c.messages.every(m => typeof m.text === 'string')) ||
      !value.conversations.some(c => c.id === value.activeId)) {
    throw Error('Cannot read conversation history');
  }
  return value;
}
export function updateHistory(state, action) {
  const {type,id,changes,items} = action;
  const {activeId} = state;
  let {conversations} = state;
  const index = conversations.findIndex(c => c.id === id);
  if (type === 'new') {
    const draft = conversations.find(c => !c.messages.length);
    if (draft) return {...state,activeId:draft.id};
    return {...state,activeId:id,conversations:[blank(id),...conversations]};
  }
  if (index < 0) return state; // Late reply to a deleted thread.
  if (type === 'select') return {...state,activeId:id};
  const chat = conversations[index];
  conversations = [...conversations];
  if (type === 'append') {
    const title = chat.messages.length ? chat.title : items[0].text.trim().replace(/\s+/g,' ').slice(0,72);
    conversations[index] = {...chat, title, updatedAt:Date.now(), messages:[...chat.messages,...items]};
  } else if (type === 'edit') {
    conversations[index] = {...chat,...changes};
  } else if (type === 'delete') conversations.splice(index,1);
  if (id === activeId && (type === 'delete' || changes?.archived)) {
    return updateHistory({...state,conversations},{type:'new',id:action.nextId});
  }
  return {...state,activeId,conversations};
}
export function groupChats(history, query, archived, now = new Date()) {
  const day = offset => new Date(now.getFullYear(),now.getMonth(),now.getDate()-offset).getTime();
  const groups = {Pinned:[], Today:[], Yesterday:[], 'Previous 7 days':[], Older:[]};
  const needle = query.toLowerCase().trim();
  for (const c of [...history].sort((a,b) => b.updatedAt-a.updatedAt)) {
    if (!c.messages.length || !!c.archived !== archived) continue;
    if (needle && !c.title.toLowerCase().includes(needle) && !c.messages.some(m=>m.text.toLowerCase().includes(needle))) continue;
    const key = c.pinned ? 'Pinned' : c.updatedAt>=day(0) ? 'Today' : c.updatedAt>=day(1) ? 'Yesterday' :
      c.updatedAt>=day(7) ? 'Previous 7 days' : 'Older';
    groups[key].push(c);
  }
  return Object.entries(groups).filter(([,list])=>list.length);
}
