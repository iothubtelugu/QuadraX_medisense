// Shared by the caregiver and dispenser screens. Only server snapshots set stock.
const Inventory = (() => {
  let slots = [], notify;
  const dialog = document.createElement("dialog");
  dialog.className = "refill-dialog";
  dialog.setAttribute("aria-labelledby","refill-title");
  dialog.innerHTML = `<form>
    <strong id="refill-title">Refill compartment</strong>
    <p></p>
    <label for="refill-count">Tablets to add</label>
    <div class="refill-input"><input id="refill-count" type="number" inputmode="numeric" min="1" step="1" required autofocus>
      <button class="btn btn-soft-blue" type="button">Fill to capacity</button></div>
    <output></output><div role="alert"></div>
    <footer><button class="btn btn-outline" type="button">Cancel</button>
    <button class="btn btn-primary" type="submit">Confirm refill</button></footer>
  </form>`;
  document.body.append(dialog);
  const form = dialog.querySelector("form"), input = form.querySelector("input");
  const [fill,cancel,submit] = form.querySelectorAll("button");
  const error = form.querySelector('[role="alert"]');
  dialog.oncancel = event => { if (submit.disabled) event.preventDefault(); };
  cancel.onclick = () => dialog.close();
  fill.onclick = () => { input.value = input.max; input.oninput(); };
  const busy = s => ["REMINDER_ACTIVE","DISPENSED","PASSAGE_DETECTED"].includes(s.state);
  function control(slot) {
    const s = slots.find(item => item.slot === slot);
    return `<button type="button" class="btn btn-sm btn-soft-blue" data-refill="${slot}" aria-label="Refill slot ${slot}"
      ${!s || busy(s) || s.inventory.remaining >= s.inventory.capacity ? "disabled" : ""}>Refill</button>`;
  }
  const detail = document.createElement("dialog");
  detail.className = "refill-dialog supply-detail";
  detail.setAttribute("aria-labelledby","stock-title");
  detail.innerHTML = `<div class="detail-title"><strong id="stock-title"></strong>
    <button class="btn btn-outline" aria-label="Close inventory">×</button></div>
    <p></p><dl></dl><div class="detail-actions"></div>`;
  document.body.append(detail);
  let selected, blocked = false;
  detail.querySelector("button").onclick = () => detail.close();
  function percent(s) {
    return Math.round(100 * s.inventory.remaining / s.inventory.capacity);
  }
  function refreshDetail() {
    const s = slots.find(item=>item.slot===selected);
    if (!s) return;
    const inv=s.inventory, f=s.forecast;
    detail.querySelector("strong").textContent = "Slot " + s.slot + " · " + s.medicine;
    detail.querySelector("p").textContent = plan(s);
    const rows = [
      ["Available",inv.remaining + " / " + inv.capacity + " · " + percent(s) + "%"],
      ["Low-stock alert",inv.threshold+" tablets"],
      ["Next scheduled",s.enabled ? inv.next_time+" × "+inv.next_quantity : "Paused"],
      ["Complete doses",s.enabled ? inv.doses_left : "—"],
      ["Estimated supply",s.enabled ? f.days_supply+" days" : "—"],
      ["Stock reminder",inv.low ? "Active" : f.reminder_date || "—"],
      ["Refill before",f.refill_before?.replace("T"," · ") || "—"]
    ];
    const dl=detail.querySelector("dl");
    dl.replaceChildren();
    for(const [label,value] of rows){
      for(const [tag,text] of [["dt",label],["dd",value]]){
        const el=document.createElement(tag);el.textContent=text;dl.append(el);
      }
    }
    const actions=detail.querySelector(".detail-actions");
    const button=actions.querySelector("button");
    if (button && Number(button.dataset.refill)===s.slot) {
      button.disabled=busy(s) || inv.remaining>=inv.capacity;
    } else {
      actions.innerHTML=control(s.slot);
    }
  }
  function row(s){
    const {remaining:n,capacity,low,threshold,insufficient} = s.inventory;
    return `<div class="stock-row" data-stock="${s.slot}" data-level="${insufficient?"empty":low?"low":"ok"}">
      <button type="button" class="stock-open" data-details="${s.slot}" aria-haspopup="dialog" title="Stock details · Alert at ${threshold}">
        <b>${n} / ${capacity}</b> ${percent(s)}% <svg class="icon" aria-hidden="true"><use href="/static/img/icons.svg#arrow"/></svg>
        <span><i style="width:${100*n/capacity}%"></i></span>
      </button>${control(s.slot)}</div>`;
  }
  document.addEventListener("click",event=>{
    if (blocked) return;
    const opener = event.target.closest("[data-details]");
    if(opener){
      selected=Number(opener.dataset.details);
      refreshDetail();
      detail.showModal();
      return;
    }
    const button = event.target.closest("[data-refill]");
    if(!button || button.disabled)return;
    if(detail.open) detail.close();
    const slot = Number(button.dataset.refill);
    const {medicine,inventory:{remaining:expected,capacity,threshold,next_quantity}} = slots.find(s=>s.slot===slot);
    dialog.querySelector("strong").textContent = "Refill slot " + slot;
    dialog.querySelector("p").textContent = medicine + " · " + expected + " of " + capacity + " tablets remaining";
    error.textContent = "";
    input.max = capacity-expected;
    input.value = Math.min(10,capacity-expected);
    input.oninput = () => {
      const total = expected+input.valueAsNumber;
      dialog.querySelector("output").textContent = input.validity.valid ?
        `After refill · ${total} / ${capacity} tablets${total<next_quantity?" · Insufficient for a dose":total<=threshold?" · Still low":""}` :
        `Enter a whole number from 1 to ${input.max}.`;
    };
    input.oninput();
    form.onsubmit = async e=>{
      e.preventDefault();
      if(submit.disabled)return;
      submit.disabled = cancel.disabled = true;
      try{
        const result = await Medi.request("/api/inventory/refill",{method:"POST",
          headers:{"Content-Type":"application/json"},body:JSON.stringify({slot,medicine,expected,quantity:input.valueAsNumber})});
        dialog.close();
        notify(`Slot ${slot} refilled · ${result.inventory.remaining} tablets`,"ok");
      }catch(err){error.textContent = err.message;}
      finally{submit.disabled = cancel.disabled = false;}
    };
    dialog.showModal();
  });
  function plan(s) {
    return s.times.map(t => t + " × " + s.quantities[t]).join(" · ");
  }
  return {row,control,plan,update(data,toast){slots=data.slots;notify=toast;
    blocked = Boolean(data.emergency_active || (data.auth_session?.locked && document.getElementById("sessionLockModal")));
    if (blocked) {
      if(dialog.open) dialog.close();
      if(detail.open) detail.close();
    } else if(detail.open) refreshDetail();}};
})();
