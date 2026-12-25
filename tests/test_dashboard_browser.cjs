"use strict";
const {test,before,after}=require("node:test");
const assert=require("node:assert/strict");
const {chromium}=require("playwright");
const {spawn}=require("node:child_process");
const net=require("node:net");
let browser,server,url,serverLog="";
before(async()=>{
 const port=await new Promise(resolve=>{const s=net.createServer();s.listen(0,"127.0.0.1",()=>{const p=s.address().port;s.close(()=>resolve(p));});});
 url="http://127.0.0.1:"+port;server=spawn(process.env.PYTHON||"python",["tests/scene_browser_server.py",String(port)]);
 server.stderr.on("data",d=>serverLog+=d);
 for(let i=0;i<300;i++){if(server.exitCode!==null)throw Error(serverLog);try{if((await fetch(url+"/health")).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));if(i===299)throw Error("Fixture did not become healthy: "+serverLog);}
 browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
});
after(async()=>{await browser?.close();server?.kill();});
for(const width of [390,1440])test("responsive control desk "+width,async()=>{
 const context=await browser.newContext({viewport:{width,height:900},isMobile:width<600,hasTouch:width<600});
 const page=await context.newPage();const errors=[];
 page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.route("**/favicon.ico",route=>route.fulfill({status:204}));
 await page.goto(url);await page.locator("#login-page").waitFor({state:"visible"});
 if(process.env.DASHBOARD_SCREENSHOT_DIR&&width===390)await page.screenshot({path:process.env.DASHBOARD_SCREENSHOT_DIR+"/login-mobile.png"});
 await page.locator("#username").fill("browseradmin");await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 if(process.env.DASHBOARD_SCREENSHOT_DIR)await page.screenshot({path:process.env.DASHBOARD_SCREENSHOT_DIR+"/dashboard-"+width+".png",fullPage:true});
 assert.equal(await page.locator("#source-select").inputValue(),"test");
 await page.locator("#source-select").selectOption("file");await page.locator("#media-select").selectOption("black.mp4");
 // A real fresh status request should not overwrite an unsaved draft.
 const statusResponse=page.waitForResponse(r=>r.url().endsWith("/api/overview"));
 await page.evaluate(()=>document.dispatchEvent(new Event("visibilitychange")));
 await statusResponse;
 assert.equal(await page.locator("#source-select").inputValue(),"file");
 assert.equal(await page.locator("#media-select").inputValue(),"black.mp4");
 for(const view of ["channels","media","destinations","scene","recordings","system","dashboard"]){
   if(width<600)await page.locator("#menu-toggle").click();
   await page.locator('[data-page="'+view+'"]').click();
   await page.locator('[data-view="'+view+'"]').waitFor({state:"visible"});
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true,"document overflow on "+view);
 }
 assert.deepEqual(errors,[]);
 await context.close();
});

test("named scenes persist and load into draft without changing program",async()=>{
 const context=await browser.newContext({viewport:{width:1440,height:900}});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 const waitScene=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene"));
 await page.locator('[data-page="scene"]').click();await waitScene;
 await page.locator("#scene-library summary").click({timeout:1500});
 await page.locator("#scene-output-settings summary").click();
 await page.locator("#scene-output-profile").selectOption("economy");
 await page.locator("#scene-canvas-preset").selectOption("portrait");
 await page.locator("#scene-library-name").fill("آغاز برنامه");
 await page.locator("#scene-library-create").click();
 await page.locator("#scene-library-select option").filter({hasText:"آغاز برنامه"}).waitFor({state:"attached"});
 await page.locator("#scene-canvas-preset").selectOption("landscape");
 await page.locator("#scene-output-profile").selectOption("server");
 await page.locator("#scene-library-load").click();
 await page.waitForFunction(()=>document.querySelector("#scene-canvas-preset").value==="portrait");
 assert.equal(await page.locator("#scene-draft-indicator").isVisible(),true);
 assert.equal(await page.locator("#scene-output-profile").inputValue(),"economy");
 const program=await page.evaluate(async()=>await (await fetch("/api/channels/main/scene")).json());
 assert.equal(program.canvas_preset,"landscape");assert.equal(program.output_profile,"server");
 await page.locator("#scene-undo").click();
 assert.equal(await page.locator("#scene-canvas-preset").inputValue(),"landscape");
 assert.equal(await page.locator("#scene-output-profile").inputValue(),"server");
 await page.locator("#scene-library-name").fill("پایان برنامه");
 await page.locator("#scene-library-update").click();
 await page.locator("#scene-library-select option").filter({hasText:"پایان برنامه"}).waitFor({state:"attached"});
 page.once("dialog", dialog=>dialog.accept());
 await page.locator("#scene-library-delete").click();
 await page.waitForFunction(()=>document.querySelector("#scene-library-select").options.length===1);
 // Duplicating a source copies its properties but keeps an independent ID and undo.
 await page.locator("#scene-add-text").click();
 await page.locator("#scene-text-input").fill("Test caption");
 await page.locator("#scene-duplicate-selected").click({timeout:1500});
 assert.equal(await page.locator("#scene-layer-list [data-select-layer]").count(),2);
 assert.equal(await page.locator("#scene-text-input").inputValue(),"Test caption");
 const ids=await page.locator("#scene-layer-list [data-select-layer]").evaluateAll(rows=>rows.map(r=>r.dataset.selectLayer));
 assert.equal(new Set(ids).size,2);
 await page.locator("#scene-undo").click();
 assert.equal(await page.locator("#scene-layer-list [data-select-layer]").count(),1);
 assert.deepEqual(errors,[]);
 await context.close();
});

