import {describe,it,expect,vi} from 'vitest';
import {CalculationTask} from './taskPolling';
import type {Job} from './types';
const job=(id:string,status:Job['status']):Job=>({id,kind:'simulation',status,progress:0,stage:status,error:null,experimentId:status==='succeeded'?'exp-'+id:null});
const deferred=<T>()=>{let resolve!:(value:T)=>void;const promise=new Promise<T>(r=>resolve=r);return {promise,resolve};};
const tick=()=>new Promise(r=>setTimeout(r,0));
describe('calculation request ownership',()=>{
 it('cancels a late submitted job after reset and never delivers its result',async()=>{
  const submit=deferred<{jobId:string}>();const cancelled:string[]=[];let loads=0;
  const task=new CalculationTask({getJob:async id=>job(id,'succeeded'),cancelJob:async id=>{cancelled.push(id);return job(id,'cancelled');}},0);
  const run=task.start({submit:()=>submit.promise,load:async()=>{loads++;return 'old';}});await tick();task.reset();submit.resolve({jobId:'late'});
  expect(await run).toBeNull();expect(cancelled).toEqual(['late']);expect(loads).toBe(0);expect(task.snapshot()).toMatchObject({job:null,submitting:false,error:''});
 });
 it('ignores a cancelled old request returning after a new job has completed',async()=>{
  const cancel=deferred<Job>();const poll=deferred<Job>();
  const task=new CalculationTask({getJob:id=>id==='old'?poll.promise:Promise.resolve(job(id,'succeeded')),cancelJob:()=>cancel.promise},0);
  const old=task.start({submit:async()=>({jobId:'old'}),load:async()=> 'old'});await tick();const cancelling=task.cancel();task.reset();
  const newer=task.start({submit:async()=>({jobId:'new'}),load:async()=> 'new'});expect(task.snapshot().job).toBeNull();cancel.resolve(job('old','cancelled'));expect(await newer).toBe('new');poll.resolve(job('old','succeeded'));
  await cancelling;expect(await old).toBeNull();expect(task.snapshot().job?.id).toBe('new');expect(task.snapshot().job?.status).toBe('succeeded');
 });
 it('rejects late detail loads and aborts polling on reset',async()=>{
  const detail=deferred<string>();let signal:AbortSignal|undefined;
  const task=new CalculationTask({getJob:async(id,current)=>{signal=current;return job(id,'succeeded');},cancelJob:async id=>job(id,'cancelled')},0);
  const run=task.start({submit:async()=>({jobId:'one'}),load:()=>detail.promise});await tick();task.reset();expect(signal?.aborted).toBe(true);detail.resolve('late');expect(await run).toBeNull();expect(task.snapshot().job).toBeNull();
 });
 it('reports terminal interruption without loading a partial result',async()=>{
  let loaded=false;const task=new CalculationTask({getJob:async id=>job(id,'interrupted'),cancelJob:async id=>job(id,'cancelled')},0);
  expect(await task.start({submit:async()=>({jobId:'interrupt'}),load:async()=>{loaded=true;return 1;}})).toBeNull();expect(loaded).toBe(false);expect(task.snapshot().error).toContain('中断');expect(task.snapshot().submitting).toBe(false);
 });
});


it('serializes cleanup before the next identical server submission',async()=>{
 const oldSubmit=deferred<{jobId:string}>();const events:string[]=[];let submitted=false;
 const task=new CalculationTask({getJob:async id=>job(id,'succeeded'),cancelJob:async id=>{events.push('cancel-'+id);return job(id,'cancelled');}},0);
 const old=task.start({submit:()=>oldSubmit.promise,load:async()=> 'old'});await tick();task.reset();
 const newer=task.start({submit:async()=>{submitted=true;events.push('new-submit');return {jobId:'shared'};},load:async()=> 'new'});
 await tick();expect(submitted).toBe(false);oldSubmit.resolve({jobId:'shared'});expect(await old).toBeNull();expect(await newer).toBe('new');expect(events).toEqual(['cancel-shared','new-submit']);
});
it('keeps observing an accepted running cancellation until the worker terminates',async()=>{
 let polls=0;const pending=deferred<Job>();
 const task=new CalculationTask({getJob:async id=>++polls===1?pending.promise:job(id,'cancelled'),cancelJob:async id=>job(id,'running')},0);
 const running=task.start({submit:async()=>({jobId:'running'}),load:async()=> 'unexpected'});await tick();
 await task.cancel();expect(task.snapshot()).toMatchObject({submitting:false,job:{status:'cancelled'}});pending.resolve(job('running','succeeded'));expect(await running).toBeNull();
});

