"use strict";
const $ = (id) => document.getElementById(id);
const state = {csrf:null, overview:null, channel:"main", page:"dashboard", playerKey:null, hls:null, studioMonitor:false, studioChannel:null, studioLoading:false, chartCPU:[], chartRAM:[], timer:null, refreshPending:null, sourceDraft:null, uploadRequest:null,replayBusy:false};
const providers = {telegram:"تلگرام",instagram:"اینستاگرام",aparat:"آپارات",youtube:"یوتیوب",twitch:"توییچ",custom:"RTMP اختصاصی"};
const providersIcons = {telegram:"bi-telegram",instagram:"bi-instagram",aparat:"bi-collection-play",youtube:"bi-youtube",twitch:"bi-twitch",custom:"bi-broadcast"};
const fa = (value) => Number(value || 0).toLocaleString("fa-IR");
const esc = (x) => String(x ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
const duration = (seconds) => {const s=Math.floor(seconds||0);return [Math.floor(s/3600),Math.floor(s%3600/60),s%60].map(v=>String(v).padStart(2,"0")).join(":");};
const size = (b) => b > 1024**3 ? (b/1024**3).toFixed(2)+" GB" : (b/1024**2).toFixed(1)+" MB";
function toast(message){const el=$("toast");el.textContent=message;el.classList.add("show");window.clearTimeout(toast.t);toast.t=window.setTimeout(()=>el.classList.remove("show"),4500);}
async function api(path, opts={}){
  const headers = {"Accept":"application/json",...(opts.body && !(opts.body instanceof FormData)?{"Content-Type":"application/json"}:{}),...(state.csrf?{"X-CSRF-Token":state.csrf}:{})};
  const res = await fetch("/api"+path,{...opts,headers:{...headers,...opts.headers},credentials:"same-origin"});
  let data={}; try{data=await res.json();}catch(_){}
  if(res.status===401 && path!=="/login"){showLogin();throw new Error("نشست منقضی شد؛ دوباره وارد شوید.");}
  if(!res.ok)throw new Error(typeof data.detail==="string"?data.detail:"خطا در اجرای درخواست ("+res.status+")");
  return data;
}
function clearViewerLink(){clearTimeout(clearViewerLink.timer);$("viewer-link").value="";$("viewer-secret").hidden=true;}
function clearIngestKey(){clearTimeout(clearIngestKey.timer);$("ingest-key").value="";$("ingest-secret").hidden=true;}
function showLogin(){resetEvents();clearIngestKey();clearViewerLink();clearTimeout(state.timer);state.timer=null;state.csrf=null;state.sourceDraft=null;state.overview=null;state.studioMonitor=false;state.studioChannel=null;$("app").hidden=true;$("login-page").hidden=false;stopPlayer();}
async function bootstrap(){
  try{const s=await api("/session");if(!s.authenticated){showLogin();return;}state.csrf=s.csrf;$("app").hidden=false;$("login-page").hidden=true;await refresh(true);scheduleRefresh();}catch(e){showLogin();}
}
async function login(event){
  event.preventDefault();
  const button=$("login-submit"),label=$("login-submit-label"),form=$("login-form");
  if(button.disabled)return;
  $("login-error").textContent="";
  button.disabled=true;form.setAttribute("aria-busy","true");label.textContent="در حال ورود…";
  try{
    const result=await api("/login",{method:"POST",body:JSON.stringify({username:$("username").value.trim(),password:$("password").value})});
    state.csrf=result.csrf;$("password").value="";
    await bootstrap();
  }catch(e){$("login-error").textContent=e.message;}
  finally{button.disabled=false;form.setAttribute("aria-busy","false");label.textContent="ورود به داشبورد";}
}
function currentChannel(){return state.overview?.channels.find(c=>c.id===state.channel) || state.overview?.channels[0];}
function renderSource(selected,media){
  const draft=state.sourceDraft?.channel===state.channel?state.sourceDraft:null;
  const mode=draft?.mode || selected?.mode || "test";
  const file=draft?draft.file:selected?.file;
  const ingestEnabled=!!state.overview?.limits?.ingest_enabled;
  $("ingest-option").hidden=!ingestEnabled && selected?.mode!=="ingest";
  $("ingest-option").disabled=!ingestEnabled;
  $("source-select").value=mode;
  $("ingest-editor").hidden=mode!=="ingest" || !ingestEnabled;
  if($("ingest-editor").hidden)clearIngestKey();
  $("ingest-status").textContent=selected?.ingest_key?(selected?.running?"ورودی در حال پخش":"کلید ثبت شده؛ در انتظار ارسال OBS"):"کلید خصوصی هنوز ساخته نشده است.";
  $("ingest-revoke").disabled=!selected?.ingest_key;

  const options='<option value="">انتخاب فایل...</option>'+media.filter(m=>m.kind==="video").map(m=>'<option value="'+esc(m.file)+'">'+esc(m.name)+'</option>').join("");
  if($("media-select").innerHTML!==options)$("media-select").innerHTML=options;
  $("media-select").value=file||"";
  $("media-select").disabled=mode!=="file";
  $("media-select").hidden=mode!=="file";
  if($("media-select-label"))$("media-select-label").hidden=mode!=="file";
  if($("transport-studio"))$("transport-studio").hidden=mode==="scene";
  $("playlist-editor").hidden=mode!=="playlist";
  if(mode==="playlist")renderPlaylist(draft?.playlist || selected?.playlist || [],media,options);
  $("save-source").innerHTML=mode==="scene"
    ?'<i class="bi bi-layers"></i> ویرایش در استودیو صحنه'
    :'<i class="bi bi-check2-circle"></i> ذخیره منبع پخش';
}
function renderPlaylist(items,media,options){
  const picker=$("playlist-media");
  if(picker.innerHTML!==options){const old=picker.value;picker.innerHTML=options;picker.value=old;}
  const html=items.map((name,i)=>{
    const label=media.find(m=>m.file===name)?.name || "فایل ناموجود";
    return '<li><span>'+esc(label)+'</span><div class="playlist-actions">'+
      '<button class="mini-action" type="button" data-queue="up" data-index="'+i+'" aria-label="انتقال آیتم '+(i+1)+' به بالا" '+(i===0?"disabled":"")+'>↑</button>'+
      '<button class="mini-action" type="button" data-queue="down" data-index="'+i+'" aria-label="انتقال آیتم '+(i+1)+' به پایین" '+(i===items.length-1?"disabled":"")+'>↓</button>'+
      '<button class="mini-action danger" type="button" data-queue="remove" data-index="'+i+'" aria-label="حذف آیتم '+(i+1)+'">×</button></div></li>';
  }).join("");
  const list=$("playlist-items");
  if(list.dataset.markup!==html){list.innerHTML=html;list.dataset.markup=html;}
  $("playlist-summary").textContent=fa(items.length)+" از ۳۲ مورد؛ ذخیره منبع، پخش فعلی را متوقف می‌کند.";
  $("playlist-add").disabled=items.length>=32;
}
function sourceDraft(){
  const previous=state.sourceDraft?.channel===state.channel?state.sourceDraft:null;
  return {channel:state.channel,mode:$("source-select").value,file:$("media-select").value,
          playlist:[...(previous?.playlist || currentChannel()?.playlist || [])],clear_playlist:previous?.clear_playlist||false};
}
function localDateValue(seconds){
  if(!seconds)return "";
  const d=new Date(seconds*1000),pad=n=>String(n).padStart(2,"0");
  return d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate())+"T"+pad(d.getHours())+":"+pad(d.getMinutes());
}
function scheduleMode(){
  const weekly=$("schedule-mode").value==="weekly";
  $("schedule-once").hidden=weekly;$("schedule-weekly").hidden=!weekly;
  for(const id of ["schedule-start","schedule-end"])$(id).disabled=weekly;
  for(const id of ["schedule-time","schedule-zone","schedule-duration"])$(id).disabled=!weekly;
}
function renderSchedule(selected){
  const schedule=selected?.schedule,editor=$("schedule-editor");
  const key=selected?.id+":"+JSON.stringify(schedule?.weekly||schedule||null);
  if(editor.dataset.key!==key){
    editor.dataset.key=key;
    const weekly=schedule?.weekly;
    $("schedule-mode").value=weekly?"weekly":"once";
    $("schedule-time").value=weekly?.local_time||"09:00";
    $("schedule-zone").value=weekly?.timezone||Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC";
    $("schedule-duration").value=weekly?.duration_minutes||60;
    for(const input of document.querySelectorAll('[name="schedule-day"]'))input.checked=!!weekly?.weekdays.includes(Number(input.value));
    scheduleMode();
    $("schedule-start").value=schedule?.status==="pending"?localDateValue(schedule.start_at):"";
    $("schedule-end").value=schedule?.status==="pending"?localDateValue(schedule.end_at):"";
  }
  const labels={pending:"در انتظار شروع",active:"بازهٔ پخش فعال است",completed:"بازهٔ زمانی پایان یافته",missed:"بازه بدون شروع پخش گذشته",cancelled:"لغو شده"};
  const format=seconds=>{
    const date=new Date(seconds*1000);
    try{return date.toLocaleString("fa-IR",schedule?.weekly?{timeZone:schedule.weekly.timezone}:{});}
    catch{return date.toISOString()+" UTC";}
  };
  $("schedule-status").textContent=schedule?labels[schedule.status]+" | "+format(schedule.start_at)+" تا "+format(schedule.end_at)+(schedule.weekly?" | هفتگی، "+schedule.weekly.timezone:""):"برنامه‌ای ثبت نشده است.";
  $("schedule-save").disabled=!!selected?.desired;
  $("schedule-cancel").disabled=!["pending","active"].includes(schedule?.status);
}
function renderRecording(selected,data){
  const rows=data?.recordings || [], active=rows.find(r=>r.channel===selected?.id&&r.status==="recording");
  $("recording-status").textContent=active?(active.bytes?"در حال ضبط · "+size(active.bytes):"در انتظار دادهٔ پخش"):"بدون ضبط فعال";
  $("recording-status").classList.toggle("recording-live",!!active);
  $("recording-start").disabled=!selected?.running||!!active;
  $("recording-stop").disabled=!active;
  const replay=data?.replay?.[selected?.id],ready=!!replay?.running;
  $("replay-status").textContent=ready?(replay.seconds>0?replay.seconds.toLocaleString("fa-IR")+" ثانیه آماده · "+size(replay.bytes):"در انتظار تکمیل بخش اول"):"بافر غیرفعال";
  $("replay-status").classList.toggle("recording-live",ready);
  $("replay-start").disabled=state.replayBusy||!selected?.running||!!replay;
  $("replay-save").disabled=state.replayBusy||!ready||!replay.seconds;
  $("replay-stop").disabled=state.replayBusy||!replay;
  if(state.page==="recordings")renderRecordingLibrary(data);
}
function renderRecordingLibrary(data){
  const rows=data?.recordings || [],limit=data?.limits?.max_total_bytes || 1,used=data?.used_bytes || 0;
  $("recording-storage").max=limit;$("recording-storage").value=Math.min(used,limit);
  $("recording-quota").textContent=size(used)+" / "+size(limit);
  const labels={recording:"در حال دریافت",finished:"پایان‌یافته",interrupted:"ناقص / متوقف"};
  const reasons={manual:"پایان دستی",ended:"پایان ورودی",low_disk:"فضای ناکافی",limit:"سقف ضبط",publisher_stopped:"پایان پخش",shutdown:"خاموشی",restart:"راه‌اندازی مجدد",replay:"بازپخش ذخیره‌شده"};
  const html=rows.map(r=>{
    const id=String(r.id||"");if(!/^[a-f0-9]{32}$/.test(id))return "";
    const when=new Date(r.started*1000).toLocaleString("fa-IR");
    const detail=esc(labels[r.status]||"نامشخص")+(r.reason?" · "+esc(reasons[r.reason]||""):"");
    return '<article class="recording-row"><div><strong>'+esc(r.channel)+'</strong><p>'+esc(when)+' · '+size(r.bytes)+'</p><span class="caption-mini">'+detail+'</span></div><div class="recording-actions">'+
      (r.downloadable?'<a class="mini-action" href="/api/recordings/'+id+'/download" download>دانلود MKV</a>':'')+
      (r.status!=="recording"?'<button class="mini-action danger" type="button" data-delete-recording="'+id+'">حذف</button>':'')+
      '</div></article>';
  }).join("")||'<p class="empty-state">هنوز فایلی ضبط نشده است.</p>';
  const list=$("recording-library");
  if(list.dataset.markup!==html){list.innerHTML=html;list.dataset.markup=html;}
}
function renderViewer(selected){
  const info=selected?.viewer||{private:false,invites:[]},metrics=info.requests_60s||{};
  $("viewer-policy").textContent=info.private?"پخش خصوصی؛ فقط مدیر و دعوت معتبر":"پخش عمومی؛ بدون دعوت";
  $("viewer-toggle").textContent=info.private?"بازگشت به پخش عمومی":"فعال‌کردن پخش خصوصی";
  $("viewer-private").hidden=!info.private;
  if(!info.private)clearViewerLink();
  const shown=info.invites||[];
  const markup=shown.map(i=>/^[a-f0-9]{32}$/.test(i.id)?
    '<div class="playlist-actions"><span class="caption-mini">تا '+esc(new Date(i.expiry*1000).toLocaleString("fa-IR"))+'</span><button class="mini-action danger" type="button" data-revoke-invite="'+i.id+'">لغو دعوت</button></div>':"").join("")||'<p class="caption-mini">دعوت فعالی وجود ندارد.</p>';
  if($("viewer-invites").dataset.markup!==markup){$("viewer-invites").innerHTML=markup;$("viewer-invites").dataset.markup=markup;}
  $("viewer-invite").disabled=shown.length>=16;
  $("viewer-requests").textContent=fa(metrics.allowed);
  $("viewer-segments").textContent=fa(metrics.segments);
  $("viewer-denied").textContent=fa(metrics.denied);
}
function render(){
  const data=state.overview, channels=data.channels, media=data.media;
  if(!channels.some(c=>c.id===state.channel)){clearIngestKey();clearViewerLink();state.channel=channels[0]?.id||"main";}
  const selected=currentChannel();
  $("channel-select").innerHTML=channels.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name)+'</option>').join("");
  $("channel-select").value=state.channel;
  renderSource(selected,media);
  renderSchedule(selected);
  renderRecording(selected,data.recording);
  renderViewer(selected);
  const active=!!selected?.running, desired=!!selected?.desired;
  $("channel-status").innerHTML='<span class="dot '+(active?"green":"gray")+'"></span> '+(active?"در حال اجرا":desired?(selected?.mode==="ingest"?"در انتظار OBS":"در حال راه‌اندازی"):"متوقف");
  $("start-channel").disabled=desired;$("stop-channel").disabled=!desired;
  $("stream-error").textContent=selected?.error||"";
  $("stat-live").textContent=fa(channels.filter(c=>c.running).length);
  $("stat-cpu").textContent=fa(data.system.cpu)+"٪";
  $("stat-ram").textContent=fa(data.system.ram)+"٪";
  $("stat-ramtotal").textContent="از "+fa(data.system.total_ram)+" گیگابایت RAM";
  $("stat-media").textContent=fa(media.length);
  const url=location.origin+"/live/"+state.channel+"/index.m3u8";
  $("hls-url").textContent=url;
  renderMedia(media);renderChannels(channels);renderDestinations(data.destinations || [], channels);renderEncoders(channels);renderChart(data.system.cpu,data.system.ram);
  window.StreamCoreScene?.sync(data);
  renderProgramMonitor();
}
// One shared player/DOM node. Studio monitoring is opt-in and never starts a publisher.
function renderProgramMonitor(){
  const inStudio=state.page==="scene", inDashboard=state.page==="dashboard";
  const root=$("program-monitor"),home=$("dashboard-monitor-home"),slot=$("studio-program-slot");
  if(!root||!home||!slot)return;
  const parent=inStudio?slot:home;
  if(root.parentElement!==parent){if(state.playerKey!==null)stopPlayer();parent.prepend(root);}
  const id=inStudio?state.studioChannel:state.channel;
  const channel=state.overview?.channels?.find(c=>c.id===id),active=!!channel?.running;
  const enabled=inDashboard||(inStudio&&state.studioMonitor&&!state.studioLoading);
  $("preview-channel").textContent=channel?.name||"کانال انتخاب نشده";
  $("preview-title").textContent=channel?.name||"StreamCore";
  $("live-chip").textContent=active?"LIVE":"OFFLINE";$("live-chip").classList.toggle("live",active);
  const monitor=$("scene-monitor-program");
  if(monitor){monitor.setAttribute("aria-pressed",String(!!state.studioMonitor));monitor.innerHTML=state.studioMonitor?'<i class="bi bi-stop-circle"></i> خاموش کردن مانیتور':'<i class="bi bi-display"></i> روشن کردن مانیتور';monitor.disabled=!channel||!!state.studioLoading;}
  const dock=$("studio-program-dock");if(dock)dock.dataset.enabled=String(!!state.studioMonitor);
  const status=$("studio-program-status");
  if(status){status.textContent=active?"پخش فعال • مانیتور HLS با تأخیر":channel?.desired?"در حال راه‌اندازی":"پخش متوقف";status.dataset.live=String(active);}
  if(!enabled||document.hidden||!channel){
    if(state.playerKey!==null)stopPlayer();
    $("preview-empty").hidden=false;
    $("preview-empty").querySelector("b").textContent=inStudio?"مانیتور برنامه خاموش است":"مانیتور برنامه";
    $("preview-empty").querySelector("span").textContent=inStudio?"برای مشاهدهٔ خروجی واقعی، مانیتور را روشن کنید.":"کانال را روشن کنید تا تصویر اینجا نمایش داده شود";
    return;
  }
  $("preview-empty").querySelector("b").textContent="مانیتور برنامه";
  $("preview-empty").querySelector("span").textContent=active?"در حال دریافت خروجی HLS…":"این کانال در حال پخش نیست.";
  const key=id+":"+(active?"live":"off");
  if(key!==state.playerKey)updatePlayer(location.origin+"/live/"+encodeURIComponent(id)+"/index.m3u8",active,key);
  renderPreviewLatency(active);
}