test("audio mixer controls persist with the selected scene",async()=>{
 const context=await browser.newContext({viewport:{width:1440,height:900}});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 const waitScene=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene"));
 await page.locator('[data-page="scene"]').click();await waitScene;
 await page.locator("#scene-output-settings summary").click();
 await page.locator("#scene-output-profile").selectOption("balanced");
 await page.locator("#scene-audio summary").click({timeout:1500});
 await page.locator("#scene-music-file").selectOption("tone.mp3");
 await page.locator("#scene-music-gain").fill("-9");
 await page.locator("#scene-music-gain").press("Tab");
 assert.equal(await page.locator("#scene-media option[value='tone.mp3']").count(),0);
 await page.locator("#scene-audio-base-enabled").uncheck();
 await page.locator("#scene-audio-base-gain").fill("-10");
 await page.locator("#scene-audio-base-gain").press("Tab");
 await page.locator("#scene-media").selectOption("black.mp4");
 await page.locator("#scene-add").click();
 await page.locator("#scene-audio-layer-enabled").check();
 await page.locator("#scene-audio-layer-gain").fill("-4");
 await page.locator("#scene-audio-layer-gain").press("Tab");
 // Media filters use the same draft history and persist with audio.
 await page.locator("#scene-media-filters summary").click();
 await page.locator("#scene-filter-saturation").fill("0");
 await page.locator("#scene-filter-saturation").press("Tab");
 await page.locator("#scene-filter-flip_h").check();
 assert.equal(await page.locator(".scene-item.selected img").evaluate(e=>e.style.transform),"scale(-1, 1)");
 await page.locator("#scene-filter-reset").click();
 assert.equal(await page.locator("#scene-filter-saturation").inputValue(),"100");
 await page.locator("#scene-undo").click();
 assert.equal(await page.locator("#scene-filter-saturation").inputValue(),"0");
 assert.equal(await page.locator("#scene-filter-flip_h").isChecked(),true);
 // Crop source axes before rotation. The selection box must remain stationary.
 const layerBounds=()=>page.locator(".scene-item.selected").boundingBox();
 const beforeTransform=await layerBounds();
 const geometry=()=>page.locator(".scene-item.selected").evaluate(e=>[e.style.left,e.style.top,e.style.width,e.style.height]);
 const beforeGeometry=await geometry();
 await page.locator("#scene-source-transform summary").click();
 await page.locator("#scene-source-crop_top").fill("25");
 await page.locator("#scene-source-crop_top").press("Tab");
 await page.locator("#scene-source-rotation").selectOption("90");
 await page.locator(".scene-crop-window[data-ready=true]").waitFor();
 const afterTransform=await layerBounds();
 assert.deepEqual(await geometry(),beforeGeometry);
 for(const k of ["width","height"])assert.ok(Math.abs(beforeTransform[k]-afterTransform[k])<1);
 const inner=await page.locator(".scene-media-transform").boundingBox();
 assert.ok(Math.abs(inner.width-afterTransform.width)<2 && Math.abs(inner.height-afterTransform.height)<2);
 const crop=await page.locator(".scene-crop-window").boundingBox();
 assert.ok(Math.abs(crop.width/crop.height-9/16)<0.03,"rotated cropped aspect");
 // Resizing uses the same fixed outer box; rotated inner axes follow container size.
 await page.locator("#scene-w").fill("45");
 await page.locator("#scene-w").press("Tab");
 await page.locator(".scene-crop-window[data-ready=true]").waitFor();
 const resized=await layerBounds(),innerResized=await page.locator(".scene-media-transform").boundingBox();
 assert.ok(Math.abs(innerResized.width-resized.width)<2 && Math.abs(innerResized.height-resized.height)<2);
 await page.locator("#scene-undo").click();
 assert.deepEqual(await geometry(),beforeGeometry);
 await page.locator("#scene-fit-selected").click();
 await page.waitForFunction(()=>Number(document.querySelector("#scene-h").value)===100);
 assert.ok(Math.abs(Number(await page.locator("#scene-w").inputValue())-31.6)<0.2);
 await page.locator("#scene-undo").click();
 assert.deepEqual(await geometry(),beforeGeometry);
 await page.locator("#scene-source-reset").click();
 assert.equal(await page.locator("#scene-source-rotation").inputValue(),"0");
 await page.locator("#scene-undo").click();
 assert.equal(await page.locator("#scene-source-rotation").inputValue(),"90");
 assert.equal(await page.locator("#scene-source-crop_top").inputValue(),"25");
 const saved=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene")&&r.request().method()==="PUT");
 await page.locator("#scene-save").click();
 const response=await saved;assert.equal(response.status(),200);
 const scene=(await response.json()).scene;
 assert.equal(scene.output_profile,"balanced");assert.equal(scene.audio_base_enabled,false);assert.equal(scene.audio_base_gain_db,-10);
 assert.deepEqual(scene.music,{file:"tone.mp3",enabled:true,gain_db:-9});
 assert.equal(scene.layers[0].audio_enabled,true);assert.equal(scene.layers[0].audio_gain_db,-4);
 assert.equal(scene.layers[0].saturation,0);assert.equal(scene.layers[0].flip_h,true);
 assert.equal(scene.layers[0].rotation,90);assert.equal(scene.layers[0].crop_top,25);
 assert.deepEqual(errors,[]);
 await context.close();
});

test("playlist reorder, save, refresh persistence and explicit clear on mobile",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},isMobile:true,hasTouch:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 const a="a".repeat(32)+".mp4",b="b".repeat(32)+".mp4";
 await page.locator("#source-select").selectOption("playlist");
 await page.locator("#playlist-media").selectOption(a);await page.locator("#playlist-add").click();
 await page.locator("#playlist-media").selectOption(b);await page.locator("#playlist-add").click();
 await page.locator('#playlist-items [data-queue="up"][data-index="1"]').click();
 assert.deepEqual(await page.locator("#playlist-items li > span").allTextContents(),["B","A"]);
 const refreshed=page.waitForResponse(r=>r.url().endsWith("/api/overview"));
 await page.evaluate(()=>document.dispatchEvent(new Event("visibilitychange")));await refreshed;
 assert.deepEqual(await page.locator("#playlist-items li > span").allTextContents(),["B","A"]);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 const saved=page.waitForResponse(r=>r.url().endsWith("/configure")&&r.request().method()==="POST");
 await page.locator("#save-source").click();assert.equal((await saved).status(),200);
 await page.reload();await page.locator("#server-status[data-state=online]").waitFor();
 assert.equal(await page.locator("#source-select").inputValue(),"playlist");
 assert.deepEqual(await page.locator("#playlist-items li > span").allTextContents(),["B","A"]);
 await page.locator("#playlist-clear").click();
 assert.equal(await page.locator("#source-select").inputValue(),"test");
 const cleared=page.waitForResponse(r=>r.url().endsWith("/configure")&&r.request().method()==="POST");
 await page.locator("#save-source").click();assert.equal((await cleared).status(),200);
 const result=await page.evaluate(async()=>await (await fetch("/api/overview")).json());
 assert.deepEqual(result.channels.find(c=>c.id==="main").playlist,[]);
 assert.deepEqual(errors,[]);await context.close();
});

test("schedule saves local date/time and persists after reload, cancels cleanly",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},timezoneId:"Asia/Tehran"});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#schedule-editor summary").click();
 const dates=await page.evaluate(()=>{
   function local(d){return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);}
   const start=new Date(Date.now()+3600000),end=new Date(Date.now()+7200000);
   return [local(start),local(end),Math.floor(new Date(local(start)).getTime()/1000)];
 });
 await page.locator("#schedule-start").fill(dates[0]);await page.locator("#schedule-end").fill(dates[1]);
 const refreshed=page.waitForResponse(r=>r.url().endsWith("/api/overview"));
 await page.evaluate(()=>document.dispatchEvent(new Event("visibilitychange")));await refreshed;
 assert.equal(await page.locator("#schedule-start").inputValue(),dates[0]);
 const saved=page.waitForResponse(r=>r.url().endsWith("/schedule")&&r.request().method()==="PUT");
 await page.locator("#schedule-save").click();const response=await saved;assert.equal(response.status(),200);
 assert.equal((await response.json()).schedule.start_at,dates[2]);
 await page.reload();await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#schedule-editor summary").click();
 assert.equal(await page.locator("#schedule-start").inputValue(),dates[0]);
 assert.equal(await page.locator("#schedule-cancel").isEnabled(),true);
 // Cancel disables its button before the DELETE and overview refresh finish.
 // Exercise slow refresh and await the actual rendered state, not the busy button.
 await page.route("**/api/overview",async route=>{
  await new Promise(resolve=>setTimeout(resolve,300));
  await route.continue();
 });
 const cancelled=page.waitForResponse(r=>r.url().endsWith("/schedule")&&r.request().method()==="DELETE");
 await page.locator("#schedule-cancel").click();assert.equal((await cancelled).status(),200);
 await page.waitForFunction(()=>document.querySelector("#schedule-status").textContent.includes("لغو شده"));
 assert.equal(await page.locator("#schedule-cancel").isDisabled(),true);
 await page.reload();await page.locator("#server-status[data-state=online]").waitFor();
 await page.waitForFunction(()=>document.querySelector("#schedule-status").textContent.includes("لغو شده"));
 assert.equal(await page.locator("#schedule-cancel").isDisabled(),true);
 assert.deepEqual(errors,[]);await context.close();
});

test("private recording workflow uses actual FFmpeg remux and authenticated download",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},acceptDownloads:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.route("**/live/**",route=>route.fulfill({status:404}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#channel-select").selectOption("record-test");
 const started=page.waitForResponse(r=>r.url().endsWith("/recording/start")&&r.request().method()==="POST");
 await page.locator("#recording-start").click();assert.equal((await started).status(),201);
 await page.locator("#recording-stop").waitFor({state:"visible"});
 // The local fixture's muxer is allowed to write frames before stop.
 await page.waitForTimeout(1400);
 const stopped=page.waitForResponse(r=>r.url().endsWith("/recording/stop")&&r.request().method()==="POST");
 await page.locator("#recording-stop").click();assert.equal((await stopped).status(),200);
 await page.locator('[data-goto="recordings"]').click();
 await page.locator("#recording-library .recording-row").waitFor();
 const link=page.locator("#recording-library a[download]");
 const downloadPromise=page.waitForEvent("download");await link.click();
 const download=await downloadPromise;assert.match(download.suggestedFilename(),/^record-test-\d+\.mkv$/);
 const file=await download.path();const bytes=require("node:fs").readFileSync(file);
 assert.equal(bytes.subarray(0,4).toString("hex"),"1a45dfa3");
 page.once("dialog",dialog=>dialog.accept());
 const deleted=page.waitForResponse(r=>r.url().includes("/api/recordings/")&&r.request().method()==="DELETE");
 await page.locator("[data-delete-recording]").click();assert.equal((await deleted).status(),200);
 await page.locator("#recording-library .empty-state").waitFor();
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 assert.deepEqual(errors,[]);await context.close();
});

