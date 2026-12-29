/**
 * MediSense AI 3.0 — Virtual DHT11 Medicine Chamber Environmental Monitoring UI.
 * 100% offline, inline SVG gauges & gap-aware historical trend charts.
 */
window.EnvironmentUI = (() => {
  const $ = (id) => document.getElementById(id);
  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch])
    );

  let latestData = null;
  let initialized = false;
  let formDirty = false;
  let settingsStamp = "";
  let currentToast = () => {};

  const PRESETS = [
    ["normal", "Normal environment", "btn-outline"],
    ["temp_increasing", "Temp increasing", "btn-soft-amber"],
    ["temp_decreasing", "Temp decreasing", "btn-soft-blue"],
    ["humidity_increasing", "Humidity increasing", "btn-soft-blue"],
    ["humidity_decreasing", "Humidity decreasing", "btn-outline"],
    ["sensor_disconnected", "Sensor disconnected", "btn-red"],
    ["stale_reading", "Stale reading", "btn-soft-amber"],
    ["invalid_reading", "Invalid reading", "btn-red"],
    ["restore_normal", "Restore normal", "btn-teal"],
  ];

  function condLabel(cond) {
    return (
      {
        WITHIN_LIMITS: "Within configured limits",
        HIGH: "Above configured limit",
        LOW: "Below configured limit",
        LIMITS_UNCONFIGURED: "Limits not configured",
        UNAVAILABLE: "Sensor unavailable",
        ONLINE: "Online",
        DISCONNECTED: "Disconnected",
        STALE: "Stale reading",
        INVALID_READING: "Invalid reading",
        OUT_OF_LIMITS: "Outside configured limits",
      }[cond] || String(cond || "Unknown").replace(/_/g, " ")
    );
  }

  function condBadgeClass(cond) {
    if (cond === "WITHIN_LIMITS" || cond === "ONLINE") return "b-acknowledged";
    if (cond === "HIGH" || cond === "DISCONNECTED" || cond === "INVALID_READING" || cond === "OUT_OF_LIMITS")
      return "b-dispense_fault";
    if (cond === "LOW" || cond === "STALE") return "b-missed_dose";
    return "b-scheduled";
  }

  function buildGaugeSvg({ value, min, max, unit, label, limitMin, limitMax, condition, accent }) {
    const r = 62;
    const cx = 90;
    const cy = 84;
    const startAngle = -210;
    const endAngle = 30;
    const totalDeg = endAngle - startAngle;
    const polar = (deg) => {
      const rad = (deg * Math.PI) / 180;
      return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
    };
    const arcPath = (a1, a2) => {
      const [x1, y1] = polar(a1);
      const [x2, y2] = polar(a2);
      const large = Math.abs(a2 - a1) > 180 ? 1 : 0;
      return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${large} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
    };
    const ratio = value === null || value === undefined ? 0 : Math.max(0, Math.min(1, (value - min) / (max - min)));
    const activeAngle = startAngle + totalDeg * ratio;
    const warn = condition === "HIGH" || condition === "LOW" || condition === "UNAVAILABLE";
    const stroke =
      condition === "UNAVAILABLE"
        ? "#9fb3c8"
        : condition === "HIGH"
          ? "#dc4545"
          : condition === "LOW"
            ? "#e9a23b"
            : accent;
    const limitBand =
      limitMin !== null && limitMin !== undefined && limitMax !== null && limitMax !== undefined
        ? (() => {
            const a1 = startAngle + totalDeg * Math.max(0, Math.min(1, (limitMin - min) / (max - min)));
            const a2 = startAngle + totalDeg * Math.max(0, Math.min(1, (limitMax - min) / (max - min)));
            return `<path d="${arcPath(a1, a2)}" fill="none" stroke="#159b70" stroke-width="4" stroke-linecap="round" opacity="0.65"/>`;
          })()
        : "";
    const displayVal = value === null || value === undefined ? "—" : `${Number(value).toFixed(1)}${unit}`;

    return `
      <svg class="env-gauge-svg" viewBox="0 0 180 136" role="img" aria-label="${esc(label)} gauge: ${esc(displayVal)}">
        <path d="${arcPath(startAngle, endAngle)}" fill="none" stroke="#dbe6ee" stroke-width="12" stroke-linecap="round"/>
        ${limitBand}
        ${value !== null && value !== undefined ? `<path class="env-gauge-arc" d="${arcPath(startAngle, Math.max(startAngle + 1, activeAngle))}" fill="none" stroke="${stroke}" stroke-width="12" stroke-linecap="round"/>` : ""}
        <text x="${cx}" y="78" text-anchor="middle" font-size="25" font-weight="700" fill="${warn ? "#9b1c2c" : "#102a43"}">${esc(displayVal)}</text>
        <text x="${cx}" y="98" text-anchor="middle" font-size="11" font-weight="600" fill="#486581">${esc(label)}</text>
        <text x="36" y="132" text-anchor="middle" font-size="10" fill="#627d98">${min}${unit}</text>
        <text x="144" y="132" text-anchor="middle" font-size="10" fill="#627d98">${max}${unit}</text>
      </svg>
    `;
  }

  function buildTrendSvg({ history, field, min, max, unit, color, limitMin, limitMax, title }) {
    if (!history || !history.length) {
      return `<div class="env-empty-chart">No samples recorded yet. Readings appear every ~2 seconds or when a simulation preset runs.</div>`;
    }
    const w = 520;
    const h = 175;
    const padL = 42;
    const padR = 14;
    const padT = 16;
    const padB = 28;
    const cw = w - padL - padR;
    const ch = h - padT - padB;
    const denom = Math.max(1, history.length - 1);
    const xOf = (i) => padL + (history.length === 1 ? cw / 2 : (i / denom) * cw);
    const yOf = (v) => padT + ch - Math.max(0, Math.min(1, (v - min) / (max - min))) * ch;

    // Build path segments that break explicitly across invalid/missing samples (never fabricate!)
    let segments = [];
    let current = [];
    let gaps = [];
    let dots = [];
    history.forEach((row, idx) => {
      const val = row.valid && row[field] !== null && row[field] !== undefined ? Number(row[field]) : null;
      const x = xOf(idx);
      if (val === null) {
        if (current.length) {
          segments.push(current.join(" "));
          current = [];
        }
        gaps.push(x);
      } else {
        const y = yOf(val);
        current.push(`${current.length ? "L" : "M"} ${x.toFixed(1)} ${y.toFixed(1)}`);
        dots.push(
          `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${history.length <= 24 ? 3.2 : 2}" fill="${row.outside_limits ? "#dc4545" : color}"><title>${esc(row.time)} · ${val.toFixed(1)}${unit}</title></circle>`
        );
      }
    });
    if (current.length) segments.push(current.join(" "));

    const bandSvg =
      limitMin !== null && limitMin !== undefined && limitMax !== null && limitMax !== undefined
        ? `<rect x="${padL}" y="${yOf(limitMax).toFixed(1)}" width="${cw}" height="${Math.max(0, yOf(limitMin) - yOf(limitMax)).toFixed(1)}" fill="#10b8a6" opacity="0.10"/>`
        : "";
    const limitLines = [
      limitMin !== null && limitMin !== undefined
        ? `<line x1="${padL}" y1="${yOf(limitMin).toFixed(1)}" x2="${w - padR}" y2="${yOf(limitMin).toFixed(1)}" stroke="#e9a23b" stroke-dasharray="4 3" stroke-width="1.2"/>`
        : "",
      limitMax !== null && limitMax !== undefined
        ? `<line x1="${padL}" y1="${yOf(limitMax).toFixed(1)}" x2="${w - padR}" y2="${yOf(limitMax).toFixed(1)}" stroke="#dc4545" stroke-dasharray="4 3" stroke-width="1.2"/>`
        : "",
    ].join("");
    const gapRects = gaps
      .map(
        (x) =>
          `<rect x="${(x - 3).toFixed(1)}" y="${padT}" width="6" height="${ch}" fill="#dc4545" opacity="0.14"><title>Missing / invalid sensor sample</title></rect>`
      )
      .join("");
    const firstT = history[0]?.time || "";
    const lastT = history[history.length - 1]?.time || "";

    return `
      <svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(title)}" style="width:100%;height:auto;display:block;">
        ${bandSvg}
        ${[0, 0.25, 0.5, 0.75, 1]
          .map((t) => {
            const v = min + (max - min) * (1 - t);
            const y = padT + ch * t;
            return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="#dbe6ee" stroke-dasharray="3 3"/><text x="${padL - 6}" y="${(y + 4).toFixed(1)}" font-size="10" text-anchor="end" fill="#627d98">${Math.round(v)}${unit}</text>`;
          })
          .join("")}
        ${gapRects}
        ${limitLines}
        ${segments.map((d) => `<path d="${d}" fill="none" stroke="${color}" stroke-width="2.3" stroke-linejoin="round" stroke-linecap="round"/>`).join("")}
        ${dots.join("")}
        <text x="${padL}" y="${h - 8}" font-size="10" fill="#627d98">${esc(firstT)}</text>
        <text x="${w - padR}" y="${h - 8}" text-anchor="end" font-size="10" fill="#627d98">${esc(lastT)}</text>
      </svg>
    `;
  }

  function renderMedicineLimitRows(slots, existingLimits) {
    const bySlot = new Map((existingLimits || []).map((m) => [Number(m.slot), m]));
    return slots
      .map((s) => {
        const cur = bySlot.get(Number(s.slot));
        return `
          <div class="env-med-row" data-med-slot="${s.slot}">
            <label class="toggle env-med-enable">
              <input type="checkbox" class="env-med-on" ${cur ? "checked" : ""} />
              <span><strong>Slot ${s.slot}</strong> · ${esc(s.medicine)}</span>
            </label>
            <div class="env-med-inputs">
              <label>Min °C<input type="number" step="0.5" min="0" max="50" class="env-med-mint" value="${cur ? cur.min_temp_c : ""}" placeholder="—"></label>
              <label>Max °C<input type="number" step="0.5" min="0" max="50" class="env-med-maxt" value="${cur ? cur.max_temp_c : ""}" placeholder="—"></label>
              <label>Min %<input type="number" step="1" min="20" max="90" class="env-med-minh" value="${cur ? cur.min_humidity_pct : ""}" placeholder="—"></label>
              <label>Max %<input type="number" step="1" min="20" max="90" class="env-med-maxh" value="${cur ? cur.max_humidity_pct : ""}" placeholder="—"></label>
              <label>Source<input type="text" maxlength="120" class="env-med-src" value="${esc(cur?.source || "")}" placeholder="Package insert"></label>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function ensureShell(root) {
    if (initialized) return;
    initialized = true;
    root.innerHTML = `
      <div class="panel-inner">
        <section class="card env-header-card">
          <div class="card-header" style="margin-bottom:0.45rem;">
            <div>
              <h2 class="card-title" data-i18n="envTitle">Virtual DHT11 Chamber Monitor</h2>
              <p class="muted" id="envPatientMeta" style="margin:0.15rem 0 0;">Loading patient chamber sensor…</p>
            </div>
            <div style="display:flex;gap:0.45rem;flex-wrap:wrap;align-items:center;">
              <span class="badge b-reminder_active">SIMULATED SENSOR</span>
              <span id="envSensorBadge" class="badge b-acknowledged">ONLINE</span>
              <span id="envAlertCountBadge" class="badge b-scheduled">0 Env Alerts</span>
            </div>
          </div>
          <div class="env-safety-note" id="envSafetyNotice"></div>
        </section>

        <div class="env-gauge-grid">
          <section class="card env-metric-card">
            <div class="summary-head">
              <strong>Chamber Temperature</strong>
              <span id="envTempCondBadge" class="badge b-scheduled">—</span>
            </div>
            <div id="envTempGauge"></div>
            <div class="env-metric-foot">
              <span id="envTempRangeLabel" class="muted">DHT11 Range: 0–50°C</span>
              <span id="envTempLimitsLabel" class="muted">Limits: Not configured</span>
            </div>
          </section>

          <section class="card env-metric-card">
            <div class="summary-head">
              <strong>Relative Humidity</strong>
              <span id="envHumCondBadge" class="badge b-scheduled">—</span>
            </div>
            <div id="envHumGauge"></div>
            <div class="env-metric-foot">
              <span id="envHumRangeLabel" class="muted">DHT11 Range: 20–90% RH</span>
              <span id="envHumLimitsLabel" class="muted">Limits: Not configured</span>
            </div>
          </section>

          <section class="card env-status-card">
            <div class="summary-head"><strong>Chamber Status</strong><span id="envPresetBadge" class="badge b-scheduled">normal</span></div>
            <dl class="env-kv">
              <dt>Chamber condition</dt><dd id="envChamberCond">—</dd>
              <dt>Last updated</dt><dd id="envLastUpdated">—</dd>
              <dt>Sensor availability</dt><dd id="envAvailability">—</dd>
              <dt>Valid / Missing</dt><dd id="envSamplesCount">—</dd>
              <dt>Time outside limits</dt><dd id="envOutsideSec">—</dd>
            </dl>
            <div id="envErrorBanner" class="env-error-banner" hidden></div>
          </section>
        </div>

        <div class="two-col">
          <section class="card">
            <div class="summary-head">
              <h3 class="card-title" data-i18n="envTempChart">Temperature history (°C)</h3>
              <span class="muted" style="font-size:0.75rem;">Red bands mark missing/fault frames</span>
            </div>
            <div id="envTempChart"></div>
          </section>
          <section class="card">
            <div class="summary-head">
              <h3 class="card-title" data-i18n="envHumChart">Humidity history (% RH)</h3>
              <span class="muted" style="font-size:0.75rem;">Never fabricates missing readings</span>
            </div>
            <div id="envHumChart"></div>
          </section>
        </div>

        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title" data-i18n="envSimTitle">Simulation controls</h2>
              <p class="muted" style="margin:0.15rem 0 0;">Authorized demo/caregiver controls for smooth virtual chamber transitions and sensor faults.</p>
            </div>
            <label class="toggle"><input id="envDeterministic" type="checkbox" /> Deterministic mode</label>
          </div>
          <div class="env-preset-grid" id="envPresetGrid">
            ${PRESETS.map(
              ([id, label, cls]) =>
                `<button type="button" class="btn btn-sm ${cls}" data-env-preset="${id}">${esc(label)}</button>`
            ).join("")}
          </div>
        </section>

        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title" data-i18n="envLimitsTitle">Configurable storage limits</h2>
              <p class="muted" style="margin:0.15rem 0 0;">Enter manufacturer storage instructions for this patient only. Leave disabled to monitor raw readings without limit alerts.</p>
            </div>
          </div>
          <form id="envSettingsForm" class="env-settings-form">
            <label class="toggle">
              <input id="envLimitsEnabled" type="checkbox" />
              <span><strong>Enable chamber temperature &amp; humidity limits</strong></span>
            </label>
            <div class="settings-grid">
              <div class="field"><label for="envMinTemp">Min Temperature (°C)</label><input id="envMinTemp" type="number" step="0.5" min="0" max="50" /></div>
              <div class="field"><label for="envMaxTemp">Max Temperature (°C)</label><input id="envMaxTemp" type="number" step="0.5" min="0" max="50" /></div>
              <div class="field"><label for="envMinHum">Min Humidity (% RH)</label><input id="envMinHum" type="number" step="1" min="20" max="90" /></div>
              <div class="field"><label for="envMaxHum">Max Humidity (% RH)</label><input id="envMaxHum" type="number" step="1" min="20" max="90" /></div>
              <div class="field"><label for="envLimitSource">Limit source / label</label><input id="envLimitSource" type="text" maxlength="160" placeholder="e.g. Manufacturer leaflet" /></div>
              <div class="field"><label for="envInterval">Sampling interval (sec)</label><input id="envInterval" type="number" step="1" min="1" max="60" required /></div>
            </div>
            <details class="formula" style="margin-top:0.4rem;">
              <summary>Optional per-medicine storage limits (Slots 1–4)</summary>
              <div id="envMedLimitsContainer" class="env-med-list"></div>
            </details>
            <div style="display:flex;gap:0.6rem;align-items:center;flex-wrap:wrap;margin-top:0.6rem;">
              <button type="submit" class="btn btn-primary btn-sm">Save storage limits</button>
              <span id="envSettingsMsg" class="muted" role="status"></span>
            </div>
          </form>
        </section>

        <section class="card">
          <div class="card-header">
            <h2 class="card-title">Environmental alerts</h2>
            <span class="muted" style="font-size:0.78rem;">Separate from medication Emergency SOS</span>
          </div>
          <div id="envAlertsList" class="alert-list"></div>
        </section>
      </div>
    `;

    const form = $("envSettingsForm");
    form.addEventListener("input", () => {
      formDirty = true;
    });
    form.addEventListener("change", () => {
      formDirty = true;
    });
    form.addEventListener("submit", saveSettings);

    $("envPresetGrid").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-env-preset]");
      if (!btn) return;
      btn.disabled = true;
      try {
        await Medi.request("/api/environment/simulation", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            preset: btn.dataset.envPreset,
            deterministic: $("envDeterministic").checked,
            steps: 1,
          }),
        });
        currentToast(`Simulation: ${btn.textContent}`, "ok");
      } catch (err) {
        currentToast(err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });

    $("envDeterministic").addEventListener("change", async () => {
      try {
        await Medi.request("/api/environment/settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ deterministic: $("envDeterministic").checked }),
        });
      } catch (err) {
        currentToast(err.message, "err");
      }
    });
  }

  async function saveSettings(e) {
    e.preventDefault();
    const msg = $("envSettingsMsg");
    msg.textContent = "Saving…";
    const enabled = $("envLimitsEnabled").checked;
    const numOrNull = (id) => ($(id).value.trim() === "" ? null : Number($(id).value));

    const medLimits = [];
    for (const row of document.querySelectorAll(".env-med-row")) {
      if (!row.querySelector(".env-med-on").checked) continue;
      const slot = Number(row.dataset.medSlot);
      const medName = latestData?.slots?.[slot - 1]?.medicine || `Slot ${slot}`;
      const minT = row.querySelector(".env-med-mint").value;
      const maxT = row.querySelector(".env-med-maxt").value;
      const minH = row.querySelector(".env-med-minh").value;
      const maxH = row.querySelector(".env-med-maxh").value;
      if (minT === "" || maxT === "" || minH === "" || maxH === "") {
        msg.textContent = `Complete all 4 limits for Slot ${slot} or uncheck it.`;
        return;
      }
      medLimits.push({
        slot,
        medicine: medName,
        min_temp_c: Number(minT),
        max_temp_c: Number(maxT),
        min_humidity_pct: Number(minH),
        max_humidity_pct: Number(maxH),
        source: row.querySelector(".env-med-src").value.trim(),
      });
    }

    const payload = {
      limits_configured: enabled,
      min_temp_c: numOrNull("envMinTemp"),
      max_temp_c: numOrNull("envMaxTemp"),
      min_humidity_pct: numOrNull("envMinHum"),
      max_humidity_pct: numOrNull("envMaxHum"),
      limit_source: $("envLimitSource").value.trim(),
      sampling_interval_sec: Number($("envInterval").value) || 2,
      deterministic: $("envDeterministic").checked,
      medicine_limits: medLimits,
    };

    try {
      await Medi.request("/api/environment/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      formDirty = false;
      settingsStamp = "";
      msg.textContent = "Saved for " + (latestData?.patient_id || Medi.pid);
      currentToast("Chamber storage limits saved.", "ok");
    } catch (err) {
      msg.textContent = err.message;
      currentToast(err.message, "err");
    }
  }

  function renderEnvAlerts(alerts) {
    const box = $("envAlertsList");
    if (!alerts || !alerts.length) {
      box.innerHTML = `<div class="muted">No active environmental alerts for this patient.</div>`;
      return;
    }
    box.innerHTML = alerts
      .map(
        (a) => `
      <div class="alert-card ${esc(a.severity || "info")}">
        <div style="flex:1;min-width:200px;">
          <div style="display:flex;gap:0.4rem;align-items:center;flex-wrap:wrap;margin-bottom:0.2rem;">
            <span class="badge p-${String(a.priority || "medium").toLowerCase()}">${esc(a.priority)}</span>
            <span class="badge b-scheduled">${esc(a.status)}</span>
            ${a.current_reading ? `<span class="slot-pill">${esc(a.current_reading)}</span>` : ""}
            ${a.configured_limit ? `<span class="muted" style="font-size:0.73rem;">Limit: ${esc(a.configured_limit)}</span>` : ""}
          </div>
          <h3>${esc(a.title)}</h3>
          <p>${esc(a.description)}</p>
        </div>
        <button type="button" class="btn btn-sm btn-soft-blue env-ack-alert" data-alert-id="${esc(a.id)}" ${a.status === "ACKNOWLEDGED" ? "disabled" : ""}>
          ${a.status === "ACKNOWLEDGED" ? "Acknowledged" : "Acknowledge"}
        </button>
      </div>`
      )
      .join("");
    box.querySelectorAll(".env-ack-alert").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await Medi.request(`/api/alerts/${btn.dataset.alertId}/transition`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: "ACKNOWLEDGED" }),
          });
          currentToast("Environmental alert acknowledged.", "ok");
        } catch (err) {
          currentToast(err.message, "err");
        }
      };
    });
  }

  function update(data, showToast) {
    latestData = data;
    if (showToast) currentToast = showToast;
    const root = $("panel-environment");
    if (!root) return;
    const env = data.environment;
    ensureShell(root);
    if (!env) return;

    const tabBadge = $("tabEnvAlertCount");
    if (tabBadge) {
      tabBadge.textContent = String(env.env_alert_count || 0);
      tabBadge.classList.toggle("hidden", !env.env_alert_count);
    }

    $("envPatientMeta").textContent = `${data.patient_profile?.name || data.patient_id} · ${data.patient_id} · ${env.sensor_model}`;
    $("envSafetyNotice").textContent = env.safety_notice;

    const sBadge = $("envSensorBadge");
    sBadge.textContent = env.sensor_status.replace(/_/g, " ");
    sBadge.className = "badge " + condBadgeClass(env.sensor_status);

    const aBadge = $("envAlertCountBadge");
    aBadge.textContent = `${env.env_alert_count} Env Alert${env.env_alert_count === 1 ? "" : "s"}`;
    aBadge.className = "badge " + (env.env_alert_count ? "b-dispense_fault" : "b-acknowledged");

    $("envTempCondBadge").textContent = condLabel(env.temp_condition);
    $("envTempCondBadge").className = "badge " + condBadgeClass(env.temp_condition);
    $("envHumCondBadge").textContent = condLabel(env.humidity_condition);
    $("envHumCondBadge").className = "badge " + condBadgeClass(env.humidity_condition);

    const s = env.settings || {};
    const limTMin = s.limits_configured ? s.min_temp_c : null;
    const limTMax = s.limits_configured ? s.max_temp_c : null;
    const limHMin = s.limits_configured ? s.min_humidity_pct : null;
    const limHMax = s.limits_configured ? s.max_humidity_pct : null;

    $("envTempLimitsLabel").textContent = s.limits_configured
      ? `Limits: ${s.min_temp_c}–${s.max_temp_c}°C`
      : s.medicine_limits?.length
        ? `${s.medicine_limits.length} slot limit(s) active`
        : "Limits: Not configured";
    $("envHumLimitsLabel").textContent = s.limits_configured
      ? `Limits: ${s.min_humidity_pct}–${s.max_humidity_pct}% RH`
      : s.medicine_limits?.length
        ? `${s.medicine_limits.length} slot limit(s) active`
        : "Limits: Not configured";

    $("envTempGauge").innerHTML = buildGaugeSvg({
      value: env.sensor_status === "ONLINE" ? env.temperature_c : null,
      min: 0,
      max: 50,
      unit: "°C",
      label: "Chamber Temp",
      limitMin: limTMin,
      limitMax: limTMax,
      condition: env.temp_condition,
      accent: "#1976d2",
    });
    $("envHumGauge").innerHTML = buildGaugeSvg({
      value: env.sensor_status === "ONLINE" ? env.humidity_pct : null,
      min: 20,
      max: 90,
      unit: "%",
      label: "Relative Humidity",
      limitMin: limHMin,
      limitMax: limHMax,
      condition: env.humidity_condition,
      accent: "#10b8a6",
    });

    $("envPresetBadge").textContent = env.preset.replace(/_/g, " ");
    $("envChamberCond").textContent = condLabel(env.chamber_condition);
    $("envLastUpdated").textContent = String(env.last_updated || "—").replace("T", " ");
    const sum = env.summary || {};
    $("envAvailability").textContent = sum.availability_pct !== null && sum.availability_pct !== undefined ? `${sum.availability_pct}%` : "—";
    $("envSamplesCount").textContent = `${sum.valid_samples ?? 0} valid / ${sum.missing_or_fault_samples ?? 0} missing`;
    $("envOutsideSec").textContent = `${sum.time_outside_limits_sec ?? 0}s`;

    const errBanner = $("envErrorBanner");
    if (env.error_message) {
      errBanner.textContent = env.error_message;
      errBanner.hidden = false;
    } else {
      errBanner.hidden = true;
    }

    $("envTempChart").innerHTML = buildTrendSvg({
      history: env.history,
      field: "temperature_c",
      min: 0,
      max: 50,
      unit: "°C",
      color: "#1976d2",
      limitMin: limTMin,
      limitMax: limTMax,
      title: "Virtual DHT11 chamber temperature trend",
    });
    $("envHumChart").innerHTML = buildTrendSvg({
      history: env.history,
      field: "humidity_pct",
      min: 20,
      max: 90,
      unit: "%",
      color: "#10b8a6",
      limitMin: limHMin,
      limitMax: limHMax,
      title: "Virtual DHT11 chamber relative humidity trend",
    });

    $("envPresetGrid").querySelectorAll("[data-env-preset]").forEach((btn) => {
      btn.classList.toggle("active-preset", btn.dataset.envPreset === env.preset);
    });
    $("envDeterministic").checked = Boolean(env.deterministic);

    const stamp = JSON.stringify([s, data.slots.map((x) => x.medicine)]);
    if (!formDirty && stamp !== settingsStamp) {
      settingsStamp = stamp;
      $("envLimitsEnabled").checked = Boolean(s.limits_configured);
      $("envMinTemp").value = s.min_temp_c ?? "";
      $("envMaxTemp").value = s.max_temp_c ?? "";
      $("envMinHum").value = s.min_humidity_pct ?? "";
      $("envMaxHum").value = s.max_humidity_pct ?? "";
      $("envLimitSource").value = s.limit_source || "";
      $("envInterval").value = s.sampling_interval_sec ?? 2;
      $("envMedLimitsContainer").innerHTML = renderMedicineLimitRows(data.slots || [], s.medicine_limits || []);
    }

    renderEnvAlerts(env.active_alerts || []);
  }

  return { update };
})();
