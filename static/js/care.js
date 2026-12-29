/* Bind the page to one immutable patient. Navigation discards all previous view state. */
const Care = (() => {
  const $ = id=>document.getElementById(id), pid=Medi.pid;
  const esc = value=>String(value??"").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  const pct = value=>value==null?"—":value+"%";
  const route = "/api/patients/"+pid;
  const json=(url,method,body)=>Medi.request(url,{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  let live, group, planStamp="", socket, lastSeen=0, reconnect, failures=0, rosterStamp, lastSOS="";
  const dashboard=!!$("panel-overview"), home=dashboard&&!new URLSearchParams(location.search).has("patient_id");
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  const motion=()=>{
    const mode=group?.animation||live?.animation||"full";
    $("motion").value=mode;
    document.documentElement.dataset.motion=mode==="full"&&reduced.matches?"reduced":mode;
  };
  reduced.addEventListener("change",motion);
  function flash(el) {
    if(!el||document.documentElement.dataset.motion!=="full")return;
    el.classList.remove("care-flash");
    void el.offsetWidth;
    el.classList.add("care-flash");
  }
  function go(id,path=location.pathname) {
    if(document.querySelector('[data-dirty="true"]')&&!confirm("Leave this patient and discard unsaved changes?")) {
      $("patientPicker").value=pid; return;
    }
    location.assign(path+(id?"?patient_id="+encodeURIComponent(id):""));
  }
  document.querySelectorAll(".mode-switch-link").forEach(a=>a.search="?patient_id="+pid);
  if($("patientQr")) $("patientQr").src=Medi.scoped("/api/qr?target=dashboard");
  $("patientPicker").onchange=e=>go(e.target.value);
  $("allPeople").onclick=()=>go(null,"/dashboard");
  $("motion").onchange=async e=>{
    try{await json("/api/caregiver/animation","PUT",{mode:e.target.value})}
    catch(error){motion();alert(error.message)}
  };
  const modal=document.createElement("dialog");
  modal.id="careDialog";modal.className="care-dialog";
  document.body.append(modal);
  function dialog(title,html,submit){
    modal.innerHTML=`<form><div class="care-head"><h2>${esc(title)}</h2><button type="button" class="btn btn-outline" aria-label="Close">×</button></div>
      ${html}<p role="alert"></p><footer><button class="btn btn-primary" type="submit">Save changes</button></footer></form>`;
    modal.querySelector("button").onclick=()=>modal.close();
    const form=modal.querySelector("form");
    form.oninput=()=>{form.dataset.dirty="true";form.querySelector(".preview")?.replaceChildren()};
    modal.onclose=()=>{modal.replaceChildren()};
    form.onsubmit=async e=>{
      e.preventDefault();
      const save=form.querySelector("[type=submit]");save.disabled=true;
      try{await submit(form);modal.close()}catch(err){form.querySelector('[role=alert]').textContent=err.message}
      finally{save.disabled=false}
    };
    modal.showModal();
    return form;
  }
  function profile(person){
    const id=person?.patient_id;
    const form=dialog(id?"Edit "+id:"Add patient",`
      <label>Display name<input name="patientName" value="${esc(person?.name)}" maxlength="60" required placeholder="Synthetic name"></label>
      <label>Profile notes<textarea maxlength="300" name="notes" placeholder="Use synthetic information only">${esc(person?.notes)}</textarea></label>
      <label class="care-check"><input type="checkbox" name="active" ${person?.active!==false?"checked":""}> Active monitoring</label>
      ${id&&!person.active?'<button type="button" class="btn btn-red" data-archive>Archive patient</button>':""}`,
      async f=>{
        const input=f.elements;
        await json("/api/patients"+(id?"/"+id:""),id?"PUT":"POST",
          {name:input.patientName.value,notes:input.notes.value,active:input.active.checked});
      });
    const archive=form.querySelector("[data-archive]");
    if(archive)archive.onclick=async()=>{
      if(prompt("History will be retained. Type "+id+" to archive this patient.")!==id)return;
      try{await json("/api/patients/"+id+"?confirm="+id,"DELETE");modal.close()}
      catch(err){form.querySelector('[role=alert]').textContent=err.message}
    };
  }
  function cards(){
    const term=$("personSearch").value.trim().toLowerCase();
    $("personCards").innerHTML=group.patients.filter(p=>(p.name+" "+p.patient_id).toLowerCase().includes(term)).map(p=>`
      <article class="person" data-status="${p.status}">
        <button class="person-main" data-open="${p.patient_id}">
          <span class="care-head"><span class="initial">${esc(p.name.trim().split(/\s+/).slice(0,2).map(n=>n[0]).join(""))}</span>
          <span class="person-title"><strong>${esc(p.name)}</strong><small>${p.patient_id}</small></span>
          <span class="care-status">${p.status}</span></span>
          <span class="up-next"><small>${p.pending?"DUE NOW":"NEXT MEDICATION"}</small>
            <span class="care-head"><strong>${esc(p.next?.medicine||"No upcoming dose")}</strong><b>${p.next?.time||"—"}</b></span></span>
          <span class="care-head"><span><small>7-day adherence</small><b>${pct(p.adherence)}</b></span><span><small>Active alerts</small><b>${p.alert_count}</b></span></span>
          ${p.environment ? `<span class="roster-env ${p.environment.sensor_status !== "ONLINE" ? "fault" : ""}">${p.environment.sensor_status === "ONLINE" && p.environment.temperature_c !== null ? `Chamber · ${Number(p.environment.temperature_c).toFixed(1)}°C · ${Number(p.environment.humidity_pct).toFixed(0)}% RH` : `Chamber · ${esc(p.environment.sensor_status.replaceAll("_", " "))}`}${p.environment.env_alert_count ? ` · ${p.environment.env_alert_count} alert${p.environment.env_alert_count === 1 ? "" : "s"}` : ""}</span>` : ""}
          <span class="stock-four">${p.stock.map((n,i)=>`<span class="${p.low.includes(i+1)?"low":""}">S${i+1} · ${n}<i style="width:${n*100/36}%"></i></span>`).join("")}</span>
        </button><footer><button data-edit="${p.patient_id}">Edit profile</button><button data-open="${p.patient_id}">Open dashboard →</button></footer>
      </article>`).join("")||"<p>No matching patients.</p>";
  }
  function roster(){
    if(!home)return;
    const root=$("roster");
    if(root.hidden){
      root.hidden=false;document.body.classList.add("all-mode");
      root.innerHTML=`<div class="roster-hero"><div class="care-head"><div><small>MEDISENSE AI &nbsp; / &nbsp; CAREGIVER</small><h1>Patient overview</h1></div>
        <button id="addPatient" class="btn btn-primary">＋ Add patient</button></div><div id="rosterStats"></div></div>
        <div class="care-head search-row"><h2>Patient directory</h2><input type="search" id="personSearch" placeholder="Search name or ID" aria-label="Find patient"></div>
        <div id="personCards"></div><p class="care-foot">Stock shows tablets remaining in slots 1–4. A dash means no eligible outcomes in the last seven days.</p>`;
      $("addPatient").onclick=()=>profile();
      $("personSearch").oninput=cards;
      root.onclick=e=>{
        const {open,edit}=e.target.closest("button")?.dataset||{};
        if(open)go(open);
        if(edit)profile(group.patients.find(p=>p.patient_id===edit));
      };
    }
    const stamp=JSON.stringify(group.patients);
    if(rosterStamp===stamp)return;
    rosterStamp=stamp;
    $("rosterStats").innerHTML=Object.entries({total:"Registered",active:"Active",attention:"Attention",emergencies:"SOS",pending:"Pending"}).map(([key,label])=>`<div><b>${group.counts[key]}</b>${label}</div>`).join("");
    cards();
  }
  if(home){
    document.body.classList.add("all-mode");
    $("appLoader").classList.add("hidden");
  }
  function connection(ok){
    Companion.connected(ok);
    if(home){
      const badge=$("wsBadge");
      badge.lastElementChild.textContent=ok?"Live sync":"Reconnecting";
      badge.classList.toggle("offline",!ok);
    }
  }
  function receive(data){
    group=data;motion();
    const patient=data.patients.find(p=>p.patient_id===pid);
    if(!patient&&!home){
      const next=data.patients.find(p=>p.active);
      location.replace(!dashboard&&next?"/device?patient_id="+next.patient_id:"/dashboard");return;
    }
    if(patient&&!home){
      document.body.classList.toggle("inactive-patient",!patient.active);
      document.querySelectorAll('[role=tabpanel]').forEach(p=>p.inert=!patient.active);
    }
    if(home&&data.patients.length) {
      $("patientPicker").hidden=true;
      document.querySelector(".tab-shell").hidden=true;
    }
    const options=data.patients.map(p=>`<option value="${p.patient_id}">${esc(p.name)} · ${p.patient_id}${p.active?"":" · Inactive"}</option>`).join("");
    if($("patientPicker").dataset.stamp!==options){
      $("patientPicker").innerHTML=options;$("patientPicker").value=pid;$("patientPicker").dataset.stamp=options;
    }
    roster();
    const activeNotes=data.notifications.filter(n=>!n.resolved);
    const badge=$("noteCount");
    const noteIds=activeNotes.map(n=>n.notification_id);
    const previous=badge.dataset.ids;
    if(previous!==undefined){
      const incoming=activeNotes.find(n=>!previous.split(",").includes(n.notification_id));
      if(incoming){
        flash(badge);
        if(!data.patients.some(p=>p.emergency)&&live?.settings.visual_notifications!==false){
          const notice=document.createElement("div");
          notice.className="care-alert";notice.setAttribute("role","status");
          notice.textContent=incoming.patient_name+" · "+incoming.title;
          document.body.append(notice);setTimeout(()=>notice.remove(),4600);
        }
      }
    }
    badge.dataset.ids=noteIds.join(",");badge.textContent=noteIds.length;
    const urgent=data.patients.filter(p=>p.emergency);
    const stamp=urgent.map(p=>p.patient_id).join();
    $("crossSOS").innerHTML=urgent.map(p=>`<a href="/dashboard?patient_id=${p.patient_id}">SOS · ${esc(p.name)} · ${p.patient_id} &nbsp; Review emergency →</a>`).join("");
    if(stamp && stamp!==lastSOS){
      document.querySelectorAll("dialog[open]:not(#companion)").forEach(d=>d.close());

    }
    if(stamp!==lastSOS)sound(live?.hardware.buzzer_pattern||"OFF");
    lastSOS=stamp;

    if(home){
      const firstActive=data.patients.find(p=>p.active);
      if(firstActive)document.querySelectorAll(".mode-switch-link").forEach(a=>a.search="?patient_id="+firstActive.patient_id);
    }
    Companion.receive(data);
  }
  function connect(){
    if(document.documentElement.dataset.legacy)return;
    clearTimeout(reconnect);
    if(socket){socket.onclose=null;socket.close()}
    socket=new WebSocket((location.protocol==="https:"?"wss://":"ws://")+location.host+"/ws/care");
    lastSeen=Date.now();
    const active=socket;
    socket.onmessage=e=>{
      if(socket!==active)return;
      const packet=JSON.parse(e.data);lastSeen=Date.now();failures=0;
      if(packet.type==="LOCKED"){location.replace("/login");return}
      if(packet.type==="CARE_UPDATE"){connection(true);receive(packet.data)}
    };
    socket.onclose=()=>{
      connection(false);
      reconnect=setTimeout(connect,Math.min(10000,600*2**failures++));
      Medi.request("/api/caregiver/watch/state").then(d=>{if(active===socket&&socket.readyState!==1)receive(d)}).catch(()=>{});
    };
  }
  setInterval(()=>{
    if(socket?.readyState===1){
      if(Date.now()-lastSeen>18000)socket.close();
      else socket.send("sync");
    }
  },8000);
  addEventListener("online",connect);
  addEventListener("DOMContentLoaded",connect);

  function line(items,preview=false){
    const now=live.server_clock_hm.slice(0,5);
    const anchor=items.filter(i=>i.kind==="meal"&&i.time<=now).at(-1);
    const next=items.find(i=>i.kind==="dose"&&i.time>now&&i.status==="SCHEDULED");
    return items.map(i=>{
      const status=i.status==="ACKNOWLEDGED"?Medi.ackLabel:i.status?.replaceAll("_"," ");
      const notes=[i.sequence,i.requires_ack?"Requires prior ACK":"",i.notes,i.reason,i.warning?"Check available stock":""].filter(Boolean).map(esc).join(" · ");
      return `<div class="meal-row ${i.kind} ${i===anchor||i===next?"current":""}" data-state="${i.status||"anchor"}">
        <time>${i.time}</time><div><b>${esc(i.name)}</b> ${i.slot?" · S"+i.slot+" × "+i.quantity:""}
        ${notes?`<small>${notes}</small>`:""}</div><span>${preview?(i.warning?"Low stock":""):status||"Meal"}</span></div>`;
    }).join("");
  }
  function renderPlan(){
    const plan=live.plan;
    const stamp=JSON.stringify([plan,live.server_clock_hm.slice(0,5)]);
    if(stamp===planStamp)return;
    planStamp=stamp;
    const root=$("builder")||$("devicePlan");
    root.innerHTML=`<div class="care-head"><div><small>DAILY PLAN · ${pid}</small><h2>Meals & medication</h2></div>
      ${dashboard?'<button class="btn btn-primary" id="newSequence">＋ Sequence</button>':""}</div>
      <div class="anchor-times">${Object.entries(plan.meals).map(([k,v])=>`<span>${k} <b>${v}</b></span>`).join("")}
      ${dashboard?'<button id="editMeals" class="btn btn-outline">Edit meals</button>':""}</div>
      ${dashboard?`<div id="sequenceList">${plan.sequences.map(seq=>`<button class="btn btn-outline" data-seq="${seq.sequence_id}">Edit · ${esc(seq.name)} (${seq.steps.filter(s=>s.enabled).length}/${seq.steps.length})</button>`).join("")}</div>`:""}
      <div class="care-head plan-caption"><strong>Today</strong><span id="sequenceCount"></span></div><div class="meal-lines">${line(plan.timeline)}</div>
      ${dashboard?"<small>Enter only prescribed instructions. Fixed times below run alongside enabled sequences. Acknowledgement never confirms ingestion.</small>":""}`;
    if(dashboard){
      $("newSequence").onclick=()=>editor();
      $("editMeals").onclick=()=>editor(null,true);
      root.querySelectorAll("[data-seq]").forEach(b=>b.onclick=()=>editor(plan.sequences.find(s=>s.sequence_id===b.dataset.seq)));
    }
  }
  function editor(seq,meals=false){
    const plan=live.plan, base=live.schedules;
    const revision=plan.revision;
    const url=route+(meals?"/meals":"/sequences"+(seq?"/"+seq.sequence_id:""))+"?revision="+revision;
    const method=meals||seq?"PUT":"POST";
    let preview="";
    const form=dialog(meals?"Meal anchors":seq?"Edit sequence":"New sequence",
      `<p>${esc(live.patient_profile.name)} · ${pid} · Copy the prescribed plan. Times use the simulated clock.</p>
       ${meals?`<div class="step-grid">${Object.entries(plan.meals).map(([k,v])=>`<label>${k}<input name="${k}" type="time" value="${v}" required></label>`).join("")}</div>`:
       `<label>Sequence name<input required maxlength="60" name="title" value="${esc(seq?.name)}" placeholder="e.g. Lunch"></label>
       <div id="stepRows"></div><button type="button" id="addStep" class="btn btn-outline">＋ Add step</button>`}
       <div class="preview"></div>`, async f=>{
        const body=read();
        if(preview!==JSON.stringify(body))throw Error("Preview your changes first.");
        await json(url,method,body);
      });
    const footer=form.querySelector("footer"),save=footer.querySelector("button");
    save.disabled=true;
    footer.insertAdjacentHTML("afterbegin",`${seq?'<button type="button" id="deleteSeq" class="btn btn-red">Delete</button>':""}<button type="button" class="btn btn-outline" id="previewPlan">Preview</button>`);
    const error=form.querySelector('[role=alert]');
    const invalidate=()=>{preview="";save.disabled=true;form.oninput()};
    form.addEventListener("input",()=>{preview="";save.disabled=true});
    if(seq)$("deleteSeq").onclick=async()=>{
      if(!confirm("Remove this sequence? History will be retained."))return;
      try{await json(url,"DELETE");modal.close()}catch(err){error.textContent=err.message}
    };
    function append(s={}){
      const row=document.createElement("fieldset");
      const opt=(v,t)=>`<option value="${v}" ${s.anchor===v?"selected":""}>${t}</option>`;
      row.innerHTML=`<div class="care-head"><b></b><button type="button" class="btn btn-outline">Remove</button></div>
        <div class="step-grid"><label>Slot & medicine<select name="slot" required><option value="">Select medicine</option>${base.map(m=>`<option value="${m.slot}" ${s.slot===m.slot?"selected":""}>S${m.slot} · ${esc(m.medicine)}</option>`).join("")}</select></label>
        <label>Tablets<input type="number" name="qty" min="1" max="36" value="${s.quantity??""}" required></label>
        <label>Timing<select name="anchor" required><option value="">Choose timing</option>${opt("breakfast","Breakfast")+opt("lunch","Lunch")+opt("dinner","Dinner")+opt("fixed","Exact time")+opt("previous","Previous step")}</select></label>
        <label>Relation<select name="relation"><option value="before">Before</option><option value="after">After</option></select></label>
        <label>Minutes<input type="number" name="offset" min="0" max="1439" value="${s.offset??""}" required></label>
        <label>Exact time<input type="time" name="fixed" value="${s.time||""}" required></label>
        <label>Notes<input name="notes" maxlength="300" value="${esc(s.notes)}"></label></div>
        <label class="care-check"><input type="checkbox" name="enabled" ${s.enabled===false?"":"checked"}> Enabled</label>
        <label class="care-check"><input type="checkbox" name="ack" ${s.requires_ack?"checked":""}> Require previous step acknowledgement</label>`;
      $("stepRows").append(row);
      const fields=row.elements;
      fields.relation.value=s.relation||"before";
      fields.anchor.onchange=()=>{
        const fixed=fields.anchor.value==="fixed",prev=fields.anchor.value==="previous";
        for(const [field,disabled] of [[fields.fixed,!fixed],[fields.offset,fixed],[fields.relation,fixed||prev]]){
          field.disabled=disabled;field.parentElement.hidden=disabled;
        }
        if(prev)fields.relation.value="after";
      };
      fields.anchor.onchange();
      row.querySelector("button").onclick=()=>{row.remove();number();invalidate()};
      number();
    }
    function number(){
      form.querySelectorAll("fieldset").forEach((row,i)=>row.querySelector("b").textContent="Step "+(i+1));
    }
    if(!meals){
      (seq?.steps||[{}]).forEach(append);
      $("addStep").onclick=()=>{append();invalidate()};
    }
    function read(){
      if(meals)return Object.fromEntries(new FormData(form));
      return {name:form.elements.title.value,steps:[...form.querySelectorAll("fieldset")].map(row=>{
        const f=row.elements,slot=Number(f.slot.value),anchor=f.anchor.value;
        return {slot,medicine:base[slot-1]?.medicine,quantity:Number(f.qty.value),anchor,relation:f.relation.value,
          offset:anchor==="fixed"?0:Number(f.offset.value),time:anchor==="fixed"?f.fixed.value:null,
          notes:f.notes.value,enabled:f.enabled.checked,requires_ack:f.ack.checked};
      })};
    }
    $("previewPlan").onclick=async()=>{
      if(!form.reportValidity())return;
      const body=read();error.textContent="";
      try{
        const result=await json(url+"&preview=true",method,body);
        if(JSON.stringify(body)!==JSON.stringify(read()))return;
        preview=JSON.stringify(body);save.disabled=false;
        form.querySelector(".preview").innerHTML="<h3>Daily preview</h3>"+line(result.timeline,true);
        form.querySelector(".preview").scrollIntoView({block:"nearest"});
      }catch(err){error.textContent=err.message}
    };
  }
  function tick(clock){
    if(!live)return;
    const seconds=t=>t.split(":").reduce((a,b)=>60*a+Number(b),0);
    const now=seconds(clock.time);
    const times=live.plan.timeline.filter(i=>i.sequence).map(i=>seconds(i.time+":00")-now);
    const diff=Math.min(...times.filter(n=>n>0),...times.map(n=>86400+n));
    const active=live.plan.timeline.find(i=>i.sequence&&["REMINDER_ACTIVE","DISPENSED","PASSAGE_DETECTED"].includes(i.status));
    if($("sequenceCount"))$("sequenceCount").textContent=active?"In progress · S"+active.slot:
      times.length?"Next step in "+new Date(diff*1000).toISOString().slice(11,19):"";
    window.TFT?.tick(clock.time);
  }
  function update(data){
    const old=live;live=data;motion();
    if(data.emergency_active&&modal.open)modal.close();
    renderPlan();
    window.TFT?.update(data);
    tick({time:data.server_clock_hm});
    if(old)requestAnimationFrame(()=>{
      for(const s of data.slots){
        const last=old.slots[s.slot-1];
        if(last.inventory.remaining!==s.inventory.remaining)document.querySelectorAll('[data-stock="'+s.slot+'"]').forEach(flash);
        if(s.state!==last.state){flash($("watchAssembly"));flash($("kpiAdherence"));flash($("dailySchedule"))}
      }
      if(old.emergency_active!==data.emergency_active)flash($("watchAssembly"));
    });
  }
  function sound(local){
    const alarm=group?.patients.some(p=>p.emergency&&p.sound);
    window.mediSenseAudio?.setPattern(alarm?"SOS":live?.settings.audio_notifications===false?"OFF":local);
  }
  return {update,tick,esc,go,json,pct,sound,get data(){return live}};
})();