test("live contribution key is one-time, private, revocable and responsive",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900}});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#source-select").selectOption("ingest");
 const saved=page.waitForResponse(r=>r.url().endsWith("/configure")&&r.request().method()==="POST");
 await page.locator("#save-source").click();assert.equal((await saved).status(),200);
 await page.locator("#ingest-rotate").click();
 await page.locator("#ingest-secret").waitFor({state:"visible"});
 const key=await page.locator("#ingest-key").inputValue();
 assert.match(key,/^main\?token=[A-Za-z0-9_-]{43}$/);
 const overview=await page.evaluate(async()=>await(await fetch("/api/overview")).json());
 assert.equal(overview.channels.find(c=>c.id==="main").ingest_key,true);
 assert.equal(JSON.stringify(overview).includes(key),false);
 await page.locator("#ingest-hide").click();assert.equal(await page.locator("#ingest-key").inputValue(),"");
 page.once("dialog",dialog=>dialog.accept());await page.locator("#ingest-rotate").click();
 await page.locator("#ingest-secret").waitFor({state:"visible"});
 assert.notEqual(await page.locator("#ingest-key").inputValue(),key);
 await page.reload();await page.locator("#server-status[data-state=online]").waitFor();
 assert.equal(await page.locator("#ingest-key").inputValue(),"");
 assert.equal(await page.locator("#ingest-revoke").isEnabled(),true);
 page.once("dialog",dialog=>dialog.accept());
 const revoked=page.waitForResponse(r=>r.url().endsWith("/ingest/key")&&r.request().method()==="DELETE");
 await page.locator("#ingest-revoke").click();assert.equal((await revoked).status(),200);
 await page.waitForFunction(()=>document.querySelector("#ingest-revoke").disabled);
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2));
 assert.deepEqual(errors,[]);
 await context.close();
});

test("private HLS invitation management and separate viewer admission",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900}});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#viewer-editor summary").click();
 page.once("dialog",dialog=>dialog.accept());await page.locator("#viewer-toggle").click();
 await page.locator("#viewer-private").waitFor({state:"visible"});
 await page.locator("#viewer-invite").click();await page.locator("#viewer-secret").waitFor({state:"visible"});
 const link=await page.locator("#viewer-link").inputValue();assert.match(link,/\/watch\/main#[A-Za-z0-9_-]{43}$/);
 const overview=await page.evaluate(async()=>await(await fetch("/api/overview")).json());
 assert.ok(overview.channels.find(c=>c.id==="main").viewer.private);assert.ok(!JSON.stringify(overview).includes(link.split("#")[1]));
 const guest=await browser.newContext({viewport:{width:390,height:900}});
 const watch=await guest.newPage();await watch.route("**/live/main/",route=>route.fulfill({body:"viewer player"}));
 await watch.goto(link);await watch.locator("#watch-token").waitFor();
 assert.equal(new URL(watch.url()).hash,"");
 assert.equal(await watch.locator("#watch-token").inputValue(),link.split("#")[1]);
 const admitted=watch.waitForResponse(r=>r.url().endsWith("/api/viewer/main/admit"));
 await watch.locator("#watch-submit").click();assert.equal((await admitted).status(),200);
 await watch.waitForURL("**/live/main/");
 assert.ok((await guest.cookies()).some(c=>c.name==="sc_view_main"&&c.httpOnly&&c.path==="/live/main"));
 await page.locator("#viewer-hide").click();assert.equal(await page.locator("#viewer-link").inputValue(),"");
 page.once("dialog",dialog=>dialog.accept());await page.locator("[data-revoke-invite]").click();
 await page.waitForFunction(()=>!document.querySelector("[data-revoke-invite]"));
 page.once("dialog",dialog=>dialog.accept());await page.locator("#viewer-toggle").click();
 await page.locator("#viewer-private").waitFor({state:"hidden"});
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2));
 assert.deepEqual(errors,[]);
 await guest.close();await context.close();
});

for(const width of [390,1440])test("group movement is atomic and excludes locked sources "+width,async()=>{
 const context=await browser.newContext({viewport:{width,height:900},isMobile:width<600,hasTouch:width<600});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 if(width<600)await page.locator("#menu-toggle").click();
 const waitScene=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene"));
 await page.locator('[data-page="scene"]').click();await waitScene;
 // Clear the fixture draft, including any previous browser test's persisted layers.
 for(const id of await page.locator("#scene-layer-list [data-select-layer]").evaluateAll(rows=>rows.map(r=>r.dataset.selectLayer))){
   const lock=page.locator('[data-layer-lock="'+id+'"]');
   if(await lock.getAttribute("aria-pressed")==="true")await lock.click();
   await page.locator('[data-layer-remove="'+id+'"]').click();
 }
 const ids=[];
 for(const [x,y] of [[10,10],[55,52],[70,10]]){
   if(x===10){await page.locator("#scene-media").selectOption("logo.png");await page.locator("#scene-add").click();}
   else await page.locator("#scene-add-text").click();
   ids.push(await page.locator(".scene-list-row.active").getAttribute("data-select-layer"));
   for(const [k,v] of Object.entries({x,y,w:20,h:18})){
      await page.locator("#scene-"+k).fill(String(v));await page.locator("#scene-"+k).press("Tab");
   }
 }
 const pos=id=>page.locator('.scene-item[data-layer="'+id+'"]').evaluate(el=>[parseFloat(el.style.left),parseFloat(el.style.top),parseFloat(el.style.width),parseFloat(el.style.height)]);
 const click=async locator=>width<600?locator.tap():locator.click();
 const toggle=id=>page.locator('[data-group-layer="'+id+'"]');
 await click(page.locator('[data-layer-lock="'+ids[2]+'"]'));
 assert.equal(await toggle(ids[2]).isDisabled(),true);
 await click(toggle(ids[0]));await click(toggle(ids[1]));
 assert.equal(await page.locator(".scene-item.group-selected").count(),2);
 assert.equal(await page.locator(".scene-transform").count(),0);
 const start=await Promise.all(ids.map(pos));
 await click(page.locator("#scene-group-right"));
 assert.deepEqual(await Promise.all(ids.map(pos)),start.map(([x,y,w,h],i)=>[x+(i<2?1:0),y,w,h]));
 await click(page.locator("#scene-undo"));
 assert.deepEqual(await Promise.all(ids.map(pos)),start);
 await click(page.locator("#scene-redo"));
 assert.deepEqual(await Promise.all(ids.map(pos)),start.map(([x,y,w,h],i)=>[x+(i<2?1:0),y,w,h]));
 {
   const item=page.locator('.scene-item[data-layer="'+ids[0]+'"]');
   await item.scrollIntoViewIfNeeded();
   const b=await item.boundingBox(),frame=await page.locator("#scene-items").boundingBox();
   const x=b.x+b.width/2,y=b.y+b.height/2;
   if(width===1440){
     await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+frame.width*.04,y+frame.height*.06,{steps:10});await page.mouse.up();
   }else{
     const cdp=await context.newCDPSession(page);
     const touch=(type,points)=>cdp.send("Input.dispatchTouchEvent",{type,touchPoints:points});
     await touch("touchStart",[{x,y}]);
     await touch("touchMove",[{x:x+frame.width*.04,y:y+frame.height*.06}]);
     await touch("touchEnd",[]);await cdp.detach();
   }
   assert.deepEqual(await Promise.all(ids.map(pos)),start.map(([x,y,w,h],i)=>[x+(i<2?5:0),y+(i<2?6:0),w,h]));
   await page.locator("#scene-undo").click();
   assert.deepEqual(await Promise.all(ids.map(pos)),start.map(([x,y,w,h],i)=>[x+(i<2?1:0),y,w,h]));
 }
 await page.locator("#scene-items").focus();
 await page.keyboard.press("Shift+ArrowRight");
 assert.deepEqual(await Promise.all(ids.map(pos)),start.map(([x,y,w,h],i)=>[Math.round((x+(i<2?1.8:0))*10)/10,y,w,h]));
 await click(page.locator("#scene-undo"));
 assert.deepEqual(await Promise.all(ids.map(pos)),start.map(([x,y,w,h],i)=>[x+(i<2?1:0),y,w,h]));
 await click(page.locator('[data-layer-visible="'+ids[0]+'"]'));
 assert.equal(await toggle(ids[0]).isDisabled(),true);
 assert.equal(await page.locator(".scene-item.group-selected").count(),1);
 assert.equal(await page.locator("#scene-group-right").isDisabled(),true);
 await click(page.locator("#scene-undo"));
 assert.equal(await page.locator(".scene-item.group-selected").count(),2);
 await click(page.locator("#scene-group-clear"));
 assert.equal(await page.locator(".scene-item.group-selected").count(),0);
 assert.equal(await page.locator("#scene-group-right").isDisabled(),true);
 assert.equal(await page.locator(".scene-transform").count(),1);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 const saved=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene")&&r.request().method()==="PUT");
 await page.locator("#scene-save").click();assert.equal((await saved).ok(),true);
 const persisted=await page.evaluate(async()=>await (await fetch("/api/channels/main/scene")).json());
 assert.deepEqual(ids.map(id=>{const l=[...persisted.layers,...persisted.text_layers].find(l=>l.layer_id===id);return [l.x,l.y,l.w,l.h];}),start.map(([x,y,w,h],i)=>[x+(i<2?1:0),y,w,h]));
 assert.equal("groupIds" in persisted,false);
 assert.deepEqual(errors,[]);
 await context.close();
});