function stopPlayer(){
  window.StreamCoreMeter?.stop();
  const vid=$("player");
  if(document.pictureInPictureElement===vid && document.exitPictureInPicture){
    document.exitPictureInPicture().catch(()=>{});
  }
  if(state.hls){state.hls.destroy();state.hls=null;}
  vid.pause();vid.removeAttribute("src");vid.load();state.playerKey=null;
  const wrapper=vid.closest(".preview");if(wrapper)delete wrapper.dataset.orientation;
  renderPreviewLatency(false);
}
function renderPreviewLatency(active){
  const node=$("preview-latency");if(!node)return;
  const player=$("player"),latency=state.hls?.latency;
  const real=active&&(state.page==="dashboard"||(state.page==="scene"&&state.studioMonitor))&&!document.hidden&&player&&!player.paused&&player.readyState>=2&&Number.isFinite(latency)&&latency>0&&latency<=3600;
  node.textContent=real?"فاصله از لبهٔ پخش: "+latency.toLocaleString("fa-IR",{maximumFractionDigits:1})+" ثانیه":"فاصله از لبهٔ پخش: —";
}
function updatePlayer(url,active,key=state.channel+":"+(active?"live":"off")){
  stopPlayer();state.playerKey=key;
  $("preview-empty").hidden=active;
  if(!active)return;
  const video=$("player");
  const wrapper=video.closest(".preview");
  video.onloadedmetadata=()=>{
    if(wrapper && video.videoWidth && video.videoHeight){
      wrapper.dataset.orientation=video.videoHeight>video.videoWidth?"portrait":"landscape";
    }
  };
  if(window.Hls && Hls.isSupported()){
    state.hls=new Hls({liveSyncDurationCount:2,liveMaxLatencyDurationCount:4,maxLiveSyncPlaybackRate:1.05,maxBufferLength:12});
    state.hls.loadSource(url);state.hls.attachMedia(video);
    state.hls.on(Hls.Events.MANIFEST_PARSED,()=>video.play().catch(()=>{}));
    video.onplaying=()=>{$("preview-empty").hidden=true;};
    state.hls.on(Hls.Events.ERROR,(_ev,info)=>{
      if(!info.fatal)return;
      $("preview-empty").hidden=false;
      $("preview-empty").querySelector("span").textContent="در حال بازیابی پیش‌نمایش HLS…";
      if(info.type===Hls.ErrorTypes.NETWORK_ERROR){state.hls?.startLoad();}
      else if(info.type===Hls.ErrorTypes.MEDIA_ERROR){state.hls?.recoverMediaError();}
      else {window.StreamCoreMeter?.stop();state.hls?.destroy();state.hls=null;state.playerKey=null;}
    });
  }else if(video.canPlayType("application/vnd.apple.mpegurl")){video.src=url;video.play().catch(()=>{});}
  else {$("preview-empty").hidden=false;$("preview-empty").querySelector("span").textContent="مرورگر شما از HLS پشتیبانی نمی‌کند یا کتابخانه پخش بارگذاری نشده است.";}
}
function uploadMediaFile(file){
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();
    state.uploadRequest=xhr;
    let finished=false;
    const done=(error,data)=>{
      if(finished)return;
      finished=true;
      if(error)reject(error);else resolve(data);
    };
    xhr.open("POST","/api/media/raw?filename="+encodeURIComponent(file.name),true);
    xhr.withCredentials=true;
    xhr.setRequestHeader("Content-Type","application/octet-stream");
    xhr.setRequestHeader("X-CSRF-Token",state.csrf||"");
    xhr.timeout=30*60*1000;
    xhr.upload.onprogress=(event)=>{
      if(event.lengthComputable && event.total>0){
        const percent=Math.min(100,Math.floor(event.loaded*100/event.total));
        $("upload-progress").value=percent;
        $("upload-percent").textContent=fa(percent)+"٪";
        $("upload-phase").textContent=percent>=100?"انتقال کامل شد؛ در حال بررسی H.264...":"در حال ارسال فایل به VPS";
      }else{
        $("upload-phase").textContent="در حال ارسال فایل به VPS...";
      }
    };
    xhr.upload.onload=()=>{
      $("upload-progress").value=100;
      $("upload-percent").textContent="۱۰۰٪";
      $("upload-phase").textContent="فایل دریافت شد؛ در حال بررسی کدک و ذخیره نهایی...";
    };
    xhr.onload=()=>{
      let data={};
      try{data=JSON.parse(xhr.responseText||"{}");}catch(_){}
      if(xhr.status===401){showLogin();return done(new Error("نشست شما منقضی شده؛ دوباره وارد شوید."));}
      if(xhr.status>=200 && xhr.status<300){return done(null,data);}
      return done(new Error(typeof data.detail==="string"?data.detail:"آپلود ناموفق بود (HTTP "+xhr.status+")."));
    };
    xhr.onerror=()=>done(new Error("ارتباط هنگام آپلود قطع شد. اتصال اینترنت را بررسی کنید."));
    xhr.ontimeout=()=>done(new Error("زمان انتظار برای آپلود به پایان رسید؛ وضعیت فایل‌ها را بررسی کنید."));
    xhr.onabort=()=>done(new Error("آپلود لغو شد."));
    xhr.send(file);
  });
}

