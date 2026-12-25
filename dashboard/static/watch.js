"use strict";
const channel=location.pathname.split("/")[2];
const input=document.getElementById("watch-token"),form=document.getElementById("watch-form");
const status=document.getElementById("watch-status"),submit=document.getElementById("watch-submit");
// Remove the secret from history before fetching anything or navigating.
const fragment=location.hash.slice(1);
if(location.hash)history.replaceState(null,"",location.pathname);
if(/^[A-Za-z0-9_-]{43}$/.test(fragment))input.value=fragment;
form.addEventListener("submit",async event=>{
  event.preventDefault();submit.disabled=true;
  const token=input.value.trim();input.value="";
  try{
    const response=await fetch("/api/viewer/"+channel+"/admit",{method:"POST",
      headers:{"Content-Type":"application/json"},body:JSON.stringify({token}),credentials:"same-origin"});
    if(!response.ok)throw Error("دعوت معتبر نیست یا منقضی شده است.");
    location.replace("/live/"+channel+"/");
  }catch(error){status.textContent=error.message||"ارتباط برقرار نشد.";}
  finally{submit.disabled=false;}
});
