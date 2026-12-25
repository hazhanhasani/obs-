"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {levels,ProgramMeter}=require("../dashboard/static/program-meter.js");

test("measured peak and RMS use independent channels and dBFS",()=>{
 const a=new Float32Array([0.5,-0.5,0.5,-0.5]);
 const b=new Float32Array([-0.5,0.5,-0.5,0.5]);
 const result=levels([a,b]);
 assert.ok(Math.abs(result.peak+6.0206)<0.001);
 assert.ok(Math.abs(result.rms+6.0206)<0.001);
 assert.deepEqual(levels([new Float32Array(4)]),{peak:-60,rms:-60});
 assert.deepEqual(levels([new Float32Array([1.2,-1.2])]),{peak:0,rms:0});
 assert.deepEqual(levels([new Float32Array([NaN,Infinity])]),{peak:-60,rms:-60});
});

function fixture(){
 const stopped=[],updates=[],timers=new Map();
 let counter=0, contexts=0;
 const t=(kind)=>({kind,readyState:"live",muted:false,stop(){stopped.push(kind);this.readyState="ended";}});
 const audio=t("audio"),videoTrack=t("video");
 const stream={getTracks:()=>[audio,videoTrack],getAudioTracks:()=>[audio],getVideoTracks:()=>[videoTrack]};
 const video={paused:false,ended:false,readyState:4,muted:true,captureStream:()=>stream};
 const node=()=>({connect(){},disconnect(){}});
 class Context{
   constructor(){contexts++;this.state="suspended";this.destination={};}
   resume(){this.state="running";return Promise.resolve();}
   close(){this.state="closed";return Promise.resolve();}
   createMediaStreamSource(){return node();}
   createChannelSplitter(){return node();}
   createAnalyser(){return {...node(),getFloatTimeDomainData(a){a.fill(.25);}};}
 }
 const meter=new ProgramMeter(video,{AudioContext:Context,MediaStream:class{},setInterval:(fn)=>{timers.set(++counter,fn);return counter;},clearInterval:id=>timers.delete(id)},value=>updates.push(value));
 return {meter,video,audio,videoTrack,stopped,updates,timers,contexts:()=>contexts};
}
test("meter is opt-in, stops unused video capture and cleans all resources",async()=>{
 const x=fixture();assert.equal(x.contexts(),0);assert.equal(x.timers.size,0);
 await x.meter.start();assert.equal(x.contexts(),1);assert.deepEqual(x.stopped,["video"]);assert.equal(x.timers.size,1);
 [...x.timers.values()][0]();assert.equal(x.updates.at(-1).state,"measuring");
 assert.ok(x.updates.at(-1).peak < -12 && x.updates.at(-1).peak > -13);
 x.video.paused=true;[...x.timers.values()][0]();assert.equal(x.updates.at(-1).state,"waiting");
 x.video.paused=false;x.audio.muted=true;[...x.timers.values()][0]();assert.equal(x.updates.at(-1).state,"waiting");
 x.meter.stop();assert.equal(x.timers.size,0);assert.equal(x.updates.at(-1).state,"off");
 assert.deepEqual(x.stopped,["video","audio"]);assert.equal(x.video.muted,true);
});
test("unsupported capture is explicit and does not create audio context",async()=>{
 const x=fixture();delete x.video.captureStream;
 await x.meter.start();assert.equal(x.updates.at(-1).state,"unsupported");assert.equal(x.contexts(),0);
});
test("stopping while audio context is resuming cannot create a stale timer",async()=>{
 const x=fixture();let complete;
 const Original=x.meter.platform.AudioContext;
 x.meter.platform.AudioContext=class extends Original{
   resume(){return new Promise(resolve=>{complete=resolve;});}
 };
 const start=x.meter.start();assert.equal(x.meter.active,true);
 x.meter.stop();complete();await start;
 assert.equal(x.timers.size,0);assert.equal(x.meter.active,false);
 assert.equal(x.updates.at(-1).state,"off");assert.equal(x.video.muted,true);
});
test("no audio track reports waiting, not measured silence",async()=>{
 const x=fixture();x.video.captureStream=()=>({getTracks:()=>[],getAudioTracks:()=>[],getVideoTracks:()=>[]});
 await x.meter.start();assert.equal(x.updates.at(-1).state,"waiting");
 x.meter.stop();assert.equal(x.timers.size,0);
});