test("replay buffer saves an actual clip and later clears only temporary segments",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},acceptDownloads:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.route("**/live/**",route=>route.fulfill({status:404}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#channel-select").selectOption("record-test");
 assert.equal(await page.locator("#replay-save").isDisabled(),true);
 const started=page.waitForResponse(r=>r.url().endsWith("/replay/start"));
 await page.locator("#replay-start").click();assert.equal((await started).status(),201);
 for(let i=0;i<30&&await page.locator("#replay-save").isDisabled();i++){
   await page.waitForTimeout(300);
   const refreshed=page.waitForResponse(r=>r.url().endsWith("/api/overview"));
   await page.evaluate(()=>document.dispatchEvent(new Event("visibilitychange")));
   await refreshed;
 }
 assert.equal(await page.locator("#replay-save").isEnabled(),true);
 const saved=page.waitForResponse(r=>r.url().endsWith("/replay/save"));
 await page.locator("#replay-save").click();const response=await saved;assert.equal(response.status(),201);
 const clip=(await response.json()).recording;
 assert.equal(clip.reason,"replay");
 const stopped=page.waitForResponse(r=>r.url().endsWith("/replay/stop"));
 await page.locator("#replay-stop").click();assert.equal((await stopped).status(),200);
 await page.locator('[data-goto="recordings"]').click();
 const link=page.locator('a[href="/api/recordings/'+clip.id+'/download"]');
 const d=page.waitForEvent("download");await link.click();
 const download=await d;const bytes=require("node:fs").readFileSync(await download.path());
 assert.equal(bytes.subarray(0,4).toString("hex"),"1a45dfa3");
 page.once("dialog",dialog=>dialog.accept());
 const deleted=page.waitForResponse(r=>r.url().endsWith("/api/recordings/"+clip.id)&&r.request().method()==="DELETE");
 await page.locator('[data-delete-recording="'+clip.id+'"]').click();assert.equal((await deleted).status(),200);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 assert.deepEqual(errors,[]);await context.close();
});

test("chroma key poster preview, real render, named draft and saved scene",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},isMobile:true,hasTouch:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#menu-toggle").click();
 const loaded=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene"));
 await page.locator('[data-page="scene"]').click();await loaded;
 for(const id of await page.locator("#scene-layer-list [data-select-layer]").evaluateAll(rows=>rows.map(r=>r.dataset.selectLayer))){
   const lock=page.locator('[data-layer-lock="'+id+'"]');
   if(await lock.getAttribute("aria-pressed")==="true")await lock.click();
   await page.locator('[data-layer-remove="'+id+'"]').click();
 }
 await page.locator("#scene-media").selectOption("logo.png");
 await page.locator("#scene-add").click();
 await page.locator("#scene-chroma-key summary").click();
 assert.equal(await page.locator("#scene-key-color").isDisabled(),true);
 await page.locator("#scene-key-enabled").check();
 await page.locator("#scene-key-color").fill("#f0141e");
 await page.locator("#scene-key-color").press("Tab");
 await page.locator("#scene-key-similarity").fill("12");await page.locator("#scene-key-similarity").press("Tab");
 await page.locator("#scene-key-blend").fill("8");await page.locator("#scene-key-blend").press("Tab");
 const keyed=page.locator(".scene-item.key-enabled img[data-key-preview=ready]");
 await keyed.waitFor();
 const alpha=await keyed.evaluate(async image=>{await image.decode();const canvas=document.createElement("canvas");canvas.width=canvas.height=1;
   const ctx=canvas.getContext("2d");ctx.drawImage(image,0,0,1,1);return ctx.getImageData(0,0,1,1).data[3];});
 assert.equal(alpha,0);
 const rendered=page.waitForResponse(r=>r.url().endsWith("/scene/preview"));
 await page.locator("#scene-render-actual").click();
 assert.equal((await rendered).status(),200);
 await page.locator("#scene-render-image").waitFor({state:"visible"});
 await page.locator("#scene-key-reset").click();assert.equal(await page.locator("#scene-key-enabled").isChecked(),false);
 await page.locator("#scene-undo").click();assert.equal(await page.locator("#scene-key-enabled").isChecked(),true);
 await page.locator("#scene-library summary").click();
 await page.locator("#scene-library-name").fill("Chroma key");
 await page.locator("#scene-library-create").click();
 await page.locator("#scene-library-select option").filter({hasText:"Chroma key"}).waitFor({state:"attached"});
 await page.locator("#scene-key-reset").click();
 await page.locator("#scene-library-load").click();
 await page.waitForFunction(()=>document.querySelector(".scene-item.key-enabled"));
 // Loaded drafts start without a primary selection; reselect the saved source.
 await page.locator(".scene-list-row").first().click();
 assert.equal(await page.locator("#scene-key-color").inputValue(),"#f0141e");
 assert.equal(await page.locator("#scene-key-blend").inputValue(),"8");
 const saved=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene")&&r.request().method()==="PUT");
 await page.locator("#scene-save").click();const response=await saved;assert.equal(response.status(),200);
 const layer=(await response.json()).scene.layers[0];
 assert.deepEqual([layer.key_enabled,layer.key_color,layer.key_similarity,layer.key_blend],[true,"#f0141e",12,8]);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 assert.deepEqual(errors,[]);await context.close();
});