function renderMedia(media){
  const telegramStatus=$("telegram-import-status");
  if(telegramStatus)telegramStatus.textContent=state.overview?.limits?.telegram_import_enabled
    ?"ورودی خصوصی تلگرام: پیکربندی شده · فایل‌ها پس از دریافت در کتابخانه ظاهر می‌شوند (حداکثر ۲۰ مگابایت)"
    :"ورودی خصوصی تلگرام: غیرفعال · راه‌اندازی از طریق تنظیمات خصوصی سرور";
  const displayType=m=>m.kind==="document"?"سند (فقط دانلود)":m.kind==="image"?"تصویر":m.kind==="audio"?"صوت · "+duration(m.duration):duration(m.duration);
  const icon=m=>m.kind==="document"?"bi-file-earmark":m.kind==="image"?"bi-image":m.kind==="audio"?"bi-music-note-beamed":"bi-film";
  const download=m=>'<a class="mini-action" href="/api/media/'+esc(m.id)+'/download" download>دانلود</a>';
  const action=m=>m.kind==="document"?download(m):m.kind==="audio"?'<button class="mini-action" data-go-music>انتخاب در میکسر صدا</button>':m.kind==="image"
    ?'<button class="mini-action" data-go-scene>افزودن به صحنه</button>'
    :'<button class="mini-action" data-use="'+esc(m.file)+'">انتخاب برای کانال</button>';
  const html=media.slice(0,6).map(m=>'<tr><td><span class="media-name"><span class="media-thumb"><i class="bi '+icon(m)+'"></i></span>'+esc(m.name)+'</span></td><td>'+displayType(m)+'</td><td dir="ltr">'+size(m.bytes)+'</td><td>'+action(m)+'</td></tr>').join("");
  $("media-queue").innerHTML=html;$("media-empty").hidden=media.length>0;
  $("media-library").innerHTML=media.map(m=>'<tr><td><span class="media-name"><span class="media-thumb"><i class="bi '+icon(m)+'"></i></span>'+esc(m.name)+'</span></td><td>'+displayType(m)+'</td><td dir="ltr">'+size(m.bytes)+'</td><td>'+action(m)+(m.kind!=="document"?' '+download(m):"")+' <button class="mini-action danger" data-remove-media="'+m.id+'">حذف</button></td></tr>').join("") || '<tr><td colspan="4" class="empty-state">هیچ رسانه‌ای موجود نیست.</td></tr>';
  $("media-count").textContent=fa(media.length)+" رسانه";
}
function renderDestinations(destinations, channels){
  const select=$("dest-channel");
  const old=select.value;
  const current=channels.map(c=>c.id).join(",");
  if(select.dataset.channelIds!==current){
    select.innerHTML=channels.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name)+'</option>').join("");
    select.dataset.channelIds=current;
    select.value=channels.some(c=>c.id===old)?old:(state.channel || "main");
  }
  $("dest-total").textContent=fa(destinations.length)+" مقصد";
  $("destination-list").innerHTML=destinations.map(d=>{
    const status=d.sending?"جریان خروجی فعال":d.enabled?"در انتظار اتصال":"غیرفعال";
    const klass=d.sending?"green":"gray";
    const pace=d.transport?.pace_deficit_seconds, speed=d.transport?.speed;
    const measured=d.sending && Number.isFinite(pace)&&pace>=0;
    const rate=d.transport?.mux_bitrate_kbps, bytes=d.transport?.mux_bytes;
    const sendingInfo=d.sending?'<small class="destination-pacing">سرعت ارسال محلی: '+encoderCell(speed,"x")+
      ' · کسری پیشروی اخیر: '+(measured?encoderCell(pace," ثانیه"):"—")+'</small>'+
      '<small class="destination-pacing">نرخ خروجی محلی: '+(Number.isFinite(rate)&&rate>=0?encoderCell(rate," کیلوبیت/ثانیه"):"—")+
      ' · حجم این اتصال محلی: '+(Number.isSafeInteger(bytes)&&bytes>=0?encoderCell(bytes/1048576," MiB"):"—")+
      ' · پخش مقصد تأیید نشده</small>':"";
    return '<article class="destination-row"><div class="destination-icon"><i class="bi '+(providersIcons[d.platform]||"bi-broadcast")+'"></i></div>'
      +'<div class="destination-info"><strong>'+esc(d.label)+'</strong>'
      +'<span>'+esc(providers[d.platform]||d.platform)+' · '+esc(d.server_host)+' · '+esc(d.channel_id)+'</span>'
      +'<small><span class="dot '+klass+'"></span>'+status+(d.error?' · '+esc(d.error):'')+'</small>'+sendingInfo+'</div>'
      +'<div class="destination-actions"><button class="mini-action" data-toggle-dest="'+esc(d.id)+'" data-next="'+(d.enabled?'false':'true')+'">'+(d.enabled?"غیرفعال کردن":"فعال کردن")+'</button>'
      +'<button class="mini-action" data-rotate-dest="'+esc(d.id)+'">تغییر کلید</button>'
      +'<button class="mini-action danger" data-delete-dest="'+esc(d.id)+'">حذف</button></div></article>';
  }).join("") || '<p class="empty-state">خروجی‌ای ثبت نشده است؛ یک مقصد RTMP اضافه کنید.</p>';
}

