import type {Job} from './types';

type TaskApi = {getJob:(id:string,signal:AbortSignal)=>Promise<Job>;cancelJob:(id:string,signal:AbortSignal)=>Promise<Job>};
export type CalculationState = {job:Job|null;submitting:boolean;error:string};
const initial = ():CalculationState=>({job:null,submitting:false,error:''});
const running=(job:Job)=>job.status==='queued'||job.status==='running';
function delay(milliseconds:number,signal:AbortSignal):Promise<void>{
 return new Promise((resolve,reject)=>{
  if(signal.aborted){reject(new DOMException('Aborted','AbortError'));return;}
  const abort=()=>{clearTimeout(timer);reject(new DOMException('Aborted','AbortError'));};
  const timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve();},milliseconds);
  signal.addEventListener('abort',abort,{once:true});
 });
}

/** Owns one calculation request chain. A late submit is cancelled by its actual ID. */
export class CalculationTask {
 private generation=0;
 private controller:AbortController|null=null;
 private ownedId:string|null=null;
 private state=initial();
 private pendingSubmit:Promise<{jobId:string}>|null=null;
 private cleanup:Promise<void>=Promise.resolve();
 private pendingCancellations=new Set<string>();
 private listeners=new Set<(state:CalculationState)=>void>();
 constructor(private readonly api:TaskApi,private readonly intervalMs=450){}
 snapshot():CalculationState{return {...this.state};}
 subscribe(listener:(state:CalculationState)=>void):()=>void{this.listeners.add(listener);listener(this.snapshot());return ()=>{this.listeners.delete(listener);};}
 private update(value:Partial<CalculationState>){this.state={...this.state,...value};for(const listener of this.listeners)listener(this.snapshot());}
 private async stopJob(id:string):Promise<Job>{
  const controller=new AbortController();const timeout=setTimeout(()=>controller.abort(),30000);
  try{
   let job=await this.api.cancelJob(id,controller.signal);
   while(running(job)){await delay(this.intervalMs,controller.signal);job=await this.api.getJob(id,controller.signal);}
   return job;
  }catch(error){if(controller.signal.aborted)throw new Error('取消确认超时，请检查本地服务后重试。');throw error;}
  finally{clearTimeout(timeout);}
 }
 private async stopTrackedJob(id:string):Promise<Job>{
  this.pendingCancellations.add(id);
  const job=await this.stopJob(id);
  this.pendingCancellations.delete(id);
  return job;
 }
 // Background failures retain their IDs; the next start must retry and confirm terminal status.
 private queueCleanup(work:Promise<unknown>){this.cleanup=Promise.all([this.cleanup,work.catch(()=>{})]).then(()=>{});}
 private invalidate(cancelOwned:boolean){
  ++this.generation;this.controller?.abort();this.controller=null;
  const id=this.ownedId;this.ownedId=null;
  if(cancelOwned&&id)this.queueCleanup(this.stopTrackedJob(id));
  const pending=this.pendingSubmit;this.pendingSubmit=null;
  if(pending)this.queueCleanup(pending.then(({jobId})=>this.stopTrackedJob(jobId)));
 }
 reset(){this.invalidate(true);this.update(initial());}
 async start<T>({submit,load}:{submit:()=>Promise<{jobId:string}>;load:(job:Job,signal:AbortSignal)=>Promise<T>}):Promise<T|null>{
  if(this.state.submitting)return null;
  this.invalidate(true);const generation=this.generation;const controller=new AbortController();this.controller=controller;
  const current=()=>generation===this.generation&&!controller.signal.aborted;
  this.update({job:null,submitting:true,error:''});
  try{
   // Do not abort submit before learning the server's ID. This preserves the
   // ability to cancel work created by a late response after a session change.
   // An invalidated submit can share a deduplicated server ID with a new
   // request. Finish cancelling that old ID before submitting again.
   await this.cleanup;if(!current())return null;
   await Promise.all([...this.pendingCancellations].map(id=>this.stopTrackedJob(id)));if(!current())return null;
   const pending=submit();this.pendingSubmit=pending;
   const {jobId}=await pending;if(this.pendingSubmit===pending)this.pendingSubmit=null;
   if(!current())return null;
   this.ownedId=jobId;
   let job:Job;
   do{
    job=await this.api.getJob(jobId,controller.signal);if(!current())return null;
    this.update({job});if(running(job))await delay(this.intervalMs,controller.signal);
   }while(current()&&running(job));
   if(!current())return null;
   this.ownedId=null;
   if(job.status!=='succeeded'||!job.experimentId){
    this.update({error:job.status==='failed'?(job.error??'计算失败'):job.status==='cancelled'?'任务已取消':job.status==='interrupted'?'任务因服务中断而停止，可重新运行':'任务没有可读取的完整结果'});return null;
   }
   const value=await load(job,controller.signal);return current()?value:null;
  }catch(error){if(current())this.update({error:error instanceof Error?error.message:'计算请求失败'});return null;}
  finally{if(current())this.update({submitting:false});}
 }
 async cancel():Promise<void>{
  if(this.state.job&&!running(this.state.job))return;
  const id=this.ownedId??(this.state.job&&running(this.state.job)?this.state.job.id:null);this.invalidate(false);const generation=this.generation;
  this.update({submitting:true,error:'正在取消任务…'});
  if(!id){this.update({submitting:false,error:'已请求取消；收到任务编号后将确认停止。'});return;}
  try{const stopping=this.stopTrackedJob(id);this.queueCleanup(stopping);const job=await stopping;if(generation!==this.generation)return;this.update({job,submitting:false,error:job.status==='cancelled'?'任务已取消':job.status==='interrupted'?'任务已中断':job.status==='succeeded'?'任务已经完成，可从实验记录读取结果。':''});}
  catch(error){if(generation===this.generation)this.update({submitting:false,error:error instanceof Error?error.message:'取消失败'});}
 }
}