test("fileless solid color supports real render, layer editing and named persistence",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},isMobile:true,hasTouch:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#menu-toggle").click();
 const loaded=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene"));
 await page.locator('[data-page="scene"]').click();await loaded;
 for(const id of await page.locator("#scene-layer-list [data-select-layer]").evaluateAll(rows=>rows.map(r=>r.dataset.selectLayer))){
   const lock=page.locator('[data-layer-lock="'+id+'"]');
   if(await lock.getAttribute("aria-pressed")==="true")await lock.click();
   await page.locator('[data-layer-remove="'+id+'"]').click();
 }
 const mediaCount=await page.locator("#scene-media option").count();
 await page.locator("#scene-add-solid").tap();
 const first=await page.locator(".scene-list-row.active").getAttribute("data-select-layer");
 assert.equal(await page.locator("#scene-media-filters").isVisible(),false);
 assert.equal(await page.locator("#scene-fit-container").isVisible(),false);
 assert.equal(await page.locator("#scene-audio-layer-controls").isVisible(),false);
 assert.equal(await page.locator("#scene-solid-color").isVisible(),true);
 await page.locator("#scene-solid-color").fill("#e02040");await page.locator("#scene-solid-color").press("Tab");
 assert.equal(await page.locator(".scene-solid-fill").evaluate(e=>getComputedStyle(e).backgroundColor),"rgb(224, 32, 64)");
 await page.locator("#scene-fit-selected").click();
 assert.equal(await page.locator("#scene-w").inputValue(),"100");
 assert.equal(await page.locator("#scene-h").inputValue(),"100");
 const preview=page.waitForResponse(r=>r.url().endsWith("/scene/preview"));
 await page.locator("#scene-render-actual").click();assert.equal((await preview).status(),200);
 await page.locator("#scene-render-image").waitFor({state:"visible"});
 await page.locator("#scene-duplicate-selected").click();
 assert.equal(await page.locator(".scene-item.solid-source").count(),2);
 const second=await page.locator(".scene-list-row.active").getAttribute("data-select-layer");
 assert.notEqual(first,second);
 await page.locator("#scene-solid-color").fill("#0088ff");await page.locator("#scene-solid-color").press("Tab");
 assert.equal(await page.locator('[data-layer="'+first+'"] .scene-solid-fill').evaluate(e=>getComputedStyle(e).backgroundColor),"rgb(224, 32, 64)");
 await page.locator("#scene-undo").click();
 assert.equal(await page.locator("#scene-solid-color").inputValue(),"#e02040");
 await page.locator('[data-layer-lock="'+second+'"]').click();
 assert.equal(await page.locator("#scene-solid-color").isDisabled(),true);
 await page.locator('[data-layer-lock="'+second+'"]').click();
 await page.locator('[data-layer-visible="'+second+'"]').click();
 assert.equal(await page.locator(".scene-item.solid-source").count(),1);
 await page.locator("#scene-library summary").click();
 await page.locator("#scene-library-name").fill("Solid color");
 await page.locator("#scene-library-create").click();
 await page.locator("#scene-library-select option").filter({hasText:"Solid color"}).waitFor({state:"attached"});
 await page.locator('[data-layer-remove="'+second+'"]').click();
 await page.locator("#scene-library-load").click();
 await page.locator('[data-select-layer="'+second+'"]').waitFor();
 assert.equal(await page.locator("#scene-media option").count(),mediaCount);
 const saved=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene")&&r.request().method()==="PUT");
 await page.locator("#scene-save").click();const response=await saved;assert.equal(response.status(),200);
 const layers=(await response.json()).scene.layers;
 assert.equal(layers.length,2);
 assert.ok(layers.every(l=>l.source_color==="#e02040"&&l.media_file===null&&l.fit==="stretch"));
 assert.equal(layers.find(l=>l.layer_id===second).visible,false);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 assert.deepEqual(errors,[]);await context.close();
});

test("scene library list refresh never disables or overwrites the name draft",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},isMobile:true,hasTouch:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#menu-toggle").click();
 const loaded=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene"));
 await page.locator('[data-page="scene"]').click();await loaded;
 let entered,unblock;
 const requested=new Promise(resolve=>entered=resolve);
 const gate=new Promise(resolve=>unblock=resolve);
 await page.route("**/api/channels/main/scene/library",async route=>{
   if(route.request().method()==="GET"){entered();await gate;}
   await route.continue();
 });
 try{
   await page.locator("#scene-library summary").click();
   await requested;
   const name=page.locator("#scene-library-name");
   // The list is deliberately still pending. Typing is independent of it.
   assert.equal(await name.isEnabled(),true,"an in-flight GET must not disable the draft input");
   await name.fill("Async draft");
   await name.evaluate(el=>el.setSelectionRange(3,3));
   assert.equal(await page.locator("#scene-library-create").isDisabled(),true,"mutations wait for the list");
   const refreshed=page.waitForResponse(r=>r.url().endsWith("/scene/library")&&r.request().method()==="GET");
   unblock();await refreshed;
   await page.waitForFunction(()=>!document.querySelector("#scene-library-create").disabled);
   assert.equal(await name.inputValue(),"Async draft");
   assert.equal(await name.evaluate(el=>el.selectionStart),3,"refresh must preserve caret");
   const saved=page.waitForResponse(r=>r.url().endsWith("/scene/library")&&r.request().method()==="POST");
   await page.locator("#scene-library-create").click();
   assert.equal((await saved).status(),201);
   await page.locator("#scene-library-select option").filter({hasText:"Async draft"}).waitFor({state:"attached"});
   assert.deepEqual(errors,[]);
 }finally{unblock();await context.close();}
});

test("weekly schedule saves selected weekdays and explicit timezone, reloads and cancels",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},timezoneId:"Asia/Tehran",isMobile:true,hasTouch:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#schedule-editor summary").click();
 await page.locator("#schedule-mode").selectOption("weekly");
 await page.locator('[name="schedule-day"][value="0"]').check();
 await page.locator('[name="schedule-day"][value="2"]').check();
 await page.locator("#schedule-time").fill("09:30");
 await page.locator("#schedule-zone").fill("Asia/Tehran");
 await page.locator("#schedule-duration").fill("45");
 const refreshed=page.waitForResponse(r=>r.url().endsWith("/api/overview"));
 await page.evaluate(()=>document.dispatchEvent(new Event("visibilitychange")));await refreshed;
 assert.equal(await page.locator("#schedule-time").inputValue(),"09:30");
 assert.equal(await page.locator("#schedule-duration").inputValue(),"45");
 const saved=page.waitForResponse(r=>r.url().endsWith("/schedule/weekly")&&r.request().method()==="PUT");
 await page.locator("#schedule-save").click();const response=await saved;
 assert.equal(response.status(),200);
 const schedule=(await response.json()).schedule;
 assert.deepEqual(schedule.weekly,{weekdays:[0,2],local_time:"09:30",timezone:"Asia/Tehran",duration_minutes:45});
 assert.equal(schedule.end_at-schedule.start_at,2700);
 await page.reload();await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator("#schedule-editor summary").click();
 assert.equal(await page.locator("#schedule-mode").inputValue(),"weekly");
 assert.equal(await page.locator('[name="schedule-day"][value="0"]').isChecked(),true);
 assert.equal(await page.locator("#schedule-zone").inputValue(),"Asia/Tehran");
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 // Cancel disables its button before the DELETE and overview refresh finish.
 // Exercise slow refresh and await the actual rendered state, not the busy button.
 await page.route("**/api/overview",async route=>{
  await new Promise(resolve=>setTimeout(resolve,300));
  await route.continue();
 });
 const cancelled=page.waitForResponse(r=>r.url().endsWith("/schedule")&&r.request().method()==="DELETE");
 await page.locator("#schedule-cancel").click();assert.equal((await cancelled).status(),200);
 await page.waitForFunction(()=>document.querySelector("#schedule-status").textContent.includes("لغو شده"));
 assert.equal(await page.locator("#schedule-cancel").isDisabled(),true);
 await page.reload();await page.locator("#server-status[data-state=online]").waitFor();
 await page.waitForFunction(()=>document.querySelector("#schedule-status").textContent.includes("لغو شده"));
 assert.equal(await page.locator("#schedule-cancel").isDisabled(),true);
 assert.deepEqual(errors,[]);await context.close();
});

