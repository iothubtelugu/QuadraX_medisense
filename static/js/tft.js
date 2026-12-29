window.TFT=(()=>{
  const $=id=>document.getElementById(id),canvas=$("tft"),ctx=canvas.getContext("2d");
  const pages=["home","medication","meals","inventory","environment","notifications","emergency"];
  const names=["Home","Dose","Meals","Stock","Env","Alerts","SOS"];
  let state,page,time,offset=0,back=[],rows=[],message="";
  const dock=$("displayDock");
  $("screenNav").innerHTML=pages.map((p,i)=>`<button class="btn btn-outline" data-page="${p}">${names[i]}</button>`).join("");
  $("openTft").onclick=()=>{dock.scrollIntoView({block:"center",behavior:document.documentElement.dataset.motion==="full"?"smooth":"instant"});canvas.focus({preventScroll:true})};
  async function select(next,remember=true){
    if(!state||state.emergency_active)return;
    if(next===page){offset=0;paint();return}
    try{
      if(remember)back.push(page);
      await Care.json("/api/tft/page","POST",{page:next});
      message="";
    }catch(err){message=err.message;paint()}
  }
  $("screenNav").onclick=e=>{if(e.target.dataset.page)select(e.target.dataset.page)};
  function text(value,x,y,size,color="#eff8ff",max=432){
    ctx.font="600 "+size+"px Segoe UI, sans-serif";ctx.fillStyle=color;
    ctx.fillText(String(value??""),x,y,max);
  }
  function rect(x,y,w,h,color,r=12){
    ctx.fillStyle=color;ctx.beginPath();ctx.roundRect(x,y,w,h,r);ctx.fill();
  }
  function paint(){
    if(!state)return;
    const sos=state.emergency_active,accent=sos?"#ffdbcb":"#6dedda",n=state.next_medication;
    const p=pages.indexOf(page);
    const bg=sos?"#9b142c":"#081d32";
    rect(0,0,480,320,bg,0);
    text("MEDISENSE  /  "+names[p].toUpperCase(),20,33,20,accent,295);
    text(time,342,35,25,"white",120);
    text(state.patient_profile.name+"   ·   "+state.patient_id,20,70,25);
    rows=[];
    if(sos){
      text("SOS ACTIVE",20,139,56);
      text(state.emergency_started_at?.replace("T"," "),20,185,28);
      text("Waiting for caregiver resolution",20,235,23);
      rect(0,268,480,52,"#d32f48",0);text("LOCAL EMERGENCY ALERT",85,302,22);
    }else{
      if(state.hardware.lcd_unavailable)rows=["Simulated TFT unavailable","Check diagnostics"];
      else if(page==="home"){
        rect(16,88,448,99,"#14416a");
        text(n?.medicine||"No scheduled dose",30,128,30);
        const target=state.virtual_clock.upcoming_timeline.find(t=>t.enabled&&t.slot===n?.slot&&t.time===n.time);
        const now=Date.parse(state.server_date+"T"+time+"Z");
        const seconds=target?Math.max(0,Math.floor((Date.parse(target.target_iso+"Z")-now)/1000)):0;
        const countdown=n?.reminder_status==="ACTIVE"?"Due now":seconds&&seconds<86400?
          new Date(seconds*1000).toISOString().slice(11,19):n?.countdown_label;
        text(n?n.time+"   ·   "+countdown:"No upcoming time",30,167,24,accent);
        text(state.system_status.replaceAll("_"," ")+"  ·  "+state.alerts.length+" alerts",20,219,21);
        text("Stock    "+state.slots.map(s=>"S"+s.slot+"  "+s.inventory.remaining).join("    "),20,251,21,accent);
      }else if(page==="medication"){
        const current=state.slots.filter(s=>s.state!=="SCHEDULED").sort((a,b)=>String(b.state_changed_at).localeCompare(String(a.state_changed_at)));
        rows=current.flatMap(s=>["S"+s.slot+" · "+s.medicine+" × "+(s.dose_quantity||s.tablets_per_dose),s.status_label]);
        if(n)rows.push("Next · "+n.time+"   S"+n.slot+"   "+n.medicine+" × "+n.tablets_per_dose);
        if(!rows.length)rows=["No active dose"];
      }else if(page==="meals"){
        rows=state.plan.timeline.map(i=>i.time+"   "+i.name+(i.slot?"   S"+i.slot+" × "+i.quantity:"   ·   Meal"));
      }else if(page==="inventory"){
        rows=state.slots.map(s=>"S"+s.slot+"  "+s.medicine+"   "+s.inventory.remaining+" / "+s.inventory.capacity+(s.inventory.low?"   LOW":""));
      }else if(page==="environment"){
        const env=state.environment;
        if(!env){
          rows=["Virtual DHT11 unavailable","Check backend telemetry"];
        }else{
          const ok=env.sensor_status==="ONLINE";
          const tVal=ok&&env.temperature_c!==null?Number(env.temperature_c).toFixed(1)+"°C":"—";
          const hVal=ok&&env.humidity_pct!==null?Number(env.humidity_pct).toFixed(0)+"% RH":"—";
          const tWarn=/HIGH|LOW/.test(env.temp_condition);
          const hWarn=/HIGH|LOW/.test(env.humidity_condition);
          rect(16,84,218,96,tWarn?"#5a2030":"#14416a");
          text("TEMP (VIRTUAL DHT11)",28,110,15,tWarn?"#ffb996":"#8fbde0",194);
          text(tVal,28,158,40,tWarn?"#ffdbcb":"#ffffff",194);
          rect(246,84,218,96,hWarn?"#5a2030":"#14416a");
          text("HUMIDITY (RH)",258,110,15,hWarn?"#ffb996":"#8fbde0",194);
          text(hVal,258,158,40,hWarn?"#ffdbcb":accent,194);
          const cond=String(env.chamber_condition||"UNKNOWN").replaceAll("_"," ");
          rect(16,188,448,32,ok?"#10344d":"#5f1e2e",8);
          text("Sensor: "+env.sensor_status+"  ·  "+cond,28,210,17,ok?accent:"#ffd2c2",424);
          const latestEnv=(env.active_alerts||[])[0];
          rect(16,226,448,32,latestEnv?"#522334":"#102d46",8);
          text(latestEnv?latestEnv.priority+" · "+latestEnv.title:"No active environmental alerts",28,248,17,latestEnv?"#ffb996":"#c9e6f8",424);
        }
      }else if(page==="notifications"){
        rows=[...state.alerts.map(a=>a.priority+" · "+a.title),...state.events.filter(e=>e.event_type==="REMINDER_ACTIVE").map(e=>e.time+" · Reminder · "+e.medicine)];
        if(!rows.length)rows=["No notifications"];
      }else rows=["No active SOS","Use the red SOS button for a local alert."];
      if(page!=="environment"){
        if(offset>=rows.length)offset=0;
        rows.slice(offset,offset+4).forEach((line,i)=>{
          rect(16,84+44*i,448,40,i%2?"#102d46":"#153d5c");
          text(line,28,112+44*i,22,/LOW|CRITICAL|HIGH/.test(line)?"#ffb996":accent,420);
        });
      }
      rect(0,266,480,54,"#145176",0);
      text("‹ Back",18,301,22);text("Home",148,301,21);
      text((p+1)+" / "+pages.length,259,301,19,accent);
      text(offset+4<rows.length?"More ›":"Next ›",376,301,22);
    }
    if(message&&!sos)text(message,16,260,17,"#ffab98");
    $("flatDisplay").getContext("2d").drawImage(canvas,0,0);
    $("screenLabel").textContent=names[p]+" · "+(p+1)+" / "+pages.length;
    document.dispatchEvent(new Event("tftpaint"));
  }
  function navigate(x,y){
    if(!state||state.emergency_active)return;
    if(y>260&&x<125)select(back.pop()||"home",false);
    else if(y>260&&x<230)select("home");
    else if(offset+4<rows.length){offset+=4;paint()}
    else select(pages[(pages.indexOf(page)+1)%pages.length]);
  }
  for(const el of [canvas,$("flatDisplay")])el.onclick=e=>{
    const rect=el.getBoundingClientRect();navigate(480*(e.clientX-rect.left)/rect.width,320*(e.clientY-rect.top)/rect.height);
  };
  canvas.onkeydown=e=>{
    if(e.key==="ArrowRight")navigate(430,300);
    if(e.key==="ArrowLeft")navigate(40,300);
    if(e.key==="Home")select("home");
  };
  return {
    tick(t){if(t!==time){time=t;paint()}},
    update(data){
      state=data;time=data.server_clock_hm;
      const changed=page!==data.tft.page;
      page=data.tft.page;
      if(changed){
        offset=0;
        if(document.documentElement.dataset.motion==="full")canvas.animate([{opacity:.6},{opacity:1}],{duration:210});
      }
      dock.classList.toggle("urgent",data.emergency_active);
      for(const b of $("screenNav").children){
        b.setAttribute("aria-pressed",b.dataset.page===page);b.disabled=data.emergency_active;
      }
      paint();
    }
  };
})();
