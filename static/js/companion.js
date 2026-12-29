/* The companion only acknowledges alerts. Resolution stays in the patient dashboard. */
const Companion=(()=>{
  const $=id=>document.getElementById(id), esc=Care.esc;
  const box=document.createElement("dialog");
  box.id="companion";box.setAttribute("aria-label","Caregiver companion watch");
  box.innerHTML=`<div class="care-head"><strong>Caregiver companion</strong><button class="btn btn-outline" id="closeCompanion">Close</button></div>
    <div class="band-watch"><div class="watch-case">
      <button id="careCrown" aria-label="Digital crown · scroll or drag, press to open"></button>
      <div class="care-oled"><header><b id="watchOnline">Connecting</b><span id="watchCountTag">CARE • 00</span></header>
        <div id="watchFace"></div>
        <footer><button id="backWatch">‹ Back</button><button id="watchHome">Home</button><button id="watchNotes">Alerts</button></footer>
      </div></div></div><small>Swipe the list or turn the crown. Press the crown to open the highlighted item.</small>`;
  document.body.append(box);
  let data,screen="overview",index=0,id,history=[],last="",selectedAlert,wasSOS="";
  const face=$("watchFace"),crown=$("careCrown");
  const active=()=>data.notifications.filter(n=>!n.resolved&&n.type==="EMERGENCY_SOS");
  const row=(action,title,sub)=>`<button data-action="${action}"><b>${esc(title)}</b><small>${esc(sub)}</small></button>`;
  function visit(page){
    face.scrollTop=0;
    history.push({screen,index,id,selectedAlert});
    screen=page;index=0;render();
  }
  function render(){
    if(!data)return;
    const p=data.patients.find(p=>p.patient_id===id),n=data.counts;
    const alertsText=c=>c+" alert"+(c===1?"":"s");
    $("watchCountTag").textContent="CARE • "+String(n.total).padStart(2,"0");
    const old=face.scrollTop;
    let html="";
    if(screen==="overview")html=`<h3>Care overview</h3><div class="watch-numbers">
      <span><b>${n.total}</b>Patients</span><span><b>${n.normal}</b>Normal</span>
      <span><b>${n.attention}</b>Attention</span><span><b>${n.emergencies}</b>SOS</span></div>`+
      row("list","Patients →",n.pending+" pending")+row("alerts","Notifications",data.notifications.filter(n=>!n.resolved).length+" active");
    if(screen==="list")html="<h3>Patients</h3>"+data.patients.map(p=>row("p:"+p.patient_id,p.name+" · "+p.patient_id,
      [p.status,p.next?p.next.medicine+" "+p.next.time:"No next dose",alertsText(p.alert_count)].join(" · "))).join("");
    if(screen==="details"){
      const env=p?.environment;
      const envText=!env?"Chamber · Unavailable":env.sensor_status==="ONLINE"&&env.temperature_c!==null?
        `Chamber · ${Number(env.temperature_c).toFixed(1)}°C · ${Number(env.humidity_pct).toFixed(0)}% RH`:
        `Chamber · Sensor ${env.sensor_status.replaceAll("_"," ")}`;
      html=!p?"Profile archived":`<h3>${esc(p.name)}</h3><small>${p.patient_id} · ${p.status}</small>
      <p>${esc(p.next?.medicine||"No dose")} ${p.next?.time||""}<br>${esc(p.dose_status==="ACKNOWLEDGED"?Medi.ackLabel:p.dose_status.replaceAll("_"," "))}</p>
      <p>7 days · ${Care.pct(p.adherence)}<br>Stock · ${p.stock.join(" / ")}<br>${esc(envText)}<br>${alertsText(p.alert_count)} active</p>`+
      row("open","Open dashboard →",p.patient_id);
    }
    if(screen==="alerts")html="<h3>Notifications</h3>"+(data.notifications.map(a=>row("a:"+a.notification_id,a.patient_name+" · "+a.title,
      a.patient_id+" · "+a.status+" · "+a.created_at.replace("T"," "))).join("")||"No notifications");
    let emergency=false;
    if(screen==="alert"){
      const a=data.notifications.find(a=>a.notification_id===selectedAlert);
      emergency=a&&!a.resolved&&a.type==="EMERGENCY_SOS";
      const isEnv=a&&(a.category==="ENVIRONMENT"||String(a.type||"").startsWith("ENV_"));
      const envDetails=isEnv?`<p>Temp · ${a.temperature_c!==null&&a.temperature_c!==undefined?Number(a.temperature_c).toFixed(1)+"°C":"No reading"}<br>Humidity · ${a.humidity_pct!==null&&a.humidity_pct!==undefined?Number(a.humidity_pct).toFixed(0)+"% RH":"No reading"}${a.configured_limit?"<br>Limit · "+esc(a.configured_limit):""}</p>`:"";
      html=!a?"No longer active":`<h3>${emergency?"Emergency SOS":esc(a.title)}</h3>
        <b>${esc(a.patient_name)}</b><small>${a.patient_id} · ${a.priority}</small><small>${esc(a.created_at.replace("T"," "))}</small>
        ${emergency?"":envDetails+`<p>${esc(a.description)}</p>`}
        ${a.resolved?"Resolved":a.status==="ACKNOWLEDGED"?"Alert acknowledged":row("ack","Acknowledge alert","Leaves alert active")}
        ${row("open","Open dashboard →",emergency?"Resolve SOS there":a.patient_id)}`;
    }
    box.classList.toggle("urgent",!!emergency);
    if(html!==last){
      face.innerHTML=html;last=html;
      face.scrollTop=["list","alerts"].includes(screen)?old:0;
      if(document.documentElement.dataset.motion==="full")face.animate([{opacity:.45},{opacity:1}],{duration:180});
      highlight();
    }
  }
  function highlight(){
    const all=[...face.querySelectorAll("button")];
    index=Math.max(0,Math.min(index,all.length-1));
    all.forEach((b,i)=>b.classList.toggle("chosen",i===index));
    if(box.open&&["list","alerts"].includes(screen))all[index]?.scrollIntoView({block:"nearest"});
  }
  face.onclick=async e=>{
    const btn=e.target.closest("button");if(!btn)return;
    index=[...face.querySelectorAll("button")].indexOf(btn);
    const [cmd,key]=btn.dataset.action.split(":");
    if(cmd==="p"){visit("details");id=key;render()}
    if(cmd==="a"){visit("alert");selectedAlert=key;id=key.split(".")[0];render()}
    if(cmd==="open")Care.go(id,"/dashboard");
    if(cmd==="list"||cmd==="alerts")visit(cmd);
    if(cmd==="ack"){
      btn.disabled=true;
      try{await Care.json("/api/caregiver/watch/notifications/"+selectedAlert+"/ack","POST")}
      catch(err){btn.disabled=false;btn.textContent=err.message}
    }
  };
  $("watchHome").onclick=()=>{history=[];screen="overview";index=0;render()};
  $("watchNotes").onclick=()=>visit("alerts");
  $("backWatch").onclick=()=>{
    const prev=history.pop();
    if(prev)({screen,index,id,selectedAlert}=prev);
    else screen="overview";
    render();
  };
  $("closeCompanion").onclick=()=>box.close();
  $("showWatch").onclick=()=>{box.showModal();render()};
  function turn(delta){index+=Math.sign(delta);highlight()}
  crown.onwheel=e=>{e.preventDefault();turn(e.deltaY)};
  let y,drag=false;
  crown.onpointerdown=e=>{y=e.clientY;drag=false;crown.setPointerCapture(e.pointerId)};
  crown.onpointermove=e=>{
    if(crown.hasPointerCapture(e.pointerId)&&Math.abs(e.clientY-y)>10){drag=true;turn(e.clientY-y);y=e.clientY}
  };
  crown.onclick=e=>{if(!drag||!e.detail)face.querySelector(".chosen")?.click()};
  box.onkeydown=e=>{if(["ArrowUp","ArrowDown"].includes(e.key)){e.preventDefault();turn(e.key==="ArrowUp"?-1:1)}};
  return {
    connected(ok){$("watchOnline").textContent=ok?"● Live":"○ Reconnecting"},
    receive(next){
      data=next;
      const sos=active();
      const stamp=sos.map(a=>a.notification_id).sort().join();
      if(stamp!==wasSOS&&sos.length){
        const a=sos.find(n=>!wasSOS.split(",").includes(n.notification_id))||sos[0];
        last="";screen="alert";selectedAlert=a.notification_id;id=a.patient_id;index=0;
        history=[];
      }
      if(!stamp&&wasSOS){screen="overview";index=0}
      wasSOS=stamp;render();
      if(box.open&&screen==="alert"&&box.classList.contains("urgent"))face.scrollTop=0;
    }
  };
})();
