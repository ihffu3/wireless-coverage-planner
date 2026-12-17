import {useLayoutEffect,useMemo,useState} from 'react';
import {api} from './api';
import {CalculationTask} from './taskPolling';
export function useCalculationTask(sessionKey:string){
 const task=useMemo(()=>new CalculationTask({getJob:(id,signal)=>api.job(id,signal),cancelJob:(id,signal)=>api.cancel(id,signal)}),[]);
 const [owned,setOwned]=useState(()=>({sessionKey,state:task.snapshot()}));
 useLayoutEffect(()=>{task.reset();const unsubscribe=task.subscribe(state=>setOwned({sessionKey,state}));return ()=>{unsubscribe();task.reset();};},[task,sessionKey]);
 return {...(owned.sessionKey===sessionKey?owned.state:{job:null,submitting:false,error:''}),isActive:()=>task.snapshot().submitting || Boolean(task.snapshot().job && ['queued','running'].includes(task.snapshot().job!.status)),start:task.start.bind(task),cancel:task.cancel.bind(task),reset:()=>task.reset()};
}
