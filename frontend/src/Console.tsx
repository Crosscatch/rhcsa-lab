import {useEffect,useRef,useState} from 'react'
import {Terminal} from '@xterm/xterm'
import {FitAddon} from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import {api,serverName,type Server} from './api'

export function Console({id}:{id:string}){
 const [server,setServer]=useState<Server>('servera'),[port,setPort]=useState(0)
 const [font,setFont]=useState(14),[status,setStatus]=useState('Connecting'),[login,setLogin]=useState('')
 const container=useRef<HTMLDivElement>(null), panel=useRef<HTMLElement>(null), term=useRef<Terminal|null>(null), fit=useRef<FitAddon|null>(null)
 useEffect(()=>{
  if(!container.current)return
  let alive=true, timer:ReturnType<typeof setTimeout>, socket:WebSocket|undefined
  const t=new Terminal({fontFamily:'"IBM Plex Mono", monospace',fontSize:font,cursorBlink:true,theme:{background:'#0a1018',foreground:'#dae5ef',cursor:'#6cdfbb'}})
  const f=new FitAddon(); t.loadAddon(f);t.open(container.current);f.fit();term.current=t;fit.current=f
  const sendSize=()=>{if(socket?.readyState===WebSocket.OPEN)socket.send('resize '+t.cols+' '+t.rows)}
  const connect=()=>{
   if(!alive)return
   setStatus('Connecting')
   const ws=new WebSocket('ws://'+location.host+'/api/attempts/'+id+'/console/'+server+'/'+port)
   socket=ws;ws.binaryType='arraybuffer'
   ws.onopen=()=>{if(alive){setStatus('Connected');sendSize();t.focus()}}
   ws.onmessage=e=>{if(alive)t.write(new Uint8Array(e.data))}
   ws.onclose=e=>{if(alive){setStatus(e.code===1008?'Session closed':'Reconnecting');if(e.code!==1008)timer=setTimeout(connect,1800)}}
  }
  const input=t.onData(data=>{if(socket?.readyState===WebSocket.OPEN)socket.send(new TextEncoder().encode(data))})
  const binary=t.onBinary(data=>{if(socket?.readyState===WebSocket.OPEN)socket.send(Uint8Array.from(data,c=>c.charCodeAt(0)))})
  const resize=t.onResize(sendSize)
  const observer=new ResizeObserver(()=>f.fit());observer.observe(container.current);connect()
  return ()=>{alive=false;clearTimeout(timer);observer.disconnect();input.dispose();binary.dispose();resize.dispose();socket?.close();t.dispose();term.current=null;fit.current=null}
 },[id,server,port])
 useEffect(()=>{if(term.current){term.current.options.fontSize=font;fit.current?.fit()}},[font])
 return <section className="console" ref={panel}><header className="row"><h2>Console</h2><span className="muted">{status}</span></header>
 <div className="controls">{(['servera','serverb'] as Server[]).map(s=><button className={server===s?'selected':''} key={s} onClick={()=>setServer(s)}>{serverName(s)}</button>)}
 <select aria-label="Console session" value={port} onChange={e=>setPort(+e.target.value)}><option value="0">Session 1</option><option value="1">Session 2</option></select></div>
 <div ref={container} className="terminal"/><div className="controls"><button onClick={()=>setFont(v=>Math.max(10,v-1))} aria-label="Decrease font size">A−</button><button onClick={()=>setFont(v=>Math.min(24,v+1))} aria-label="Increase font size">A+</button>
 <button onClick={()=>navigator.clipboard.writeText(term.current?.getSelection()??'').catch(e=>setLogin(e.message))}>Copy</button>
 <button onClick={()=>navigator.clipboard.readText().then(s=>term.current?.paste(s)).catch(e=>setLogin(e.message))}>Paste</button>
 <button onClick={()=>{if(confirm('Reboot '+serverName(server)+'?')){api('attempts/'+id+'/machines/'+server+'/reboot',{}).then(()=>setStatus('Reboot requested')).catch(e=>setLogin(e.message))}}}>Reboot</button>
 <button onClick={()=>document.fullscreenElement?document.exitFullscreen():panel.current?.requestFullscreen()}>Fullscreen</button>
 <button onClick={()=>login?setLogin(''):api<{user:string,password:string}>('attempts/'+id+'/credentials',{}).then(v=>setLogin(v.user+' / '+v.password)).catch(e=>setLogin(e.message))}>{login?'Hide login':'Show login'}</button></div>{login&&<code>{login}</code>}</section>
}