// Encoder health is local FFmpeg progress, never remote stream acceptance.
const encoderLabels={
  stopped:"متوقف",starting:"در حال آغاز",healthy:"سالم",slow:"کندتر از پخش زنده",
  stalled:"گزارش متوقف شده", "no-data":"بدون آمار FFmpeg"
};
function encoderCell(value,suffix=""){
  if(value===null || value===undefined || !Number.isFinite(Number(value)))return "—";
  return esc(Number(value).toLocaleString("fa-IR",{maximumFractionDigits:1})+suffix);
}
function renderEncoders(channels){
  const chosen=channels.find(c=>c.id===state.channel)||channels[0];
  const alerts=channels.filter(c=>c.running && ["slow","stalled","no-data"].includes(c.encoder?.state));
  $("encoder-headline").textContent=alerts.length?fa(alerts.length)+" کانال نیازمند بررسی":"وضعیت پردازش روی VPS";
  if(!chosen){
    $("encoder-summary").textContent="هنوز کانالی ساخته نشده است.";
  }else{
    const e=chosen.encoder||{state:chosen.running?"starting":"stopped"};
    const stage=encoderLabels[e.state]||"نامشخص";
    const cls=["healthy","slow","stalled","starting","stopped","no-data"].includes(e.state)?e.state:"starting";
    $("encoder-summary").innerHTML='<div class="encoder-summary-title"><span class="encoder-state '+cls+'">'+esc(stage)+'</span><b>'+esc(chosen.name)+'</b></div>'
      +'<div class="encoder-kpis"><span><small>FPS</small><strong>'+encoderCell(e.fps)+'</strong></span>'
      +'<span><small>سرعت</small><strong>'+encoderCell(e.speed,"x")+'</strong></span>'
      +'<span><small>CPU فرآیند</small><strong>'+encoderCell(e.cpu_percent,"٪")+'</strong></span>'
      +'<span><small>RAM فرآیند</small><strong>'+encoderCell(e.memory_mb," MB")+'</strong></span></div>';
  }
  $("encoder-detail").innerHTML=channels.map(c=>{
    const e=c.encoder||{state:c.running?"starting":"stopped"};
    const cls=["healthy","slow","stalled","starting","stopped","no-data"].includes(e.state)?e.state:"starting";
    return '<tr><td><strong>'+esc(c.name)+'</strong></td>'
      +'<td><span class="encoder-state '+cls+'">'+esc(encoderLabels[e.state]||"نامشخص")+'</span></td>'
      +'<td>'+encoderCell(e.fps)+'</td><td>'+encoderCell(e.speed,"x")+'</td>'
      +'<td>'+encoderCell(e.cpu_percent,"٪")+'</td><td>'+encoderCell(e.memory_mb," MB")+'</td>'
      +'<td>'+encoderCell(e.age_seconds," ثانیه")+'</td></tr>';
  }).join("")||'<tr><td colspan="7">کانالی وجود ندارد.</td></tr>';
}
function renderChannels(channels){
  $("channel-cards").innerHTML=channels.map(c=>'<article class="channel-card"><div class="status-row"><span class="dot '+(c.running?"green":"gray")+'"></span> '+(c.running?"پخش فعال":c.desired?"در حال اتصال":"متوقف")+'</div><h3>'+esc(c.name)+'</h3><div class="channel-id">/live/'+esc(c.id)+'/index.m3u8</div><div class="card-actions"><button class="primary" data-manage="'+esc(c.id)+'"><i class="bi bi-sliders"></i> مدیریت</button>'+ (c.id==="main"?"":'<button class="mini-action danger" data-remove-channel="'+esc(c.id)+'">حذف</button>') +'</div></article>').join("");
}
function renderChart(cpu,ram,record=true){
  if(record){state.chartCPU.push(cpu);state.chartRAM.push(ram);}
  if(state.chartCPU.length>48){state.chartCPU.shift();state.chartRAM.shift();}
  const canvas=$("metric-chart"), box=canvas.getBoundingClientRect();if(!box.width)return;
  const ratio=window.devicePixelRatio||1;canvas.width=Math.round(box.width*ratio);canvas.height=Math.round(145*ratio);
  const ctx=canvas.getContext("2d");ctx.scale(ratio,ratio);const w=box.width,h=145;
  ctx.clearRect(0,0,w,h);ctx.strokeStyle="#273443";ctx.lineWidth=1;
  for(let i=1;i<5;i++){const y=(h-12)*i/5;ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(w,y);ctx.stroke();}
  function line(values,color){ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=2;values.forEach((v,i)=>{const x=(i/Math.max(values.length-1,1))*w;const y=h-10-Math.min(100,Math.max(0,v))*(h-20)/100;if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);});ctx.stroke();}
  line(state.chartCPU,"#0bdaad");line(state.chartRAM,"#ff682b");
}
function displayConnection(connected){
  const status=$("server-status");
  if(status){
    status.textContent=connected?"ارتباط پنل برقرار":"ارتباط پنل قطع شده";
    status.dataset.state=connected?"online":"offline";
  }
}
async function refresh(force=false){
  if(state.refreshPending){
    if(!force)return state.refreshPending;
    await state.refreshPending.catch(()=>{});
    if(!state.csrf)return;
    return refresh();
  }
  const session=state.csrf;
  const pending=(async()=>{
    try{
      const data=await api("/overview");
      if(state.csrf!==session||!session)return;
      state.overview=data;displayConnection(true);
      if(!document.hidden)render();
    }catch(error){if(state.csrf===session&&session)displayConnection(false);throw error;}
  })();
  state.refreshPending=pending;
  try{return await pending;}finally{if(state.refreshPending===pending)state.refreshPending=null;}
}
function scheduleRefresh(){
  clearTimeout(state.timer);state.timer=null;
  if(!state.csrf||document.hidden)return;
  const active=state.overview?.channels.some(c=>c.desired||c.running);
  state.timer=setTimeout(async()=>{
    state.timer=null;
    if(document.hidden||!state.csrf)return;
    try{await refresh();}catch(e){console.error(e);}
    scheduleRefresh();
  },active?5000:15000);
}
function onVisibilityChange(){
  clearTimeout(state.timer);state.timer=null;
  if(document.hidden){
    window.StreamCoreMeter?.stop();
    if(state.playerKey!==null && document.pictureInPictureElement!==$("player"))stopPlayer();
    return;
  }
  if(state.csrf)refresh().catch(e=>console.error(e)).finally(scheduleRefresh);
}
const EVENT_LABELS = Object.freeze({
  "auth.success":"ورود موفق", "auth.failure":"نمونه تلاش ناموفق یا محدودشدهٔ ورود", "auth.logout":"خروج از نشست",
  "channel.create":"ایجاد کانال", "channel.delete":"حذف کانال", "channel.configure":"ذخیرهٔ منبع پخش",
  "channel.start":"پذیرش فرمان شروع پخش", "channel.stop":"پذیرش فرمان توقف پخش",
  "schedule.save":"ذخیرهٔ زمان‌بندی", "schedule.cancel":"لغو زمان‌بندی", "schedule.start":"شروع بازهٔ زمان‌بندی",
  "schedule.stop":"پایان بازهٔ زمان‌بندی", "schedule.missed":"رد شدن بازهٔ ازدست‌رفته",
  "schedule.invalid":"لغو زمان‌بندی نامعتبر",
  "scene.apply":"اعمال صحنه", "scene.library.save":"ذخیرهٔ صحنه در کتابخانه", "scene.library.delete":"حذف صحنه از کتابخانه",
  "viewer.configure":"تغییر دسترسی پخش", "viewer.invite.create":"ایجاد دعوت‌نامه", "viewer.invite.revoke":"لغو دعوت‌نامه",
  "ingest.rotate":"تولید کلید ورودی", "ingest.revoke":"لغو کلید ورودی",
  "recording.start":"پذیرش فرمان ضبط", "recording.stop":"پذیرش فرمان توقف ضبط", "recording.delete":"حذف ضبط",
  "replay.start":"فعال‌سازی بافر بازپخش", "replay.stop":"توقف بافر بازپخش", "replay.save":"ذخیرهٔ بازپخش",
  "media.upload":"بارگذاری رسانه", "media.delete":"حذف رسانه",
  "destination.create":"ایجاد مقصد پخش", "destination.configure":"ویرایش مقصد پخش", "destination.delete":"حذف مقصد پخش"
});
let eventEpoch=0,eventBefore=null;
function resetEvents(){
  eventEpoch++;eventBefore=null;
  $("events-list").replaceChildren();
  $("events-older").disabled=true;
  $("events-refresh").disabled=false;
  $("events-status").textContent="برای مشاهده، آخرین رویدادها را دریافت کنید.";
}
async function loadEventLog(older=false){
  if(state.page!=="system"||!state.csrf||older&&!eventBefore)return;
  const epoch=++eventEpoch,session=state.csrf;
  const cursor=older?eventBefore:null;
  $("events-refresh").disabled=true;$("events-older").disabled=true;
  $("events-status").textContent="در حال دریافت…";
  try{
    const data=await api("/events?limit=100"+(cursor?"&before="+encodeURIComponent(cursor):""));
    if(epoch!==eventEpoch||state.csrf!==session||state.page!=="system")return;
    $("events-list").replaceChildren();
    for(const row of data.events||[]){
      const tr=document.createElement("tr"),timeCell=document.createElement("td"),label=document.createElement("td");
      timeCell.textContent=new Date(row.timestamp*1000).toLocaleString("fa-IR");
      label.textContent=Object.hasOwn(EVENT_LABELS,row.code)?EVENT_LABELS[row.code]:"رویداد";
      tr.append(timeCell,label);$("events-list").append(tr);
    }
    eventBefore=Number.isSafeInteger(data.next_before)?data.next_before:null;
    $("events-status").textContent=data.events?.length
      ? fa(data.events.length)+" رویداد · حداکثر "+fa(data.max_rows)+" رویداد / "+fa(data.retention_days)+" روز"
      : "رویدادی برای نمایش وجود ندارد.";
  }catch(_){
    if(epoch!==eventEpoch||state.csrf!==session||state.page!=="system")return;
    $("events-status").textContent="دریافت تاریخچه ممکن نشد. دوباره تلاش کنید.";
  }finally{
    if(epoch===eventEpoch&&state.csrf===session&&state.page==="system"){
      $("events-refresh").disabled=false;$("events-older").disabled=!eventBefore;
    }
  }
}

