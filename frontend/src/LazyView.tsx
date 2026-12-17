import {Component, Suspense, createElement, lazy} from 'react';
import type {Attributes, ComponentType, ReactNode} from 'react';

class ViewBoundary extends Component<{label:string;children:ReactNode},{failed:boolean}> {
 state={failed:false};
 static getDerivedStateFromError(){return {failed:true};}
 render(){
  if(this.state.failed)return <section role="alert" className="lazy-view-message"><h2>{this.props.label}暂时无法加载</h2><p>请确认本地服务正在运行，然后重新加载重试。</p><button type="button" onClick={()=>window.location.reload()}>重新加载重试</button></section>;
  return this.props.children;
 }
}
/** All chunks remain local. Reload starts a fresh browser module graph after a failed import. */
export function lazyView<P extends object>(load:()=>Promise<{default:ComponentType<P>}>,label:string):ComponentType<P>{
 const View=lazy(load);
 return function DeferredView(props:P){return <ViewBoundary label={label}><Suspense fallback={<div className="lazy-view-message" role="status">正在加载{label}…</div>}>{createElement(View,props as Attributes & P)}</Suspense></ViewBoundary>;};
}
