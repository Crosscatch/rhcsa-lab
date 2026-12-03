import {useEffect,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {api,serverName,type Attempt,type Dashboard,type Exam,type Mode,type Question,type Report,type Result,type Server} from './api'
import {Console} from './Console'
import './style.css'

function download(report:Report){
 const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}))
 const link=document.createElement('a');link.href=url;link.download='rhcsa-results.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
}
function Results({r}:{r:Report}){
 return <article className="card results"><div className="row"><div><small>Exam report</small><h2>{r.outcome}</h2></div><strong className="big">{r.earned} / {r.maximum}</strong></div>
 <p>{r.percentage}% · {Object.entries(r.counts).map(([s,n])=>n+' '+s.toLowerCase()).join(' · ')}</p>
 <div className="scores">{Object.entries({...r.topics,...r.servers}).map(([label,[score,max]])=><div key={label}><div className="row"><span>{label}</span><span>{score} / {max}</span></div><progress value={score} max={max}/></div>)}</div>
 {r.details.map(d=><details key={d.subtask}><summary>{d.subtask} · {d.status} · {d.earned}/{d.pre.available}</summary><p>{d.pre.expected}</p>{[d.pre,d.post].map((s,i)=>s&&<p key={i}><b>{i?'After reboot':'Before reboot'} · {s.status}</b><br/>{s.actual}<br/>{s.explanation} ({s.seconds}s)</p>)}</details>)}
 <div className="controls"><button onClick={()=>download(r)}>Export JSON</button><button onClick={()=>window.print()}>Print report</button><button onClick={()=>{
 const doc=document.implementation.createHTMLDocument('RHCSA examination report');const copy=document.querySelector('.results')!.cloneNode(true) as HTMLElement;copy.querySelector('.controls')?.remove();copy.querySelectorAll('details').forEach(d=>d.open=true);doc.body.append(copy);const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['<!doctype html>'+doc.documentElement.outerHTML],{type:'text/html'}));a.download='rhcsa-results.html';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
 }}>Save HTML</button></div></article>
}