function page(pageName){clearIngestKey();clearViewerLink();
  if(state.page==="system"&&pageName!=="system")resetEvents();
  if(pageName!==state.page && state.playerKey!==null)stopPlayer();
  if(pageName!=="scene")state.studioMonitor=false;
  const changed=state.page!==pageName;
  state.page=pageName;
  document.querySelectorAll("[data-view]").forEach(el=>el.hidden=el.dataset.view!==pageName);
  document.querySelectorAll("[data-page]").forEach(el=>{const active=el.dataset.page===pageName;el.classList.toggle("active",active);if(active)el.setAttribute?.("aria-current","page");else el.removeAttribute?.("aria-current");});
  $("page-heading").textContent=({dashboard:"داشبورد استریم",channels:"کانال‌ها",media:"کتابخانه رسانه",scene:"استودیو صحنه",system:"وضعیت سیستم",destinations:"پخش چندمقصدی",recordings:"کتابخانهٔ ضبط‌ها"})[pageName];
  $("app").classList.remove("menu-open");
  if(changed)window.scrollTo?.(0,0);
  if(pageName==="dashboard" && state.overview)render();
  else renderProgramMonitor();
  if(pageName==="scene")window.StreamCoreScene?.open(state.channel);
  if(pageName==="recordings"&&state.overview)renderRecordingLibrary(state.overview.recording);
  if(pageName==="system")loadEventLog();
}
async function action(path,opts){try{await api(path,opts);await refresh(true);return true;}catch(e){toast(e.message);return false;}}
function json(data){return JSON.stringify(data);}
async function selectMedia(name){if(!name)return;const ok=await action("/channels/"+state.channel+"/configure",{method:"POST",body:json({mode:"file",file:name})});if(ok){state.sourceDraft=null;toast("منبع ذخیره شد؛ برای اجرا شروع پخش را بزنید.");page("dashboard");}}
function setup(){
  window.StreamCoreMeter?.setup();
  $("events-refresh").addEventListener("click",()=>loadEventLog());
  $("events-older").addEventListener("click",()=>loadEventLog(true));
  $("login-form").addEventListener("submit",login);
  $("logout").addEventListener("click",async()=>{try{await api("/logout",{method:"POST"});}finally{showLogin();}});
  document.querySelectorAll("[data-page]").forEach(el=>el.addEventListener("click",()=>page(el.dataset.page)));
  document.querySelectorAll("[data-goto]").forEach(el=>el.addEventListener("click",()=>page(el.dataset.goto)));
  $("scene-monitor-program")?.addEventListener("click",()=>{state.studioMonitor=!state.studioMonitor;renderProgramMonitor();});
  $("menu-toggle").addEventListener("click",()=>$("app").classList.toggle("menu-open"));
  $("channel-select").addEventListener("change",(e)=>{clearIngestKey();clearViewerLink();state.channel=e.target.value;state.sourceDraft=null;render();});
  $("source-select").addEventListener("change",()=>{
    state.sourceDraft=sourceDraft();
    renderSource(currentChannel(),state.overview?.media||[]);
  });
  $("ingest-rotate").addEventListener("click",async()=>{
    const channel=state.channel;
    if(currentChannel()?.ingest_key && !confirm("کلید قبلی نامعتبر و ورودی فعلی قطع می‌شود. کلید تازه بسازیم؟"))return;
    clearIngestKey();$("ingest-rotate").disabled=true;
    try{
      const data=await api("/channels/"+channel+"/ingest/key",{method:"POST"});
      await refresh(true);
      if(state.channel===channel && state.page==="dashboard" && state.csrf && !$("ingest-editor").hidden){
        $("ingest-key").value=data.stream_key;$("ingest-secret").hidden=false;
        clearIngestKey.timer=setTimeout(clearIngestKey,120000);
        toast("کلید جدید فقط برای دو دقیقه نمایش داده می‌شود.");
      }
    }catch(e){toast(e.message);}finally{$("ingest-rotate").disabled=false;}
  });
  $("ingest-copy").addEventListener("click",async()=>{try{await navigator.clipboard.writeText($("ingest-key").value);toast("کلید کپی شد؛ خصوصی نگه دارید.");}catch(_){$("ingest-key").select();}});
  $("ingest-hide").addEventListener("click",clearIngestKey);
  $("ingest-revoke").addEventListener("click",async()=>{
    if(!confirm("کلید فعلی لغو و ورودی زنده متوقف شود؟"))return;
    clearIngestKey();
    if(await action("/channels/"+state.channel+"/ingest/key",{method:"DELETE"}))toast("کلید لغو شد.");
  });
  $("media-select").addEventListener("change",()=>{state.sourceDraft=sourceDraft();});
  $("playlist-add").addEventListener("click",()=>{
    const draft=sourceDraft(),file=$("playlist-media").value;
    if(file && draft.playlist.length<32){draft.playlist.push(file);draft.clear_playlist=false;state.sourceDraft=draft;renderSource(currentChannel(),state.overview?.media||[]);}
  });
  $("playlist-items").addEventListener("click",event=>{
    const button=event.target.closest("[data-queue]");if(!button||button.disabled)return;
    const draft=sourceDraft(),i=Number(button.dataset.index),op=button.dataset.queue;
    if(!Number.isInteger(i)||i<0||i>=draft.playlist.length)return;
    if(op==="remove")draft.playlist.splice(i,1);
    else {const j=op==="up"?i-1:i+1;if(j<0||j>=draft.playlist.length)return;[draft.playlist[i],draft.playlist[j]]=[draft.playlist[j],draft.playlist[i]];}
    state.sourceDraft=draft;renderSource(currentChannel(),state.overview?.media||[]);
  });
  $("playlist-clear").addEventListener("click",()=>{
    const draft=sourceDraft();draft.playlist=[];draft.mode="test";draft.clear_playlist=true;
    state.sourceDraft=draft;renderSource(currentChannel(),state.overview?.media||[]);
    toast("صف در پیش‌نویس پاک شد؛ برای اعمال، منبع را ذخیره کنید.");
  });
  document.addEventListener("visibilitychange",onVisibilityChange);
  $("schedule-mode").addEventListener("change",scheduleMode);
  $("schedule-form").addEventListener("submit",async event=>{
    event.preventDefault();
    if($("schedule-mode").value==="weekly"){
      const weekdays=[...document.querySelectorAll('[name="schedule-day"]:checked')].map(input=>Number(input.value));
      if(!weekdays.length){toast("حداقل یک روز را انتخاب کنید.");return;}
      const channel=state.channel;
      $("schedule-save").disabled=true;
      const body={weekdays,local_time:$("schedule-time").value,timezone:$("schedule-zone").value.trim(),duration_minutes:Number($("schedule-duration").value)};
      const ok=await action("/channels/"+channel+"/schedule/weekly",{method:"PUT",body:json(body)});
      if(state.channel===channel){renderSchedule(currentChannel());if(ok)toast("برنامهٔ هفتگی ثبت شد.");}
      return;
    }
    const start=Math.floor(new Date($("schedule-start").value).getTime()/1000);
    const end=Math.floor(new Date($("schedule-end").value).getTime()/1000);
    if(!Number.isFinite(start)||!Number.isFinite(end)||localDateValue(start)!==$("schedule-start").value||localDateValue(end)!==$("schedule-end").value||start<=Date.now()/1000||end<=start){toast("بازهٔ زمانی معتبر در آینده انتخاب کنید.");return;}
    const channel=state.channel;
    $("schedule-save").disabled=true;
    const ok=await action("/channels/"+channel+"/schedule",{method:"PUT",body:json({start_at:start,end_at:end})});
    if(state.channel===channel){renderSchedule(currentChannel());if(ok)toast("زمان‌بندی پخش ثبت شد.");}
  });
  $("schedule-cancel").addEventListener("click",async()=>{
    $("schedule-cancel").disabled=true;
    const ok=await action("/channels/"+state.channel+"/schedule",{method:"DELETE"});
    renderSchedule(currentChannel());if(ok)toast("برنامهٔ پخش لغو شد.");
  });
  for(const operation of ["start","stop"]){
    $("recording-"+operation).addEventListener("click",async()=>{
      const channel=state.channel;
      $("recording-start").disabled=true;$("recording-stop").disabled=true;
      const ok=await action("/channels/"+channel+"/recording/"+operation,{method:"POST"});
      if(state.overview)renderRecording(currentChannel(),state.overview.recording);
      if(ok)toast(operation==="start"?"درخواست ضبط ثبت شد.":"ضبط پایان یافت؛ وضعیت فایل را در کتابخانه بررسی کنید.");
    });
  }
  for(const operation of ["start","save","stop"]){
    $("replay-"+operation).addEventListener("click",async()=>{
      if(state.replayBusy)return;
      const channel=state.channel;state.replayBusy=true;
      for(const op of ["start","save","stop"])$("replay-"+op).disabled=true;
      try{
        const ok=await action("/channels/"+channel+"/replay/"+operation,{method:"POST"});
        if(ok)toast({start:"بافر بازپخش فعال شد.",save:"بازپخش در کتابخانهٔ ضبط‌ها ذخیره شد.",stop:"بافر موقت پاک شد."}[operation]);
      }finally{
        state.replayBusy=false;if(state.overview)renderRecording(currentChannel(),state.overview.recording);
      }
    });
  }
  $("start-channel").addEventListener("click",()=>action("/channels/"+state.channel+"/start",{method:"POST"}));
  $("stop-channel").addEventListener("click",()=>action("/channels/"+state.channel+"/stop",{method:"POST"}));
  $("save-source").addEventListener("click",async()=>{
    const mode=$("source-select").value,file=$("media-select").value;
    if(mode==="scene"){page("scene");return;}
    if(mode==="file"&&!file){toast("ابتدا یک فایل ویدئویی انتخاب کنید.");return;}
    const draft=sourceDraft();
    if(mode==="playlist"&&!draft.playlist.length){toast("ابتدا حداقل یک ویدئو به صف اضافه کنید.");return;}
    const channel=state.channel;
    $("save-source").disabled=true;
    const ok=await action("/channels/"+channel+"/configure",{method:"POST",body:json({mode,file:mode==="file"?file:null,playlist:mode==="playlist"?draft.playlist:[],clear_playlist:draft.clear_playlist})});
    $("save-source").disabled=false;
    if(state.channel!==channel)return;
    if(ok){state.sourceDraft=null;render();toast("منبع کانال ثبت شد؛ در صورت نیاز پخش را دوباره شروع کنید.");}
  });
  $("viewer-toggle").addEventListener("click",async()=>{
    const channel=state.channel,privateMode=!currentChannel()?.viewer?.private;
    if(!confirm(privateMode?"تماشای عمومی این کانال متوقف می‌شود. فعال شود؟":"با عمومی‌کردن، همهٔ دعوت‌های قبلی لغو می‌شوند و هرکس لینک داشته باشد می‌تواند تماشا کند. ادامه؟"))return;
    clearViewerLink();$("viewer-toggle").disabled=true;
    try{if(await action("/channels/"+channel+"/viewer",{method:"PUT",body:json({private:privateMode})}))toast("سیاست دسترسی تغییر کرد.");}
    finally{$("viewer-toggle").disabled=false;}
  });
  $("viewer-invite").addEventListener("click",async()=>{
    const channel=state.channel;clearViewerLink();$("viewer-invite").disabled=true;
    try{
      const data=await api("/channels/"+channel+"/viewer/invite",{method:"POST",body:json({duration:Number($("viewer-duration").value)})});
      await refresh(true);
      if(state.channel===channel&&state.page==="dashboard"&&state.csrf&&!$("viewer-private").hidden){
        $("viewer-link").value=location.origin+"/watch/"+channel+"#"+data.token;
        $("viewer-secret").hidden=false;clearViewerLink.timer=setTimeout(clearViewerLink,120000);
      }
    }catch(error){toast(error.message);}finally{$("viewer-invite").disabled=(currentChannel()?.viewer?.invites||[]).length>=16;}
  });
  $("viewer-copy").addEventListener("click",async()=>{try{await navigator.clipboard.writeText($("viewer-link").value);toast("لینک دعوت کپی شد.");}catch(_){$("viewer-link").select();}});
  $("viewer-hide").addEventListener("click",clearViewerLink);
  $("viewer-invites").addEventListener("click",async event=>{
    const button=event.target.closest("[data-revoke-invite]");if(!button||!confirm("این دعوت و نشست‌های آن لغو شوند؟"))return;
    clearViewerLink();
    if(await action("/channels/"+state.channel+"/viewer/invite/"+button.dataset.revokeInvite,{method:"DELETE"}))toast("دعوت لغو شد.");
  });
  $("copy-hls").addEventListener("click",async()=>{try{await navigator.clipboard.writeText($("hls-url").textContent);toast("لینک HLS کپی شد.");}catch(_){toast("کپی در این مرورگر مجاز نیست؛ لینک را دستی انتخاب کنید.");}});
  $("create-channel").addEventListener("click",openModal);document.querySelectorAll("[data-create]").forEach(el=>el.addEventListener("click",openModal));
  $("modal-close").addEventListener("click",closeModal);$("modal").addEventListener("click",e=>{if(e.target===$("modal"))closeModal();});
  $("channel-form").addEventListener("submit",async(e)=>{e.preventDefault();const id=$("new-channel-id").value.trim(),name=$("new-channel-name").value.trim();const ok=await action("/channels",{method:"POST",body:json({id,name})});if(ok){clearIngestKey();state.channel=id;state.sourceDraft=null;closeModal();page("dashboard");await refresh(true);toast("کانال ساخته شد.");}});
  $("destination-form").addEventListener("submit",async(e)=>{
    e.preventDefault();
    const body={channel_id:$("dest-channel").value,platform:$("dest-platform").value,label:$("dest-label").value.trim(),
      server_url:$("dest-server").value.trim(),stream_key:$("dest-key").value,enabled:false};
    $("dest-submit").disabled=true;
    try{await api("/destinations",{method:"POST",body:json(body)});$("destination-form").reset();await refresh(true);toast("مقصد با موفقیت ذخیره شد؛ اکنون می‌توانید آن را فعال کنید.");}
    catch(err){toast(err.message);}finally{$("dest-submit").disabled=false;}
  });
  $("upload-form").addEventListener("submit",async(e)=>{
    e.preventDefault();
    if(state.uploadRequest)return;
    const file=$("media-file").files[0];if(!file)return;
    const isImage=/\.(png|jpe?g|webp)$/i.test(file.name);
    const isAudio=/\.(mp3|wav|m4a|aac|ogg|opus|flac)$/i.test(file.name);
    const maxMB=isImage?(state.overview?.limits?.max_image_mb||12):isAudio?(state.overview?.limits?.max_audio_mb||128):(state.overview?.limits?.max_upload_mb||1024);
    if(!file.size || file.size>maxMB*1024*1024){
      const message=!file.size?"فایل انتخاب‌شده خالی است.":"حداکثر حجم مجاز "+fa(maxMB)+" مگابایت است.";
      $("upload-result").textContent=message;toast(message);return;
    }
    $("upload-btn").disabled=true;
    $("upload-progress-wrap").hidden=false;
    $("upload-progress").value=0;
    $("upload-percent").textContent="۰٪";
    $("upload-phase").textContent="در حال ارسال فایل به VPS";
    $("upload-result").textContent="لطفاً تا پایان انتقال این صفحه را باز نگه دارید.";
    try{
      const result=await uploadMediaFile(file);
      $("upload-result").textContent="فایل با موفقیت ذخیره و بررسی شد: "+result.name;
      $("media-file").value="";
      await refresh(true);toast("رسانه اضافه شد.");
    }catch(err){
      $("upload-result").textContent=err.message;
      toast(err.message);
    }finally{
      state.uploadRequest=null;
      $("upload-btn").disabled=false;
      $("upload-progress-wrap").hidden=true;
    }
  });
  $("upload-cancel").addEventListener("click",()=>state.uploadRequest?.abort());
  document.addEventListener("click",async(e)=>{
    const recordingDelete=e.target.closest("[data-delete-recording]");
    if(recordingDelete){if(confirm("این فایل ضبط‌شده از سرور حذف شود؟"))await action("/recordings/"+recordingDelete.dataset.deleteRecording,{method:"DELETE"});return;}
    const destToggle=e.target.closest("[data-toggle-dest]");
    if(destToggle){await action("/destinations/"+destToggle.dataset.toggleDest,{method:"PATCH",body:json({enabled:destToggle.dataset.next==="true"})});return;}
    const destDelete=e.target.closest("[data-delete-dest]");
    if(destDelete){if(confirm("این خروجی و کلید ذخیره‌شده آن حذف شوند؟"))await action("/destinations/"+destDelete.dataset.deleteDest,{method:"DELETE"});return;}
    const destRotate=e.target.closest("[data-rotate-dest]");
    if(destRotate){const key=prompt("کلید جدید استریم را وارد کنید (کلید ذخیره‌شده هرگز نمایش داده نمی‌شود):");
      if(key)await action("/destinations/"+destRotate.dataset.rotateDest,{method:"PATCH",body:json({stream_key:key})});return;}
    const music=e.target.closest("[data-go-music]");if(music){page("scene");$("scene-audio").open=true;return;}
    const scene=e.target.closest("[data-go-scene]");if(scene){page("scene");return;}
    const use=e.target.closest("[data-use]");if(use){await selectMedia(use.dataset.use);return;}
    const manage=e.target.closest("[data-manage]");if(manage){state.channel=manage.dataset.manage;state.sourceDraft=null;page("dashboard");render();return;}
    const rm=e.target.closest("[data-remove-media]");if(rm){if(confirm("فایل ویدئویی از سرور حذف شود؟"))await action("/media/"+rm.dataset.removeMedia,{method:"DELETE"});return;}
    const rmch=e.target.closest("[data-remove-channel]");if(rmch){if(confirm("کانال حذف شود؟"))await action("/channels/"+rmch.dataset.removeChannel,{method:"DELETE"});return;}
  });
  window.addEventListener("resize",()=>{if(state.overview)renderChart(state.overview.system.cpu,state.overview.system.ram,false);});
}
function openModal(){$("modal").hidden=false;$("new-channel-name").focus();}
function closeModal(){$("modal").hidden=true;$("channel-form").reset();}
setup();bootstrap();
window.addEventListener("DOMContentLoaded",()=>window.StreamCoreScene?.init({api,state,toast,page,monitor:renderProgramMonitor}));
