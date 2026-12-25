"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const {test}=require("node:test");
const vm=require("node:vm");
const source=fs.readFileSync("dashboard/static/app.js","utf8");
function harness(){
 const dom=new Map();const timers=new Map();let seq=0, calls=0, resolves=[];
 const stateDoc={hidden:false,pictureInPictureElement:null,addEventListener(){}};
 const mk=()=>({value:"",innerHTML:"",hidden:false,disabled:false,textContent:"",dataset:{},classList:{toggle(){},remove(){},add(){}},addEventListener(){},closest:()=>null,pause(){},removeAttribute(){},load(){}});
 const $=id=>{if(!dom.has(id))dom.set(id,mk());return dom.get(id)};
 const sandbox={document:stateDoc,window:{addEventListener(){}},location:{origin:"http://example.test"},console,
   setTimeout:(fn,delay)=>{timers.set(++seq,{fn,delay});return seq;},clearTimeout:id=>timers.delete(id),
   setInterval:(fn,delay)=>{timers.set(++seq,{fn,delay});return seq;},clearInterval:id=>timers.delete(id),
 };
 const stripped=source.slice(0,source.lastIndexOf("setup();bootstrap();"));
 vm.runInNewContext(stripped+"\nthis.h={state,refresh,render,showLogin,setup,typeofSchedule:typeof scheduleRefresh};",sandbox);
 const h=sandbox.h;
 sandbox.document.getElementById=$;
 const overview={channels:[{id:"main",name:"Main",mode:"test",file:null,desired:false,running:false}],media:[{id:1,file:"clip.mp4",name:"Clip",kind:"video",bytes:100}],system:{cpu:1,ram:2,total_ram:4},destinations:[]};
 // Run the polling functions in the same scope as app, replacing only network and visual rendering.
 vm.runInNewContext("api=globalApi;render=globalRender;stopPlayer=globalStop;",Object.assign(sandbox,{globalApi:()=>{calls++;return new Promise(resolve=>resolves.push(resolve))},globalRender:()=>{},globalStop:()=>{h.state.playerKey=null}}));
 h.state.csrf="a";h.state.overview=overview;
 return {h,sandbox,dom,timers,overview,$,calls:()=>calls,resolve:()=>resolves.shift()(overview)};
}
test("slow overview requests share one in-flight request",async()=>{
 const x=harness();const p=x.h.refresh();const q=x.h.refresh();
 assert.equal(x.calls(),1);x.resolve();await Promise.all([p,q]);
});
test("hidden tab cancels scheduled refresh and stops dashboard preview",()=>{
 const x=harness();
 vm.runInNewContext("scheduleRefresh()",x.sandbox);
 assert.equal(x.timers.size,1);
 x.h.state.playerKey="main:live";x.sandbox.document.hidden=true;
 vm.runInNewContext("onVisibilityChange()",x.sandbox);
 assert.equal(x.timers.size,0);assert.equal(x.h.state.playerKey,null);
});
test("source draft is preserved on periodic render and isolated by channel",()=>{
 const vmContext={state:{sourceDraft:{channel:"main",mode:"file",file:"clip.mp4"},channel:"main"},$:(id)=>elements[id],esc:s=>s,clearIngestKey:()=>{}};
 const elements={"source-select":{value:""},"media-select":{value:"",innerHTML:""},"save-source":{innerHTML:""},"playlist-editor":{hidden:true},"ingest-option":{},"ingest-editor":{},"ingest-status":{},"ingest-revoke":{}};
 const start=source.indexOf("function renderSource("),end=source.indexOf("function render(){",start);
 assert.ok(start>=0&&end>start,"renderSource helper should exist");
 vm.runInNewContext(source.slice(start,end)+"\nrenderSource({id:'main',mode:'test',file:null},[{kind:'video',file:'clip.mp4',name:'Clip'}]);",vmContext);
 assert.equal(elements["source-select"].value,"file");assert.equal(elements["media-select"].value,"clip.mp4");
 vm.runInNewContext("state.channel='other';renderSource({id:'other',mode:'test',file:null},[])",vmContext);
 assert.equal(elements["source-select"].value,"test");assert.equal(elements["media-select"].value,"");
});
