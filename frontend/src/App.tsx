import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, describeError } from './api'
import type { Conversation, Message, SavedTurn, Session } from './types'
import Admin from './Admin'
import { ResultView } from './ResultView'
import { statusLabels } from './presentation'

function Login({onLogin,theme,onTheme}:{onLogin:(s:Session)=>void;theme:string;onTheme:()=>void}) {
  const [username,setUsername]=useState(''),[password,setPassword]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('')
  async function submit(e:FormEvent) {
    e.preventDefault()
    if(busy)return
    setBusy(true);setError('')
    try { onLogin(await api.login(username,password)) }
    catch(err){setError(describeError(err))}
    finally {setBusy(false);setPassword('')}
  }
  return <main className="login-shell"><button className="theme-toggle" onClick={onTheme}>{theme==='light'?'☾ Dark':'☀ Light'}</button>
    <div className="login-card"><div className="brand-mark">E</div><div className="eyebrow">ENTERPRISE WORKSPACE</div>
      <h1>Welcome back</h1><p className="muted">Sign in to your company's authorized AI workspace.</p>
      <form onSubmit={submit}><label>Username<input autoComplete="username" value={username} maxLength={254} required onChange={e=>setUsername(e.target.value)}/></label>
        <label>Password<input type="password" autoComplete="current-password" value={password} maxLength={1024} required onChange={e=>setPassword(e.target.value)}/></label>
        {error&&<p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy?'Signing in…':'Sign in'}</button></form>
      <p className="muted small">Your company and data permissions are resolved securely by the server.</p>
    </div></main>
}

