"use strict";
(function(root){
  const FLOOR=-60;
  const db=value=>value>0?Math.max(FLOOR,Math.min(0,20*Math.log10(value))):FLOOR;
  function levels(channels){
    let peak=0,rms=0;
    for(const samples of channels){
      let squares=0;
      for(const value of samples){
        const amplitude=Number.isFinite(value)?Math.min(1,Math.abs(value)):0;
        peak=Math.max(peak,amplitude);squares+=amplitude*amplitude;
      }
      rms=Math.max(rms,Math.sqrt(squares/Math.max(1,samples.length)));
    }
    return {peak:db(peak),rms:db(rms)};
  }

  class ProgramMeter{
    constructor(video,platform,render){
      this.video=video;this.platform=platform;this.render=render;
      this.session=null;
    }
    status(state,reading={}){
      this.render({state,peak:FLOOR,rms:FLOOR,...reading});
    }
    get active(){return this.session!==null;}
    get supported(){
      return typeof this.video.captureStream==="function" &&
        typeof this.platform.AudioContext==="function" && typeof this.platform.MediaStream==="function";
    }
    async start(){
      if(this.active)return;
      if(!this.supported){this.status("unsupported");return;}
      const s={context:null,stream:null,track:null,source:null,splitter:null,analysers:[],arrays:[],timer:null};
      this.session=s;this.status("waiting");
      try{
        // Explicit click only: do not touch the player's own audio routing or volume.
        s.stream=this.video.captureStream();
        this.discardVideo(s);
        s.context=new this.platform.AudioContext();
        await s.context.resume();
        if(this.session!==s)return; // A navigation or stop may have closed it during resume.
        if(s.context.state!=="running")throw Error("Audio context not running");
        this.sample(s);
        if(this.session===s)s.timer=this.platform.setInterval(()=>this.sample(s),100);
      }catch(_){
        if(this.session===s)this.stop("error");
      }
    }
    discardVideo(s){
      for(const track of s.stream.getVideoTracks()){
        if(track.readyState!=="ended")track.stop();
      }
    }
    disconnect(s){
      for(const node of [s.source,s.splitter,...s.analysers]){
        if(node){try{node.disconnect();}catch(_){}}
      }
      s.track=null;s.source=null;s.splitter=null;s.analysers=[];s.arrays=[];
    }
    sample(s){
      if(this.session!==s)return;
      try{
        this.discardVideo(s);
        const track=s.stream.getAudioTracks().find(t=>t.readyState==="live")||null;
        if(s.track!==track){
          this.disconnect(s);
          if(track){
            s.source=s.context.createMediaStreamSource(new this.platform.MediaStream([track]));
            s.splitter=s.context.createChannelSplitter(2);
            s.source.connect(s.splitter);
            for(let channel=0;channel<2;channel++){
              const analyser=s.context.createAnalyser();
              analyser.fftSize=2048;
              s.splitter.connect(analyser,channel);
              s.analysers.push(analyser);s.arrays.push(new Float32Array(analyser.fftSize));
            }
            s.track=track;
          }
        }
        // No samples are reported when the browser is stalled, paused, or missing audio.
        if(this.video.paused||this.video.ended||this.video.readyState<3||!track||track.muted||s.context.state!=="running"){
          this.status("waiting");return;
        }
        for(let i=0;i<s.analysers.length;i++)s.analysers[i].getFloatTimeDomainData(s.arrays[i]);
        this.status("measuring",levels(s.arrays));
      }catch(_){this.stop("error");}
    }
    stop(status="off"){
      const s=this.session;
      this.session=null;
      if(s){
        if(s.timer!==null)this.platform.clearInterval(s.timer);
        this.disconnect(s);
        if(s.stream)for(const track of s.stream.getTracks()){
          if(track.readyState!=="ended")track.stop();
        }
        if(s.context&&s.context.state!=="closed")s.context.close().catch(()=>{});
      }
      this.status(status);
    }
  }

  let meter=null;
  function setup(){
    const video=root.document.getElementById("player"),button=root.document.getElementById("meter-toggle");
    const panel=root.document.getElementById("program-meter"),status=root.document.getElementById("meter-status");
    const bars={peak:root.document.getElementById("meter-peak"),rms:root.document.getElementById("meter-rms")};
    const values={peak:root.document.getElementById("meter-peak-value"),rms:root.document.getElementById("meter-rms-value")};
    if(meter||!video||!button||!panel||!status)return;
    const labels={off:"خاموش",waiting:"در انتظار صدای پیش‌نمایش",measuring:"در حال سنجش صدای برنامه",unsupported:"این مرورگر از سنجش صدای پخش پشتیبانی نمی‌کند.",error:"سنجش صدا در دسترس نیست؛ دوباره امتحان کنید."};
    let previousState=null;
    meter=new ProgramMeter(video,root,result=>{
      panel.dataset.state=result.state;
      const active=meter?.active===true;
      button.setAttribute("aria-pressed",String(active));
      button.textContent=active?"توقف سنجش":"فعال‌سازی سنجش";
      if(previousState!==result.state){status.textContent=labels[result.state];previousState=result.state;}
      for(const key of ["peak","rms"]){
        bars[key].value=result[key];
        values[key].textContent=result.state==="measuring"?(result[key]===FLOOR?"≤ −60":result[key].toFixed(1))+" dBFS":"—";
      }
    });
    if(!meter.supported){meter.status("unsupported");button.disabled=true;}
    button.addEventListener("click",()=>{if(meter.active)meter.stop();else meter.start();});
    // A media source reset or leaving the visible dashboard releases capture and audio context.
    video.addEventListener("emptied",()=>{if(meter.active)meter.stop();});
    video.addEventListener("ended",()=>{if(meter.active)meter.stop();});
    root.addEventListener("pagehide",()=>{if(meter.active)meter.stop();});
  }
  const api={levels,ProgramMeter,setup,stop(){if(meter?.active)meter.stop();}};
  if(typeof module!=="undefined"&&module.exports)module.exports=api;
  else root.StreamCoreMeter=api;
})(typeof window!=="undefined"?window:globalThis);
