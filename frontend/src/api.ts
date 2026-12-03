export type Server = 'servera' | 'serverb'
export type Mode = 'mock' | 'practice'
export type Result = {status:string,actual:string,expected:string,explanation:string,seconds:number,available:number,server:Server,subtask:string}
export type Report = {earned:number,maximum:number,percentage:number,outcome:string,counts:Record<string,number>,topics:Record<string,[number,number]>,servers:Record<string,[number,number]>,details:{subtask:string,earned:number,status:string,pre:Result,post:Result|null}[]}
export type Attempt = {id:string,exam:string,mode:Mode,state:string,deadline:number|null,started:number|null,marks:Record<string,{completed:boolean,flagged:boolean}>,report:Report|null,error:string|null}
export type Question = {resettable:boolean,id:string,title:string,topic:string,server:Server,description:string,points:number,subtasks:{id:string,description:string,points:number,server:Server}[]}
export type Exam = {id:string,title:string,description:string,difficulty:string,duration_minutes:number,total_points:number,count:number}
export type Dashboard = {exams:Exam[],attempts:Attempt[],servers:Record<Server,string>,now:number}
export async function api<T>(path:string, body?:unknown): Promise<T> {
  const response=await fetch('/api/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  const data=await response.json()
  if (!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'Request failed')
  return data
}
export function serverName(id:Server) {return id==='servera'?'ServerA':'ServerB'}
