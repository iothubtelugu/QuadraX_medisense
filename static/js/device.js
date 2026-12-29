/**
 * MediSense AI 2.0 — 3D Virtual Dispenser, Smartwatch, Demo Centre, Time Machine & Diagnostics Controller
 */
(function () {
  const apiPost = Medi.actions(showToast);
  let currentDashboardUrl = "";
  let currentSettings = {};
  let watchTab = "live";
  let lastWatchSignalKey = "";
  let passageEpisode = null;
  const colors = ["#e1ad42", "#2379c5", "#cf4b4d", "#da8d75"];
  let cameraPreset = "perspective";
  let catalogRendered = false;

  const $ = (id) => document.getElementById(id);

  function showToast(msg, kind = "") {
    const el = $("toast");
    el.textContent = msg;
    el.className = "toast show" + (kind ? ` ${kind}` : "");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => { el.className = "toast"; }, 3200);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }


  function initTabs() {
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));

    function selectTab(selected, moveFocus = false) {
      tabs.forEach((tab) => {
        const active = tab === selected;
        tab.setAttribute("aria-selected", String(active));
        tab.tabIndex = active ? 0 : -1;
      });
      const panelId = selected.dataset.panel;
      panels.forEach((panel) => { panel.hidden = panel.id !== panelId; });
      window.scrollTo(0,0);
      document.querySelector(".scenario-live").hidden = selected.id !== "dtab-controls" || !$("scenarioLiveText").textContent;
      if (moveFocus) selected.focus();
    }

    tabs.forEach((tab, idx) => {
      tab.addEventListener("click", () => selectTab(tab, false));
      tab.addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight") { e.preventDefault(); selectTab(tabs[(idx + 1) % tabs.length], true); }
        else if (e.key === "ArrowLeft") { e.preventDefault(); selectTab(tabs[(idx - 1 + tabs.length) % tabs.length], true); }
        else if (e.key === "Home") { e.preventDefault(); selectTab(tabs[0], true); }
        else if (e.key === "End") { e.preventDefault(); selectTab(tabs[tabs.length - 1], true); }
      });
    });
  }

  let twin;
  function init3DCamera() {
    const viewport = $("stageViewport");
    const wrap = $("device3dWrap");
    if (!viewport || !wrap) return;
    try {
      twin = window.createDispenser($("orbit"));
      document.querySelector('[data-cam="rear"]').hidden = !twin;
    } catch (error) {
      console.warn("Using simplified dispenser views", error);
    }

    document.querySelectorAll(".hopper-3d").forEach((button,index) => {
      button.style.setProperty("--index",index);
      button.style.setProperty("--capsule",colors[index]);
      const bin = document.createElement("span");
      bin.className = "bin";
      bin.setAttribute("aria-hidden","true");
      for (let n=0; n<36; n++) {
        const pill = document.createElement("i");
        pill.style.left = (n%4)*24 + (n%2)*2 + "%";
        pill.style.bottom = Math.floor(n/4)*9 + n%3 + "%";
        pill.style.transform = `rotate(${(n*37+index*47)%120 - 60}deg)`;
        bin.append(pill);
      }
      button.prepend(bin);
    });
    document.querySelectorAll(".cam-btn[data-cam]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.cam;
        cameraPreset = mode === "reset" ? "perspective" : mode;
        document.querySelectorAll(".cam-btn[data-cam]").forEach((b) => {
          b.classList.toggle("active", b.dataset.cam === cameraPreset);
          if (b.dataset.cam !== "reset") b.setAttribute("aria-pressed",String(b.dataset.cam === cameraPreset));
        });
        twin?.preset(cameraPreset);
        wrap.style.transform = "";
        wrap.className = `device-3d-wrap cam-${cameraPreset}`;
      });
    });

    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (twin) return;
    viewport.addEventListener("mousemove", (e) => {
      if (cameraPreset !== "perspective") return;
      const rect = viewport.getBoundingClientRect();
      const nx = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
      const ny = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
      wrap.style.transform = `rotateX(${(-ny * 2.5).toFixed(2)}deg) rotateY(${(nx * 3.5).toFixed(2)}deg)`;
    });
    viewport.addEventListener("mouseleave", () => {
      if (cameraPreset === "perspective") wrap.style.transform = "";
    });
  }

  function updateGuidedWorkflow(data) {
    const slots = data.slots || [];
    const dispensedSlot = slots.find((s) => s.state === "DISPENSED");
    const passageSlot = slots.find((s) => s.state === "PASSAGE_DETECTED");
    const ackSlot = slots.filter(s => s.state === "ACKNOWLEDGED").sort((a,b) => b.state_changed_at.localeCompare(a.state_changed_at))[0];
    const faultSlot = slots.find((s) => s.state === "DISPENSE_FAULT");
    const missedSlot = slots.find((s) => s.state === "MISSED_DOSE");

    const s1 = $("step1Chip"), s2 = $("step2Chip"), s3 = $("step3Chip");
    const hint = $("guideHint");
    const irBtn = $("irPassageBtn"), jamBtn = $("jamBtn"), ackBtn = $("ackBtn"), ack3d = $("ack3dBtn");

    [s1, s2, s3].forEach((el) => { el.className = "guide-step"; });
    irBtn.classList.remove("pulse-next");
    ackBtn.classList.remove("pulse-next");
    ack3d.classList.remove("pulse-next");
    irBtn.disabled = !dispensedSlot;
    jamBtn.disabled = !dispensedSlot;
    ackBtn.disabled = !passageSlot;
    ack3d.disabled = !passageSlot;

    irBtn.dataset.slot = jamBtn.dataset.slot = dispensedSlot?.slot || "";
    for (const btn of [ackBtn,ack3d,$("watchAckBtn")]) {
      btn.dataset.slot = passageSlot?.slot || "";
      btn.title = passageSlot ? `Acknowledge slot ${passageSlot.slot} · ${passageSlot.medicine}` : "Waiting for passage";
    }
    if (data.emergency_active) {
      hint.innerHTML = `<strong style="color:#dc2626;">Emergency SOS active!</strong> Resolve explicitly from the Caregiver Dashboard or banner.`;
      return;
    }

    if (dispensedSlot) {
      s1.classList.add("done"); s2.classList.add("active"); irBtn.classList.add("pulse-next");
      hint.innerHTML = `<span><strong>Slot ${dispensedSlot.slot} (${escapeHtml(dispensedSlot.medicine)})</strong> gate open — choose <strong>IR passage</strong> or <strong>Simulate jam</strong>.</span>`;
    } else if (passageSlot) {
      s1.classList.add("done"); s2.classList.add("done"); s3.classList.add("active");
      ackBtn.classList.add("pulse-next"); ack3d.classList.add("pulse-next");
      hint.innerHTML = `<span><strong>Slot ${passageSlot.slot}</strong> ${passageSlot.tablets_per_dose} in tray — tap <strong>ACK</strong> on the Smartwatch or 3D Dispenser.</span>`;
    } else if (faultSlot) {
      s1.classList.add("done");
      hint.innerHTML = `<span style="color:#dc2626;"><strong>Dispense Fault on Slot ${faultSlot.slot}.</strong> Review the fault in the <strong>alert centre</strong>.</span>`;
    } else if (missedSlot) {
      s1.classList.add("done"); s2.classList.add("done");
      hint.innerHTML = `<span style="color:#b45309;"><strong>Missed Dose on Slot ${missedSlot.slot}.</strong> Caregiver alerted (no auto replacement dose).</span>`;
    } else if (ackSlot) {
      s1.classList.add("done"); s2.classList.add("done"); s3.classList.add("done");
      hint.innerHTML = `<span><strong>Acknowledged – Ingestion Unverified</strong> The event is saved in history.</span>`;
    } else {
      s1.classList.add("active");
      hint.innerHTML = `<span>Select a numbered compartment or start a scenario in <strong>Judge demo</strong>.</span>`;
    }
  }

  function update3DScene(data) {
    twin?.update(data);
    const slots = data.slots || [];
    const hw = data.hardware || {};
    const servos = hw.servos || {};
    const diag = data.diagnostics || {};

    let openSlot = null, irActiveSlot = null, faultSlot = null;

    slots.forEach((s) => {
      const el = $(`h3d-${s.slot}`);
      const tag = $(`h3d-tag-${s.slot}`);
      if (!el || !tag) return;
      const inFlight = ["REMINDER_ACTIVE", "DISPENSED", "PASSAGE_DETECTED"].includes(s.state);
      el.disabled = s.inventory.insufficient || inFlight || s.retry_blocked || Boolean(hw.controller_offline);

      const cls = ["hopper-3d", `h3d-${s.slot}`];
      if (s.state === "DISPENSED" || s.state === "REMINDER_ACTIVE") { cls.push("active"); openSlot ??= s; }
      else if (s.state === "PASSAGE_DETECTED") { cls.push("passage"); irActiveSlot ??= s; }
      else if (s.state === "ACKNOWLEDGED") { cls.push("ack"); }
      else if (s.state === "DISPENSE_FAULT") { cls.push("fault"); faultSlot ??= s; }
      el.className = cls.join(" ");
      tag.textContent = `S${s.slot} · ${s.inventory.remaining}`;
      el.querySelectorAll(".bin i").forEach((pill,i)=>pill.hidden=i>=s.inventory.remaining);
      el.setAttribute("aria-label", `Dispense slot ${s.slot} · ${s.medicine}`);
      el.title = `Slot ${s.slot}: ${s.medicine} (${Inventory.plan(s)}) · ${s.inventory.remaining} tablets left — ${s.state.replace(/_/g, " ")}`;
    });


    const leds = hw.leds || {};
    $("led3dGreen").className = "led-3d led-3d-green" + (leds.green ? " on" : "");
    $("led3dAmber").className = "led-3d led-3d-amber" + (leds.red || leds.red_blink ? " on" : "");
    $("led3dBlue").className = "led-3d led-3d-blue" + (leds.blue_blink ? " on" : "");

    const buz = hw.buzzer_pattern || "OFF";
    $("buzzer3dWave").className = "buzzer-3d-wave" + (
      buz === "SOS" ? " sos" : buz !== "OFF" && buz !== "ACK" ? " ringing" : ""
    );
    $("sos3dBtn").className = "btn-3d-hotspot btn-3d-sos" + (data.emergency_active ? " active" : "");

    const pill = $("trayDropPill"), beam = $("ir3dBeam");
    const episode = irActiveSlot?.episode_id ?? null;
    if (episode !== passageEpisode) {
      pill.classList.remove("dropping");
      document.querySelectorAll(".extra-drop").forEach(el=>el.remove());
      if (episode) {
        pill.style.setProperty("--capsule", colors[irActiveSlot.slot - 1]);
        void pill.offsetWidth;
        pill.classList.add("dropping");
        for(let i=1;i<irActiveSlot.tablets_per_dose;i++){
          const extra=pill.cloneNode(false);
          extra.removeAttribute("id");
          extra.classList.add("extra-drop");
          extra.style.marginLeft=((i%6)*4.2)+"%";
          extra.style.marginTop=(-Math.floor(i/6)*2.1)+"%";
          extra.style.animationDelay=Math.min(145,1600/irActiveSlot.tablets_per_dose)*i+"ms";
          pill.after(extra);
        }
      }
      passageEpisode = episode;
    }
    beam.className = "ir-3d-beam" + (irActiveSlot ? " detected" : openSlot ? " scanning" : faultSlot ? " fault" : "");

    const anyServoOpen = Object.values(servos).some((ang) => Number(ang) > 0) || Boolean(openSlot);
    $("cutawayServoGlow").className = "cutaway-servo-glow" + (anyServoOpen ? " active" : "");

    // Floating HUD Chips
    $("hudEspVal").textContent = hw.controller_offline ? "SIM OFFLINE" : "Online · Sim";
    $("hudEspVal").style.color = hw.controller_offline ? "var(--signal-error)" : "var(--signal-ok)";

    const gates = Object.entries(servos).filter(([,angle]) => angle > 0);
    $("hudServoVal").textContent = gates.map(([slot,angle]) => `S${slot} · ${angle}°`).join(" / ") || "All closed";
    $("hudServoVal").style.color = gates.length ? "var(--signal-ok)" : "";
    $("hudIrVal").textContent = irActiveSlot ? `S${irActiveSlot.slot} · Detected` : openSlot ? `S${openSlot.slot} · Scanning` : faultSlot ? `S${faultSlot.slot} · Fault` : "Beam clear";
    $("hudIrVal").style.color = irActiveSlot ? "var(--signal-ok)" : !openSlot && faultSlot ? "var(--signal-error)" : "";
    const hScore = diag.health_score;
    $("hudBuzzerVal").textContent = buz !== "OFF" ? `BUZZER: ${buz}` : `Twin health ${hScore}%`;
    $("hudBuzzerVal").style.color = hScore < 100 ? "var(--signal-error)" : "var(--ink)";
    const envEl = $("hudEnvVal");
    const env = data.environment;
    if (envEl && env) {
      if (env.sensor_status === "ONLINE" && env.temperature_c !== null) {
        envEl.textContent = `${Number(env.temperature_c).toFixed(1)}°C · ${Number(env.humidity_pct).toFixed(0)}% RH`;
        envEl.style.color = env.chamber_condition === "OUT_OF_LIMITS" ? "var(--signal-error)" : "var(--signal-ok)";
      } else {
        envEl.textContent = `SIM ${env.sensor_status.replace(/_/g, " ")}`;
        envEl.style.color = "var(--signal-error)";
      }
    }
  }

  function updateSmartwatch(data) {
    const screen = $("watchScreen"), assembly = $("watchAssembly");
    const pill = $("watchPill"), bigTime = $("watchTimeBig");
    const headline = $("watchHeadline"), sub = $("watchSub");
    const ackBtn = $("watchAckBtn"), miniClock = $("watchMiniClock"), feedView = $("watchFeedView");
    const hw = data.hardware || {};

    const hhmm = String(data.server_clock_hm || "--:--").slice(0, 5);
    miniClock.textContent = hhmm;
    bigTime.textContent = hhmm;

    $("watchConnLabel").textContent = hw.ws_simulated_disconnected ? "WS LOST" : "Linked";
    $("watchLinkBadge").textContent = hw.ws_simulated_disconnected ? "Offline (Sim)" : "Connected";
    $("watchLinkBadge").className = "badge " + (hw.ws_simulated_disconnected ? "b-dispense_fault" : "b-passage_detected");

    const slots = data.slots || [];
    const dispensedSlot = slots.find((s) => s.state === "DISPENSED" || s.state === "REMINDER_ACTIVE");
    const passageSlot = slots.find((s) => s.state === "PASSAGE_DETECTED");
    const ackSlot = slots.filter(s => s.state === "ACKNOWLEDGED").sort((a,b) => b.state_changed_at.localeCompare(a.state_changed_at))[0];
    const missedSlot = slots.find((s) => s.state === "MISSED_DOSE");
    const faultSlot = slots.find((s) => s.state === "DISPENSE_FAULT");

    let screenCls = "watch-screen";
    let signalKey = "READY";
    ackBtn.classList.add("hidden");
    bigTime.style.display = "none";

    if (data.emergency_active) {
      screenCls += " st-sos";
      pill.textContent = "EMERGENCY SOS";
      headline.textContent = "Help Requested!";
      sub.textContent = "Local caregiver alerted. Stay calm.";
      signalKey = "SOS";
    } else if (faultSlot && !dispensedSlot && !passageSlot) {
      screenCls += " st-fault";
      pill.textContent = `SLOT ${faultSlot.slot} FAULT`;
      headline.textContent = "Dispenser Jam";
      sub.textContent = `${faultSlot.medicine} (${faultSlot.dose_time || faultSlot.time}) — check tray`;
      signalKey = `FAULT-${faultSlot.slot}`;
    } else if (passageSlot) {
      screenCls += " st-passage";
      pill.textContent = `SLOT ${passageSlot.slot} · ${passageSlot.dose_time || passageSlot.time}`;
      headline.textContent = passageSlot.medicine;
      sub.textContent = `${passageSlot.tablets_per_dose} in tray · Tap ACK`;
      ackBtn.classList.remove("hidden");
      signalKey = `PASSAGE-${passageSlot.slot}`;
    } else if (dispensedSlot) {
      screenCls += " st-dispensed";
      pill.textContent = `REMINDER · S${dispensedSlot.slot} (${dispensedSlot.dose_time || dispensedSlot.time})`;
      headline.textContent = dispensedSlot.medicine;
      sub.textContent = `Dispensing × ${dispensedSlot.tablets_per_dose} · Awaiting IR`;
      signalKey = `DISP-${dispensedSlot.slot}`;
    } else if (missedSlot) {
      screenCls += " st-missed";
      pill.textContent = `MISSED · SLOT ${missedSlot.slot}`;
      headline.textContent = missedSlot.medicine;
      sub.textContent = "Caregiver alerted. Do not double-dose.";
      signalKey = `MISS-${missedSlot.slot}`;
    } else if (ackSlot) {
      screenCls += " st-ack";
      pill.textContent = `LOGGED · SLOT ${ackSlot.slot}`;
      headline.textContent = Medi.ackLabel;
      sub.textContent = `${ackSlot.medicine}`;
      signalKey = `ACK-${ackSlot.episode_id}`;
    } else {
      bigTime.style.display = "block";
      pill.textContent = data.server_date;
      headline.textContent = data.next_medication?.medicine || "No schedules";
      sub.textContent = data.next_medication ? `Next · ${data.next_medication.time} · × ${data.next_medication.tablets_per_dose}` : "System ready";
      signalKey = "READY";
    }

    screen.className = screenCls;
    if (signalKey !== lastWatchSignalKey && signalKey !== "READY") {
      setWatchTab("live");
      assembly.classList.remove("vibrating");
      void assembly.offsetWidth;
      assembly.classList.add("vibrating");
    }
    lastWatchSignalKey = signalKey;

    const evs = (data.events || []).slice(0, 8);
    const newest = evs[0]?.id || "empty";
    if (feedView.dataset.newest === newest) return;
    feedView.dataset.newest = newest;
    feedView.innerHTML = evs.length
      ? evs.map((ev) => `
          <div class="watch-feed-item">
            <strong>${escapeHtml(ev.medicine)} · ${escapeHtml(String(ev.time).slice(0, 5))}</strong>
            <span>${escapeHtml(Medi.statusOf(ev))}</span>
          </div>
        `).join("")
      : `<div class="watch-sub" style="margin:auto;">No updates yet.</div>`;
  }

  function setWatchTab(mode) {
    watchTab = mode === "feed" ? "feed" : "live";
    $("watchMainView").classList.toggle("hidden", watchTab !== "live");
    $("watchFeedView").classList.toggle("hidden", watchTab !== "feed");
    $("watchTabLive").classList.toggle("active", watchTab === "live");
    $("watchTabFeed").classList.toggle("active", watchTab === "feed");
  }

  function renderSlotDeck(slots, hw) {
    const container = $("compartmentsContainer");
    container.innerHTML = slots.map((s) => {
      const stKey = String(s.state || "SCHEDULED").toLowerCase();
      const servoAngle = hw.servos ? hw.servos[s.slot] || 0 : 0;
      const inFlight = ["REMINDER_ACTIVE", "DISPENSED", "PASSAGE_DETECTED"].includes(s.state);
      const cls = [
        "slot-tile",
        s.state === "DISPENSED" || s.state === "REMINDER_ACTIVE" ? "active" : "",
        s.state === "PASSAGE_DETECTED" ? "passage" : "",
        s.state === "ACKNOWLEDGED" ? "ack" : "",
        s.state === "DISPENSE_FAULT" ? "fault" : "",
      ].filter(Boolean).join(" ");

      return `
        <article class="${cls}" data-slot="${s.slot}">
          <div class="hopper-top">
            <span class="slot-pill">SLOT ${s.slot}</span>
            <span class="slot-time">${inFlight?"Active":"Next"} × ${s.tablets_per_dose}</span>
          </div>
          <div class="hopper-name" title="${escapeHtml(s.medicine)}">${escapeHtml(s.medicine)}</div>
          <div class="muted" style="font-size:.78rem">${Inventory.plan(s)}</div>
          ${Inventory.row(s)}
          <span class="badge b-${stKey}">${s.state==="ACKNOWLEDGED"?Medi.ackLabel:escapeHtml(s.state.replace(/_/g, " "))}</span>
          <div class="muted" style="font-size:0.72rem;">Servo ${servoAngle}° · IR ${s.ir_detected ? "Detected" : "Clear"}</div>
          <button type="button" class="btn btn-sm btn-soft-blue" data-deck-trigger="${s.slot}" ${s.inventory.insufficient || inFlight || s.retry_blocked || hw.controller_offline ? "disabled" : ""}>
            ${inFlight ? "Active…" : `Dispense S${s.slot}`}
          </button>
        </article>
      `;
    }).join("");

    container.querySelectorAll("[data-deck-trigger]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const slot = Number(btn.dataset.deckTrigger);
        const res = await apiPost("/api/demo/trigger", { slot });
        if (res) showToast(`Dispensing Slot ${slot}: ${res.medicine}`, "ok");
      });
    });
  }

  function renderDemoCentre(demo) {
    if (!demo) return;
    $("demoStepLabel").textContent = demo.step_label || "Select a scenario to begin.";
    $("demoProgressFill").style.width = `${demo.progress_pct || 0}%`;
    const badge = $("demoStatusBadge");
    badge.textContent = demo.status;
    badge.className = "badge " + (
      demo.status === "RUNNING" ? "b-reminder_active"
      : demo.status === "COMPLETED" ? "b-acknowledged"
      : demo.status === "WAITING_CAREGIVER" ? "b-emergency_active"
      : demo.status === "PAUSED" ? "b-missed_dose"
      : "b-scheduled"
    );
    $("demoSummaryBox").textContent = demo.completion_summary || "";

    const running = ["RUNNING","PAUSED","WAITING_CAREGIVER"].includes(demo.status);
    $("scenarioLiveText").textContent = running ? demo.step_label : "";
    document.querySelector(".scenario-live").hidden = !running || $("dpanel-controls").hidden;
    $("demoPauseBtn").disabled = demo.status !== "RUNNING";
    $("demoResumeBtn").disabled = demo.status !== "PAUSED";
    const grid = $("scenarioGrid");
    if (!catalogRendered && demo.catalog) {
      const coreScenarios = demo.catalog.filter((c) => c.id !== "guided_presentation");
      grid.innerHTML = coreScenarios.map((sc) => `
        <article class="scenario-card" data-sc-id="${escapeHtml(sc.id)}">
          <div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.35rem;">
              <span class="slot-pill">SCENARIO ${escapeHtml(sc.code)}</span>
              <span class="muted" style="font-size:0.72rem;">${sc.steps.length} steps</span>
            </div>
            <h3>${escapeHtml(sc.name)}</h3>
            <p style="margin-top:0.25rem;">${escapeHtml(sc.description)}</p>
          </div>
          <button type="button" class="btn btn-sm btn-primary sc-start-btn" data-sc="${escapeHtml(sc.id)}">Start Scenario ${escapeHtml(sc.code)}</button>
        </article>
      `).join("");

      grid.querySelectorAll(".sc-start-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const scId = btn.dataset.sc;
          const res = await apiPost("/api/demo/scenarios", { action: "start", scenario_id: scId });
          if (res) $("dtab-controls").click();
          if (res) showToast(`Started scenario: ${scId.replace(/_/g, " ")}`, "ok");
        });
      });
      catalogRendered = true;
    }

    grid.querySelectorAll(".scenario-card").forEach((card) => {
      card.classList.toggle("active", card.dataset.scId === demo.active_scenario_id);
    });
  }

  function renderVirtualClock(vc) {
    if (!vc) return;
    $("clkPauseBtn").disabled = vc.paused;
    $("clkResumeBtn").disabled = !vc.paused;
    $("vClockTimeBig").textContent = vc.simulated_time;
    $("vClockDateBig").textContent = vc.simulated_date;
    $("vClockLabelSub").textContent = vc.clock_label;
    $("clockModeTag").textContent = vc.clock_label;
    $("clockSourceLabel").textContent = vc.clock_label;

    const banner = $("simClockBanner");
    if (vc.is_accelerated) {
      banner.classList.remove("hidden");
      $("simClockBannerText").textContent = `SIMULATED TIME ACTIVE · ${vc.simulated_date} ${vc.simulated_time} (${vc.clock_label})`;
    } else {
      banner.classList.add("hidden");
    }

    document.querySelectorAll(".clk-speed-btn").forEach((btn) => {
      const sp = Number(btn.dataset.speed);
      btn.className = "btn btn-sm clk-speed-btn " + (sp === vc.speed ? "btn-primary" : "btn-outline");
    });

    const tl = vc.upcoming_timeline || [];
    $("clockTimelineGrid").innerHTML = tl.map((item) => `
      <div class="tl-slot-card">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span class="slot-pill">S${item.slot}</span>
          <span class="slot-time">${escapeHtml(item.time)}</span>
        </div>
        <strong style="display:block;margin-top:0.25rem;">${escapeHtml(item.medicine)} × ${item.tablets_per_dose}</strong>
        <span class="muted" style="font-size:0.72rem;">
          ${item.enabled ? (item.is_tomorrow ? `Tomorrow · in ${Math.floor(item.in_minutes / 60)}h ${item.in_minutes % 60}m` : `In ${Math.floor(item.in_minutes / 60)}h ${item.in_minutes % 60}m`) : "Disabled"}
        </span>
      </div>
    `).join("");
  }

  function renderDiagnostics(diag) {
    if (!diag) return;
    const badge = $("diagHealthBadge");
    badge.textContent = `${diag.overall_health} · ${diag.health_score}%`;
    badge.className = "badge " + (diag.active_fault_count > 0 ? "b-dispense_fault" : "b-acknowledged");

    const fBadge = $("diagFaultBadge");
    fBadge.textContent = String(diag.active_fault_count);
    fBadge.classList.toggle("hidden", diag.active_fault_count === 0);

    $("diagnosticsGrid").innerHTML = (diag.components || []).map((c) => `
      <article class="diag-item ${c.fault_state ? "fault" : ""}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.3rem;">
          <strong>${escapeHtml(c.name)}</strong>
          <span class="badge ${c.fault_state ? "b-dispense_fault" : c.status === "ACTIVE" ? "b-reminder_active" : "b-acknowledged"}">${escapeHtml(c.status.replace(/_/g, " "))}</span>
        </div>
        <div style="font-family:var(--mono);font-size:0.75rem;color:var(--ink);">${escapeHtml(c.value)}</div>
        <div class="muted" style="font-size:0.72rem;">${escapeHtml(c.message)}</div>
        <div class="muted" style="font-size:0.68rem;">Simulated Twin · Updated ${escapeHtml(String(c.last_update).slice(11, 19) || c.last_update)}</div>
      </article>
    `).join("");
  }

  function renderState(data) {
    Inventory.update(data,showToast);
    currentDashboardUrl = data.dashboard_url;
    currentSettings = data.settings || {};
    if (window.mediSenseI18n) window.mediSenseI18n.applyPreferences(currentSettings);

    $("clockBadge").textContent = data.server_clock_hm;
    const sysEl = $("systemStatusBadge");
    sysEl.textContent = data.system_status.replace(/_/g, " ");
    sysEl.className = "badge b-" + (data.system_status === "SYSTEM_READY" ? "acknowledged" : data.system_status.toLowerCase());

    $("lanDashboardUrl").textContent = data.dashboard_url;
    $("clientCountBadge").textContent = `${data.connected_clients} Client${data.connected_clients === 1 ? "" : "s"}`;

    // Simulated WS disconnect banner cue
    const banner = $("sosBanner"), chassis = $("chassis");
    if (data.emergency_active) {
      banner.classList.remove("hidden");
      chassis.classList.add("sos-active");
      $("sosDetails").textContent = `Activated at ${data.emergency_started_at || "now"}. Local caregiver resolution required.`;
    } else {
      banner.classList.add("hidden");
      chassis.classList.remove("sos-active");
    }

    update3DScene(data);
    updateSmartwatch(data);
    renderSlotDeck(data.slots, data.hardware);
    updateGuidedWorkflow(data);
    renderDemoCentre(data.demo_scenarios);
    renderVirtualClock(data.virtual_clock);
    renderDiagnostics(data.diagnostics);


    const leds = data.hardware.leds || {};
    $("ledGreen").className = "led green" + (leds.green ? " on" : "");
    $("ledRed").className = "led red" + (leds.red_blink ? " blink" : leds.red ? " on" : "");
    $("ledBlue").className = "led blue" + (leds.blue_blink ? " blink" : "");

    const buz = data.hardware.buzzer_pattern || "OFF";
    const buzEl = $("buzzerBadge");
    buzEl.textContent = `Buzzer: ${buz}`;
    buzEl.className = "buzzer-tag" + (buz === "SOS" ? " sos" : buz !== "OFF" && buz !== "ACK" ? " active" : "");

    Care.sound(buz);

    const evs = (data.events || []).slice(0, 12);
    $("recentEventsList").innerHTML = evs.length
      ? evs.map((ev) => {
          return `
            <div class="timeline-item">
              ${Medi.eventMark(ev)}
              <div style="flex:1;min-width:0;">
                <div style="display:flex;justify-content:space-between;gap:0.4rem;">
                  <strong style="color:var(--ink);">${escapeHtml(ev.medicine)}${Medi.stockChange(ev)}</strong>
                  <span class="muted" style="font-family:var(--mono);font-size:0.72rem;">${escapeHtml(ev.date)} ${escapeHtml(ev.time)}</span>
                </div>
                <div class="muted" style="font-size:0.76rem;">${escapeHtml(Medi.statusOf(ev))} — ${escapeHtml(ev.message)}</div>
              </div>
            </div>
          `;
        }).join("")
      : `<div class="muted">No events recorded yet.</div>`;
  }

  async function triggerAck(source = "BUTTON_ACK") {
    const slot = Number($("ackBtn").dataset.slot);
    if (!slot) return;
    const res = await apiPost("/api/device/ack", { source, slot });
    if (res) showToast(`Slot ${res.slot}: Acknowledged – Ingestion Unverified.`, "ok");
  }

  async function triggerSos(source = "SOS_BUTTON") {
    const res = await apiPost("/api/device/emergency", { source });
    if (res) showToast("EMERGENCY SOS ACTIVATED! Caregiver notified.", "err");
  }

  async function init() {
    initTabs();
    init3DCamera();
    $("scenarioReturn").onclick = () => $("dtab-demo").click();
    $("watchCrownBtn").addEventListener("wheel", event => {
      event.preventDefault();
      setWatchTab("feed");
      $("watchFeedView").scrollTop += Math.sign(event.deltaY)*48;
    }, {passive:false});

    // 3D Hoppers & Buttons
    document.querySelectorAll(".hopper-3d").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const slot = Number(btn.dataset.trigger);
        const res = await apiPost("/api/demo/trigger", { slot });
        if (res) showToast(`Dispensing Slot ${slot}: ${res.medicine}`, "ok");
      });
    });

    $("sos3dBtn").addEventListener("click", () => triggerSos("3D_SOS_BUTTON"));
    $("ack3dBtn").addEventListener("click", () => triggerAck("3D_ACK_BUTTON"));
    $("ackBtn").addEventListener("click", () => triggerAck("PANEL_ACK_BUTTON"));
    $("sosBtn").addEventListener("click", () => triggerSos("PANEL_SOS_BUTTON"));

    // Smartwatch interactions
    $("watchAckBtn").addEventListener("click", () => triggerAck("SMARTWATCH_ACK"));
    $("watchSideSosBtn").addEventListener("click", () => triggerSos("SMARTWATCH_SIDE_SOS"));
    $("watchSosQuickBtn").addEventListener("click", () => triggerSos("SMARTWATCH_SOS"));
    $("watchTabLive").addEventListener("click", () => setWatchTab("live"));
    $("watchTabFeed").addEventListener("click", () => setWatchTab("feed"));
    $("watchCrownBtn").addEventListener("click", () => {
      if (watchTab === "live") { setWatchTab("feed"); }
      else {
        const feed = $("watchFeedView");
        if (feed.scrollTop + feed.clientHeight < feed.scrollHeight - 4) feed.scrollTop += 44;
        else { feed.scrollTop = 0; setWatchTab("live"); }
      }
    });

    $("irPassageBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/demo/ir-passage", {slot: Number($("irPassageBtn").dataset.slot)});
      if (res) showToast(`IR passage detected on Slot ${res.slot}. Tap ACK!`, "ok");
    });

    $("jamBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/demo/jam", {slot: Number($("jamBtn").dataset.slot)});
      if (res) showToast(`Dispense Fault triggered on Slot ${res.slot}.`, "err");
    });

    $("resolveSosBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/device/resolve", { type: "EMERGENCY_SOS", notes: "Resolved from dispenser console." });
      if (res) showToast("Emergency SOS resolved.", "ok");
    });

    $("resetDemoBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/demo/reset");
      if (res) showToast("Demo reset complete. Event history preserved.", "ok");
    });

    // Judge Demo Centre controls
    $("guidedStartBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/demo/scenarios", { action: "start", scenario_id: "guided_presentation" });
      if (res) $("dtab-controls").click();
    });
    $("demoPauseBtn").addEventListener("click", () => apiPost("/api/demo/scenarios", { action: "pause" }));
    $("demoResumeBtn").addEventListener("click", () => apiPost("/api/demo/scenarios", { action: "resume" }));
    $("demoResetBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/demo/scenarios", { action: "reset" });
      if (res) showToast("Scenarios, clock & dispenser reset.", "ok");
    });

    // Virtual Time Machine controls
    document.querySelectorAll(".clk-speed-btn").forEach((btn) => {
      btn.addEventListener("click", () => apiPost("/api/clock", { action: "speed", speed: Number(btn.dataset.speed) }));
    });
    $("clkPauseBtn").addEventListener("click", () => apiPost("/api/clock", { action: "pause" }));
    $("clkResumeBtn").addEventListener("click", () => apiPost("/api/clock", { action: "resume" }));
    document.querySelectorAll(".clk-adv-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const secs = Number(btn.dataset.sec);
        const res = await apiPost("/api/clock", { action: "advance", seconds: secs });
        if (res) showToast(`Advanced virtual clock by ${secs >= 86400 ? "1 day" : secs >= 3600 ? "1 hour" : "5 minutes"}.`, "ok");
      });
    });
    $("clkNextDoseBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/clock", { action: "next_dose" });
      if (res) $("dtab-controls").click();
    });
    const resetClockFn = async () => {
      const res = await apiPost("/api/clock", { action: "reset" });
      if (res) showToast("Virtual clock reset to real-time 1×.", "ok");
    };
    $("clkResetBtn").addEventListener("click", resetClockFn);
    $("bannerResetClockBtn").addEventListener("click", resetClockFn);

    // Diagnostics Fault Injection Lab
    $("injectFaultBtn").addEventListener("click", async () => {
      const ft = $("faultTypeSelect").value;
      const slot = Number($("faultSlotSelect").value);
      const res = await apiPost("/api/diagnostics/fault", { action: "inject", fault_type: ft, slot });
      if (res) showToast(`Injected simulated fault: ${ft}`, "err");
    });
    $("clearAllFaultsBtn").addEventListener("click", async () => {
      const res = await apiPost("/api/diagnostics/fault", { action: "clear_all" });
      if (res) showToast("All simulated faults cleared.", "ok");
    });

    // Accessibility Quick Toggles (persisted in settings.json)
    $("langToggleBtn").addEventListener("click", () => {
      const nextLang = currentSettings.language === "te" ? "en" : "te";
      apiPost("/api/settings", { language: nextLang });
    });
    $("fontToggleBtn").addEventListener("click", () => {
      apiPost("/api/settings", { large_font: !currentSettings.large_font });
    });
    $("contrastToggleBtn").addEventListener("click", () => {
      apiPost("/api/settings", { high_contrast: !currentSettings.high_contrast });
    });

    $("copyUrlBtn").addEventListener("click", async () => {
      if (!currentDashboardUrl) return;
      try { await navigator.clipboard.writeText(currentDashboardUrl); showToast("Caregiver URL copied!", "ok"); }
      catch (_err) { showToast(currentDashboardUrl, "ok"); }
    });

    $("audioToggleBtn").addEventListener("click", () => {
      const btn = $("audioToggleBtn");
      if (window.mediSenseAudio && !window.mediSenseAudio.enabled) {
        window.mediSenseAudio.unlock();
        Care.sound(Care.data?.hardware?.buzzer_pattern || "OFF");
        btn.className = "btn btn-sm btn-green";
        btn.querySelector("span").textContent = window.mediSenseI18n ? window.mediSenseI18n.t("soundOn") : "Sound On";
        showToast("Buzzer audio enabled.", "ok");
      } else if (window.mediSenseAudio) {
        window.mediSenseAudio.disable();
        btn.className = "btn btn-sm btn-soft-teal";
        btn.querySelector("span").textContent = window.mediSenseI18n ? window.mediSenseI18n.t("enableSound") : "Enable Sound";
      }
    });

    Medi.start(renderState);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