function Workspace({session,onEnd,theme,onTheme}:{session:Session;onEnd:()=>void;theme:string;onTheme:()=>void}) {
  const [conversations,setConversations]=useState<Conversation[]>([]),[active,setActive]=useState<string|null>(null)
  const [saved,setSaved]=useState<SavedTurn[]>([]),[messages,setMessages]=useState<Message[]>([])
  const [draft,setDraft]=useState(''),[busy,setBusy]=useState(false),[notice,setNotice]=useState(''),[sidebar,setSidebar]=useState(false)
  const controller=useRef<AbortController|null>(null), alive=useRef(true), running=useRef(false)
  const bottom=useRef<HTMLDivElement>(null)
  const token=session.access_token
  function fail(error:unknown) {
    if(error instanceof ApiError && error.status===401){onEnd();return}
    if(error instanceof ApiError && error.status===403){setMessages([]);setSaved([])}
    setNotice(describeError(error))
  }
  useEffect(()=>{
    alive.current=true
    const abort=new AbortController()
    api.conversations(token,abort.signal).then(data=>{if(!abort.signal.aborted)setConversations(data.conversations)}).catch(err=>{if(!abort.signal.aborted)fail(err)})
    return ()=>{alive.current=false;abort.abort();controller.current?.abort()}
  },[token])
  useEffect(()=>{bottom.current?.scrollIntoView({block:'end'})},[messages,busy])
  async function action(work:(signal:AbortSignal)=>Promise<void>) {
    if(running.current)return
    running.current=true;setBusy(true);setNotice('')
    const abort=new AbortController();controller.current=abort
    try{await work(abort.signal)}catch(err){if(!abort.signal.aborted&&alive.current)fail(err)}
    finally{running.current=false;if(alive.current)setBusy(false)}
  }
  async function open(id:string) {
    await action(async signal=>{
      const data=await api.history(token,id,signal)
      if(signal.aborted)return
      setActive(id);setSaved(data.turns);setMessages([]);setDraft('');setSidebar(false)
    })
  }
  async function create() {
    await action(async signal=>{
      const data=await api.create(token,signal)
      if(signal.aborted)return
      setConversations(old=>[{conversation_id:data.conversation_id,created_at:new Date().toISOString()},...old])
      setActive(data.conversation_id);setSaved([]);setMessages([]);setDraft('');setSidebar(false)
    })
  }
  async function send(exportMode=false) {
    const text=draft.trim()
    if(!text||!active||running.current)return
    const id=crypto.randomUUID(), conversation=active
    setDraft('');setMessages(old=>[...old,{id,question:text}])
    await action(async signal=>{
      try {
        if(exportMode){
          const response=await api.export(token,conversation,id,text,signal)
          if(signal.aborted)return
          const url=URL.createObjectURL(response.blob)
          const a=document.createElement('a');a.href=url;a.download='query-result.csv';a.click()
          setTimeout(()=>URL.revokeObjectURL(url),1000)
          setMessages(old=>old.map(m=>m.id===id?{...m,exported:response.status}:m))
        }else{
          const turn=await api.ask(token,conversation,id,text,signal)
          if(signal.aborted)return
          if(turn.request_id!==id||turn.conversation_id!==conversation)throw new Error('Response identity mismatch')
          setMessages(old=>old.map(m=>m.id===id?{...m,turn}:m))
        }
      }catch(err){
        if(!signal.aborted)setMessages(old=>old.map(m=>m.id===id?{...m,error:describeError(err)}:m))
        throw err
      }
    })
  }
  async function signOut(){
    controller.current?.abort()
    onEnd()
    // Clear the local session immediately, even if server revocation fails.
    try {await api.logout(token)} catch { /* server token expires independently */ }
  }
  return <div className="workspace">
    {sidebar&&<button className="overlay" aria-label="Close menu" onClick={()=>setSidebar(false)}/>}
    <aside className={'sidebar '+(sidebar?'open':'')}>
      <div className="brand"><div className="brand-mark">E</div><div><strong>Enterprise AI</strong><small>Private workspace</small></div></div>
      <button className="new-chat" disabled={busy} onClick={create}>+ New conversation</button>
      <div className="sidebar-label">RECENT CONVERSATIONS</div>
      <nav aria-label="Conversations">{conversations.map(c=><button key={c.conversation_id} disabled={busy} onClick={()=>open(c.conversation_id)} className={active===c.conversation_id?'selected':''}>
        <strong>Conversation {c.conversation_id.slice(0,8)}</strong><small>{new Date(c.created_at).toLocaleString()}</small></button>)}</nav>
      {!conversations.length&&<p className="muted small">No conversations loaded.</p>}
      <div className="sidebar-bottom"><p className="small muted">Tenant {session.identity.tenant_id.slice(0,8)}</p><button onClick={onTheme}>{theme==='light'?'☾ Dark mode':'☀ Light mode'}</button><button onClick={signOut}>Sign out</button></div>
    </aside>
    <main className="chat">
      <header><button className="mobile-menu" onClick={()=>setSidebar(true)} aria-label="Open conversation menu">☰</button>
        <div><strong>Enterprise Assistant</strong><small>{active?'Conversation '+active.slice(0,8):'Authorized business intelligence'}</small></div>
        <span className="session-label">Authenticated</span></header>
      <div className="thread">
        {!active&&<div className="welcome"><div className="brand-mark">E</div><div className="eyebrow">YOUR COMPANY KNOWLEDGE</div><h1>How can I help you today?</h1><p className="muted">Ask questions about authorized records, company documents or business analysis in your preferred language.</p><button className="primary" onClick={create} disabled={busy}>Start a conversation</button></div>}
        {active&&!saved.length&&!messages.length&&<div className="welcome"><h1>Start with a question</h1><p className="muted">Use your preferred language. The assistant will use your company's authorized sources.</p></div>}
        {!!saved.length&&<details className="history-notice" open><summary>Saved turn history ({saved.length})</summary><p className="muted small">The server retains context, but prior message content is withheld for security. Only turn metadata is available after reopening.</p>
          {saved.map(t=><div key={t.request_id} className="saved-turn"><span>Turn {t.sequence}</span><span>{statusLabels[t.status]??t.status}</span><small>{new Date(t.created_at).toLocaleString()}</small></div>)}</details>}
        {messages.map(m=><article key={m.id} className="message-group"><div className="user-message" dir="auto">{m.question}</div>
          <div className="assistant-message"><div className="assistant-label">Enterprise AI</div>
            {m.turn?<ResultView turn={m.turn}/>:m.error?<p className="error">{m.error}</p>:m.exported?<p>CSV download requested. Result status: {m.exported}.</p>:<p className="muted" role="status">Processing request…</p>}
          </div></article>)}
        {notice&&<p role="alert" className="notice">{notice}</p>}<div ref={bottom}/>
      </div>
      <footer><div className="composer"><textarea aria-label="Your question" dir="auto" placeholder={active?'Ask your company a question…':'Create a conversation first'} value={draft} maxLength={20000} disabled={!active||busy} onChange={e=>setDraft(e.target.value)}
          onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void send()}}}/>
        <div className="composer-actions"><span className="muted small">{busy?'Request in progress':'Enter to send · Shift+Enter for a new line'}</span><div><button disabled={!active||busy||!draft.trim()} onClick={()=>send(true)} title="Run this question as a new request and download fresh results">Run &amp; CSV</button><button className="primary" disabled={!active||busy||!draft.trim()} onClick={()=>send()}>Send</button></div></div></div>
        <p className="muted small footer-note">Answers depend on authorized sources and verification. CSV runs a new query; no historical export.</p></footer>
    </main>
  </div>
}
export default function App(){
  const [session,setSession]=useState<Session|null>(null)
  const [theme,setTheme]=useState('light')
  const [admin,setAdmin]=useState(false)
  useEffect(()=>{if(!session)setAdmin(false)},[session])
  useEffect(()=>{document.documentElement.dataset.theme=theme},[theme])
  useEffect(()=>{if(!session)return;const timer=setTimeout(()=>setSession(null),Math.max(0,session.expires_in*1000-1000));return()=>clearTimeout(timer)},[session])
  const toggle=()=>setTheme(t=>t==='light'?'dark':'light')
  return session&&admin&&session.identity.permissions.includes('admin:manage')?<Admin token={session.access_token} onClose={()=>setAdmin(false)} onEnd={()=>setSession(null)}/>:session?<><Workspace key={session.identity.user_id+session.identity.tenant_id} session={session} onEnd={()=>setSession(null)} theme={theme} onTheme={toggle}/>{session.identity.permissions.includes('admin:manage')&&<button className="admin-launch" onClick={()=>setAdmin(true)}>Administration</button>}</>:<Login onLogin={setSession} theme={theme} onTheme={toggle}/>
}
