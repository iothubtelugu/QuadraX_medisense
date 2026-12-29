/**
 * MediSense AI 2.1 — Caregiver Dashboard Controller
 * Patient Overview, Unified Activity Timeline, Smart Notifications, Replay, Reports, Reliability & Demo Lock
 */
(function () {
  const apiPost = Medi.actions(showToast);
  let savedSchedule = "";
  let latestSchedules = [];
  let savingSlots = new Set();
  let settingsStamp = "";
  let reportRequest = 0;
  let settingsInitialized = false;
  let timelineFilter = "all";
  let lastEvents = [];
  let lastAllAlerts = [];
  let currentSettings = {};
  let seenAlertIds = new Set();
  let firstLoadDone = false;
  let sosModalMinimized = false;

  // Read-only Replay player state
  let replayEpisodes = [];
  let replayCurrentEp = null;
  let replayFrameIdx = 0;
  let replayTimer = null;

  const $ = (id) => document.getElementById(id);

  function showToast(msg, kind = "") {
    if (kind === "ok" && !$("sosOverlayModal").classList.contains("hidden")) return;
    const el = $("toast");
    el.textContent = msg;
    el.className = "toast show" + (kind ? ` ${kind}` : "");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => { el.className = "toast"; }, 3000);
  }

  function pushNotifPopup(alert) {
    if (!currentSettings.visual_notifications && currentSettings.visual_notifications !== undefined) return;
    const stack = $("notifStack");
    if (!stack) return;
    const div = document.createElement("div");
    div.className = `notif-popup ${escapeHtml(alert.severity || "info")}`;
    div.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;">
        <strong style="color:var(--navy);">${escapeHtml(alert.title)}</strong>
        <span class="badge p-${String(alert.priority || "medium").toLowerCase()}">${escapeHtml(alert.priority || "MEDIUM")}</span>
      </div>
      <div class="muted" style="margin-top:0.2rem;font-size:0.78rem;">${escapeHtml(alert.description || alert.message)}</div>
    `;
    div.dataset.alertId = alert.id;
    stack.replaceChildren(div);
    setTimeout(() => { div.remove(); }, 5500);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function labelRows(body) {
    const headings = Array.from(body.closest("table").querySelectorAll("th"), cell => cell.textContent);
    for (const row of body.rows) {
      if (row.cells.length === headings.length) Array.from(row.cells).forEach((cell,i) => cell.dataset.label = headings[i]);
    }
  }

  function fmtPct(val) {
    return val === null || val === undefined ? "—" : `${val}%`;
  }

  function paintReplayTft(frame, total) {
    const canvas = $("replayTft");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const emergency = frame?.tft_bg === "emergency" || frame?.event_type === "EMERGENCY_ACTIVE";
    const accentMap = {
      teal: "#6dedda",
      blue: "#7ec8ff",
      green: "#6ef0b4",
      amber: "#ffd075",
      red: "#ff9e96",
    };
    const accent = emergency ? "#ffdbcb" : (accentMap[frame?.tft_accent] || "#6dedda");
    const bg = emergency ? "#9b142c" : "#081d32";
    const cardBg = emergency ? "#7a0e22" : "#12385b";
    const rect = (x, y, w, h, color, r = 12) => {
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, r);
      ctx.fill();
    };
    const drawText = (val, x, y, size, color = "#eff8ff", max = 436) => {
      ctx.font = `600 ${size}px Segoe UI, sans-serif`;
      ctx.fillStyle = color;
      ctx.fillText(String(val ?? ""), x, y, max);
    };

    rect(0, 0, 480, 320, bg, 0);
    const pageTag = frame ? String(frame.tft_page || "replay").toUpperCase() : "IDLE";
    drawText(`MEDISENSE  /  REPLAY · ${pageTag}`, 20, 33, 18, accent, 305);
    drawText(frame?.time || "--:--:--", 344, 34, 22, "#ffffff", 118);

    if (!frame) {
      rect(18, 66, 444, 178, "#102d46", 14);
      drawText("Read-Only Audit Replay", 34, 134, 28, "#eff8ff", 412);
      drawText("Complete a dose or scenario to inspect transitions.", 34, 176, 18, "#9ec2df", 412);
      rect(0, 266, 480, 54, "#145176", 0);
      drawText("READ-ONLY COLOUR TFT", 20, 300, 19, "#eff8ff", 280);
      drawText("0 / 0", 408, 300, 19, accent, 60);
      return;
    }

    const pid = frame.patient_id || Medi.pid;
    drawText(`${pid}   ·   ${frame.date || ""}`, 20, 66, 18, "#b7d5ec", 440);
    rect(18, 82, 444, 118, cardBg, 14);
    drawText(frame.tft_title || frame.lcd_line1 || "Event", 32, 126, 26, "#ffffff", 416);
    drawText(frame.tft_subtitle || frame.lcd_line2 || "", 32, 162, 20, accent, 416);
    drawText(
      `Servo ${frame.servo_open ? "90° OPEN" : "0° CLOSED"}  ·  IR ${frame.ir_detected ? "DETECTED" : "CLEAR"}  ·  ${frame.tablet_count} tab${frame.tablet_count === 1 ? "" : "s"}`,
      32, 189, 15, "#d3e8f8", 416
    );

    const pillColor = frame.alert_generated ? "#5f2030" : "#10324f";
    rect(18, 212, 444, 42, pillColor, 10);
    drawText(frame.message || frame.status || "", 30, 239, 16, frame.alert_generated ? "#ffd2c2" : "#cfe6f8", 420);

    rect(0, 266, 480, 54, emergency ? "#d32f48" : "#145176", 0);
    drawText(emergency ? "LOCAL EMERGENCY REPLAY" : "READ-ONLY COLOUR TFT", 20, 300, 18, "#ffffff", 310);
    drawText(`Step ${frame.step} / ${total}`, 364, 300, 19, accent, 100);
  }

  function selectTabById(tabId) {
    const target = $(tabId);
    if (!target) return;
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));
    tabs.forEach((tab) => {
      const active = tab === target;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    const panelId = target.dataset.panel;
    panels.forEach((panel) => { panel.hidden = panel.id !== panelId; });
    window.scrollTo(0, 0);
    if (panelId === "panel-reports") loadReport();
  }

  function initTabs() {
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    tabs.forEach((tab, idx) => {
      tab.addEventListener("click", () => selectTabById(tab.id));
      tab.addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight") { e.preventDefault(); selectTabById(tabs[(idx + 1) % tabs.length].id); tabs[(idx + 1) % tabs.length].focus(); }
        else if (e.key === "ArrowLeft") { e.preventDefault(); selectTabById(tabs[(idx - 1 + tabs.length) % tabs.length].id); tabs[(idx - 1 + tabs.length) % tabs.length].focus(); }
        else if (e.key === "Home") { e.preventDefault(); selectTabById(tabs[0].id); tabs[0].focus(); }
        else if (e.key === "End") { e.preventDefault(); selectTabById(tabs[tabs.length - 1].id); tabs[tabs.length - 1].focus(); }
      });
    });

    document.querySelectorAll(".qa-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectTabById(btn.dataset.jump);
        if (btn.id === "historyJump") $("unifiedTimelineList").closest("section").scrollIntoView();
      });
    });
  }

  function updateProgressRing(progressId, labelId, subId, stat) {
    const prog = $(progressId), lbl = $(labelId), sub = $(subId);
    const pct = stat && stat.adherence_pct !== null && stat.adherence_pct !== undefined ? stat.adherence_pct : 0;
    const hasData = stat && stat.total_outcomes > 0;
    prog.value = hasData ? pct : 0;
    prog.style.setProperty("--value", hasData ? String(pct) : "0");
    prog.setAttribute("aria-valuetext", hasData ? `${pct}% adherence` : "No eligible outcomes");
    lbl.textContent = hasData ? `${pct}%` : "—";
    sub.textContent = hasData ? `${stat.acknowledged} ACK · ${stat.missed} Missed` : "No outcomes";
  }

  function renderMiniStepper(state) {
    const s = String(state || "SCHEDULED");
    const c1 = s === "SCHEDULED" ? "now" : "done";
    const c2 = s === "DISPENSED" || s === "REMINDER_ACTIVE" ? "now" : s === "DISPENSE_FAULT" ? "fail" : ["PASSAGE_DETECTED", "ACKNOWLEDGED", "MISSED_DOSE"].includes(s) ? "done" : "";
    const c3 = s === "PASSAGE_DETECTED" ? "now" : s === "DISPENSE_FAULT" ? "fail" : ["ACKNOWLEDGED", "MISSED_DOSE"].includes(s) ? "done" : "";
    const c4 = s === "ACKNOWLEDGED" ? "done" : s === "MISSED_DOSE" ? "warn" : "";
    return `
      <div class="mini-steps" aria-label="Dose stage progress">
        <span class="mstep ${c1}">Plan</span>
        <span class="mstep ${c2}">Gate</span>
        <span class="mstep ${c3}">IR</span>
        <span class="mstep ${c4}">ACK</span>
      </div>
    `;
  }

  function openEventModal(ev) {
    $("evModalTitle").textContent = `${ev.medicine} — ${ev.event_type.replace(/_/g, " ")}`;
    $("evModalBody").innerHTML = `
      <div><strong>Event ID:</strong> <span style="font-family:var(--mono);">${escapeHtml(ev.id)}</span></div>
      <div><strong>Timestamp:</strong> <span style="font-family:var(--mono);">${escapeHtml(ev.date)} ${escapeHtml(ev.time)}</span></div>
      <div><strong>Medicine:</strong> ${escapeHtml(ev.medicine)} (${ev.slot ? `Slot ${ev.slot}` : "System"})</div>
      <div><strong>Status:</strong> <span class="badge b-${String(ev.event_type).toLowerCase()}">${escapeHtml(Medi.statusOf(ev))}</span></div>
      <div><strong>Operating Mode:</strong> ${escapeHtml(ev.mode || "SIMULATION")}</div>
      <div style="margin-top:0.35rem;padding:0.65rem;background:var(--surface-alt);border:1px solid var(--border);border-radius:10px;">
        <strong>Details:</strong><br/>${escapeHtml(ev.message)}
      </div>
    `;
    $("eventDetailModal").classList.remove("hidden");
    $("closeEvModalBtn").focus();
  }

  function renderUnifiedTimeline() {
    const medSet = new Set(["PLAN_UPDATED","SEQUENCE_REVIEW","STOCK_REFILLED","STOCK_EMPTY","BLOCKED","SCHEDULE_UPDATED", "REMINDER_ACTIVE", "DISPENSED", "PASSAGE_DETECTED", "ACKNOWLEDGED", "MISSED_DOSE"]);
    const alertSet = new Set(["SEQUENCE_REVIEW","MISSED_DOSE", "DISPENSE_FAULT", "EMERGENCY_ACTIVE", "DEVICE_DISCONNECTED"]);
    const emSet = new Set(["EMERGENCY_ACTIVE", "EMERGENCY_RESOLVED"]);
    const diagSet = new Set(["DIAGNOSTIC_FAULT_INJECTED", "DIAGNOSTIC_FAULT_CLEARED", "DISPENSE_FAULT"]);
    const sysSet = new Set(["DEMO_RESET", "MODE_CHANGED", "SYSTEM_BACKUP_CREATED", "SYSTEM_BACKUP_RESTORED", "DEVICE_DISCONNECTED"]);

    // Deduplicate strictly by unique event ID
    const unique = [];
    const seen = new Set();
    for (const ev of lastEvents) {
      if (ev.id && seen.has(ev.id)) continue;
      if (ev.id) seen.add(ev.id);
      unique.push(ev);
    }

    const filtered = unique.filter((ev) => {
      const t = ev.event_type;
      if (timelineFilter === "medication") return medSet.has(t);
      if (timelineFilter === "alerts") return alertSet.has(t);
      if (timelineFilter === "emergency") return emSet.has(t);
      if (timelineFilter === "diagnostics") return diagSet.has(t);
      if (timelineFilter === "system") return sysSet.has(t) || (diagSet.has(t) && /WS_DISCONNECT|network|websocket/i.test(ev.message));
      return true;
    });

    const box = $("unifiedTimelineList");
    if (!filtered.length) {
      box.innerHTML = `<div class="muted" style="text-align:center;padding:1rem;">No timeline entries match this category.</div>`;
      return;
    }

    box.innerHTML = filtered.map((ev, idx) => `
      <div class="tl-clickable" data-ev-idx="${idx}" tabindex="0" role="button">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:0.45rem;flex-wrap:wrap;">
            ${Medi.eventMark(ev)}<span class="badge b-${String(ev.event_type).toLowerCase()}">${escapeHtml(Medi.statusOf(ev))}</span>
            <strong>${escapeHtml(ev.medicine)}</strong>
            ${ev.slot ? `<span class="slot-pill">Slot ${ev.slot}</span>` : ""}
          </div>
          <span class="muted" style="font-family:var(--mono);font-size:0.74rem;">${escapeHtml(ev.date)} ${escapeHtml(ev.time)}${Medi.stockChange(ev)}</span>
        </div>
        <div class="muted" style="margin-top:0.2rem;font-size:0.78rem;">${escapeHtml(ev.message)}</div>
      </div>
    `).join("");

    box.querySelectorAll(".tl-clickable").forEach((row) => {
      const ev = filtered[Number(row.dataset.evIdx)];
      row.addEventListener("click", () => openEventModal(ev));
      row.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openEventModal(ev); } });
    });
  }

  function renderFilteredAlerts() {
    const prioFilter = $("alertFilterPriority").value;
    const statFilter = $("alertFilterStatus").value;
    const sortBy = $("alertSortBy").value;
    const prioRank = { CRITICAL: 5, HIGH: 4, MEDIUM: 3, LOW: 2, INFORMATION: 1 };

    let list = lastAllAlerts.filter((a) => {
      if (statFilter === "ACTIVE" && a.status === "RESOLVED") return false;
      if (statFilter !== "ACTIVE" && statFilter !== "ALL" && a.status !== statFilter) return false;
      if (prioFilter !== "ALL" && a.priority !== prioFilter) return false;
      return true;
    });

    if (sortBy === "priority") {
      list.sort((a, b) => (prioRank[b.priority] || 0) - (prioRank[a.priority] || 0) || String(b.created_at).localeCompare(String(a.created_at)));
    } else {
      list.sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
    }
    renderAlertCards($("alertList"), list, true);
  }

  function renderAlertCards(containerEl, alerts, fullLifecycle = false) {
    if (!alerts.length) {
      containerEl.innerHTML = `<div class="muted" style="padding:0.4rem 0;">No alerts match this filter.</div>`;
      return;
    }
    containerEl.innerHTML = alerts.map((a) => {
      const pCls = `p-${String(a.priority || "medium").toLowerCase()}`;
      const isResolved = a.status === "RESOLVED";
      return `
        <div class="alert-card ${escapeHtml(a.severity || "info")}">
          <div style="flex:1;min-width:210px;">
            <div style="display:flex;align-items:center;gap:0.4rem;flex-wrap:wrap;margin-bottom:0.2rem;">
              <span class="badge ${pCls}">${escapeHtml(a.priority || "MEDIUM")}</span>
              <span class="badge b-scheduled">${escapeHtml(a.status || "NEW")}</span>
              ${a.slot ? `<span class="slot-pill">Slot ${a.slot}</span>` : ""}
              <span class="muted" style="font-size:0.72rem;font-family:var(--mono);">${escapeHtml((a.created_at || a.timestamp || "").replace("T", " "))}</span>
            </div>
            <h3>${escapeHtml(a.title)}</h3>
            <p>${escapeHtml(a.description || a.message)}</p>
            ${a.resolution_notes ? `<p style="font-size:0.75rem;color:var(--teal-dark);margin-top:0.2rem;"><strong>Note:</strong> ${escapeHtml(a.resolution_notes)}</p>` : ""}
            ${a.response_time_sec !== null && a.response_time_sec !== undefined ? `<p style="font-size:0.72rem;color:var(--muted);">Response time: ${a.response_time_sec}s</p>` : ""}
          </div>
          ${!isResolved ? `
            <div style="display:flex;flex-wrap:wrap;gap:0.35rem;align-items:center;">
              ${fullLifecycle && a.status === "NEW" ? `<button type="button" class="btn btn-sm btn-outline al-act-btn" data-id="${escapeHtml(a.id)}" data-st="VIEWED">Viewed</button>` : ""}
              ${fullLifecycle && a.status !== "ACKNOWLEDGED" ? `<button type="button" class="btn btn-sm btn-soft-blue al-act-btn" data-id="${escapeHtml(a.id)}" data-st="ACKNOWLEDGED">Acknowledge</button>` : ""}
              ${a.type === "LOW_STOCK" ? Inventory.control(a.slot) : `<button type="button" class="btn btn-sm btn-teal al-resolve-btn" data-id="${escapeHtml(a.id)}">Resolve</button>`}
            </div>
          ` : `<span class="badge b-acknowledged">Resolved</span>`}
        </div>
      `;
    }).join("");

    containerEl.querySelectorAll(".al-act-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const res = await apiPost(`/api/alerts/${btn.dataset.id}/transition`, { status: btn.dataset.st });
        if (res) showToast(`Alert marked ${btn.dataset.st}.`, "ok");
      });
    });
    containerEl.querySelectorAll(".al-resolve-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const modal = $("resolveDialog");
        modal.returnValue = "cancel";
        $("resolutionNote").value = "";
        $("resolveTitle").textContent = alerts.find(a => a.id === btn.dataset.id)?.title || "";
        modal.showModal();
        await new Promise(resolve => modal.addEventListener("close", resolve, { once:true }));
        if (modal.returnValue !== "resolve") return;
        const note = $("resolutionNote").value.trim();
        const res = await apiPost(`/api/alerts/${btn.dataset.id}/transition`, { status: "RESOLVED", notes: note });
        if (res) showToast("Alert resolved.", "ok");
      });
    });
  }

  function doseRows(card) {
    return Array.from(card.querySelectorAll(".dose-time"), row => ({
      time: row.querySelector(".sch-time").value,
      quantity: row.querySelector(".sch-quantity").valueAsNumber
    }));
  }

  function schedulePayload(card) {
    const rows = doseRows(card);
    return {
      slot: Number(card.dataset.slot),
      medicine: card.querySelector(".sch-med").value.trim(),
      times: rows.map(row => row.time),
      quantities: Object.fromEntries(rows.map(row => [row.time,row.quantity])),
      enabled: card.querySelector(".sch-enabled").checked
    };
  }

  function updateTotal(card) {
    const values = doseRows(card);
    const total = values.reduce((sum,row) => sum + row.quantity, 0);
    card.querySelector(".daily-total").textContent = values.every(row =>
      Number.isInteger(row.quantity) && row.quantity>0 && row.quantity<=36) ?
      `${total} tablet${total===1?"":"s"} per day` : "Enter 1–36 tablets per time";
  }

  function setTimes(card, rows) {
    const slot = card.dataset.slot;
    const list = card.querySelector(".dose-times");
    list.innerHTML = rows.map(({time,quantity},i)=>{
      const id = slot + (i ? "-" + i : "");
      return `<div class="dose-time">
        <label>Time<input type="time" class="sch-time" id="time-${id}" required value="${escapeHtml(time)}"></label>
        <label>Tablets<input type="number" min="1" max="36" step="1" inputmode="numeric"
          class="sch-quantity" id="qty-${id}" required value="${Number.isFinite(quantity)?quantity:""}"></label>
        ${rows.length>1?`<button type="button" aria-label="Remove time ${i+1} from slot ${slot}" data-remove="${i}">×</button>`:""}
      </div>`;
    }).join("");
    updateTotal(card);
    list.onclick = e => {
      if (!e.target.hasAttribute("data-remove")) return;
      const values = doseRows(card);
      values.splice(Number(e.target.dataset.remove),1);
      setTimes(card, values);
      card.dataset.dirty = "true";
    };
  }

  function renderScheduleCards(schedules) {
    const container = $("scheduleFormContainer");
    container.innerHTML = schedules.map((s) => `
      <article class="sched-card" data-slot="${s.slot}">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span class="slot-pill">COMPARTMENT ${s.slot}</span>
          <label class="toggle"><input type="checkbox" class="sch-enabled" ${s.enabled ? "checked" : ""} /><span>Enabled</span></label>
        </div>
        <div class="field"><label for="med-${s.slot}">Medicine name</label><input id="med-${s.slot}" type="text" class="sch-med" maxlength="40" value="${escapeHtml(s.medicine)}" /></div>
        <div class="field">
          <div class="times-heading"><strong class="daily-total"></strong>
          <button type="button" class="btn btn-sm btn-soft-blue add-time">+ Add time</button></div>
          <div class="dose-times"></div>
        </div>
        <div style="display:flex;gap:0.5rem;justify-content:flex-end;">
          <button type="button" class="btn btn-sm btn-soft-blue sch-trigger" data-slot="${s.slot}">Test Dispense</button>
          <button type="button" class="btn btn-sm btn-teal sch-save-one" data-slot="${s.slot}">Save Slot</button>
        </div>
      </article>
    `).join("");

    container.querySelectorAll(".sch-trigger").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const slot = Number(btn.dataset.slot);
        if (btn.closest(".sched-card")?.dataset.dirty) {
          showToast("Save changes before testing this compartment.","err");
          return;
        }
        const res = await apiPost("/api/demo/trigger", { slot });
        if (res) showToast(`Dispensing Slot ${slot}: ${res.medicine}`, "ok");
      });
    });
    container.querySelectorAll(".sch-save-one").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const card = btn.closest(".sched-card");
        const payload = schedulePayload(card);
        savingSlots.add(payload.slot);
        const res = await apiPost("/api/schedule", payload);
        if (res) syncSchedule(res.schedules, true);
        savingSlots.delete(payload.slot);
        if (res) showToast(`Slot ${payload.slot} saved!`, "ok");
      });
    });
    container.querySelectorAll(".sched-card").forEach(card => {
      card.querySelector(".add-time").onclick = () => {
        setTimes(card, [...doseRows(card), {time:"",quantity:1}]);
        card.dataset.dirty = "true";
        card.querySelector(".dose-time:last-child input").focus();
      };
      card.oninput = () => { card.dataset.dirty = "true"; updateTotal(card); };
    });
  }

  function syncSchedule(schedules, force = false) {
    const stamp = JSON.stringify(schedules);
    if (!force && savedSchedule === stamp) return;
    if (!savedSchedule) renderScheduleCards(schedules);
    for (const item of schedules) {
      const card = document.querySelector(`.sched-card[data-slot="${item.slot}"]`);
      if (card.dataset.dirty && !savingSlots.has(item.slot)) {
        if (JSON.stringify(latestSchedules.find(s => s.slot === item.slot)) !== JSON.stringify(item)) {
          card.dataset.conflict = "true";
        }
        continue;
      }
      card.querySelector(".sch-med").value = item.medicine;
      setTimes(card,item.times.map(time=>({time,quantity:item.quantities[time]})));
      card.querySelector(".sch-enabled").checked = item.enabled;
      delete card.dataset.dirty;
      delete card.dataset.conflict;
    }
    latestSchedules = schedules;
    savedSchedule = stamp;
    $("scheduleConflict").hidden = !document.querySelector(".sched-card[data-conflict]");
  }

  function renderChart(series) {
    const box = $("adherenceChart");
    if (!series.some(d => d.acknowledged || d.missed || d.faults)) {
      box.innerHTML = '<p class="muted">No recorded outcomes in the last seven days.</p>';
      return;
    }
    const width = 460, height = 182, padL = 35, padB = 26, padT = 17;
    const chartH = height - padB - padT;
    const maxVal = Math.max(2, ...series.map((d) => Math.max(d.acknowledged, d.missed, d.faults)));
    const groupW = (width - padL - 10) / series.length;

    const bars = series.map((d, i) => {
      const gx = padL + i * groupW + 7;
      const bw = Math.max(6, Math.floor((groupW - 20) / 3));
      const hFault = Math.round(d.faults / maxVal * chartH);
      const hAck = Math.round((d.acknowledged / maxVal) * chartH);
      const hMiss = Math.round((d.missed / maxVal) * chartH);
      return `
        <g>
          <rect x="${gx}" y="${padT + chartH - hAck}" width="${bw}" height="${hAck}" rx="4" fill="#10b8a6"><title>${escapeHtml(d.date)}: ${d.acknowledged} ACK</title></rect>
          <rect x="${gx + bw + 3}" y="${padT + chartH - hMiss}" width="${bw}" height="${hMiss}" rx="4" fill="#e9a23b"><title>${escapeHtml(d.date)}: ${d.missed} Missed</title></rect>
          <rect x="${gx + 2 * (bw + 3)}" y="${padT + chartH - hFault}" width="${bw}" height="${hFault}" rx="4" fill="#dc4545"><title>${d.faults} faults</title></rect>
          <text x="${gx + bw * 1.5}" y="${height - 6}" font-size="15" text-anchor="middle" fill="#627d98">${escapeHtml(d.label)}</text>
        </g>
      `;
    }).join("");

    box.innerHTML = `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="7-day dose outcome chart" style="width:100%;height:auto;display:block;">
        ${[0,.25,.5,.75].map(n => `<line x1="${padL}" y1="${padT + chartH*n}" x2="${width-8}" y2="${padT + chartH*n}" stroke="#dbe6ee" stroke-dasharray="4 3"/>`).join("")}
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + chartH}" stroke="#cbd5e1" stroke-width="1" />
        <line x1="${padL}" y1="${padT + chartH}" x2="${width - 8}" y2="${padT + chartH}" stroke="#cbd5e1" stroke-width="1" />
        <text x="${padL - 6}" y="${padT + 8}" font-size="14" text-anchor="end" fill="#627d98">${maxVal}</text>
        <text x="${padL - 6}" y="${padT + chartH}" font-size="14" text-anchor="end" fill="#627d98">0</text>
        ${bars}
      </svg>
    `;
  }

  function renderWeeklyTrend(trend) {
    const box = $("weeklyTrendChart");
    const width = 420, height = 110, padL = 48, padB = 20, padT = 12;
    const ch = height - padB - padT;
    const pts = trend.map((t, idx) => {
      const x = padL + idx * ((width - padL * 2) / Math.max(1, trend.length - 1));
      const val = t.adherence_pct !== null && t.adherence_pct !== undefined ? t.adherence_pct : 0;
      const y = padT + ch - Math.round((val / 100) * ch);
      return { x, y, val, label: t.label, hasData: t.adherence_pct !== null };
    });
    const poly = pts.map((p,i) => p.hasData ? `${pts[i-1]?.hasData ? "L":"M"}${p.x} ${p.y}` : "").join(" ");
    box.innerHTML = `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="4-week adherence trend" style="width:100%;height:auto;display:block;">
        ${[0,50,100].map(value => `<g transform="translate(0 ${padT+ch-value*ch/100})"><text x="0" y="4" font-size="11" fill="#526d84">${value}%</text><path d="M35 0H414" stroke="#dbe6ee" stroke-dasharray="4 3"/></g>`).join("")}
        <path fill="none" stroke="#1976d2" stroke-width="2.5" d="${poly}" />
        ${pts.map((p) => `
          <circle cx="${p.x}" cy="${p.y}" r="${p.hasData ? 4.5 : 0}" fill="${p.hasData ? "#10b8a6" : "#cbd5e1"}" />
          <text x="${p.x}" y="${height - 4}" font-size="12" text-anchor="middle" fill="#627d98">${escapeHtml(p.label)} (${p.hasData ? p.val + "%" : "—"})</text>
        `).join("")}
      </svg>
    `;
  }

  /* ── Upgraded Read-Only Event Replay ── */
  function stopReplayTimer() {
    if (replayTimer) { clearInterval(replayTimer); replayTimer = null; }
  }

  function renderReplayFrame() {
    if (!replayCurrentEp || !replayCurrentEp.frames.length) return;
    const total = replayCurrentEp.frames.length;
    const f = replayCurrentEp.frames[replayFrameIdx];
    paintReplayTft(f, total);
    $("replayStepTag").textContent = `Step ${f.step} / ${total}`;
    $("replayTimeTag").textContent = f.time || "--:--:--";
    $("replayProgressFill").style.width = `${Math.round((f.step / total) * 100)}%`;

    $("replayMarkers").innerHTML = replayCurrentEp.frames.map((fr, idx) => `
      <span class="rmarker ${idx < replayFrameIdx ? "done" : idx === replayFrameIdx ? "active" : ""}">
        ${idx + 1}. ${escapeHtml(fr.event_type.replace(/_/g, " "))}
      </span>
    `).join("");

    $("replayServoPill").textContent = `Servo: ${f.servo_open ? "90° OPEN" : "0° Closed"}`;
    $("replayDropPill").textContent = `Tablets dropped · ${f.tablet_count}`;
    $("replayIrPill").textContent = `IR Beam: ${f.ir_detected ? "Detected" : "Clear"}`;
    $("replayAlertPill").textContent = `Alert: ${f.alert_generated ? "Triggered" : "None"}`;
    $("replayEventTitle").textContent = `${f.medicine} — ${f.status} (${f.event_type.replace(/_/g, " ")})`;
    $("replayEventMsg").textContent = f.message || "";
  }

  function syncReplayList(episodes) {
    replayEpisodes = episodes || [];
    const sel = $("replayEpisodeSelect");
    const prevId = replayCurrentEp ? replayCurrentEp.episode_id : null;
    if (!replayEpisodes.length) {
      stopReplayTimer();
      replayCurrentEp = null;
      paintReplayTft(null, 0);
      $("replayStepTag").textContent = "Step 0 / 0";
      $("replayTimeTag").textContent = "--:--:--";
      $("replayProgressFill").style.width = "0%";
      $("replayMarkers").replaceChildren();
      sel.innerHTML = `<option value="">No recorded episodes yet</option>`;
      return;
    }
    sel.innerHTML = replayEpisodes.map((ep) => `
      <option value="${escapeHtml(ep.episode_id)}">${escapeHtml(ep.date)} ${escapeHtml(ep.started_at)} · ${escapeHtml(ep.medicine)} (${ep.slot ? "S" + ep.slot : "SOS"}) → ${escapeHtml(ep.outcome)}</option>
    `).join("");
    if (prevId && replayEpisodes.some((e) => e.episode_id === prevId)) {
      sel.value = prevId;
      replayCurrentEp = replayEpisodes.find((e) => e.episode_id === prevId);
          replayFrameIdx = Math.min(replayFrameIdx, replayCurrentEp.frames.length - 1);
      renderReplayFrame();
    } else {
      stopReplayTimer();
      replayCurrentEp = replayEpisodes[0];
      replayFrameIdx = 0;
      renderReplayFrame();
    }
  }

  function renderReliability(health) {
    if (!health) return;
    const badge = $("sysOverallBadge");
    badge.textContent = health.overall_status;
    badge.className = "badge " + (health.overall_status === "HEALTHY" ? "b-acknowledged" : health.overall_status === "CRITICAL" ? "b-dispense_fault" : "b-missed_dose");

    const items = [
      ["FastAPI Server", health.server_status, `Uptime ${health.uptime_sec}s`],
      ["RTC Scheduler", health.scheduler_running ? "RUNNING" : "STOPPED", health.virtual_clock],
      ["WebSocket Sync", health.websocket_status, `${health.connected_clients} connected client(s)`],
      ["JSON Storage", health.storage_status, `Platform v${Care.data?.version || "3.0"} · Registry v3 · Data v${health.schema_version}`],
      ["Operating Mode", health.operating_mode, `Active alerts: ${health.active_alerts}`],
      ["Last Sync & Event", String(health.last_sync_at || "").slice(11, 19), health.last_system_event],
    ];
    $("reliabilityGrid").innerHTML = items.map(([k, v, sub]) => `
      <article class="diag-item">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>${escapeHtml(k)}</strong>
          <span class="badge b-reminder_active">${escapeHtml(v)}</span>
        </div>
        <div class="muted" style="font-size:0.74rem;">${escapeHtml(sub)}</div>
      </article>
    `).join("");

    const bSel = $("backupSelect");
    const backups = health.backups || [];
    const previous = bSel.value;
    bSel.innerHTML = backups.length
      ? backups.map((b) => `<option value="${escapeHtml(b.backup_id)}">${escapeHtml(b.backup_id)} (${b.event_count} events)</option>`).join("")
      : `<option value="">No backups created yet</option>`;
    if (backups.some(b => b.backup_id === previous)) bSel.value = previous;
  }

  async function loadReport() {
    const params = new URLSearchParams();
    params.set("report_type", $("repType").value);
    if ($("repFrom").value.trim()) params.set("date_from", $("repFrom").value.trim());
    if ($("repTo").value.trim()) params.set("date_to", $("repTo").value.trim());
    if ($("repSlot").value) params.set("slot", $("repSlot").value);

    const index = ++reportRequest;
    $("reportMetaDetails").textContent = "Loading report…";
    $("reportNumbers").replaceChildren();
    $("reportTableBody").replaceChildren();
    try {
      const rep = await Medi.request(`/api/reports?${params}`);
      if (index !== reportRequest) return;
      if (rep.report_type === "environment") {
        const av = rep.summary.availability_pct;
        $("reportNumbers").innerHTML = `<strong>${escapeHtml(rep.patient_id + " · " + rep.title)}</strong>
          <span>${Number(rep.summary.record_count)} records</span>
          <span>${av !== null && av !== undefined ? av + "%" : "—"} availability</span>
          <span>${Number(rep.summary.time_outside_limits_sec || 0)}s outside limits</span>`;
      } else {
        $("reportNumbers").innerHTML = `<strong>${escapeHtml(rep.patient_id + " · " + rep.title)}</strong>
          <span>${Number(rep.summary.record_count)} records</span><span>${fmtPct(rep.summary.adherence_pct)} adherence</span>`;
      }
      $("reportMetaDetails").textContent = `${rep.monitoring_period} · Generated ${rep.generated_at.replace("T"," ")} · ${rep.disclaimer}`;
      $("reportTableBody").innerHTML = rep.records.length
        ? rep.records.map((r) => `
          <tr>
            <td>${escapeHtml(r.date)}</td>
            <td style="font-family:var(--mono);">${escapeHtml(r.time)}</td>
            <td><strong>${escapeHtml(r.medicine)}</strong></td>
            <td>${escapeHtml(r.slot)}</td>
            <td>${escapeHtml(r.event_type.replace(/_/g, " "))}</td>
            <td>${escapeHtml(r.status)}</td>
            <td><span class="badge b-scheduled">${escapeHtml(r.data_origin)}</span></td>
          </tr>
        `).join("")
        : `<tr><td colspan="7" class="muted" style="text-align:center;padding:1rem;">No matching events. Try a wider date range or select all slots.</td></tr>`;
      labelRows($("reportTableBody"));
    } catch (err) {
      if (index === reportRequest) $("reportMetaDetails").textContent = err.message;
    }
  }

  const shortDate = new Intl.DateTimeFormat("en-GB", {day:"numeric",month:"short",year:"numeric",timeZone:"UTC"});
  const dateLabel = date => shortDate.format(new Date(date.slice(0,10) + "T00:00:00Z"));

  function forecastCard(s) {
    const {days_supply:days, reminder_date:reminder, refill_before:before} = s.forecast;
    const {threshold,low,remaining} = s.inventory;
    return `<section class="supply" aria-label="Slot ${s.slot} refill forecast">
      ${days === null ? '<strong>Schedule paused</strong><span>No refill estimate</span>' :
        `<strong>${days} ${days===1?"day":"days"} · ${s.inventory.doses_left} full dose${s.inventory.doses_left===1?"":"s"}</strong>
         <span>Refill before <time datetime="${before}">${dateLabel(before)} · ${before.slice(11)}</time></span>`}
      <button type="button" data-threshold="${s.slot}" aria-label="Edit slot ${s.slot} low-stock threshold, ${threshold} tablets">
        <span>${low ? (s.inventory.insufficient ? "Refill now" : "Refill soon") : reminder ? "Alert around " + dateLabel(reminder) : "Low-stock alert"}
        <small>At ${threshold} ${threshold===1?"tablet":"tablets"}</small></span><b>Edit</b>
      </button></section>`;
  }

  function editThreshold(s) {
    const dialog = $("thresholdDialog"), input = $("thresholdInput"), save = $("thresholdSave");
    const {capacity,threshold,remaining} = s.inventory;
    $("thresholdMedicine").textContent = `Slot ${s.slot} · ${s.medicine} · ${remaining} tablets left`;
    $("thresholdError").textContent = "";
    input.max = capacity-1;
    input.value = threshold;
    input.oninput = () => {
      $("thresholdPreview").textContent = !input.validity.valid ? `Enter a whole number from 0 to ${input.max}.` :
        input.valueAsNumber >= remaining || s.inventory.insufficient ? "This will activate the alert now." :
        `Alert at ${input.valueAsNumber} tablets or when the next dose cannot be filled.`;
    };
    input.oninput();
    $("thresholdCancel").onclick = () => dialog.close();
    $("thresholdForm").onsubmit = async event => {
      event.preventDefault();
      if (save.disabled) return;
      save.disabled = true;
      try {
        await Medi.request("/api/inventory/threshold",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({slot:s.slot,expected:threshold,threshold:input.valueAsNumber})});
        dialog.close();
        showToast(`Slot ${s.slot} reminder saved`,"ok");
      } catch (err) {
        $("thresholdError").textContent = err.message;
      } finally { save.disabled = false; }
    };
    dialog.showModal();
  }

  function renderState(data) {
    Inventory.update(data,showToast);
    window.EnvironmentUI?.update(data, showToast);
    if (data.auth_session?.locked || data.emergency_active) {
      if ($("thresholdDialog").open) $("thresholdDialog").close();
    }
    currentSettings = data.settings || {};
    if (window.mediSenseI18n) window.mediSenseI18n.applyPreferences(currentSettings);

    // Demo session lock modal
    const auth = data.auth_session || { locked: false };
    $("sessionLockModal").classList.toggle("hidden", !auth.locked);
    if (auth.locked && $("resolveDialog").open) $("resolveDialog").close("cancel");

    $("clockBadge").textContent = data.server_clock_hm;
    const vc = data.virtual_clock || {};
    const simBanner = $("simClockBanner");
    if (vc.is_accelerated) {
      simBanner.classList.remove("hidden");
      $("simClockBannerText").textContent = `SIMULATED TIME ACTIVE · ${vc.simulated_date} ${vc.simulated_time} (${vc.clock_label})`;
    } else {
      simBanner.classList.add("hidden");
    }

    const sosBanner = $("sosBanner"), sosModal = $("sosOverlayModal");
    if (data.emergency_active) {
      if ($("resolveDialog").open) $("resolveDialog").close("cancel");
      $("eventDetailModal").classList.add("hidden");
      sosBanner.classList.remove("hidden");
      $("sosDetails").textContent = `Activated at ${data.emergency_started_at || "now"}. Local caregiver alert only — resolve manually once safe.`;
      $("sosModalDesc").textContent = `${data.patient_id} · ${data.patient_profile.name} · SOS received at ${data.emergency_started_at?.slice(11,19) || "—"}. This alert stays on the local network. Emergency services have not been contacted.`;
      if (!sosModalMinimized && sosModal.classList.contains("hidden")) {
        $("toast").className = "toast";
        $("notifStack").replaceChildren();
        sosModal.classList.remove("hidden");
        $("sosModalMinimizeBtn").focus();
      }
    } else {
      sosBanner.classList.add("hidden");
      sosModal.classList.add("hidden");
      sosModalMinimized = false;
      $("sosModalNotes").value = $("sosResolveNotes").value = "";
    }

    Care.sound(data.hardware.buzzer_pattern || "OFF");

    // Patient Profile & Next Medication Card (strictly from backend)
    const pat = data.patient_profile || {};
    $("patientName").textContent = pat.name || "—";
    $("patientId").textContent = pat.patient_id || "—";
    $("heroStatusBadge").textContent = data.system_status.replace(/_/g, " ");
    $("heroStatusBadge").className = "badge b-" + (data.system_status === "SYSTEM_READY" ? "acknowledged" : data.system_status.toLowerCase());
    $("heroConnPill").textContent = pat.connection_status || "—";
    const diag = data.diagnostics || {};
    $("heroHealthPill").textContent = `Twin health ${diag.health_score}%`;
    $("heroStatusSub").textContent = pat.synthetic_notice || "Synthetic demonstration profile.";

    const nxt = data.next_medication;
    const nxtKey = nxt?.reminder_status === "ACTIVE" ? "doseInProgress" : "nextMedication";
    $("nextLabel").textContent = window.mediSenseI18n ? window.mediSenseI18n.t(nxtKey) : (nxt?.reminder_status === "ACTIVE" ? "Dose in progress" : "Next medication");
    if (nxt) {
      $("nextMedTitle").textContent = nxt.medicine;
      $("nextMedCountdown").textContent = nxt.countdown_label;
      $("nextMedTime").textContent = nxt.time;
      $("nextMedStatus").textContent = `Slot ${nxt.slot} · × ${nxt.tablets_per_dose} · ${nxt.status_label}`;
      $("nextMedReminder").textContent = nxt.reminder_status;
    } else {
      $("nextMedTitle").textContent = "No active schedules";
      for (const id of ["nextMedCountdown","nextMedStatus","nextMedTime","nextMedReminder"]) $(id).textContent = "";
    }

    const m = data.metrics;
    $("kpiScheduled").textContent = m.total_scheduled;
    $("kpiAck").textContent = m.daily_adherence.acknowledged;
    $("kpiPending").textContent = m.pending;
    $("kpiMissed").textContent = m.daily_adherence.missed;
    $("kpiAdherence").textContent = fmtPct(m.today_adherence_pct);

    const att = m.attention_indicator || { level: "NORMAL", reason: "" };
    $("attentionCard").className = "attention-card" + (att.level === "ATTENTION_RECOMMENDED" ? " attention" : att.level === "WATCH" ? " watch" : "");
    $("attentionTitle").textContent = { NORMAL:"Routine monitoring", WATCH:"Keep watch", ATTENTION_RECOMMENDED:"Attention recommended" }[att.level];
    $("attentionReason").textContent = att.reason;
    $("attentionCard").title = att.rules_doc || "";
    document.querySelector(".daily-ring").style.setProperty("--pct", `${m.today_adherence_pct ?? 0}%`);
    $("dailyDate").textContent = data.server_date;
    $("dailySchedule").innerHTML = m.daily_plan.map(item =>
      `<div class="schedule-row"><time>${escapeHtml(item.time)}</time><strong>${escapeHtml(item.medicine)} × ${item.tablets_per_dose}</strong>
        <span class="badge b-${item.state.toLowerCase()}">${item.state==="ACKNOWLEDGED"?Medi.ackLabel:escapeHtml(item.state.replaceAll("_"," "))}</span></div>`
    ).join("");
    $("recentActivity").innerHTML = data.events.slice(0,4).map((ev,index) =>
      `<button class="activity-row" data-event="${index}">${Medi.eventMark(ev)}<time>${escapeHtml(ev.time)}</time>
        <span>${escapeHtml(ev.medicine)} · ${escapeHtml(Medi.statusOf(ev))}${Medi.stockChange(ev)}</span></button>`
    ).join("") || '<p class="muted">Dose events will appear here when the simulation runs.</p>';
    $("recentActivity").onclick = e => {
      const row = e.target.closest("[data-event]");
      if (row) openEventModal(data.events[row.dataset.event]);
    };
    const activeAlerts = data.alerts || [];
    for (const notice of $("notifStack").children) {
      if (!activeAlerts.some(a => a.id === notice.dataset.alertId)) notice.remove();
    }
    if (firstLoadDone) {
      activeAlerts.forEach((a) => {
        if (!seenAlertIds.has(a.id)) {
          seenAlertIds.add(a.id);
          if (!data.emergency_active && $("panel-settings").hidden) pushNotifPopup(a);
        }
      });
    } else {
      activeAlerts.forEach((a) => seenAlertIds.add(a.id));
      firstLoadDone = true;
    }

    lastAllAlerts = [...activeAlerts, ...(data.alert_history || []).filter(a => a.status === "RESOLVED")];
    const aStats = data.alert_stats || {};
    $("alertStatsLine").textContent =
      `Active: ${aStats.active_count ?? activeAlerts.length} · Resolved: ${aStats.resolved_count ?? 0} · ` +
      `Avg Response: ${aStats.avg_response_time_sec !== null && aStats.avg_response_time_sec !== undefined ? aStats.avg_response_time_sec + "s" : "—"} · Local alerts only.`;

    const tabCount = $("tabAlertCount");
    tabCount.textContent = String(activeAlerts.length);
    tabCount.classList.toggle("hidden", activeAlerts.length === 0);

    $("overviewAlertsCard").hidden = !activeAlerts.length;
    $("overviewAlertCount").textContent = `${activeAlerts.length} active alert${activeAlerts.length === 1 ? "" : "s"}`;
    renderAlertCards($("overviewAlertList"), activeAlerts, false);

    $("alertCountBadge").textContent = `${activeAlerts.length} active alert${activeAlerts.length === 1 ? "" : "s"}`;
    $("alertCountBadge").className = "badge " + (activeAlerts.length > 0 ? "b-dispense_fault" : "b-acknowledged");
    renderFilteredAlerts();

    // Live 4-Compartment Tracker
    const trackEl = $("liveTrackList");
    trackEl.innerHTML = data.slots.map((s) => {
      const inFlight = ["REMINDER_ACTIVE", "DISPENSED", "PASSAGE_DETECTED"].includes(s.state);
      return `
        <article class="tracker-card" data-slot="${s.slot}" data-current="${s.slot === nxt?.slot}">
          <div class="tracker-head">
            <span class="slot-pill">Slot ${s.slot}</span>
            <span class="slot-time">${s.times.length===1?"Once":s.times.length+" times"} daily</span>
          </div>
          <strong>${escapeHtml(s.medicine)}</strong>
          <div class="dose-summary">${Inventory.plan(s)}</div>
          ${Inventory.row(s)}
          ${forecastCard(s)}
          ${renderMiniStepper(s.state)}
          <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;">
            <span class="badge b-${s.state.toLowerCase()}">${!s.enabled && s.state === "SCHEDULED" ? "Disabled" : escapeHtml(s.status_label)}</span>
            <button type="button" class="btn btn-sm btn-soft-blue live-trigger-btn" data-slot="${s.slot}" ${s.inventory.insufficient || inFlight || data.hardware.controller_offline || s.retry_blocked ? "disabled" : ""}>${inFlight ? "Active" : s.retry_blocked ? "Halted" : "Dispense now"}</button>
          </div>
        </article>
      `;
    }).join("");

    trackEl.querySelectorAll("[data-threshold]").forEach(btn => {
      btn.onclick = () => editThreshold(data.slots.find(s => s.slot === Number(btn.dataset.threshold)));
    });
    trackEl.querySelectorAll(".live-trigger-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const slot = Number(btn.dataset.slot);
        const res = await apiPost("/api/demo/trigger", { slot });
        if (res) showToast(`Dispensing Slot ${slot}: ${res.medicine}`, "ok");
      });
    });

    $("ovClockTag").textContent = vc.clock_label || "REAL-TIME 1×";
    $("ovTimelineGrid").innerHTML = (vc.upcoming_timeline || []).map((item) => `
      <div class="tl-slot-card">
        <div style="display:flex;justify-content:space-between;"><span class="slot-pill">Slot ${item.slot}</span><span class="slot-time">${escapeHtml(item.time)}</span></div>
        <strong style="display:block;margin-top:0.2rem;">${escapeHtml(item.medicine)} × ${item.tablets_per_dose}</strong>
        <span class="muted" style="font-size:0.72rem;">${item.enabled ? (item.is_tomorrow ? "Tomorrow" : `In ${Math.floor(item.in_minutes / 60)}h ${item.in_minutes % 60}m`) : "Disabled"}</span>
      </div>
    `).join("");

    syncSchedule(data.schedules);

    // Adherence
    $("adhFormulaText").textContent = `${m.formula} · ${m.eligibility_rule}`;
    $("weekDeltaBadge").textContent = m.week_delta_pct !== null && m.week_delta_pct !== undefined
      ? `WoW: ${m.week_delta_pct >= 0 ? "+" : ""}${m.week_delta_pct}% · Rule-Based`
      : "Rule-based";

    updateProgressRing("ringDaily", "adhDaily", "adhDailySub", m.daily_adherence);
    updateProgressRing("ringWeekly", "adhWeekly", "adhWeeklySub", m.weekly_adherence);
    updateProgressRing("ringMonthly", "adhMonthly", "adhMonthlySub", m.monthly_adherence);
    renderChart(m.daily_series || []);
    renderWeeklyTrend(m.weekly_trend || []);

    $("calendar14d").innerHTML = (m.calendar_14d || []).map((d) => {
      const cls = d.adherence_pct === null ? "" : d.adherence_pct >= 80 ? "good" : d.adherence_pct >= 50 ? "mid" : "low";
      return `<button type="button" class="cal-cell ${cls}" title="${escapeHtml(d.date)}: ${d.acknowledged} ACK, ${d.missed} Missed"><div style="font-weight:800;">${escapeHtml(d.day_num)}</div><div style="font-size:0.68rem;">${d.adherence_pct !== null ? d.adherence_pct + "%" : "—"}</div></button>`;
    }).join("");

    $("calendar14d").onclick = ev => {
      const day = ev.target.closest(".cal-cell");
      if(day) $("calendarReadout").textContent = day.title;
    };
    $("explainableInsightsList").innerHTML = (m.explainable_insights || []).map((ins) => `
      <div class="insight-card ${escapeHtml(ins.severity)}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;"><strong>${escapeHtml(ins.condition)}</strong><span class="muted" style="font-size:0.74rem;">${escapeHtml(ins.period)}</span></div>
        <div style="margin-top:0.2rem;">${escapeHtml(ins.explanation)}</div>
        <div class="muted" style="font-size:0.76rem;margin-top:0.2rem;"><strong>Evidence:</strong> ${escapeHtml(ins.supporting_events)}</div>
        <div style="font-size:0.76rem;color:var(--teal-dark);margin-top:0.15rem;"><strong>Suggested Review:</strong> ${escapeHtml(ins.suggested_review_action)}</div>
      </div>
    `).join("");

    $("compartmentStatsBody").innerHTML = (m.compartment_stats || []).map((cs) => `
      <tr>
        <td><span class="slot-pill">Slot ${cs.slot}</span></td>
        <td><strong>${escapeHtml(cs.medicine)}</strong></td>
        <td>${cs.acknowledged}</td><td>${cs.missed}</td><td>${cs.faults}</td>
        <td>${cs.avg_ack_delay_sec !== null ? cs.avg_ack_delay_sec + "s" : "—"}</td>
        <td><strong>${fmtPct(cs.adherence_pct)}</strong></td>
      </tr>
    `).join("");

    // Replay, Timeline & Reliability
    labelRows($("compartmentStatsBody"));
    syncReplayList(data.replay_episodes || []);
    if (lastEvents[0]?.id !== data.events?.[0]?.id || !$("unifiedTimelineList").childElementCount) {
      lastEvents = data.events || [];
      renderUnifiedTimeline();
    }
    renderReliability(data.system_health);

    $("settingsLanIp").textContent = `LAN: ${data.local_ip}:${data.port}`;
    if (!settingsInitialized || (settingsStamp !== JSON.stringify(currentSettings) && !$("settingsForm").dataset.dirty)) {
      settingsStamp = JSON.stringify(currentSettings);
      $("setReminderTimeout").value = currentSettings.reminder_timeout_sec;
      $("setDispensingTimeout").value = currentSettings.dispensing_timeout_sec;
      $("setLanguage").value = currentSettings.language || "en";
      $("setMode").value = currentSettings.operating_mode || "SIMULATION";
      $("setLargeFont").checked = Boolean(currentSettings.large_font);
      $("setHighContrast").checked = Boolean(currentSettings.high_contrast);
      $("setAudioNotif").checked = Boolean(currentSettings.audio_notifications);
      $("setVisualNotif").checked = Boolean(currentSettings.visual_notifications);
      $("setBuzzer").checked = Boolean(currentSettings.buzzer_enabled);
      $("setLed").checked = Boolean(currentSettings.led_enabled);
      $("setDemo").checked = Boolean(currentSettings.demo_mode);
      settingsInitialized = true;
    }
  }

  async function init() {
    initTabs();
    $("reloadSchedules").onclick = () => {
      savedSchedule="";
      syncSchedule(latestSchedules,true);
      $("scheduleConflict").hidden = true;
    };
    $("settingsForm").oninput = () => { $("settingsForm").dataset.dirty = "true"; };
    document.addEventListener("keydown", e => {
      if (e.key === "Escape") $("eventDetailModal").classList.add("hidden");
    });

    document.querySelectorAll(".filter-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        document.querySelectorAll(".filter-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        timelineFilter = pill.dataset.filter;
        renderUnifiedTimeline();
      });
    });

    ["alertFilterPriority", "alertFilterStatus", "alertSortBy"].forEach((id) => {
      $(id).addEventListener("change", renderFilteredAlerts);
    });

    // Event detail modal
    $("closeEvModalBtn").addEventListener("click", () => $("eventDetailModal").classList.add("hidden"));
    $("eventDetailModal").addEventListener("click", (e) => { if (e.target.id === "eventDetailModal") $("eventDetailModal").classList.add("hidden"); });

    // Full-screen SOS Modal
    $("sosModalResolveBtn").addEventListener("click", async () => {
      const notes = $("sosModalNotes").value.trim();
      const res = await apiPost("/api/device/resolve", { type: "EMERGENCY_SOS", notes });
      if (res) { $("sosModalNotes").value = ""; showToast("Emergency SOS resolved.", "ok"); }
    });
    $("sosModalMinimizeBtn").addEventListener("click", () => {
      sosModalMinimized = true;
      $("sosOverlayModal").classList.add("hidden");
    });

    // Replay controls
    $("replayEpisodeSelect").addEventListener("change", (e) => {
      stopReplayTimer();
      replayCurrentEp = replayEpisodes.find((ep) => ep.episode_id === e.target.value) || null;
      replayFrameIdx = 0;
      renderReplayFrame();
    });
    $("replayPrevBtn").addEventListener("click", () => { stopReplayTimer(); if (replayCurrentEp) { replayFrameIdx = Math.max(0, replayFrameIdx - 1); renderReplayFrame(); } });
    $("replayNextBtn").addEventListener("click", () => { stopReplayTimer(); if (replayCurrentEp) { replayFrameIdx = Math.min(replayCurrentEp.frames.length - 1, replayFrameIdx + 1); renderReplayFrame(); } });
    $("replayPlayBtn").addEventListener("click", () => {
      stopReplayTimer();
      if (!replayCurrentEp || !replayCurrentEp.frames.length) return;
      if (replayFrameIdx >= replayCurrentEp.frames.length - 1) replayFrameIdx = 0;
      renderReplayFrame();
      replayTimer = setInterval(() => {
        if (replayFrameIdx < replayCurrentEp.frames.length - 1) { replayFrameIdx += 1; renderReplayFrame(); }
        else stopReplayTimer();
      }, Number($("replaySpeedSelect").value) || 1000);
    });
    $("replayPauseBtn").addEventListener("click", stopReplayTimer);
    $("replayRestartBtn").addEventListener("click", () => { stopReplayTimer(); replayFrameIdx = 0; renderReplayFrame(); });

    // Reports & Export
    $("loadReportBtn").addEventListener("click", loadReport);
    $("repType").addEventListener("change", loadReport);
    $("exportCsvBtn").addEventListener("click", async () => {
      const params = new URLSearchParams();
      params.set("report_type", $("repType").value);
      if ($("repFrom").value.trim()) params.set("date_from", $("repFrom").value.trim());
      if ($("repTo").value.trim()) params.set("date_to", $("repTo").value.trim());
      if ($("repSlot").value) params.set("slot", $("repSlot").value);
      try {
        const response = await fetch(Medi.scoped(`/api/reports/export.csv?${params}`));
        if (!response.ok) throw new Error((await response.json()).detail || "Export failed");
        const link = document.createElement("a");
        link.href = URL.createObjectURL(await response.blob());
        link.download = `medisense_${params.get("report_type")}_report.csv`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href),10000);
      } catch (error) { showToast(error.message, "err"); }
    });
    $("printReportBtn").addEventListener("click", () => window.print());

    // Reliability Backup & Restore
    $("createBackupBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/system/backup", { label: "caregiver" });
      if (res) showToast(`Backup created: ${res.backup_id}`, "ok");
    });
    $("restoreBackupBtn").addEventListener("click", async () => {
      const id = $("backupSelect").value;
      if (!id) { showToast("Select a backup first.", "err"); return; }
      if (!window.confirm("Replace saved data with " + id + "?")) return;
      const res = await apiPost("/api/system/restore", { backup_id: id });
      if (res) showToast(`Restored backup ${res.backup_id}!`, "ok");
    });

    // Demo Session Lock & Unlock
    $("lockSessionBtn").addEventListener("click", () => apiPost("/api/auth/lock"));
    $("logoutSessionBtn").addEventListener("click", async () => {
      if (await apiPost("/api/auth/logout")) window.location.href = "/login";
    });
    $("unlockForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("unlockErr").classList.add("hidden");
      const username = $("unlockUser").value.trim();
      const pin = $("unlockPin").value.trim();
      const res = await apiPost("/api/auth/login", { username, pin });
      if (!res) {
        $("unlockErr").textContent = $("toast").textContent;
        $("unlockErr").classList.remove("hidden");
        return;
      }
      $("unlockPin").value = "";
      showToast("Session unlocked.", "ok");
    });
    $("unlockQuickBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/auth/quick-login");
      if (res) showToast("Judge quick unlock active.", "ok");
    });

    $("saveAllSchedulesBtn").addEventListener("click", async () => {
      const cards = Array.from(document.querySelectorAll(".sched-card"));
      const schedules = cards.map(schedulePayload);
      savingSlots = new Set(schedules.map(s => s.slot));
      const res = await apiPost("/api/schedule", { schedules });
      if (res) syncSchedule(res.schedules, true);
      savingSlots.clear();
      if (res) { showToast("All schedules saved!", "ok"); }
    });

    $("resolveEmergencyBtn").addEventListener("click", async () => {
      const notes = $("sosResolveNotes").value.trim();
      const res = await apiPost("/api/device/resolve", { type: "EMERGENCY_SOS", notes });
      if (res) { $("sosResolveNotes").value = ""; showToast("Emergency SOS resolved.", "ok"); }
    });

    $("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        reminder_timeout_sec: Number($("setReminderTimeout").value),
        dispensing_timeout_sec: Number($("setDispensingTimeout").value),
        language: $("setLanguage").value,
        operating_mode: $("setMode").value,
        large_font: $("setLargeFont").checked,
        high_contrast: $("setHighContrast").checked,
        audio_notifications: $("setAudioNotif").checked,
        visual_notifications: $("setVisualNotif").checked,
        buzzer_enabled: $("setBuzzer").checked,
        led_enabled: $("setLed").checked,
        demo_mode: $("setDemo").checked,
      };
      const res = await apiPost("/api/settings", payload);
      if (res) { delete $("settingsForm").dataset.dirty; settingsInitialized = false; showToast("Settings & accessibility saved!", "ok"); }
    });

    $("langToggleBtn").addEventListener("click", () => { settingsInitialized = false; apiPost("/api/settings", { language: currentSettings.language === "te" ? "en" : "te" }); });
    $("fontToggleBtn").addEventListener("click", () => { settingsInitialized = false; apiPost("/api/settings", { large_font: !currentSettings.large_font }); });
    $("contrastToggleBtn").addEventListener("click", () => { settingsInitialized = false; apiPost("/api/settings", { high_contrast: !currentSettings.high_contrast }); });

    $("audioToggleBtn").addEventListener("click", () => {
      const btn = $("audioToggleBtn");
      if (window.mediSenseAudio && !window.mediSenseAudio.enabled) {
        window.mediSenseAudio.unlock();
        Care.sound(Care.data?.hardware?.buzzer_pattern || "OFF");
        btn.className = "btn btn-sm btn-green";
        btn.querySelector("span").textContent = window.mediSenseI18n ? window.mediSenseI18n.t("soundOn") : "Sound On";
        showToast("Alert sound enabled.", "ok");
      } else if (window.mediSenseAudio) {
        window.mediSenseAudio.disable();
        btn.className = "btn btn-sm btn-soft-teal";
        btn.querySelector("span").textContent = window.mediSenseI18n ? window.mediSenseI18n.t("alertSound") : "Alert Sound";
      }
    });

    Medi.start(renderState);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
