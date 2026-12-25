'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
function setup(){
  const source=fs.readFileSync('dashboard/static/app.js','utf8');
  const fragment=source.slice(source.indexOf('function updatePlayer('),source.indexOf('function uploadMediaFile('));
  const events={};
  const video={closest:()=>null,play:()=>Promise.resolve(),canPlayType:()=>false};
  const empty={hidden:true,querySelector:()=>({textContent:''})};
  let loads=0,recoveries=0,destroys=0,meterStops=0;
  class Hls{
    static isSupported(){return true;}
    static Events={MANIFEST_PARSED:'manifest',ERROR:'error'};
    static ErrorTypes={NETWORK_ERROR:'network',MEDIA_ERROR:'media'};
    constructor(config){this.config=config;}
    loadSource(){} attachMedia(){} on(e,fn){events[e]=fn;}
    startLoad(){loads++;} recoverMediaError(){recoveries++;} destroy(){destroys++;}
  }
  const state={channel:'main',hls:null};
  new Function('state','$','stopPlayer','window','Hls',fragment+';updatePlayer("/live/main/index.m3u8",true);')(
    state,id=>id==='player'?video:empty,()=>{}, {Hls,StreamCoreMeter:{stop(){meterStops++;}}},Hls);
  return {events,state,video,empty,counts:()=>({loads,recoveries,destroys,meterStops})};
}
test('fatal media error uses media decoder recovery',()=>{
  const s=setup();s.events.error(null,{fatal:true,type:'media'});
  assert.equal(s.counts().recoveries,1);assert.equal(s.counts().loads,0);
});
test('unrecoverable player error allows next overview to recreate player',()=>{
  const s=setup();s.events.error(null,{fatal:true,type:'other'});
  assert.equal(s.state.playerKey,null);assert.equal(s.counts().destroys,1);assert.equal(s.counts().meterStops,1);
});
test('network error retries loading and resumed playback clears warning',()=>{
  const s=setup();s.events.error(null,{fatal:true,type:'network'});
  assert.equal(s.counts().loads,1);assert.equal(s.empty.hidden,false);
  s.video.onplaying();assert.equal(s.empty.hidden,true);
});

test("preview targets two segments and bounds accumulated live delay",()=>{
 const s=setup();
 assert.deepEqual(s.state.hls.config,{liveSyncDurationCount:2,liveMaxLatencyDurationCount:4,maxLiveSyncPlaybackRate:1.05,maxBufferLength:12});
});
test("preview latency label distinguishes missing measurement and live-edge distance",()=>{
 const source=fs.readFileSync("dashboard/static/app.js","utf8");
 const fragment=source.slice(source.indexOf("function renderPreviewLatency("),source.indexOf("function updatePlayer("));
 const node={textContent:""},video={paused:false,readyState:4};
 const state={page:"dashboard",hls:{latency:4.2}};
 const document={hidden:false};
 const render=new Function("state","$","document",fragment+";return renderPreviewLatency;")(state,id=>id==="player"?video:node,document);
 render(true);assert.match(node.textContent,/ثانیه/);assert.doesNotMatch(node.textContent,/—/);
 video.paused=true;render(true);assert.match(node.textContent,/—/);
 video.paused=false;state.hls={latency:NaN};render(true);assert.match(node.textContent,/—/);
 state.hls={latency:4.2};document.hidden=true;render(true);assert.match(node.textContent,/—/);
});