test("program audio meter measures actual decoded media signal locally, stays silent and stops on navigation",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},isMobile:true,hasTouch:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 const {spawnSync}=require("node:child_process");
 const fixture=spawnSync("ffmpeg",["-v","error","-f","lavfi","-i","color=c=black:s=160x96:r=25",
   "-f","lavfi","-i","aevalsrc=0.25*sin(2*PI*440*t)*lt(t\\,4)|-0.25*sin(2*PI*440*t)*lt(t\\,4):s=48000:d=8",
   "-t","8","-c:v","libvpx-vp9","-deadline","realtime","-cpu-used","8","-pix_fmt","yuv420p","-g","25",
   "-c:a","libopus","-b:a","128k","-cluster_time_limit","1000","-live","1","-write_crc32","0","-f","webm","pipe:1"],{maxBuffer:2*1024*1024});
 assert.equal(fixture.status,0,fixture.stderr.toString());
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.route("**/meter-fixture.webm",route=>route.fulfill({status:200,contentType:"video/webm",body:fixture.stdout}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 // Actual decoded VP9/Opus input on the existing dashboard video.
 await page.evaluate(async()=>{
   const video=document.querySelector("#player");video.muted=true;
   video.src="/meter-fixture.webm";await video.play();
 });
 assert.equal(await page.locator("#program-meter").getAttribute("data-state"),"off");
 await page.locator("#meter-toggle").click();
 // Antiphase stereo would vanish with mono downmix; independent channels must see actual signal.
 await page.waitForFunction(()=>document.querySelector("#program-meter").dataset.state==="measuring"&&document.querySelector("#meter-peak").value>-20,{},{timeout:3500});
 const metrics=await page.evaluate(()=>({peak:document.querySelector("#meter-peak").value,rms:document.querySelector("#meter-rms").value,muted:document.querySelector("#player").muted}));
 assert.ok(metrics.peak >= -17 && metrics.peak <= -7,JSON.stringify(metrics));
 assert.ok(metrics.rms >= -20 && metrics.rms <= -10,JSON.stringify(metrics));
 assert.equal(metrics.muted,true);
 await page.evaluate(()=>{document.querySelector("#player").currentTime=5.1;});
 await page.waitForFunction(()=>document.querySelector("#program-meter").dataset.state==="measuring"&&document.querySelector("#meter-peak").value<=-50,{},{timeout:2500});
 await page.locator("#meter-toggle").click();
 assert.equal(await page.locator("#program-meter").getAttribute("data-state"),"off");
 assert.equal(await page.evaluate(()=>document.querySelector("#player").paused),false);
 await page.locator("#meter-toggle").click();
 await page.waitForFunction(()=>document.querySelector("#meter-toggle").getAttribute("aria-pressed")==="true");
 await page.locator("#menu-toggle").click();
 await page.locator('[data-page="scene"]').click();
 assert.equal(await page.locator("#meter-toggle").getAttribute("aria-pressed"),"false");
 assert.equal(await page.locator("#program-meter").getAttribute("data-state"),"off");
 assert.deepEqual(errors,[]);await context.close();
});

test("program audio meter captures separate MSE audio and video buffers",async()=>{
 const context=await browser.newContext({viewport:{width:1440,height:900}});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 const {spawnSync}=require("node:child_process");
 const video=spawnSync("ffmpeg",["-v","error","-f","lavfi","-i","color=c=black:s=160x96:r=25",
   "-t","8","-an","-c:v","libvpx-vp9","-deadline","realtime","-cpu-used","8","-pix_fmt","yuv420p","-g","25",
   "-cluster_time_limit","1000","-live","1","-f","webm","pipe:1"]);
 const audio=spawnSync("ffmpeg",["-v","error","-f","lavfi","-i","aevalsrc=0.25*sin(2*PI*440*t)|-0.25*sin(2*PI*440*t):s=48000:d=8",
   "-vn","-c:a","libopus","-b:a","128k","-live","1","-f","webm","pipe:1"]);
 assert.equal(video.status,0,video.stderr.toString());assert.equal(audio.status,0,audio.stderr.toString());
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.route("**/meter-video.webm",route=>route.fulfill({status:200,contentType:"video/webm",body:video.stdout}));
 await page.route("**/meter-audio.webm",route=>route.fulfill({status:200,contentType:"audio/webm",body:audio.stdout}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.evaluate(async()=>{
   const video=document.querySelector("#player");video.muted=true;
   const source=new MediaSource();video.src=URL.createObjectURL(source);
   await new Promise(resolve=>source.addEventListener("sourceopen",resolve,{once:true}));
   await Promise.all([['video/webm; codecs="vp9"',"/meter-video.webm"],['audio/webm; codecs="opus"',"/meter-audio.webm"]].map(async([mime,url])=>{
     const buffer=source.addSourceBuffer(mime);
     const data=await (await fetch(url)).arrayBuffer();
     await new Promise((resolve,reject)=>{
       buffer.addEventListener("updateend",resolve,{once:true});
       buffer.addEventListener("error",()=>reject(Error("MSE append failed "+mime)),{once:true});
       buffer.appendBuffer(data);
     });
   }));
   source.endOfStream();await video.play();
 });
 await page.locator("#meter-toggle").click();
 await page.waitForFunction(()=>document.querySelector("#program-meter").dataset.state==="measuring"&&document.querySelector("#meter-peak").value>-20,{},{timeout:4000});
 assert.equal(await page.evaluate(()=>document.querySelector("#player").muted),true);
 // Hidden dashboard stops capture even if a player were retained for PiP.
 await page.evaluate(()=>{
   Object.defineProperty(document,"hidden",{configurable:true,value:true});
   document.dispatchEvent(new Event("visibilitychange"));
 });
 assert.equal(await page.locator("#program-meter").getAttribute("data-state"),"off");
 await page.evaluate(()=>{
   delete document.hidden;
   stopPlayer();
 });
 assert.equal(await page.locator("#program-meter").getAttribute("data-state"),"off");
 assert.equal(await page.locator("#meter-toggle").getAttribute("aria-pressed"),"false");
 assert.deepEqual(errors,[]);await context.close();
});

test("mobile local audit history shows fixed events and never polls or exposes identifiers",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900},isMobile:true,hasTouch:true});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 let reads=0;page.on("request",r=>{if(new URL(r.url()).pathname==="/api/events")reads++;});
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 assert.equal(reads,0);
 const statuses=await page.evaluate(async()=>{
   const session=await (await fetch("/api/session")).json();
   const headers={"Content-Type":"application/json","X-CSRF-Token":session.csrf};
   const created=await fetch("/api/channels",{method:"POST",headers,body:JSON.stringify({id:"unlisted-audit-fixture",name:"Private raw fixture"})});
   const deleted=await fetch("/api/channels/unlisted-audit-fixture",{method:"DELETE",headers});
   return [created.status,deleted.status];
 });
 assert.deepEqual(statuses,[200,200]);
 await page.locator("#menu-toggle").click();
 await page.locator('[data-page="system"]').click();
 await page.locator("#events-list tr").first().waitFor();
 assert.equal(reads,1);
 assert.ok((await page.locator("#events-list tr").first().textContent()).includes("حذف کانال"));
 const content=await page.locator(".event-panel").textContent();
 assert.ok(!content.includes("unlisted-audit-fixture")&&!content.includes("Private raw fixture"));
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 await page.evaluate(()=>document.dispatchEvent(new Event("visibilitychange")));
 await page.waitForTimeout(300);
 assert.equal(reads,1);
 const refreshed=page.waitForResponse(r=>new URL(r.url()).pathname==="/api/events");
 await page.locator("#events-refresh").click();
 assert.equal((await refreshed).status(),200);
 await page.waitForFunction(()=>!document.querySelector("#events-refresh").disabled);
 assert.equal(reads,2);
 await page.locator("#menu-toggle").click();
 await page.locator('[data-page="dashboard"]').click();
 assert.equal(await page.locator("#events-list tr").count(),0);
 assert.deepEqual(errors,[]);await context.close();
});