function Workspace({a,qs,now,refresh,exit,servers,notify}:{a:Attempt,qs:Question[],now:number,refresh:()=>Promise<void>,exit:()=>void,servers:Dashboard['servers'],notify:(s:string)=>void}){
 const [index,select]=useState(0),[clock,setClock]=useState(Date.now()),[feedback,setFeedback]=useState('')
 useEffect(()=>{setClock(Date.now());const t=setInterval(()=>setClock(Date.now()),500);return()=>clearInterval(t)},[])
 const q=qs[index]??qs[0];const marked=a.marks[q.id]??{completed:false,flagged:false}
 const seconds=Math.max(0,Math.ceil((a.deadline??0)-clock/1000-now))
 const remaining=a.deadline?[Math.floor(seconds/3600),Math.floor(seconds/60)%60,seconds%60].map(v=>String(v).padStart(2,'0')).join(':'):'Untimed'
 const base='attempts/'+a.id
 async function action(path:string,body:unknown={}){try{await api(base+'/'+path,body);await refresh()}catch(e){notify(String(e))}}
 async function practice(act:string,sub=''){try{const r=await api<{text?:string,results?:Result[]}>(base+'/practice/'+q.id+'/'+act+(sub?'?subtask='+sub:''),act==='reset'?{confirmed:true}:{});setFeedback(r.text??r.results!.map(v=>v.subtask+' '+v.status+' — '+v.actual+'\n'+v.explanation).join('\n'))}catch(e){notify(String(e))}}
 if(a.state!=='active')return <main><button onClick={exit}>← Dashboard</button><h1>{a.state==='grading'?'Grading in progress':a.state==='review'?'Grading review':'Attempt results'}</h1>{a.state==='grading'&&<p>Checking guest state and reboot persistence.</p>}{a.error&&<p role="alert">{a.error}</p>}{a.report&&<Results r={a.report}/>} {a.state==='review'&&<div className="controls"><button onClick={()=>action('retry')}>Retry infrastructure checks</button><button onClick={()=>{if(confirm('Archive the incomplete report and release these machines for a new attempt?'))action('archive')}}>Archive incomplete attempt</button></div>}</main>
 return <main className="workspace"><div className="toolbar"><button onClick={exit}>← Dashboard</button><strong>{a.exam} / {a.mode}</strong><span className="timer">{remaining}</span><span>{Object.values(a.marks).filter(m=>m.completed).length}/{qs.length} marked</span><button className="accent" onClick={()=>{if(confirm('Submit this attempt and close all student consoles?'))action('submit')}}>Submit exam</button></div>
 <div className="split"><section className="card questions"><div className="row"><small>Exam questions</small><span>{index+1} / {qs.length}</span></div><nav className="question-nav">{qs.map((item,i)=><button key={item.id} title={item.title} aria-current={i===index} onClick={()=>{select(i);setFeedback('')}}>{item.id}{a.marks[item.id]?.flagged?' ⚑':a.marks[item.id]?.completed?' ✓':''}</button>)}</nav>
 <div className="row"><small>{q.topic}</small><span>{q.points} points</span></div><h2>{q.title}</h2><p>{q.description}</p><ol>{q.subtasks.map(t=><li key={t.id}><small>{serverName(t.server)} · {t.points} pts</small><p>{t.description}</p>{a.mode==='practice'&&<button onClick={()=>practice('check',t.id)}>Check subtask</button>}</li>)}</ol>
 <div className="controls"><button aria-pressed={marked.completed} onClick={()=>action('marks/'+q.id,{...marked,completed:!marked.completed})}>{marked.completed?'Marked completed':'Mark completed'}</button>
 <button aria-pressed={marked.flagged} onClick={()=>action('marks/'+q.id,{...marked,flagged:!marked.flagged})}>{marked.flagged?'Flagged':'Flag for review'}</button></div>
 {a.mode==='practice'&&<><div className="controls">{['check','hint','solution'].map(s=><button key={s} onClick={()=>practice(s)}>{s==='check'?'Check question':'Show '+s}</button>)}{q.resettable&&<button onClick={()=>{if(confirm('Remove the guest output files for this question?'))practice('reset')}}>Reset question</button>}</div>{feedback&&<pre>{feedback}</pre>}</>}
 </section><div><div className="serverline">{(['servera','serverb'] as Server[]).map(s=><span key={s}>{serverName(s)} · {servers[s]}</span>)}</div><Console id={a.id}/></div></div></main>
}
function App(){
 const [data,setData]=useState<Dashboard|null>(null),[id,setId]=useState(sessionStorage.getItem('attempt')??''),[view,setView]=useState<{attempt:Attempt,questions:Question[],now:number}|null>(null)
 const [error,setError]=useState(''),[busy,setBusy]=useState(false),[mode,setMode]=useState<Mode>('mock')
 function open(next:string){sessionStorage.setItem('attempt',next);setView(null);setId(next)}
 async function refresh(){const d=await api<Dashboard>('dashboard');setData(d);if(id){const v=await api<{attempt:Attempt,questions:Question[],now:number}>('attempts/'+id);setView({...v,now:v.now-Date.now()/1000})}}
 const [syncError,setSyncError]=useState('')
 useEffect(()=>{
  let live=true, failures=0, timer:ReturnType<typeof setTimeout>
  async function poll(){
   try{
    const token=new URLSearchParams(location.hash.slice(1)).get('token')
    if(token){await api('session',{token});history.replaceState(null,'',location.pathname)}
    if(!live)return
    await refresh()
    if(live){failures=0;setSyncError('')}
   }catch(e){
    failures++
    if(live && (!(e instanceof TypeError)||failures>=2))
     setSyncError(e instanceof TypeError?'Connection interrupted. Reconnecting…':String(e))
   }finally{if(live)timer=setTimeout(poll,3500)}
  }
  poll()
  return()=>{live=false;clearTimeout(timer)}
 },[id])
 async function start(exam:Exam){if(!confirm('Start a fresh attempt? This resets every writable disk on ServerA and ServerB and discards their current contents.'))return
 setBusy(true);setError('');try{const a=await api<Attempt>('attempts',{exam:exam.id,mode,confirm_reset:true});open(a.id)}catch(e){setError(String(e))}finally{setBusy(false)}}
 const current=data?.attempts.find(a=>['active','preparing','grading','review'].includes(a.state))
 return <><header className="mast"><span className="logo" aria-hidden="true">▤</span><b>RHCSA Mock Lab</b><span className="edition">RHEL 10</span></header>{syncError&&<div className="alert" role="status">{syncError}</div>}{error&&<div role="alert" className="alert">{error} <button onClick={()=>setError('')}>Dismiss</button></div>}
 {id&&view&&data?<Workspace a={view.attempt} qs={view.questions} now={view.now} refresh={refresh} exit={()=>open('')} servers={data.servers} notify={setError}/>:<main><h1>Exam dashboard</h1>
 {data?<><div className="dashboard"><section><h2>Available exams</h2>{data.exams.map(e=><article className="card exam" key={e.id}><small>{e.id} · {e.difficulty}</small><h3>{e.title}</h3><p>{e.description}</p>
 <div className="metrics">{[[e.duration_minutes,'minutes'],[e.count,'questions'],[e.total_points,'points']].map(([n,s])=><div key={s}><strong>{n}</strong><span>{s}</span></div>)}</div>
 <div className="controls">{current?.exam===e.id?<button className="accent" disabled={current.state==='preparing'} onClick={()=>open(current.id)}>{current.state==='active'?'Resume exam':current.state==='preparing'?'Preparing guests…':'View grading'}</button>:<><select aria-label="Examination mode" value={mode} onChange={ev=>setMode(ev.target.value as Mode)}><option value="mock">Mock exam</option><option value="practice">Practice</option></select><button className="accent" disabled={busy||!!current} onClick={()=>start(e)}>{busy?'Preparing guests…':'Start exam'}</button></>}</div></article>)}</section>
 <aside><h2>Lab machines</h2><div className="card">{(['servera','serverb'] as Server[]).map(s=><div className="machine" key={s}><span className={'dot '+(data.servers[s]==='running'?'online':'')}/><div><b>{serverName(s)}</b><p>{s}.lab.local</p></div><small>{data.servers[s]}</small></div>)}</div></aside></div>
 <section><h2>Attempt history</h2><div className="card">{data.attempts.length===0?<p>Your attempts and scores will appear here.</p>:<><p>Best completed score · {Math.max(0,...data.attempts.filter(a=>a.state==='finished').map(a=>a.report?.percentage??0))}%</p>{data.attempts.map(a=><div className="history" key={a.id}><span>{a.started?new Date(a.started*1000).toLocaleString():'Preparation'} · {a.exam} · {a.mode}</span><span>{a.state} {a.report&&a.report.earned+'/'+a.report.maximum}</span><button onClick={()=>open(a.id)}>Open</button></div>)}</>}</div></section></>:<p>{error?'Session unavailable':'Loading lab…'}</p>}</main>}</>
}
createRoot(document.getElementById('root')!).render(<App/>)