it('settles a running cancellation when its HTTP request reaches the 30-second abort deadline',async()=>{
 vi.useFakeTimers();
 try{
  const firstPoll=deferred<void>();let cancellationSettled=false;
  const task=new CalculationTask({
   getJob:async id=>{firstPoll.resolve();return job(id,'running');},
   cancelJob:(id,signal?:AbortSignal)=>new Promise<Job>((_resolve,reject)=>{
    if(signal?.aborted){reject(new DOMException('Aborted','AbortError'));return;}
    signal?.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true});
   })
  },0);
  const running=task.start({submit:async()=>({jobId:'known-running'}),load:async()=> 'unexpected'});
  await firstPoll.promise;
  const cancelling=task.cancel().then(()=>{cancellationSettled=true;});
  await vi.advanceTimersByTimeAsync(30000);
  for(let i=0;i<8;i++)await Promise.resolve();
  expect(cancellationSettled).toBe(true);
  expect(task.snapshot().submitting).toBe(false);
  await cancelling;
  expect(await running).toBeNull();
 }finally{vi.useRealTimers();}
});

it('retries an unconfirmed old same-hash job stop before submitting its replacement',async()=>{
 const firstPoll=deferred<void>();const failedCancelPoll=deferred<void>();const events:string[]=[];
 let oldPolls=0;let cancelCalls=0;let newSubmissions=0;
 const task=new CalculationTask({
  getJob:async id=>{
   if(id==='same-hash-job'){
    oldPolls++;
    if(oldPolls===1){firstPoll.resolve();return job(id,'running');}
    if(oldPolls===2){events.push('poll-failed');failedCancelPoll.resolve();throw new Error('temporary poll failure');}
    events.push('old-terminal');return job(id,'cancelled');
   }
   events.push('new-terminal');return job(id,'succeeded');
  },
  cancelJob:async id=>{cancelCalls++;events.push(`cancel-${id}-${cancelCalls}`);return job(id,'running');}
 },0);
 const old=task.start({submit:async()=>({jobId:'same-hash-job'}),load:async()=> 'old'});
 await firstPoll.promise;
 task.reset();
 await failedCancelPoll.promise;
 const replacement=task.start({submit:async()=>{newSubmissions++;events.push('submit-new');return {jobId:'new-job'};},load:async()=> 'new-result'});
 expect(await replacement).toBe('new-result');
 expect(await old).toBeNull();
 expect(cancelCalls).toBe(2);
 expect(events.indexOf('old-terminal')).toBeGreaterThanOrEqual(0);
 expect(events.indexOf('old-terminal')).toBeLessThan(events.indexOf('submit-new'));
 expect(newSubmissions).toBe(1);
});

it('does not cancel a succeeded task while its result is still loading',async()=>{
 const resultRead=deferred<string>();const loadStarted=deferred<void>();
 const task=new CalculationTask({getJob:async id=>job(id,'succeeded'),cancelJob:async id=>job(id,'cancelled')},0);
 const run=task.start({submit:async()=>({jobId:'completed'}),load:async()=>{loadStarted.resolve();return resultRead.promise;}});
 await loadStarted.promise;
 await task.cancel();
 resultRead.resolve('completed-result');
 expect(await run).toBe('completed-result');
 expect(task.snapshot()).toMatchObject({job:{status:'succeeded'},submitting:false,error:''});
});
