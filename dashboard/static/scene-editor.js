"use strict";
/* Scene editor: normalized transforms use scene-transform.js; live encoder
   output is viewed in the dashboard after saving. Works on touch and mouse. */
(function(){
  const $=(id)=>document.getElementById(id);
  const clamp=(n,min,max)=>Math.max(min,Math.min(max,n));
  const safe=(x)=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  let api,overview,page,toast,appState,monitor;
  let channel=null,baseFile=null,layers=[],textLayers=[],selected=null,dirty=false,drag=null,loading=false;
  let canvasPreset="landscape",outputProfile="server",groupIds=[];
  const validOutputProfile=(v)=>["server","balanced","economy"].includes(v)?v:"server";
  function renderOutputProfile(){$("scene-output-profile").value=outputProfile;}
  let audioBaseEnabled=true,audioBaseGainDb=0;
  const normalizeMusic=value=>({file:typeof value?.file==="string"&&value.file?value.file:null,enabled:value?.enabled!==false,gain_db:clamp(Number(value?.gain_db)||0,-60,12)});
  let musicDraft=normalizeMusic(null);
  let pendingRender=false, saving=false, lastResize=null;
  let draftVersion=0, actualPreviewUrl=null, previewRendering=false;
  let media=[],loadSequence=0;
  let libraryItems=[],libraryBusy=false,libraryFetching=false,libraryLoaded=false,libraryEpoch=0;
  let aspectLocked=false,snapping=false,editorZoom=1,panMode=false,pan=null;
  const history=new window.StreamCoreTransform.History(100);
  const fieldNames=["x","y","w","h","opacity"];
  const {transform:transformFromGesture,hitTest,handleRects,snap,translateGroup,HANDLES,MIN_POSITION,MAX_POSITION,MIN_SIZE,MAX_SIZE}=window.StreamCoreTransform;
  const tenth=(v)=>Math.round(v*10)/10;
  // Native buttons matter: Chromium's finite-contact touch adjustment can
  // retarget decorative span grips to the nearby media role=button instead.
  // Numeric properties provide keyboard access; these grips stay pointer-only.
  const cornerHandles=()=>HANDLES.map(corner=>
    '<button type="button" class="scene-handle scene-handle-'+corner+'" data-resize-corner="'+corner+
    '" title="Resize '+corner+'" tabindex="-1" aria-hidden="true"></button>').join("");
  const orderedLayers=()=>[...layers,...textLayers].map((item,index)=>({item,index}))
    .sort((a,b)=>(a.item.z_index??a.index)-(b.item.z_index??b.index)).map(entry=>entry.item);
  const snapshot=()=>JSON.parse(JSON.stringify({baseFile,canvasPreset,layers,textLayers,selected,groupIds,audioBaseEnabled,audioBaseGainDb,outputProfile,musicDraft}));
  function updateHistory(){
    $("scene-undo").disabled=!!drag||!history.canUndo;
    $("scene-redo").disabled=!!drag||!history.canRedo;
  }
  function checkpoint(before,group=null){history.record(before,snapshot(),group);updateHistory();}
  function restoreSnapshot(value){
    ({baseFile,canvasPreset,layers,textLayers,selected}=value);
    groupIds=Array.isArray(value.groupIds)?value.groupIds:[];
    outputProfile=validOutputProfile(value.outputProfile);renderOutputProfile();
    audioBaseEnabled=value.audioBaseEnabled!==false;audioBaseGainDb=Number(value.audioBaseGainDb)||0;
    musicDraft=normalizeMusic(value.musicDraft);renderBaseAudio();
    if(selected&&!getLayer(selected))selected=null;
    applyCanvas();fillChoices();preview();recordGeometry();
  }
  function travelHistory(redo=false){
    if(drag)return;
    const value=redo?history.redo(snapshot()):history.undo(snapshot());
    if(!value)return;
    restoreSnapshot(value);markDirty();updateHistory();
  }
  function groupMembers(){return groupIds.map(getLayer).filter(l=>l&&!l.locked&&l.visible!==false);}
  function groupActive(){return groupMembers().length>1;}
  function syncGroup(){
    groupIds=groupMembers().map(l=>l.layer_id);
    const count=groupIds.length;
    if(count&&!groupIds.includes(selected))selected=groupIds.at(-1);
    $("scene-group-status").textContent=count?count+" لایه انتخاب شده":"انتخاب گروهی موقت";
    $("scene-group-clear").disabled=!count;
    for(const dir of ["left","right","up","down"])$("scene-group-"+dir).disabled=count<2;
  }
  function toggleGroup(id){
    if(drag)return;
    const l=getLayer(id);if(!l||l.locked||l.visible===false)return;
    if(groupIds.includes(id))groupIds=groupIds.filter(x=>x!==id);
    else groupIds.push(id);
    selected=groupIds.includes(id)?id:groupIds.at(-1)||id;
    preview();
    $("scene-layer-list").querySelector('[data-group-layer="'+id+'"]')?.focus({preventScroll:true});
  }
  function moveGroup(dx,dy){
    if(drag||!groupActive())return false;
    const before=snapshot(),members=groupMembers();
    for(const pos of translateGroup(members,dx,dy))applyTransform(getLayer(pos.layer_id),pos);
    if(JSON.stringify(before)===JSON.stringify(snapshot()))return false;
    checkpoint(before);markDirty();preview();recordGeometry();return true;
  }
  function updateHandles(){
    const current=getLayer(selected),overlay=$("scene-items").querySelector(".scene-transform");
    if(!current||!overlay)return;
    const handles=handleRects(current,$("scene-items").getBoundingClientRect());
    overlay.querySelectorAll?.("[data-resize-corner]").forEach(node=>{
      node.hidden=!handles[node.dataset.resizeCorner];
    });
  }
  function applyTransform(item,geometry){
    for(const key of ["x","y","w","h"])item[key]=tenth(geometry[key]);
  }
  let visualFrame=null;
  function state(next){$("scene-items").dataset.transformState=next;}
  function paintGeometry(){
    visualFrame=null;
    const items=drag?.group?drag.group.map(l=>getLayer(l.layer_id)):[getLayer(drag?.id||selected)];
    const root=$("scene-items");
    for(const item of items.filter(Boolean))for(const node of root.querySelectorAll('[data-layer="'+item.layer_id+'"]')){
      Object.assign(node.style,{left:item.x+"%",top:item.y+"%",width:item.w+"%",height:item.h+"%"});
    }
    updateHandles();
  }
  function scheduleGeometry(){
    if(!window.requestAnimationFrame){paintGeometry();return;}
    if(visualFrame===null)visualFrame=window.requestAnimationFrame(paintGeometry);
  }
  function flushGeometry(){
    if(visualFrame!==null)window.cancelAnimationFrame?.(visualFrame);
    paintGeometry();
  }
  const outputDimensions={landscape:[1280,720],landscape_fullhd:[1920,1080],portrait:[720,1280],portrait_fullhd:[1080,1920]};
  const outputSize=()=>outputDimensions[canvasPreset]||outputDimensions.landscape;
  function applyCanvas(){
    const [w,h]=outputSize(),portrait=h>w;
    const canvas=$("scene-canvas");
    canvas.style.aspectRatio=w+"/"+h;
    canvas.dataset.orientation=portrait?"portrait":"landscape";
    $("scene-render-image").style.aspectRatio=w+"/"+h;
    $("scene-render-image").dataset.orientation=portrait?"portrait":"landscape";
    $("scene-resolution").textContent=w+" × "+h;
    $("scene-ratio-heading").textContent="پیش‌نمایش چیدمان "+(portrait?"۹:۱۶":"۱۶:۹");
    $("scene-canvas-preset").value=canvasPreset;
    applyZoom();
  }
  function applyZoom(){
    const canvas=$("scene-canvas"),workspace=canvas.parentElement;
    if(!workspace)return;
    // Enlarge layout width, not CSS zoom: grips stay 44 CSS pixels at every
    // magnification and pointer coordinates remain in the viewport space.
    canvas.style.width="";
    if(editorZoom!==1)canvas.style.width=canvas.getBoundingClientRect().width*editorZoom+"px";
    workspace.classList.toggle("scene-zoomed",editorZoom!==1);
    updateHandles();
  }
  const byFile=(name)=>media.find(m=>m.file===name);
  const getLayer=(id)=>layers.find(l=>l.layer_id===id)||textLayers.find(l=>l.layer_id===id);
  const isText=(l)=>!!l&&typeof l.text==="string";
  const isSolid=l=>!!l&&typeof l.source_color==="string"&&/^#[a-f0-9]{6}$/i.test(l.source_color);
  const staticLayerCount=()=>layers.filter(l=>isSolid(l)||byFile(l.media_file)?.kind==="image").length;
  const filterNames=["brightness","contrast","saturation"];
  const flipNames=["flip_h","flip_v"];
  const filterValue=(v)=>v==null||!Number.isFinite(Number(v))?100:clamp(Math.round(Number(v)),0,200);
  const filterDefaults=(l)=>Object.fromEntries([...filterNames.map(k=>[k,filterValue(l[k])]),...flipNames.map(k=>[k,!!l[k]])]);
  const filterCSS=(l)=>{const f=filterDefaults(l);if(filterNames.every(k=>f[k]===100)&&flipNames.every(k=>!f[k]))return "";return "filter:saturate("+f.saturation+"%) contrast("+f.contrast+"%) brightness("+f.brightness+"%);transform:scale("+ (f.flip_h?-1:1)+","+(f.flip_v?-1:1)+");";};
  const keyDefaults=l=>({
    key_enabled:!!l.key_enabled,
    key_color:/^#[0-9a-f]{6}$/i.test(l.key_color||"")?l.key_color.toLowerCase():"#00ff00",
    key_similarity:l.key_similarity==null||!Number.isFinite(Number(l.key_similarity))?10:clamp(Math.round(Number(l.key_similarity)),1,100),
    key_blend:l.key_blend==null||!Number.isFinite(Number(l.key_blend))?5:clamp(Math.round(Number(l.key_blend)),0,100)
  });
  const keyPosterCache=new Map();
  function updateKeyPreviews(){
    for(const image of $("scene-items").querySelectorAll(".scene-item.key-enabled img")){
      const layer=getLayer(image.closest("[data-layer]")?.dataset.layer);
      if(!layer)continue;
      const key=keyDefaults(layer);
      const cacheKey=[poster(layer.media_file),key.key_color,key.key_similarity,key.key_blend].join("|");
      const paint=()=>{
        if(!image.isConnected||!image.naturalWidth||!image.naturalHeight)return;
        try{
          let masked=keyPosterCache.get(cacheKey);
          if(!masked){
            // Bound CPU and memory: at most 480px on the longest poster side.
            const width=image.naturalWidth,height=image.naturalHeight,ratio=Math.min(1,480/Math.max(width,height));
            const canvas=document.createElement("canvas");
            canvas.width=Math.max(1,Math.round(width*ratio));canvas.height=Math.max(1,Math.round(height*ratio));
            const ctx=canvas.getContext("2d",{willReadFrequently:true});
            ctx.drawImage(image,0,0,canvas.width,canvas.height);
            const pixels=ctx.getImageData(0,0,canvas.width,canvas.height);
            window.StreamCoreTransform.keyPixels(pixels.data,key.key_color,key.key_similarity,key.key_blend);
            ctx.putImageData(pixels,0,0);
            masked={url:canvas.toDataURL("image/png"),width,height};
            if(keyPosterCache.size>=8)keyPosterCache.delete(keyPosterCache.keys().next().value);
            keyPosterCache.set(cacheKey,masked);
          }
          image.dataset.posterWidth=String(masked.width);image.dataset.posterHeight=String(masked.height);
          image.src=masked.url;image.dataset.keyPreview="ready";
        }catch(_){image.dataset.keyPreview="unavailable";}
      };
      if(image.complete)paint();else image.addEventListener("load",paint,{once:true});
    }
  }
  const cropNames=["crop_left","crop_top","crop_right","crop_bottom"];
  const cropValue=v=>Number.isFinite(Number(v))?clamp(Math.round(Number(v)),0,45):0;
  const rotationValue=v=>[0,90,180,270].includes(Number(v))?Number(v):0;
  const sourceDefaults=l=>({rotation:rotationValue(l.rotation),...Object.fromEntries(cropNames.map(k=>[k,cropValue(l[k])]))});
  const croppedAspect=(l,image)=>{
    const t=sourceDefaults(l);
    return (Number(image.dataset?.posterWidth)||image.naturalWidth)*(100-t.crop_left-t.crop_right)/((Number(image.dataset?.posterHeight)||image.naturalHeight)*(100-t.crop_top-t.crop_bottom));
  };
  function sourceImage(l){
    if(isSolid(l))return '<div class="scene-solid-fill" style="background-color:'+safe(l.source_color)+'"></div>';
    const t=sourceDefaults(l),f=filterDefaults(l),url=poster(l.media_file);
    if(!t.rotation&&cropNames.every(k=>!t[k]))return '<img draggable="false" src="'+url+'" style="object-fit:'+(l.fit==="stretch"?"fill":safe(l.fit))+';'+filterCSS(l)+'" alt="">';
    const turn=t.rotation===90||t.rotation===270;
    const w=100-t.crop_left-t.crop_right,h=100-t.crop_top-t.crop_bottom;
    const flip="scale("+(f.flip_h?-1:1)+","+(f.flip_v?-1:1)+")";
    const color="filter:saturate("+f.saturation+"%) contrast("+f.contrast+"%) brightness("+f.brightness+"%);";
    return '<div class="scene-media-box"><div class="scene-media-transform" style="width:'+(turn?"100cqh":"100cqw")+';height:'+(turn?"100cqw":"100cqh")+';transform:translate(-50%,-50%) '+flip+' rotate('+t.rotation+'deg);">'
      +'<div class="scene-crop-window" data-fit="'+safe(l.fit)+'"><img class="scene-cropped-image" draggable="false" src="'+url+'" alt="" style="width:'+(10000/w)+'%;height:'+(10000/h)+'%;left:'+(-100*t.crop_left/w)+'%;top:'+(-100*t.crop_top/h)+'%;'+color+'"></div></div></div>';
  }
  function updateSourcePreviews(){
    for(const image of $("scene-items").querySelectorAll(".scene-cropped-image")){
      const layer=getLayer(image.closest("[data-layer]")?.dataset.layer);
      if(!layer)continue;
      const paint=()=>{
        if(!image.isConnected||!image.naturalWidth||!image.naturalHeight)return;
        const ratio=croppedAspect(layer,image);
        if(!Number.isFinite(ratio)||ratio<=0)return;
        image.parentElement.style.setProperty("--crop-ratio",String(ratio));
        image.parentElement.style.setProperty("--crop-inverse",String(1/ratio));
        image.parentElement.dataset.ready="true";
      };
      if(image.complete)paint();else image.addEventListener("load",paint,{once:true});
    }
  }
  const normalize=(l)=>({...l,locked:!!l.locked,visible:l.visible!==false&&l.visible!==0,effect:l.effect||"none",start_sec:Number(l.start_sec)||0,
    duration_sec:Number(l.duration_sec)||0,repeat_sec:Number(l.repeat_sec)||0,
    ...(typeof l.text!=="string"?{audio_enabled:!!l.audio_enabled,audio_gain_db:Number(l.audio_gain_db)||0,...filterDefaults(l),...sourceDefaults(l),...keyDefaults(l)}:{})});
  const poster=(name)=>{const m=byFile(name);return m?"/api/media/poster/"+m.id:"";};
  const fileName=(name)=>byFile(name)?.name||"Unknown file";
  function invalidateActualPreview(){
    draftVersion++;
    const frame=$("scene-render-image");
    frame.hidden=true;
    frame.removeAttribute("src");
    if(actualPreviewUrl){URL.revokeObjectURL(actualPreviewUrl);actualPreviewUrl=null;}
    $("scene-render-status").textContent="چیدمان تغییر کرده است؛ برای تطبیق با خروجی تلگرام، دوباره «رندر خروجی» را بزنید.";
  }
  function markDirty(){
    dirty=true;
    $("scene-draft-indicator").hidden=false;
    invalidateActualPreview();
    $("scene-save").disabled=saving||loading;
    $("scene-note").dataset.state="dirty";$("scene-note").textContent="تغییرات ذخیره‌نشده — رندر را بررسی و سپس اعمال کنید.";
  }
  function resetDirty(){
    dirty=false;
    $("scene-draft-indicator").hidden=true;
    $("scene-save").disabled=true;
    $("scene-note").dataset.state="clean";$("scene-note").textContent="بدون تغییر ذخیره‌نشده — پیش‌نمایش تقریبی است.";
  }
  function fillChoices(){
    const choices=media.filter(m=>m.kind==="video").map(m=>'<option value="'+safe(m.file)+'">'+safe(m.name)+'</option>').join("");
    const selectedBase=baseFile;
    $("scene-base").innerHTML='<option value="">پس‌زمینه آزمایشی متناسب با خروجی</option>'+choices;
    $("scene-base").value=selectedBase||"";
    const visual=media.filter(m=>m.kind==="video"||m.kind==="image");
    const old=$("scene-media").value;
    $("scene-media").innerHTML=visual.map(m=>'<option value="'+safe(m.file)+'">'+safe(m.name)+' ('+(m.kind==="image"?"تصویر":"ویدئو")+')</option>').join("")
      || '<option value="">ابتدا عکس یا ویدئو آپلود کنید</option>';
    if(visual.some(m=>m.file===old))$("scene-media").value=old;
    $("scene-add").disabled=loading||!visual.length;
    renderMusic();
  }
  function preview(){
    // Never destroy the element under an active finger. Live overview polling,
    // media library refreshes and responsive layout changes may call preview().
    if(drag){pendingRender=true;return;}
    pendingRender=false;syncGroup();
    const bg=$("scene-base-image");
    // Use an actual FFmpeg testsrc2 frame, not muted CSS bars that disagree
    // with the published stream. Keep CSS bars only as an offline fallback.
    const src=baseFile?poster(baseFile):"/api/scene/test-pattern?preset="+encodeURIComponent(canvasPreset);
    bg.onerror=()=>{bg.hidden=true;$("scene-colorbars").hidden=false;};
    if(src){
      if(bg.getAttribute?.("src")!==src)bg.src=src;
      bg.hidden=false;
      $("scene-colorbars").hidden=true;
    }else{
      bg.hidden=true;bg.removeAttribute("src");
      $("scene-colorbars").hidden=false;
    }
    const mediaHtml=layers.filter(l=>l.visible!==false).map((l,i)=>{
      const m=byFile(l.media_file);
      const css='left:'+l.x+'%;top:'+l.y+'%;width:'+l.w+'%;height:'+l.h+'%;opacity:'+(l.opacity/100)+';z-index:'+orderedLayers().indexOf(l)+';';
      return '<div class="scene-item '+(isSolid(l)?"solid-source ":"")+(l.key_enabled?"key-enabled ":"")+(selected===l.layer_id?"selected":"")+(groupIds.includes(l.layer_id)?" group-selected":"")+'" data-layer="'+safe(l.layer_id)+'" style="'+css+'" data-locked="'+!!l.locked+'" tabindex="0" role="button" aria-label="انتخاب لایه '+(i+1)+'">'
        +sourceImage(l)
        +(m?.kind==="video"?'<span class="scene-video-chip"><i class="bi bi-play-fill"></i> ویدئو</span>':'')
        +'<span class="scene-item-name">'+(i+1)+'</span></div>';
    });
    const textHtml=textLayers.filter(l=>l.visible!==false).map((l,i)=>{
      const css='left:'+l.x+'%;top:'+l.y+'%;width:'+l.w+'%;height:'+l.h+'%;opacity:'+(l.opacity/100)+';z-index:'+orderedLayers().indexOf(l)+';';
      const bg=l.background==="transparent"?"transparent":safe(l.background);
      const size=(l.font_size/outputSize()[0]*100).toFixed(3)+"cqw";
      return '<div class="scene-item scene-text-item '+(selected===l.layer_id?"selected":"")+(groupIds.includes(l.layer_id)?" group-selected":"")+'" data-layer="'+safe(l.layer_id)+'" style="'+css+'" data-locked="'+!!l.locked+'" tabindex="0" role="button" aria-label="متن '+(i+1)+'">'
        +'<span class="scene-text-content" dir="auto" style="font-size:'+size+';color:'+safe(l.color)+';text-align:'+safe(l.align)+';background:'+bg+';">'+safe(l.text)+'</span>'
        +'<span class="scene-item-name">T'+(i+1)+'</span></div>';
    });
    const current=getLayer(selected);
    const selection=current&&current.visible!==false&&!current.locked&&!groupActive()?'<div class="scene-transform" data-layer="'+safe(selected)+'" style="left:'+current.x+'%;top:'+current.y+'%;width:'+current.w+'%;height:'+current.h+'%;">'+cornerHandles()+'</div>':"";
    $("scene-items").innerHTML=[...mediaHtml,...textHtml,selection].join("");
    updateSourcePreviews();updateKeyPreviews();
    state(selected?"selected":"idle");
    function listItem(l,i,textLayer){
      const icon=textLayer?"T":isSolid(l)?"#":byFile(l.media_file)?.kind==="image"?"IMG":"VID";
      const lockShape=l.locked?"M6 11V8a6 6 0 0 1 12 0v3":"M6 11V8a6 6 0 0 1 11-3";
      const label=textLayer?l.text:isSolid(l)?"رنگ "+l.source_color:fileName(l.media_file);
      return '<div class="scene-list-row '+(l.layer_id===selected?"active":"")+(groupIds.includes(l.layer_id)?" group-selected":"")+'" data-select-layer="'+safe(l.layer_id)+'">'
        +'<button type="button" class="mini-action scene-group-toggle" data-group-layer="'+safe(l.layer_id)+'" aria-label="انتخاب گروهی '+safe(label)+'" aria-pressed="'+groupIds.includes(l.layer_id)+'" '+(l.locked||l.visible===false?'disabled':'')+'>'+(groupIds.includes(l.layer_id)?'✓':'＋')+'</button>'
        +'<span class="scene-list-icon" aria-hidden="true">'+icon+'</span>'
        +'<span class="scene-list-name">'+safe(label)+'<small>'+(textLayer?"متن ":isSolid(l)?"رنگ ":"رسانه ")+(i+1)+'</small></span>'
        +'<div class="scene-list-actions">'
        +'<button type="button" data-layer-visible="'+safe(l.layer_id)+'" class="mini-action" aria-label="نمایش لایه" aria-pressed="'+(l.visible!==false)+'">'+(l.visible!==false?'◉':'○')+'</button>'
        +'<button type="button" data-layer-lock="'+safe(l.layer_id)+'" class="mini-action" aria-label="قفل لایه" aria-pressed="'+!!l.locked+'"><svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="'+lockShape+'"/></svg></button>'
        +'<button type="button" data-layer-up="'+safe(l.layer_id)+'" class="mini-action" aria-label="بالا">↑</button>'
        +'<button type="button" data-layer-down="'+safe(l.layer_id)+'" class="mini-action" aria-label="پایین">↓</button>'
        +'<button type="button" data-layer-remove="'+safe(l.layer_id)+'" class="mini-action danger" aria-label="حذف">×</button></div></div>';
    }
    $("scene-layer-list").innerHTML=[
      ...orderedLayers().slice().reverse().map((l,i)=>listItem(l,i,isText(l)))
    ].join("") || '<p class="empty-state">هنوز لایه‌ای اضافه نشده است.</p>';
    renderProperties();updateHandles();updateHistory();
    const solids=layers.filter(isSolid).length;
    $("scene-counter").textContent=(layers.length-solids)+" رسانه · "+solids+" رنگ · "+textLayers.length+" متن";
  }
  function renderMusic(){
    const select=$("scene-music-file");if(!select)return;
    const tracks=media.filter(m=>m.kind==="audio");
    select.innerHTML='<option value="">بدون موسیقی</option>'+tracks.map(m=>'<option value="'+safe(m.file)+'">'+safe(m.name)+'</option>').join("");
    if(musicDraft.file&&!tracks.some(m=>m.file===musicDraft.file))select.innerHTML+='<option value="'+safe(musicDraft.file)+'">فایل در دسترس نیست</option>';
    select.value=musicDraft.file||"";
    $("scene-music-enabled").checked=musicDraft.enabled;
    $("scene-music-gain").value=musicDraft.gain_db;
    $("scene-music-gain").disabled=$("scene-music-enabled").disabled=!musicDraft.file;
  }
  function musicChanged(){
    if(!channel||drag)return;
    const before=snapshot();
    musicDraft=normalizeMusic({file:$("scene-music-file").value||null,enabled:$("scene-music-enabled").checked,gain_db:Number($("scene-music-gain").value)});
    renderMusic();checkpoint(before);markDirty();
  }
  function renderBaseAudio(){
    if(!$("scene-audio-base-enabled"))return;
    $("scene-audio-base-enabled").checked=audioBaseEnabled;
    $("scene-audio-base-gain").value=audioBaseGainDb;
  }
  function baseAudioChanged(){
    if(!channel||drag)return;
    const before=snapshot();
    audioBaseEnabled=$("scene-audio-base-enabled").checked;
    audioBaseGainDb=clamp(Number($("scene-audio-base-gain").value)||0,-60,12);
    renderBaseAudio();checkpoint(before);markDirty();
  }
  function layerAudioChanged(){
    if(drag)return;
    const item=getLayer(selected);
    if(!item||item.locked||isText(item)||byFile(item.media_file)?.kind!=="video")return;
    const before=snapshot();
    item.audio_enabled=$("scene-audio-layer-enabled").checked&&!item.start_sec&&!item.duration_sec&&!item.repeat_sec;
    item.audio_gain_db=clamp(Number($("scene-audio-layer-gain").value)||0,-60,12);
    renderProperties();checkpoint(before);markDirty();
  }
  function layerFiltersChanged(reset=false){
    if(drag)return;
    const item=getLayer(selected);
    if(!item||item.locked||isText(item)||isSolid(item))return;
    const before=snapshot();
    for(const k of filterNames)item[k]=reset?100:filterValue($("scene-filter-"+k).value);
    for(const k of flipNames)item[k]=reset?false:$("scene-filter-"+k).checked;
    checkpoint(before);markDirty();preview();
  }
  function keyChanged(reset=false){
    if(drag)return;
    const item=getLayer(selected);
    if(!item||item.locked||isText(item)||isSolid(item))return;
    const before=snapshot();
    Object.assign(item,keyDefaults(reset?{}:{key_enabled:$("scene-key-enabled").checked,
      key_color:$("scene-key-color").value,key_similarity:$("scene-key-similarity").value,
      key_blend:$("scene-key-blend").value}));
    checkpoint(before);markDirty();preview();
  }
  function sourceTransformChanged(reset=false){
    if(drag)return;
    const item=getLayer(selected);
    if(!item||item.locked||isText(item)||isSolid(item))return;
    const before=snapshot();
    item.rotation=reset?0:rotationValue($("scene-source-rotation").value);
    for(const k of cropNames)item[k]=reset?0:cropValue($("scene-source-"+k).value);
    checkpoint(before);markDirty();preview();
  }
  function renderProperties(){
    const item=getLayer(selected),textItem=isText(item),solidItem=isSolid(item);
    $("scene-properties-empty").hidden=!!item;
    $("scene-properties").hidden=!item;
    for(const node of $("scene-properties").querySelectorAll("input,select,textarea,button"))node.disabled=!!item?.locked;
    for(const id of ["scene-center-selected","scene-fit-selected","scene-stretch-selected","scene-reset-selected",... [25,50,75].map(n=>"scene-preset-"+n)])$(id).disabled=!item||!!item.locked;
    if(!item)return;
    $("scene-current-label").textContent=textItem?"متن: "+item.text.slice(0,28):solidItem?"منبع رنگ "+item.source_color:fileName(item.media_file);
    for(const n of fieldNames)$("scene-"+n).value=item[n];
    $("scene-effect").value=item.effect||"none";
    for(const n of ["start","duration","repeat"])$("scene-"+n).value=Number(item[n+"_sec"])||0;
    $("scene-fit-container").hidden=textItem||solidItem;
    $("scene-media-filters").hidden=textItem||solidItem;
    $("scene-source-transform").hidden=textItem||solidItem;
    $("scene-chroma-key").hidden=textItem||solidItem;
    $("scene-solid-controls").hidden=!solidItem;
    if(solidItem)$("scene-solid-color").value=item.source_color;
    if(!textItem&&!solidItem){
      const t=sourceDefaults(item);
      $("scene-source-rotation").value=String(t.rotation);
      for(const k of cropNames)$("scene-source-"+k).value=t[k];
      const key=keyDefaults(item);
      $("scene-key-enabled").checked=key.key_enabled;
      for(const field of ["color","similarity","blend"]){
        $("scene-key-"+field).value=String(key["key_"+field]);
        $("scene-key-"+field).disabled=!!item.locked||!key.key_enabled;
      }
      const f=filterDefaults(item);
      for(const k of filterNames)$("scene-filter-"+k).value=f[k];
      for(const k of flipNames)$("scene-filter-"+k).checked=f[k];
    }
    $("scene-text-properties").hidden=!textItem;
    const videoLayer=!textItem&&byFile(item.media_file)?.kind==="video";
    $("scene-audio-layer-controls").hidden=!videoLayer;
    if(videoLayer){
      const timed=!!(item.start_sec||item.duration_sec||item.repeat_sec);
      $("scene-audio-layer-enabled").disabled=!!item.locked||timed;
      $("scene-audio-layer-enabled").checked=!!item.audio_enabled&&!timed;
      $("scene-audio-layer-gain").value=Number(item.audio_gain_db)||0;
    }
    if(textItem){
      const textarea=$("scene-text-input");
      // Do not reset the caret while typing Persian/English in the middle.
      if(document.activeElement!==textarea)textarea.value=item.text;
      $("scene-font-size").value=item.font_size;
      $("scene-text-color").value=item.color;
      $("scene-text-background").value=item.background;
      $("scene-text-align").value=item.align;
      $("scene-text-outline").value=item.outline;
    }else $("scene-fit").value=solidItem?"stretch":item.fit;
  }
  function libraryButtons(){
    const library=$("scene-library");
    if(!library)return;
    const selectedId=$("scene-library-select").value;
    const ready=!!channel&&libraryLoaded&&!libraryBusy&&!libraryFetching;
    $("scene-library-select").disabled=!ready;
    // A read-only list request must not interrupt typing or focus.
    $("scene-library-name").disabled=!channel||libraryBusy;
    $("scene-library-create").disabled=!ready||!$("scene-library-name").value.trim();
    $("scene-library-load").disabled=!ready||!selectedId;
    $("scene-library-update").disabled=!ready||!selectedId||!$("scene-library-name").value.trim();
    $("scene-library-delete").disabled=!ready||!selectedId;
  }
  function libraryStatus(message){$("scene-library-status").textContent=message;}
  function libraryPath(id=""){
    return "/channels/"+encodeURIComponent(channel)+"/scene/library"+(id?"/"+encodeURIComponent(id):"");
  }
  function displayLibrary(items,selectedId="",preserveName=false){
    libraryItems=items;
    const select=$("scene-library-select");
    select.innerHTML='<option value="">انتخاب صحنه...</option>';
    for(const entry of items){
      const option=document.createElement("option");option.value=entry.id;option.textContent=entry.name;
      select.appendChild(option);
    }
    select.value=selectedId;
    const selectedItem=items.find(item=>item.id===selectedId);
    if(!preserveName)$("scene-library-name").value=selectedItem?.name||"";
    libraryButtons();
  }
  async function fetchLibrary(selectedId=""){
    if(!channel||libraryBusy||libraryFetching)return;
    const epoch=libraryEpoch;
    libraryFetching=true;libraryButtons();libraryStatus("در حال دریافت فهرست صحنه‌ها…");
    try{
      const data=await api(libraryPath());
      if(epoch!==libraryEpoch)return;
      const currentId=$("scene-library-select").value;
      // Preserve the actual input value AND caret during a background read.
      libraryLoaded=true;
      displayLibrary(data.scenes||[],selectedId||currentId,true);
      libraryStatus("صحنه‌های ذخیره‌شده: "+libraryItems.length+" از ۳۲");
    }catch(error){if(epoch===libraryEpoch)libraryStatus(error.message+"؛ برای تلاش دوباره پنل را ببندید و باز کنید.");}
    finally{if(epoch===libraryEpoch){libraryFetching=false;libraryButtons();}}
  }
  async function libraryOperation(operation){
    if(!channel||!libraryLoaded||libraryBusy||libraryFetching||drag||saving)return;
    const epoch=libraryEpoch,version=draftVersion;
    const selectedId=$("scene-library-select").value;
    if(operation!=="create"&&!selectedId)return;
    if(operation==="delete"&&!confirm("فقط صحنهٔ ذخیره‌شده حذف شود؟ پخش زنده بدون تغییر می‌ماند."))return;
    libraryBusy=true;libraryButtons();
    try{
      if(operation==="load"){
        const data=await api(libraryPath(selectedId));
        if(epoch!==libraryEpoch)return;
        if(version!==draftVersion||drag||saving){libraryStatus("چیدمان تغییر کرده است؛ بارگذاری را دوباره اجرا کنید.");return;}
        const before=snapshot(),scene=data.scene;
        restoreSnapshot({baseFile:scene.base_file,canvasPreset:scene.canvas_preset,
          audioBaseEnabled:scene.audio_base_enabled,audioBaseGainDb:scene.audio_base_gain_db,outputProfile:scene.output_profile,musicDraft:scene.music,
          layers:(scene.layers||[]).map(normalize),textLayers:(scene.text_layers||[]).map(normalize),selected:null});
        checkpoint(before);markDirty();libraryStatus("صحنه در پیش‌نمایش بارگذاری شد. پخش زنده تغییری نکرد.");
        return;
      }
      if(operation==="delete"){
        await api(libraryPath(selectedId),{method:"DELETE"});
        if(epoch!==libraryEpoch)return;
        displayLibrary(libraryItems.filter(entry=>entry.id!==selectedId));
        libraryStatus("صحنهٔ ذخیره‌شده حذف شد.");return;
      }
      const payload={name:$("scene-library-name").value.trim(),scene:{
        base_file:baseFile||null,canvas_preset:canvasPreset,output_profile:outputProfile,layers,text_layers:textLayers,audio_base_enabled:audioBaseEnabled,audio_base_gain_db:audioBaseGainDb,music:musicDraft}};
      const item=await api(libraryPath(operation==="update"?selectedId:""),{
        method:operation==="update"?"PUT":"POST",body:JSON.stringify(payload)});
      if(epoch!==libraryEpoch)return;
      const updated=libraryItems.filter(entry=>entry.id!==item.id).concat(item);
      updated.sort((a,b)=>a.name.localeCompare(b.name,"fa"));
      displayLibrary(updated,item.id);
      libraryStatus("صحنه ذخیره شد؛ پخش زنده تغییر نکرد.");
    }catch(error){if(epoch===libraryEpoch){libraryStatus(error.message);toast(error.message);}}
    finally{if(epoch===libraryEpoch){libraryBusy=false;libraryButtons();}}
  }
  function sceneLoading(value){
    loading=value;
    const unavailable=value||!channel;
    const workspace=$("studio-workspace");
    if(workspace){workspace.inert=unavailable;workspace.setAttribute("aria-busy",String(value));}
    $("scene-channel").disabled=value;
    $("scene-canvas-preset").disabled=unavailable;
    $("scene-add").disabled=unavailable||!media.some(m=>m.kind==="video"||m.kind==="image");
    $("scene-add-solid").disabled=unavailable;
    $("scene-add-text").disabled=unavailable;
    $("scene-save").disabled=unavailable||saving||!dirty;
    if(appState)appState.studioLoading=unavailable;
    monitor?.();
  }
  async function open(nextChannel){
    if(!nextChannel)return;
    if(drag){$("scene-channel").value=channel;return;}
    if(dirty && nextChannel===channel){
      // Reopening a local draft is not a reload; invalidate any outstanding request.
      ++loadSequence;sceneLoading(false);
      toast("تغییرات ذخیره‌نشده حفظ شدند؛ ابتدا صحنه را ذخیره کنید.");
      return;
    }
    if(dirty && nextChannel!==channel && !confirm("تغییرات ذخیره نشده‌اند؛ کانال عوض شود؟")){$("scene-channel").value=channel;return;}
    const request=++loadSequence;
    sceneLoading(true);
    try{
      const scene=await api("/channels/"+encodeURIComponent(nextChannel)+"/scene");
      if(request!==loadSequence)return;
      // Do not replace local gesture/draft data with a stale request response.
      if(drag || (dirty && channel===nextChannel)){
        toast("تغییرات ذخیره‌نشده حفظ شدند؛ ابتدا صحنه را ذخیره کنید.");
        return;
      }
      channel=nextChannel;
      if(appState)appState.studioChannel=channel;monitor?.();
      libraryEpoch++;libraryBusy=false;libraryFetching=false;libraryLoaded=false;displayLibrary([]);
      if($("scene-library")?.open)fetchLibrary();
      invalidateActualPreview();
      $("scene-render-status").textContent=scene.mode==="scene"
        ?"این صحنه روی کانال انتخاب‌شده ذخیره شده است. برای مشاهده تصویر واقعی FFmpeg روی «رندر خروجی» بزنید."
        :"این کانال هنوز روی حالت پخش صحنه نیست. بعد از ذخیره و اعمال صحنه، منبع آن به Scene تغییر می‌کند.";
      baseFile=scene.base_file;
      outputProfile=validOutputProfile(scene.output_profile);renderOutputProfile();
      audioBaseEnabled=scene.audio_base_enabled!==false;audioBaseGainDb=Number(scene.audio_base_gain_db)||0;musicDraft=normalizeMusic(scene.music);renderBaseAudio();
      canvasPreset=Object.prototype.hasOwnProperty.call(outputDimensions,scene.canvas_preset)
        ?scene.canvas_preset:"landscape";
      applyCanvas();
      layers=(scene.layers||[]).map(normalize);
      textLayers=(scene.text_layers||[]).map(normalize);
      groupIds=[];selected=layers[0]?.layer_id||textLayers[0]?.layer_id||null;
      $("scene-channel").value=channel;
      history.clear();fillChoices();preview();resetDirty();showOutputBindings();
    }catch(e){if(request===loadSequence){toast(e.message);if(channel)$("scene-channel").value=channel;}}
    finally{if(request===loadSequence)sceneLoading(false);}
  }
  function showOutputBindings(){
    const node=$("scene-output-bindings");
    if(!node || !overview || !channel)return;
    const chosen=(overview.channels||[]).find(item=>item.id===channel);
    if(!chosen){node.textContent="کانال انتخاب‌شده در سرور وجود ندارد.";return;}
    const bound=(overview.destinations||[]).filter(item=>item.channel_id===channel&&item.enabled);
    const otherTelegram=(overview.destinations||[]).filter(item=>
      item.platform==="telegram"&&item.enabled&&item.channel_id!==channel);
    const button=$("scene-go-telegram");
    const ids=[...new Set(otherTelegram.map(x=>x.channel_id))];
    if(button){button.hidden=ids.length!==1;button.dataset.channel=ids.length===1?ids[0]:"";}
    const output=[];
    if(chosen.encoder && ["stalled","no-data"].includes(chosen.encoder.state)){
      output.push("⚠️ پردازش FFmpeg صحنه گزارش سالم ندارد ("+chosen.encoder.state+"). خروجی زنده ممکن است به‌روز نباشد.");
    }
    if(chosen.mode!=="scene"){
      output.push("⚠️ کانال «"+channel+"» در حالت "+chosen.mode+
        " است؛ چیدمان استودیو تا هنگام ذخیره صحنه، منبع پخش نیست.");
    }else if(chosen.running){
      output.push("کانال "+channel+" در حالت Scene است و پردازش FFmpeg اجرا می‌شود؛ دریافت تلگرام جداگانه بررسی می‌شود.");
    }else{
      output.push("کانال "+channel+" در حالت Scene ذخیره شده، اما اکنون پخش آن فعال نیست.");
    }
    if(bound.length)output.push("مقصدهای فعال این کانال: "+bound.map(x=>x.label||x.platform).join("، "));
    else output.push("مقصد خارجی فعالی برای این کانال تنظیم نشده است.");
    if(otherTelegram.length)output.push("⚠️ تلگرام فعال روی کانال دیگر: "+
      [...new Set(otherTelegram.map(x=>x.channel_id))].join("، "));
    node.textContent=output.join("\n");
    node.dataset.warning=(chosen.mode!=="scene"||otherTelegram.length||
      ["stalled","no-data"].includes(chosen.encoder?.state))?"true":"false";
  }
  function sync(data){
    overview=data;
    showOutputBindings();
    const old=media.map(x=>x.file+":"+x.kind).join(",");
    media=data.media||[];
    const channelOptions=(data.channels||[]).map(c=>'<option value="'+safe(c.id)+'">'+safe(c.name)+'</option>').join("");
    if($("scene-channel").dataset.ids!==(data.channels||[]).map(c=>c.id).join(",")){
      $("scene-channel").dataset.ids=(data.channels||[]).map(c=>c.id).join(",");
      $("scene-channel").innerHTML=channelOptions;
    }
    if(channel)$("scene-channel").value=channel;
    if(old!==media.map(x=>x.file+":"+x.kind).join(",") || !channel){fillChoices();if(channel)preview();}
  }
  function inputChanged(event){
    if(drag)return;
    const item=getLayer(selected);if(!item||item.locked)return;
    const before=snapshot();
    for(const n of fieldNames){
      const input=$("scene-"+n),value=Number(input.value);
      if(!Number.isFinite(value))continue;
      item[n]=n==="opacity"?clamp(Math.round(value),10,100):
        n==="w"||n==="h"?clamp(tenth(value),MIN_SIZE,MAX_SIZE):
        clamp(tenth(value),MIN_POSITION,MAX_POSITION);
    }
    if(aspectLocked&&["scene-w","scene-h"].includes(event?.target?.id)){
      const previous=[...before.layers,...before.textLayers].find(l=>l.layer_id===selected);
      const widthChanged=event.target.id==="scene-w";
      applyTransform(item,transformFromGesture({...item,w:previous.w,h:previous.h},"se",
        widthChanged?item.w-previous.w:0,widthChanged?0:item.h-previous.h,{aspect:true}));
    }
    // Off-canvas staging is deliberate: x/y may be negative or >100.

    item.effect=$("scene-effect").value;
    for(const n of ["start","duration","repeat"]){
      const num=Number($("scene-"+n).value);
      item[n+"_sec"]=clamp(Number.isFinite(num)?num:0,0,3600);
    }
    if(isText(item)){
      item.text=$("scene-text-input").value.slice(0,240);
      item.font_size=clamp(Number($("scene-font-size").value)||46,12,110);
      item.color=$("scene-text-color").value;
      item.background=$("scene-text-background").value;
      item.align=$("scene-text-align").value;
      item.outline=clamp(Number($("scene-text-outline").value)||0,0,5);
    }else{
      item.fit=isSolid(item)?"stretch":$("scene-fit").value;
      if(item.audio_enabled&&(item.start_sec||item.duration_sec||item.repeat_sec)){
        item.audio_enabled=false;toast("صدا برای لایه زمان‌بندی‌شده غیرفعال شد.");
      }
    }
    checkpoint(before,event?.type==="input"?"text:"+selected:null);markDirty();preview();
  }
  // Do not reconstruct the layer DOM while a pointer is active: replacing the
  // touched element loses Pointer Capture on mobile and snaps the size back.
  function activateLayer(id){
    selected=id;
    $("scene-items").querySelectorAll(".scene-item").forEach(el=>{
      el.classList.toggle("selected",el.dataset.layer===id);
    });
    $("scene-layer-list").querySelectorAll(".scene-list-row").forEach(el=>{
      el.classList.toggle("active",el.dataset.selectLayer===id);
    });
    renderProperties();
  }
  function select(id){if(drag)return;groupIds=[];selected=id;preview();}
  function changeOrder(id,delta){
    if(drag)return;
    const collection=orderedLayers(),i=collection.findIndex(l=>l.layer_id===id),j=i+delta;
    if(i<0||j<0||j>=collection.length||getLayer(id)?.locked)return;
    const before=snapshot();
    [collection[i],collection[j]]=[collection[j],collection[i]];
    collection.forEach((l,index)=>l.z_index=index);
    select(id);checkpoint(before);markDirty();
  }
  function duplicateSelected(){
    if(drag)return;
    const source=getLayer(selected);if(!source)return;
    const text=isText(source),kind=text?null:isSolid(source)?"color":byFile(source.media_file)?.kind;
    if(text&&textLayers.length>=5){toast("حداکثر پنج لایه متن مجاز است.");return;}
    if(!text){
      if(!kind){toast("رسانهٔ لایه در کتابخانه موجود نیست.");return;}
      const count=kind==="video"?layers.filter(l=>byFile(l.media_file)?.kind==="video").length:staticLayerCount();
      if(layers.length>=8||(kind==="video"&&count>=3)||((kind==="image"||kind==="color")&&count>=5)){
        toast("سقف لایه‌های تصویری و ویدئویی برای حفظ منابع سرور اعمال شده است.");return;
      }
    }
    const before=snapshot();
    orderedLayers().forEach((l,index)=>l.z_index=index);
    const id=(text?"text_":"layer_")+Date.now().toString(36)+"_"+Math.random().toString(36).slice(2,7);
    const copy={...source,layer_id:id,locked:false,z_index:orderedLayers().length,
      x:tenth(clamp(source.x+3,MIN_POSITION,MAX_POSITION)),y:tenth(clamp(source.y+3,MIN_POSITION,MAX_POSITION))};
    (text?textLayers:layers).push(copy);
    select(id);checkpoint(before);markDirty();
  }
  function removeLayer(id){
    if(drag||getLayer(id)?.locked)return;
    const before=snapshot();
    layers=layers.filter(l=>l.layer_id!==id);textLayers=textLayers.filter(l=>l.layer_id!==id);
    if(selected===id)selected=orderedLayers().at(-1)?.layer_id||null;
    preview();checkpoint(before);markDirty();
  }
  function toggleSource(id,key){
    const l=getLayer(id);if(drag||!l)return;
    const before=snapshot();l[key]=key==="visible"?l.visible===false:!l.locked;
    preview();checkpoint(before);markDirty();
  }

  function addLayer(){
    if(drag)return;
    const file=$("scene-media").value,m=byFile(file);
    if(!m||!["video","image"].includes(m.kind)){toast("ابتدا عکس یا ویدئو آپلود کنید؛ موسیقی را در میکسر صدا انتخاب کنید.");return;}
    if(layers.length>=8){toast("حداکثر ۸ لایه برای هر صحنه مجاز است.");return;}
    const count=m.kind==="video"?layers.filter(l=>byFile(l.media_file)?.kind==="video").length:staticLayerCount();
    if((m.kind==="video"&&count>=3)||(m.kind==="image"&&count>=5)){toast("حداکثر ۳ لایه ویدئو و ۵ تصویر یا رنگ پشتیبانی می‌شود.");return;}
    const before=snapshot(),n=layers.length;
    orderedLayers().forEach((l,index)=>l.z_index=index);
    const id="layer_"+Date.now().toString(36)+"_"+Math.random().toString(36).slice(2,7);
    layers.push({layer_id:id,media_file:file,locked:false,visible:true,z_index:orderedLayers().length,x:clamp(10+(n%4)*8,0,60),
      y:clamp(10+(n%3)*10,0,65),w:30,h:27,fit:"contain",opacity:100,
      effect:"none",start_sec:0,duration_sec:0,repeat_sec:0});
    select(id);checkpoint(before);markDirty();
  }
  function addSolid(){
    if(loading)return;
    if(drag)return;
    if(layers.length>=8||staticLayerCount()>=5){toast("حداکثر ۵ لایه تصویری یا رنگی و ۸ لایه رسانه‌ای مجاز است.");return;}
    const before=snapshot();
    orderedLayers().forEach((l,index)=>l.z_index=index);
    const id="layer_"+Date.now().toString(36)+"_"+Math.random().toString(36).slice(2,7);
    layers.push({layer_id:id,media_file:null,source_color:"#1c3559",locked:false,visible:true,z_index:orderedLayers().length,
      x:25,y:25,w:50,h:50,fit:"stretch",opacity:100,effect:"none",start_sec:0,duration_sec:0,repeat_sec:0});
    select(id);checkpoint(before);markDirty();
  }
  function solidColorChanged(){
    if(drag)return;
    const item=getLayer(selected);
    if(!isSolid(item)||item.locked)return;
    const color=$("scene-solid-color").value;
    if(!/^#[a-f0-9]{6}$/i.test(color))return;
    const before=snapshot();
    item.source_color=color.toLowerCase();
    checkpoint(before);markDirty();preview();
  }
  function addText(){
    if(loading)return;
    if(drag)return;
    if(textLayers.length>=5){toast("حداکثر پنج لایه متن مجاز است.");return;}
    const before=snapshot();
    orderedLayers().forEach((l,index)=>l.z_index=index);
    const id="text_"+Date.now().toString(36)+"_"+Math.random().toString(36).slice(2,7);
    textLayers.push({layer_id:id,locked:false,visible:true,z_index:orderedLayers().length,text:"متن جدید",x:20,y:40,w:56,h:20,
      font_size:46,color:"#ffffff",background:"transparent",align:"right",
      outline:2,opacity:100,effect:"fade",start_sec:0,duration_sec:0,repeat_sec:0});
    select(id);checkpoint(before);markDirty();
  }
  function previewEffect(){
    const item=getLayer(selected);if(!item)return;
    const element=$("scene-items").querySelector('[data-layer="'+item.layer_id+'"]');
    if(!element)return;
    for(const cls of ["fx-fade","fx-slide-left","fx-slide-right","fx-blink"])element.classList.remove(cls);
    void element.offsetWidth;
    const effect="fx-"+item.effect;
    if(["fx-fade","fx-slide-left","fx-slide-right","fx-blink"].includes(effect))element.classList.add(effect);
    else toast("این لایه افکت حرکتی ندارد.");
  }
  async function renderActualPreview(){
    if(!channel || previewRendering || drag || saving)return;
    previewRendering=true;
    const currentDraft=draftVersion, activeChannel=channel;
    const button=$("scene-render-actual");
    button.disabled=true;
    $("scene-render-status").textContent="در حال ساخت فریم واقعی FFmpeg روی VPS؛ لطفاً صبر کنید...";
    try{
      const response=await fetch("/api/channels/"+encodeURIComponent(activeChannel)+"/scene/preview",{
        method:"POST",
        headers:{"Accept":"image/jpeg","Content-Type":"application/json",
          "X-CSRF-Token":appState?.csrf||""},
        credentials:"same-origin",
        body:JSON.stringify({base_file:baseFile||null,canvas_preset:canvasPreset,output_profile:outputProfile,layers,text_layers:textLayers,audio_base_enabled:audioBaseEnabled,audio_base_gain_db:audioBaseGainDb,music:musicDraft})
      });
      if(!response.ok){
        let message="رندر واقعی ناموفق بود (HTTP "+response.status+").";
        try{const data=await response.json();if(typeof data.detail==="string")message=data.detail;}catch(_){}
        throw new Error(message);
      }
      const data=await response.blob();
      if(currentDraft!==draftVersion || channel!==activeChannel){
        $("scene-render-status").textContent="چیدمان در زمان رندر تغییر کرد؛ دوباره رندر بگیرید.";
        return;
      }
      if(data.type && !data.type.includes("image/jpeg"))throw new Error("سرور تصویر JPEG معتبر برنگرداند.");
      const url=URL.createObjectURL(data);
      const frame=$("scene-render-image");
      if(actualPreviewUrl)URL.revokeObjectURL(actualPreviewUrl);
      actualPreviewUrl=url;
      frame.src=url;frame.hidden=false;
      $("scene-render-status").textContent="این تصویر از همان فیلترهای FFmpeg خروجی کانال ساخته شده، پیش از ذخیره و بدون قطع پخش.";
    }catch(error){
      $("scene-render-status").textContent=error.message;
      toast(error.message);
    }finally{
      previewRendering=false;
      button.disabled=false;
    }
  }
  async function save(){
    if(loading)return;
    if(!channel)return;
    if(drag || saving){toast("ابتدا حرکت انگشت را تمام کنید.");return;}
    saving=true;
    const version=draftVersion;
    const payload=JSON.parse(JSON.stringify({base_file:baseFile||null,canvas_preset:canvasPreset,output_profile:outputProfile,layers,text_layers:textLayers,audio_base_enabled:audioBaseEnabled,audio_base_gain_db:audioBaseGainDb,music:musicDraft}));
    const button=$("scene-save");
    button.disabled=true;button.textContent="در حال ذخیره و اعمال...";
    try{
      const response=await api("/channels/"+encodeURIComponent(channel)+"/scene",{
        method:"PUT",body:JSON.stringify(payload)
      });
      // Only report success after the API returns persisted layer geometry.
      const remote=response.scene;
      const matches=(local,stored)=>Array.isArray(stored) && local.length===stored.length
        && local.every((l,index)=>Object.keys(l).filter(k=>k!=="layer_order")
          .every(k=>String(l[k])===String(stored[index][k])));
      if(!remote || remote.canvas_preset!==payload.canvas_preset || remote.output_profile!==payload.output_profile || remote.audio_base_enabled!==payload.audio_base_enabled || Number(remote.audio_base_gain_db)!==payload.audio_base_gain_db || JSON.stringify(normalizeMusic(remote.music))!==JSON.stringify(normalizeMusic(payload.music)) || !matches(payload.layers,remote.layers) || !matches(payload.text_layers,remote.text_layers)){
        throw new Error("سرور اندازه لایه را مطابق درخواست ذخیره نکرد؛ وضعیت را دوباره بررسی کنید.");
      }
      if(version===draftVersion)resetDirty();
      else button.disabled=false;
      recordGeometry();
      try{overview=await api("/overview");showOutputBindings();}catch(_){/* periodic poll will refresh */}
      toast(response.program_update==="switched"?"صحنهٔ جدید بدون بازآغاز اتصال برنامه اعمال شد.":response.program_update==="unchanged"?"چیدمان بدون تغییر است؛ پخش دست‌نخورده ماند.":"چیدمان برنامه ذخیره شد.");
    }catch(e){toast(e.message);button.disabled=false;}
    finally{saving=false;button.textContent="ذخیره و اعمال صحنه";}
  }
  // Pointer capture belongs to the persistent scene-items container, not to
  // .scene-item nodes regenerated during preview updates.
  function getCanvasSize(){
    const rect=$("scene-items").getBoundingClientRect();
    return {width:rect.width,height:rect.height};
  }
  function recordGeometry(){
    const item=getLayer(selected);
    if(!item)return;
    lastResize={id:item.layer_id,x:item.x,y:item.y,w:item.w,h:item.h};
    $("scene-gesture-status").textContent=
      "X: "+item.x+"٪  Y: "+item.y+"٪  عرض: "+item.w+"٪  ارتفاع: "+item.h+"٪";
  }
  function onPointerDown(e){
    if(drag && (e.pointerId===drag.pointerId || (drag.captureLost && e.isPrimary!==false))){
      pointerDone({pointerId:drag.pointerId,type:"pointercancel"});
    }
    if(drag || (e.pointerType==="mouse" && e.button!==0))return;
    const frame=$("scene-items").getBoundingClientRect();
    const canvas={width:frame.width,height:frame.height};
    if(canvas.width<=0||canvas.height<=0)return;
    const el=e.target?.closest?.("[data-layer]")||e.target?.closest?.(".scene-item");
    const handle=e.target?.closest?.("[data-resize-corner]");
    const hit=hitTest(orderedLayers(),groupActive()?null:selected,{x:e.clientX,y:e.clientY},frame);
    // An explicit native grip is authoritative; geometric picking handles
    // browser retargeting to the canvas or another source under the finger.
    const id=handle?selected:hit?.id||el?.dataset?.layer;
    const item=getLayer(id);
    if(!item||item.locked||item.visible===false)return;
    const corner=handle?.dataset?.resizeCorner||hit?.handle||
      (e.target?.closest?.(".scene-handle")?"se":null);
    const movingGroup=!corner&&groupActive()&&groupIds.includes(id);
    const resize=!!corner;
    if(!movingGroup&&groupIds.length){groupIds=[];selected=id;preview();}
    drag={
      pointerId:e.pointerId,id:item.layer_id,group:movingGroup?groupMembers().map(l=>({...l})):null,
      lastX:e.clientX,lastY:e.clientY,dx:0,dy:0,
      x:item.x,y:item.y,w:item.w,h:item.h,
      width:canvas.width,height:canvas.height,
      type:resize?"resize":"move",corner,changed:false,
      source:e.gestureSource||"pointer",wasDirty:dirty
    };
    // If selection changes, render the overlay BEFORE capture, never mid-gesture.
    if(selected!==item.layer_id){
      const active=drag;drag=null;selected=item.layer_id;preview();drag=active;
    }else activateLayer(item.layer_id);
    drag.before=snapshot();history.group=null;updateHistory();
    $("scene-items").focus({preventScroll:true});
    state(resize?"resizing":"dragging");
    $("scene-items").querySelectorAll(".scene-item").forEach(node=>{
      for(const cls of ["fx-fade","fx-slide-left","fx-slide-right","fx-blink"])node.classList.remove(cls);
    });
    $("scene-canvas").classList.add("scene-gesturing");
    recordGeometry();
    // Mobile Chromium can report a lost capture after rotation/scroll,
    // and WebViews may reject capture. Window listeners provide a fallback.
    if(drag.source==="pointer"){
      try{$("scene-items").setPointerCapture?.(e.pointerId);}catch(_){}
    }
    e.stopPropagation?.();
    e.preventDefault?.();
  }
  function onPointerMove(e){
    if(pan&&e.pointerId===pan.pointerId){
      pan.workspace.scrollLeft-=e.clientX-pan.x;pan.workspace.scrollTop-=e.clientY-pan.y;
      pan.x=e.clientX;pan.y=e.clientY;e.preventDefault?.();return;
    }
    if(!drag || e.pointerId!==drag.pointerId)return;
    // A missed release must not turn subsequent mouse/pen hover into edits.
    if(drag.source==="pointer" && ["mouse","pen"].includes(e.pointerType) && e.buttons===0 && e.type!=="pointerup"){
      pointerDone({pointerId:drag.pointerId,type:"pointercancel"});return;
    }
    const l=getLayer(drag.id);if(!l)return;
    // Use the current canvas dimensions if viewport changes during a gesture.
    const current=getCanvasSize();
    const width=current.width>0?current.width:drag.width;
    const height=current.height>0?current.height:drag.height;
    drag.dx+=(e.clientX-drag.lastX)*100/width;
    drag.dy+=(e.clientY-drag.lastY)*100/height;
    drag.lastX=e.clientX;drag.lastY=e.clientY;
    if(drag.group){
      const positions=translateGroup(drag.group,drag.dx,drag.dy);
      const changed=positions.some(p=>{const item=getLayer(p.layer_id);return p.x!==item.x||p.y!==item.y;});
      for(const pos of positions)applyTransform(getLayer(pos.layer_id),pos);
      scheduleGeometry();
      for(const name of ["x","y","w","h"])$("scene-"+name).value=l[name];
      recordGeometry();
      if(changed&&!drag.changed){drag.changed=true;markDirty();}
      e.preventDefault?.();return;
    }
    const old=[l.x,l.y,l.w,l.h];
    const aspect=aspectLocked||!!e.shiftKey;
    let geometry=transformFromGesture(drag,drag.corner,drag.dx,drag.dy,{aspect});
    let guides=[];
    if(snapping&&!e.ctrlKey&&!e.metaKey&&!(aspect&&drag.corner)){
      const result=snap(geometry,drag.corner,orderedLayers().filter(item=>item.layer_id!==drag.id),{width,height});
      geometry=result.geometry;guides=result.guides;
    }
    paintSnapGuides(guides);
    applyTransform(l,geometry);
    scheduleGeometry();
    for(const name of ["x","y","w","h"])$("scene-"+name).value=l[name];
    recordGeometry();
    if(!drag.changed && old.some((value,i)=>value!==[l.x,l.y,l.w,l.h][i])){
      drag.changed=true;
      // Expensive preview invalidation belongs to the first changed frame.
      markDirty();
    }
    e.preventDefault?.();
  }
  function pointerDone(e){
    if(pan&&e.pointerId===pan.pointerId){finishPan();return;}
    if(!drag || e.pointerId!==drag.pointerId)return;
    if(e.type==="pointerup")onPointerMove(e);
    flushGeometry();
    const completed=drag;
    drag=null;
    paintSnapGuides([]);
    state("committed");
    $("scene-canvas").classList.remove("scene-gesturing");
    const root=$("scene-items");
    if(completed.source==="pointer"){
      try{
        if(root.hasPointerCapture?.(e.pointerId))root.releasePointerCapture(e.pointerId);
      }catch(_){}
    }
    // Keep stable layer and selection nodes on release. Deferred library updates
    // may now rebuild, using the committed model (never stale styles).
    if(e.type==="escape"){
      restoreSnapshot(completed.before);
      if(completed.wasDirty)markDirty();else resetDirty();
    }else{
      checkpoint(completed.before);
      if(pendingRender)preview();
    }
    updateHistory();
    state(selected?"selected":"idle");
  }
  function onCaptureLost(e){
    // Unexpected capture loss must NOT abort the drag on Android. Keep the
    // gesture alive: window pointermove/up listeners continue tracking it.
    if(!drag || e.pointerId!==drag.pointerId)return;
    drag.captureLost=true;
    // If a WebView never sends pointerup, the following real pointerdown
    // can safely finalize the old draft before starting another gesture.
  }
  // Android WebViews may deliver Touch Events without usable Pointer Events.
  // Track a single Touch.identifier to prevent the second finger moving a layer.
  function onTouchStart(e){
    if(drag)return;
    const t=e.changedTouches?.[0];
    if(!t)return;
    onPointerDown({target:e.target,pointerId:"touch:"+t.identifier,
      pointerType:"touch",button:0,clientX:t.clientX,clientY:t.clientY,
      gestureSource:"touch",preventDefault:()=>e.preventDefault?.()});
  }
  function onTouchContinue(e,end){
    if(!drag || drag.source!=="touch")return;
    const t=Array.from(e.changedTouches||[]).find(t=>"touch:"+t.identifier===drag.pointerId);
    if(!t)return;
    const event={pointerId:drag.pointerId,clientX:t.clientX,clientY:t.clientY,
      type:end?(e.type==="touchcancel"?"pointercancel":"pointerup"):"pointermove",
      preventDefault:()=>e.preventDefault?.()};
    if(end)pointerDone(event);
    else onPointerMove(event);
  }
  // Older embedded desktop dashboards may only emit Mouse Events.
  function onMouseStart(e){
    if(drag || e.button!==0)return;
    onPointerDown({target:e.target,pointerId:"legacy-mouse",pointerType:"mouse",
      button:0,clientX:e.clientX,clientY:e.clientY,
      gestureSource:"mouse",preventDefault:()=>e.preventDefault?.()});
  }
  function onMouseContinue(e,end){
    if(!drag || drag.source!=="mouse")return;
    const event={pointerId:drag.pointerId,clientX:e.clientX,clientY:e.clientY,
      type:end?"pointerup":"pointermove",preventDefault:()=>e.preventDefault?.()};
    if(end)pointerDone(event);
    else onPointerMove(event);
  }
  function finishPan(){
    if(!pan)return;
    const completed=pan;pan=null;
    completed.workspace.classList.remove("scene-panning");
    try{completed.workspace.releasePointerCapture(completed.pointerId);}catch(_){}
  }
  function beginPan(e){
    if(!panMode||drag||e.button!==0||e.pointerType==="touch")return;
    const workspace=$("scene-canvas").parentElement;
    pan={workspace,pointerId:e.pointerId,x:e.clientX,y:e.clientY};
    workspace.classList.add("scene-panning");
    try{workspace.setPointerCapture(e.pointerId);}catch(_){}
    e.preventDefault();
  }
  function paintSnapGuides(guides){
    const node=$("scene-snap-guides");
    node.innerHTML=guides.map(g=>'<i class="scene-snap-guide '+g.axis+'" style="'+(g.axis==="x"?'left':'top')+':'+g.value+'%"></i>').join("");
  }
  async function transformCommand(command){
    if(drag)return;
    const l=getLayer(selected);if(!l||l.locked)return;
    const before=snapshot(),version=draftVersion,activeChannel=channel;
    let ratio=l.w/l.h;
    if(command==="fit"&&!isText(l)&&!isSolid(l)){
      const image=$("scene-items").querySelector('.scene-item[data-layer="'+l.layer_id+'"] img')||new window.Image();
      try{
        if(!image.src)image.src=poster(l.media_file);
        await image.decode();
        if(drag||draftVersion!==version||channel!==activeChannel||selected!==l.layer_id)return;
        if(!image.naturalWidth||!image.naturalHeight)throw new Error("Invalid source dimensions");
        const [w,h]=outputSize(),t=sourceDefaults(l),cropped=croppedAspect(l,image);
        ratio=(t.rotation===90||t.rotation===270?1/cropped:cropped)*h/w;
      }catch(_){toast("ابعاد رسانه هنوز آماده نیست؛ پس از بارگذاری تصویر دوباره تلاش کنید.");return;}
    }
    if(command==="stretch"||(command==="fit"&&isSolid(l))){applyTransform(l,{x:0,y:0,w:100,h:100});if(!isText(l))l.fit="stretch";}
    else if(command==="fit"){
      const w=ratio>=1?100:Math.max(MIN_SIZE,tenth(100*ratio));
      const h=ratio>=1?Math.max(MIN_SIZE,tenth(100/ratio)):100;
      applyTransform(l,{x:tenth((100-w)/2),y:tenth((100-h)/2),w,h});
      if(!isText(l))l.fit="contain";
    }else applyTransform(l,{x:0,y:0,w:isText(l)?56:30,h:isText(l)?20:27});
    checkpoint(before);markDirty();preview();recordGeometry();
  }
  function onKeyDown(e){
    const canvas=$("scene-canvas");
    if(canvas.closest?.("[hidden]"))return;
    const target=e.target;
    if(target?.isContentEditable||target?.closest?.("input,textarea,select,[contenteditable]"))return;
    if(e.key==="Escape"&&drag){pointerDone({pointerId:drag.pointerId,type:"escape"});e.preventDefault();return;}
    if(drag)return;
    const command=e.ctrlKey||e.metaKey,key=e.key?.toLowerCase();
    if(command&&(key==="z"||key==="y")){
      const inCanvas=target?.closest?.("#scene-items");
      travelHistory(key==="y"||e.shiftKey);
      if(inCanvas)$("scene-items").focus();
      e.preventDefault();return;
    }
    // Source shortcuts apply only while focus is inside the editor workspace.
    if(!target?.closest?.("#scene-items"))return;
    const focused=target?.closest?.(".scene-item")?.dataset?.layer;
    if(focused&&focused!==selected){if(groupIds.includes(focused)){selected=focused;preview();}else select(focused);$("scene-items").focus();}
    if(key==="enter"||key===" "){if(focused)select(focused);$("scene-items").focus();e.preventDefault();return;}
    if(command&&key==="d"){duplicateSelected();e.preventDefault();return;}
    if(key==="delete"||key==="backspace"){removeLayer(selected);e.preventDefault();return;}
    const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
    if(!delta)return;
    const l=getLayer(selected);if(!l||l.locked||l.visible===false)return;
    const before=snapshot(),[w,h]=outputSize(),step=e.shiftKey?10:1;
    if(groupActive()&&groupIds.includes(selected)){
      moveGroup(delta[0]*step*100/w,delta[1]*step*100/h);
      $("scene-items").focus();e.preventDefault();return;
    }
    applyTransform(l,transformFromGesture(l,null,delta[0]*step*100/w,delta[1]*step*100/h));
    checkpoint(before);markDirty();flushGeometry();renderProperties();recordGeometry();e.preventDefault();
  }
  function centerSelected(){
    if(drag)return;
    const l=getLayer(selected);if(!l||l.locked)return;
    const before=snapshot();
    l.x=tenth((100-l.w)/2);l.y=tenth((100-l.h)/2);
    checkpoint(before);markDirty();preview();recordGeometry();
  }
  function resizeSelected(width,height){
    if(drag)return;
    const layer=getLayer(selected);if(!layer||layer.locked)return;
    const before=snapshot();
    // Size presets alter dimensions only. Never reposition an intentionally
    // off-canvas overlay; use "Center layer" for explicit recovery.
    layer.w=clamp(width,MIN_SIZE,MAX_SIZE);
    layer.h=clamp(height,MIN_SIZE,MAX_SIZE);
    checkpoint(before);markDirty();preview();recordGeometry();
  }
  function init(deps){
    api=deps.api;toast=deps.toast;page=deps.page;appState=deps.state;monitor=deps.monitor;
    $("scene-channel").addEventListener("change",e=>open(e.target.value));
    for(const id of ["scene-audio-base-enabled","scene-audio-base-gain"])$(id)?.addEventListener("change",baseAudioChanged);
    for(const id of ["scene-music-file","scene-music-enabled","scene-music-gain"])$(id)?.addEventListener("change",musicChanged);
    for(const id of ["scene-audio-layer-enabled","scene-audio-layer-gain"])$(id)?.addEventListener("change",layerAudioChanged);
    for(const k of [...filterNames,...flipNames])$("scene-filter-"+k).addEventListener("change",()=>layerFiltersChanged());
    $("scene-filter-reset").addEventListener("click",()=>layerFiltersChanged(true));
    for(const field of ["enabled","color","similarity","blend"])$("scene-key-"+field).addEventListener("change",()=>keyChanged());
    $("scene-key-reset").addEventListener("click",()=>keyChanged(true));
    for(const k of ["rotation",...cropNames])$("scene-source-"+k).addEventListener("change",()=>sourceTransformChanged());
    $("scene-source-reset").addEventListener("click",()=>sourceTransformChanged(true));
    if($("scene-library")){
      $("scene-library").addEventListener("toggle",()=>{if($("scene-library").open)fetchLibrary();});
      $("scene-library-select").addEventListener("change",e=>{
        $("scene-library-name").value=libraryItems.find(item=>item.id===e.target.value)?.name||"";
        libraryButtons();
      });
      $("scene-library-name").addEventListener("input",libraryButtons);
      for(const op of ["load","create","update","delete"])$("scene-library-"+op).addEventListener("click",()=>libraryOperation(op));
    }
    $("scene-go-telegram").addEventListener("click",async()=>{
      const target=$("scene-go-telegram").dataset.channel;
      if(target && target!==channel)await open(target);
    });
    $("scene-base").addEventListener("change",e=>{if(drag)return;const before=snapshot();baseFile=e.target.value||null;checkpoint(before);markDirty();preview();});
    $("scene-output-profile").addEventListener("change",e=>{
      if(drag){renderOutputProfile();return;}
      const before=snapshot();outputProfile=validOutputProfile(e.target.value);
      renderOutputProfile();checkpoint(before);markDirty();
    });
    $("scene-canvas-preset").addEventListener("change",e=>{
      if(drag){e.target.value=canvasPreset;return;}
      if(!Object.prototype.hasOwnProperty.call(outputDimensions,e.target.value))return;
      const before=snapshot();canvasPreset=e.target.value;applyCanvas();checkpoint(before);markDirty();preview();
    });
    $("scene-undo").addEventListener("click",()=>travelHistory());
    $("scene-redo").addEventListener("click",()=>travelHistory(true));
    $("scene-aspect").addEventListener("click",()=>{
      aspectLocked=!aspectLocked;$("scene-aspect").setAttribute("aria-pressed",String(aspectLocked));
    });
    $("scene-snapping").addEventListener("click",()=>{
      snapping=!snapping;$("scene-snapping").setAttribute("aria-pressed",String(snapping));
    });
    $("scene-pan").addEventListener("click",()=>{
      if(drag)return;
      finishPan();panMode=!panMode;
      $("scene-canvas").parentElement.classList.toggle("scene-pan-mode",panMode);
      $("scene-pan").setAttribute("aria-pressed",String(panMode));
    });
    $("scene-canvas").parentElement?.addEventListener("pointerdown",beginPan);
    $("scene-zoom").addEventListener("change",e=>{
      if(drag){e.target.value=String(editorZoom);return;}
      const value=Number(e.target.value);if([.5,.75,1,1.5,2].includes(value)){editorZoom=value;applyZoom();}
    });
    for(const cmd of ["fit","stretch","reset"])$("scene-"+cmd+"-selected").addEventListener("click",()=>transformCommand(cmd));
    window.addEventListener("keydown",onKeyDown);
    window.addEventListener("resize",()=>{applyZoom();updateHandles();});
    if(window.ResizeObserver)new window.ResizeObserver(updateHandles).observe($("scene-items"));
    $("scene-text-input").addEventListener("blur",()=>{history.group=null;});
    $("scene-center-selected").addEventListener("click",centerSelected);
    $("scene-toggle-safe").addEventListener("click",()=>{
      const guides=$("scene-safe-area");
      guides.hidden=!guides.hidden;
      $("scene-toggle-safe").setAttribute("aria-pressed",String(!guides.hidden));
    });
    $("scene-add").addEventListener("click",addLayer);
    $("scene-add-solid").addEventListener("click",addSolid);
    $("scene-solid-color").addEventListener("change",solidColorChanged);
    $("scene-add-text").addEventListener("click",addText);
    $("scene-duplicate-selected")?.addEventListener("click",duplicateSelected);
    $("scene-effect-preview").addEventListener("click",previewEffect);
    for(const id of ["scene-text-input","scene-font-size","scene-text-color",
      "scene-text-background","scene-text-align","scene-text-outline"]){
      $(id).addEventListener(id==="scene-text-input"?"input":"change",inputChanged);
    }
    for(const name of ["effect","start","duration","repeat"])$("scene-"+name).addEventListener("change",inputChanged);
    $("scene-save").addEventListener("click",save);
    document.querySelector?.("[data-studio-render]")?.addEventListener("click",()=>{
      $("scene-render-actual").scrollIntoView({block:"center",behavior:"auto"});
      $("scene-render-actual").click();
    });
    $("scene-render-actual").addEventListener("click",renderActualPreview);
    $("scene-open-media").addEventListener("click",()=>page("media"));
    for(const n of fieldNames)$("scene-"+n).addEventListener("change",inputChanged);
    $("scene-fit").addEventListener("change",inputChanged);
    $("scene-group-clear").addEventListener("click",()=>{if(!drag){groupIds=[];preview();}});
    for(const [dir,delta] of Object.entries({left:[-1,0],right:[1,0],up:[0,-1],down:[0,1]})){
      $("scene-group-"+dir).addEventListener("click",()=>moveGroup(...delta));
    }
    $("scene-layer-list").addEventListener("click",e=>{
      if(drag)return;
      const group=e.target.closest("[data-group-layer]");
      if(group){toggleGroup(group.dataset.groupLayer);return;}
      const rem=e.target.closest("[data-layer-remove]");
      if(rem){removeLayer(rem.dataset.layerRemove);return;}
      const lock=e.target.closest("[data-layer-lock]");
      if(lock){toggleSource(lock.dataset.layerLock,"locked");return;}
      const visible=e.target.closest("[data-layer-visible]");
      if(visible){toggleSource(visible.dataset.layerVisible,"visible");return;}
      const up=e.target.closest("[data-layer-up]");
      if(up){changeOrder(up.dataset.layerUp,1);return;}
      const down=e.target.closest("[data-layer-down]");
      if(down){changeOrder(down.dataset.layerDown,-1);return;}
      const row=e.target.closest("[data-select-layer]");if(row)select(row.dataset.selectLayer);
    });
    if(window.PointerEvent){
      $("scene-items").addEventListener("pointerdown",onPointerDown);
      $("scene-items").addEventListener("lostpointercapture",onCaptureLost);
      window.addEventListener("pointermove",onPointerMove,{passive:false});
      window.addEventListener("pointerup",pointerDone);
      window.addEventListener("pointercancel",pointerDone);
    }else{
      $("scene-items").addEventListener("touchstart",onTouchStart,{passive:false});
      window.addEventListener("touchmove",e=>onTouchContinue(e,false),{passive:false});
      window.addEventListener("touchend",e=>onTouchContinue(e,true));
      window.addEventListener("touchcancel",e=>onTouchContinue(e,true));
      $("scene-items").addEventListener("mousedown",onMouseStart);
      window.addEventListener("mousemove",e=>onMouseContinue(e,false));
      window.addEventListener("mouseup",e=>onMouseContinue(e,true));
    }
    const finishActive=()=>{finishPan();if(drag)pointerDone({pointerId:drag.pointerId,type:"pointercancel"});};
    window.addEventListener("blur",finishActive);
    document.addEventListener?.("visibilitychange",()=>{if(document.hidden)finishActive();});
    for(const size of [25,50,75]){
      $("scene-preset-"+size).addEventListener("click",()=>resizeSelected(size,Math.round(size*9/16)));
    }
  }
  window.StreamCoreScene={init,sync,open,hasUnsaved:()=>dirty};
})();