for(const width of [390,1100])test("login focus ring stays on rounded field, CTA remains readable "+width,async()=>{
 const context=await browser.newContext({viewport:{width,height:820},isMobile:width<600,hasTouch:width<600});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#login-page").waitFor();
 await page.locator("#username").focus();
 const field=await page.locator("#username").evaluate(el=>{
   const style=getComputedStyle(el),wrapper=getComputedStyle(el.parentElement);
   return {inputOutline:style.outlineStyle,wrapperOutline:wrapper.outlineStyle,wrapperWidth:wrapper.outlineWidth,wrapperColor:wrapper.outlineColor,radius:wrapper.borderRadius};
 });
 assert.equal(field.inputOutline,"none");
 assert.equal(field.wrapperOutline,"solid");assert.ok(parseFloat(field.wrapperWidth)>=2);assert.ok(parseFloat(field.radius)>=8);
 await page.waitForFunction(()=>getComputedStyle(document.querySelector("#username").parentElement).outlineColor==="rgb(255, 189, 151)");
 if(process.env.DASHBOARD_SCREENSHOT_DIR)await page.screenshot({path:process.env.DASHBOARD_SCREENSHOT_DIR+"/login-focus-"+width+".png"});
 await page.keyboard.press("Tab");
 assert.equal(await page.evaluate(()=>document.activeElement.id),"password");
 assert.equal(await page.locator("#password").evaluate(el=>getComputedStyle(el.parentElement).outlineStyle),"solid");
 function contrast(colors){
   const f=color=>{const [r,g,b]=color.match(/[\d.]+/g).slice(0,3).map(Number).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;});return .2126*r+.7152*g+.0722*b;};
   const a=f(colors[0]),b=f(colors[1]);return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);
 }
 const cta=page.locator("#login-submit");
 const normal=await cta.evaluate(el=>[getComputedStyle(el).color,getComputedStyle(el).backgroundColor]);
 assert.ok(contrast(normal)>=4.5,normal.join(" "));
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");
 let release;let gate=new Promise(resolve=>release=resolve);
 await page.route("**/api/login",async route=>{await gate;await route.continue();});
 await cta.click();
 await page.waitForFunction(()=>document.querySelector("#login-submit").disabled);
 try{
   assert.ok((await cta.textContent()).includes("در حال ورود"));
   const disabled=await cta.evaluate(el=>[getComputedStyle(el).color,getComputedStyle(el).backgroundColor,getComputedStyle(el).opacity]);
   assert.equal(disabled[2],"1");assert.ok(contrast(disabled)>=4.5,disabled.join(" "));
 }finally{release();}
 await page.locator("#server-status[data-state=online]").waitFor();
 assert.deepEqual(errors,[]);await context.close();
});

for(const width of [390,1440,1920])test("studio workbench keeps preview, sources and inspector accessible "+width,async()=>{
 const context=await browser.newContext({viewport:{width,height:900},isMobile:width<600,hasTouch:width<600});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");
 await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 if(width<870)await page.locator("#menu-toggle").click();
 await page.locator('[data-page="scene"]').click();
 await page.locator("#scene-add-solid").click();
 assert.equal(await page.locator("#scene-properties").isVisible(),true);
 assert.equal(await page.locator("#scene-draft-indicator").isVisible(),true);
 assert.equal(await page.locator("#scene-canvas #scene-draft-indicator").count(),0,"draft status must not cover program pixels");
 await page.locator("#scene-w").fill("42");
 await page.locator("#scene-w").press("Tab");
 assert.equal(await page.locator("#scene-w").inputValue(),"42");
 const geometry=await page.evaluate(()=>{
   const r=id=>document.getElementById(id).getBoundingClientRect();
   const c=r("studio-canvas-dock"),s=r("studio-sources"),i=r("studio-inspector");
   return {page:document.documentElement.scrollWidth,inner:innerWidth,canvas:c.x,sources:s.x,inspector:i.x,canvasWidth:r("scene-canvas").width};
 });
 assert.ok(geometry.page<=geometry.inner+2,"page overflow "+JSON.stringify(geometry));
 assert.ok(geometry.canvasWidth>200,JSON.stringify(geometry));
 if(width>=1380)assert.ok(geometry.canvas<geometry.sources&&geometry.sources<geometry.inspector,"three docks on desktop");
 if(width<600){
   const jump=page.locator('.studio-jump a[href="#studio-inspector"]');
   await jump.click();
   assert.equal(await page.evaluate(()=>location.hash),"#studio-inspector");
 }
 await page.locator("#scene-output-settings summary").click();
 await page.locator("#scene-output-profile").selectOption("economy");
 await page.locator("#scene-save").click();
 await page.waitForFunction(()=>!window.StreamCoreScene.hasUnsaved());
 assert.deepEqual(errors,[]);await context.close();
});

