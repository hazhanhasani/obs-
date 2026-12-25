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
 for(let i=0;i<100;i++){if(server.exitCode!==null)throw Error(serverLog);try{if((await fetch(url+"/health")).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));if(i===99)throw Error(serverLog);}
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
 await page.locator("#scene-canvas-preset").selectOption("portrait");
 await page.locator("#scene-library-name").fill("آغاز برنامه");
 await page.locator("#scene-library-create").click();
 await page.locator("#scene-library-select option").filter({hasText:"آغاز برنامه"}).waitFor({state:"attached"});
 await page.locator("#scene-canvas-preset").selectOption("landscape");
 await page.locator("#scene-library-load").click();
 await page.waitForFunction(()=>document.querySelector("#scene-canvas-preset").value==="portrait");
 assert.equal(await page.locator("#scene-draft-indicator").isVisible(),true);
 const program=await page.evaluate(async()=>await (await fetch("/api/channels/main/scene")).json());
 assert.equal(program.canvas_preset,"landscape");
 await page.locator("#scene-undo").click();
 assert.equal(await page.locator("#scene-canvas-preset").inputValue(),"landscape");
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
 await page.locator("#scene-audio summary").click({timeout:1500});
 await page.locator("#scene-audio-base-enabled").uncheck();
 await page.locator("#scene-audio-base-gain").fill("-10");
 await page.locator("#scene-audio-base-gain").press("Tab");
 await page.locator("#scene-media").selectOption("black.mp4");
 await page.locator("#scene-add").click();
 await page.locator("#scene-audio-layer-enabled").check();
 await page.locator("#scene-audio-layer-gain").fill("-4");
 await page.locator("#scene-audio-layer-gain").press("Tab");
 const saved=page.waitForResponse(r=>r.url().endsWith("/api/channels/main/scene")&&r.request().method()==="PUT");
 await page.locator("#scene-save").click();
 const response=await saved;assert.equal(response.status(),200);
 const scene=(await response.json()).scene;
 assert.equal(scene.audio_base_enabled,false);assert.equal(scene.audio_base_gain_db,-10);
 assert.equal(scene.layers[0].audio_enabled,true);assert.equal(scene.layers[0].audio_gain_db,-4);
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
 const cancelled=page.waitForResponse(r=>r.url().endsWith("/schedule")&&r.request().method()==="DELETE");
 await page.locator("#schedule-cancel").click();assert.equal((await cancelled).status(),200);
 await page.waitForFunction(()=>document.querySelector("#schedule-cancel").disabled);
 assert.ok((await page.locator("#schedule-status").textContent()).includes("لغو شده"));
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