test("dashboard loads HLS and icon font without any third-party network",async()=>{
 const context=await browser.newContext({viewport:{width:390,height:900}});
 const page=await context.newPage();const external=[],errors=[];
 page.on("pageerror",e=>errors.push(e.message));
 await page.route("**/*",route=>{
   if(new URL(route.request().url()).origin!==url){external.push(new URL(route.request().url()).origin);return route.abort();}
   return route.continue();
 });
 const response=await page.goto(url);await page.locator("#login-page").waitFor({state:"visible"});
 const assets=await page.evaluate(async()=>{
   await document.fonts.ready;
   return {hlsVersion:window.Hls?.version,iconFont:document.fonts.check('16px bootstrap-icons'),
     loaded: [...document.fonts].some(font=>font.family.replace(/[\"']/g,'')==='bootstrap-icons' && font.status==='loaded')};
 });
 assert.equal(assets.hlsVersion,"1.6.15");
 assert.equal(assets.iconFont,true);assert.equal(assets.loaded,true);
 assert.deepEqual(external,[]);assert.deepEqual(errors,[]);
 const csp=response.headers()["content-security-policy"];
 assert.ok(!csp.includes("cdn.jsdelivr.net"));assert.ok(csp.includes("worker-src 'self' blob:"));
 await context.close();
});


test("private Telegram document downloads as an attachment and is never a playback source",async()=>{
 const context=await browser.newContext({viewport:{width:1440,height:900},acceptDownloads:true});
 const page=await context.newPage(),errors=[];
 page.on("pageerror",e=>errors.push(e.message));
 await page.route("https://**/*",route=>route.fulfill({status:200,body:""}));
 await page.goto(url);await page.locator("#username").fill("browseradmin");await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 const data=await page.evaluate(async()=>await(await fetch("/api/overview")).json());
 const doc=data.media.find(m=>m.name==="Telegram note.txt");
 assert.equal(doc.kind,"document");
 await page.locator('[data-page="media"]').click();
 const row=page.locator("#media-library tr").filter({hasText:"Telegram note.txt"});
 await row.waitFor();
 assert.equal(await row.locator("[data-use],[data-go-scene],[data-go-music]").count(),0);
 assert.ok((await row.textContent()).includes("سند"));
 const downloaded=page.waitForEvent("download");
 await row.locator('a[download]').click();
 const download=await downloaded;
 assert.equal(download.suggestedFilename(),"Telegram note.txt");
 const chunks=[];
 for await(const chunk of await download.createReadStream())chunks.push(chunk);
 assert.equal(Buffer.concat(chunks).toString(),"private inert document fixture");
 await page.locator('[data-page="dashboard"]').click();
 await page.locator("#source-select").selectOption("file");
 assert.equal(await page.locator("#media-select option").filter({hasText:"Telegram note.txt"}).count(),0);
 const waitScene=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene"));
 await page.locator('[data-page="scene"]').click();await waitScene;
 for(const id of ["scene-media","scene-base","scene-music-file"]){
   assert.equal(await page.locator("#"+id+" option").filter({hasText:"Telegram note.txt"}).count(),0);
 }
 assert.deepEqual(errors,[]);
 await context.close();
});

// The browser suite shares the real isolated SQLite fixture. Earlier workbench
// tests intentionally persist five visual sources; a subsequent add at capacity
// is rejected by design. Establish a clean stopped scene for each draft test.
async function resetDraftFixture(page){
 const session=await (await page.request.get(url+"/api/session")).json();
 assert.ok(session.csrf,"authenticated fixture session");
 const r=await page.request.put(url+"/api/channels/main/scene",{headers:{"X-CSRF-Token":session.csrf},data:{base_file:null,canvas_preset:"landscape",output_profile:"server",layers:[],text_layers:[],audio_base_enabled:true,audio_base_gain_db:0,music:{file:null,enabled:true,gain_db:0}}});
 assert.equal(r.status(),200,await r.text());
 const saved=(await r.json()).scene;assert.equal(saved.layers.length,0);assert.equal(saved.text_layers.length,0);
}

test("scene editor blocks draft changes during its initial asynchronous load",async()=>{
 const context=await browser.newContext({viewport:{width:1440,height:900}});const page=await context.newPage();
 let release,seen;const paused=new Promise(r=>release=r),requested=new Promise(r=>seen=r);
 await page.route("**/api/channels/main/scene",async route=>{if(route.request().method()==="GET"){seen();await paused;}await route.continue();});
 try{
  await page.goto(url);await page.locator("#username").fill("browseradmin");await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();await page.locator("#server-status[data-state=online]").waitFor();
  await resetDraftFixture(page);await page.locator('[data-page="scene"]').click();await requested;
  assert.equal(await page.locator("#scene-add-solid").isDisabled(),true,"do not accept edits before the selected draft is loaded");
  assert.equal(await page.locator("#scene-save").isDisabled(),true);
  release();await page.locator("#scene-add-solid").click();
  assert.equal(await page.evaluate(()=>window.StreamCoreScene.hasUnsaved()),true);
  assert.equal(await page.locator("#scene-draft-indicator").isVisible(),true);
 }finally{release();await context.close();}
});

for(const width of [390,1280,1440])test("broadcast control room workflow and draft-safe monitor "+width,async()=>{
 const context=await browser.newContext({viewport:{width,height:width===1280?720:900},isMobile:width<600,hasTouch:width<600});
 const page=await context.newPage(),errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.goto(url);await page.locator("#username").fill("browseradmin");await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await resetDraftFixture(page);
 assert.equal(await page.locator("#control-workflows #recording-start").count(),1,"recording separated from primary transport");
 assert.equal(await page.locator("#control-workflows #schedule-editor").count(),1);
 assert.equal(await page.locator("#control-workflows #viewer-editor").count(),1);
 assert.equal(await page.locator(".control-column #recording-start").count(),0);
 assert.equal(await page.locator("#media-select").isVisible(),false,"unrelated file control hidden for test source");
 await page.locator("#source-select").selectOption("file");assert.equal(await page.locator("#media-select").isVisible(),true);
 await page.locator("#source-select").selectOption("scene");assert.equal(await page.locator("#media-select").isVisible(),false);assert.equal(await page.locator("#transport-studio").isVisible(),false);
 await page.locator("#source-select").selectOption("test");
 const start=await page.locator("#start-channel").boundingBox(),monitor=await page.locator(".preview").boundingBox();
 if(width>=1280){assert.ok(start.y<500);assert.ok(monitor.width>420);}else{const meter=await page.locator("#program-meter").boundingBox();assert.ok(start.y<meter.y,"mobile transport before diagnostics");}
 if(width<870)await page.locator("#menu-toggle").click();
 await page.locator('[data-page="scene"]').click();await page.locator("#scene-add-solid").click();
 assert.equal(await page.locator("#studio-settings").evaluate(e=>e.closest(".studio-canvas-dock")===null),true,"advanced settings separate from preview");
 if(width===1280){const canvas=await page.locator("#scene-canvas").boundingBox();assert.ok(canvas.y+canvas.height<=720,"full 720p editor frame should fit initial viewport: "+JSON.stringify(canvas));}
 const initial=await page.locator("#scene-channel").inputValue();
 const requests=[];page.on("request",r=>{if(r.method()==="PUT"||r.url().endsWith("/configure"))requests.push(r.url());});
 assert.equal(await page.locator("#studio-program-slot #player").count(),1,"single player in program dock");
 await page.locator("#scene-monitor-program").click();
 assert.equal(await page.locator("#scene-monitor-program").getAttribute("aria-pressed"),"true");
 assert.equal(await page.locator('[data-view="scene"]').isVisible(),true);
 assert.equal(await page.locator("#preview-channel").textContent(),await page.locator("#scene-channel option:checked").textContent());
 assert.equal(await page.evaluate(()=>window.StreamCoreScene.hasUnsaved()),true);
 await page.locator("#scene-monitor-program").click();
 assert.equal(await page.locator("#scene-monitor-program").getAttribute("aria-pressed"),"false");
 if(width<870)await page.locator("#menu-toggle").click();
 await page.locator('[data-page="dashboard"]').click();
 assert.equal(await page.locator("#dashboard-monitor-home #player").count(),1);
 assert.equal(await page.locator("#channel-select").inputValue(),initial);
 if(width<870)await page.locator("#menu-toggle").click();
 await page.locator('[data-page="scene"]').click();
 assert.equal(await page.evaluate(()=>window.StreamCoreScene.hasUnsaved()),true);
 assert.equal(await page.locator("#scene-draft-indicator").isVisible(),true);
 assert.equal(await page.locator("#scene-monitor-program").getAttribute("aria-pressed"),"false");
 assert.deepEqual(requests,[]);assert.deepEqual(errors,[]);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);
 await context.close();
});

test("studio program monitor requests only the selected live channel and releases on exit",async()=>{
 const context=await browser.newContext({viewport:{width:1440,height:900}});
 const page=await context.newPage(),requests=[],mutations=[];
 const fs=require("node:fs"),os=require("node:os"),path=require("node:path"),{spawnSync}=require("node:child_process");
 const hls=fs.mkdtempSync(path.join(os.tmpdir(),"studio-program-"));
 try{
 const encoded=spawnSync("ffmpeg",["-v","error","-f","lavfi","-i","color=c=0x12b886:s=320x180:r=25","-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-t","5","-c:v","libx264","-threads","1","-pix_fmt","yuv420p","-g","25","-c:a","aac","-f","hls","-hls_time","1","-hls_list_size","0","-hls_playlist_type","vod",path.join(hls,"index.m3u8")]);
 assert.equal(encoded.status,0,encoded.stderr.toString());
 await page.route("**/live/**",route=>{const pathname=new URL(route.request().url()).pathname;requests.push(pathname);const name=path.basename(pathname);const file=path.join(hls,name);if(!fs.existsSync(file))return route.fulfill({status:404});return route.fulfill({status:200,contentType:name.endsWith(".m3u8")?"application/vnd.apple.mpegurl":"video/mp2t",path:file});});
 await page.goto(url);await page.locator("#username").fill("browseradmin");await page.locator("#password").fill("browser-test-password");await page.locator("#login-submit").click();
 await page.locator("#server-status[data-state=online]").waitFor();
 await page.locator('[data-page="scene"]').click();
 const response=page.waitForResponse(r=>r.url().endsWith("/record-test/scene"));
 await page.locator("#scene-channel").selectOption("record-test");await response;
 await page.waitForFunction(()=>document.querySelector("#preview-channel").textContent==="Recording fixture");
 assert.equal(requests.length,0,"monitor disabled by default");
 page.on("request",r=>{if(r.method()==="PUT"||r.url().endsWith("/configure")||r.url().endsWith("/start")||r.url().endsWith("/stop"))mutations.push(r.url());});
 await page.locator("#scene-monitor-program").click();
 await page.waitForFunction(()=>document.querySelector("#scene-monitor-program").getAttribute("aria-pressed")==="true");
 await page.waitForFunction(()=>{const v=document.querySelector("#player");return v.readyState>=2&&v.videoWidth===320&&v.currentTime>0;},{},{timeout:12000});
 const pixel=await page.evaluate(()=>{const c=document.createElement("canvas");c.width=c.height=1;const ctx=c.getContext("2d");ctx.drawImage(document.querySelector("#player"),0,0,1,1);return Array.from(ctx.getImageData(0,0,1,1).data);});
 assert.ok(pixel[1]>pixel[0]+80&&pixel[1]>pixel[2]+20,"actual decoded green program frame: "+pixel);
 assert.ok(requests.some(path=>path==="/live/record-test/index.m3u8"),requests.join(","));
 assert.ok(requests.every(path=>path.startsWith("/live/record-test/")));
 assert.equal(await page.locator("video#player").count(),1);
 await page.locator('[data-page="dashboard"]').click();
 assert.equal(await page.locator("#dashboard-monitor-home #player").count(),1);
 assert.equal(await page.locator("#scene-monitor-program").getAttribute("aria-pressed"),"false");
 assert.deepEqual(mutations,[]);
 }finally{await context.close();fs.rmSync(hls,{recursive:true,force:true});}
});
