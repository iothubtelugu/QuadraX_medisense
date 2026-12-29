/* Shared local transport. Only a complete server snapshot establishes live status. */
const Medi = (() => {
  const $ = id => document.getElementById(id);
  const requested = new URLSearchParams(location.search).get("patient_id");
  const pid = requested === null ? "MED-001" : requested;
  if(!/^MED-[0-9]{3,8}$/.test(pid)) throw new Error("Invalid patient link");
  function scoped(url) {
    if (!url.startsWith("/api/") || /^\/api\/(patients|auth|caregiver)(\/|$)/.test(url)) return url;
    return "/api/patients/" + pid + url.slice(4);
  }
  const pending = new Set();
  async function request(url, options = {}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(scoped(url), {cache:"no-store", ...options, signal:controller.signal});
      const data = await response.json();
      if (response.status===404 && url==="/api/caregiver/watch/state"){
        document.documentElement.dataset.legacy="true";
        $("appLoader").classList.add("hidden");
        if(!$("legacyNotice")){
          const notice=document.createElement("section");
          notice.id="legacyNotice";
          notice.className="card";
          notice.setAttribute("role","alert");
          notice.textContent="This server is still running the previous version. On the laptop, stop the old server with Ctrl+C, run run_demo.bat from the updated project and refresh this page.";
          $("careBar").before(notice);
        }
      }
      if (response.status===401 && !url.includes("/auth/")) location.replace("/login");
      if (!response.ok || data.ok === false) {
        const detail = Array.isArray(data.detail) ? data.detail.map(e => e.msg).join(" · ") : data.detail;
        throw new Error(data.error || detail || "Request failed. Check the current state.");
      }
      return data;
    } catch (err) {
      if (err.name === "AbortError") throw new Error("Server timed out. Check the current state before retrying.");
      if (err instanceof TypeError) throw new Error("Cannot reach MediSense. Check the local connection.");
      throw err;
    } finally { clearTimeout(timeout); }
  }

  function actions(showToast) {
    return async (url,body) => {
      const json = JSON.stringify(body);
      const key = url + json;
      if (pending.has(key)) return null;
      pending.add(key);
      try {
        const result = await request(url,{method:"POST", headers:{"Content-Type":"application/json"}, body:json});
        if (!live) refresh();
        return result;
      } catch (err) {
        showToast(err.message, "err");
        return null;
      } finally { pending.delete(key); }
    };
  }

  let live = false;
  let refresh = () => {};
  function start(render) {
    if(location.pathname==="/dashboard"&&!new URLSearchParams(location.search).has("patient_id")){
      const tools=document.querySelector("details.tools");
      document.addEventListener("click",e=>{if(!tools.contains(e.target))tools.open=false});
      return;
    }
    let socket, reconnect, attempt = 0, lastMessage = 0, generation = 0, lastMinute = "";
    let polling = false, clientCount;
    const badge = $("wsBadge");
    function status(label, online) {
      badge.className = "status-chip" + (online ? "" : " offline");
      badge.lastElementChild.textContent = label;
      if (!online) {
        if ($("heroConnPill")) $("heroConnPill").textContent = label;
        if ($("watchLinkBadge")) {
          $("watchLinkBadge").textContent = label;
          $("watchLinkBadge").className = "badge b-dispense_fault";
          $("watchConnLabel").textContent = "Offline";
        }
      }
    }
    function apply(data, fromSocket) {
      if (data.patient_id!==pid) throw new Error("Incorrect patient snapshot");
      Care.update(data);
      render(data);
      clientCount = data.connected_clients;
      lastMinute = data.server_time.slice(0,16);
      live = fromSocket;
      const simulated = data.hardware.ws_simulated_disconnected;
      status(simulated ? "Sim offline" : live ? "Live sync" : "Polling", live && !simulated);
      $("appLoader").classList.add("hidden");
    }
    refresh = async () => {
      if (polling || live) return;
      polling = true;
      const version = generation;
      try {
        const data = await request("/api/state");
        if (version === generation && !live) apply(data,false);
      } catch (error) {
        if (!live) {
          console.warn(error);
          status("Offline",false);
          $("appLoader").classList.add("hidden");
          $("toast").textContent = "Server unavailable. Reconnecting…";
          $("toast").className = "toast show err";
          setTimeout(() => { if (!live) $("toast").className = "toast"; },3000);
        }
      } finally { polling = false; }
    };
    function retry() {
      live = false;
      generation++;
      clearTimeout(reconnect);
      status("Reconnecting",false);
      refresh();
      reconnect = setTimeout(connect,Math.min(12000,600 * 2 ** attempt++) + Math.random()*300);
    }
    function connect() {
      if(document.documentElement.dataset.legacy)return;
      live = false;
      clearTimeout(reconnect);
      if (socket) { socket.onclose = null; socket.close(); }
      try {
        const scheme = location.protocol === "https:" ? "wss" : "ws";
        socket = new WebSocket(`${scheme}://${location.host}/ws/${pid}`);
      } catch { retry(); return; }
      const active = socket;
      lastMessage = Date.now();
      active.onmessage = event => {
        if (active !== socket) return;
        lastMessage = Date.now();
        try {
          const {type,data} = JSON.parse(event.data);
          if (type==="ARCHIVED") { location.replace("/dashboard"); return; }
          if (type==="LOCKED") { location.replace("/login"); return; }
          if (type === "STATE_UPDATE") {
            apply(data,true);
            attempt = 0;
          } else if (type === "CLOCK") {
            Care.tick(data);
            for (const id of ["clockBadge","vClockTimeBig","watchTimeBig","watchMiniClock"]) {
              if ($(id)) $(id).textContent = data.time.slice(0,id.startsWith("watch") ? 5 : 8);
            }
            if ($("clientCountBadge")) $("clientCountBadge").textContent = data.clients + (data.clients === 1 ? " client" : " clients");
            const sim = $("simClockBannerText");
            if (sim && !$("simClockBanner").classList.contains("hidden")) {
              sim.textContent = sim.textContent.replace(/\d{2}:\d{2}:\d{2}/, data.time);
            }
            if (data.minute !== lastMinute || clientCount !== data.clients) active.send("sync");
          }
        } catch (error) {
          console.error("Failed to render server update",error);
          active.close();
        }
      };
      active.onclose = retry;
      active.onerror = () => active.close();
    }
    setInterval(() => {
      if (!socket || socket.readyState === WebSocket.CLOSED) return;
      if (Date.now() - lastMessage > 8500) {
        socket.onclose = null;
        socket.close();
        retry();
      } else if (socket.readyState === WebSocket.OPEN) socket.send("clock");
    },1000);
    window.addEventListener("online",connect);
    document.addEventListener("visibilitychange",() => {
      if (document.hidden) return;
      if (live && socket.readyState === WebSocket.OPEN) socket.send("sync");
      else connect();
    });
    document.addEventListener("click", event => {
      const tools = document.querySelector("details.tools");
      if (!tools.contains(event.target)) tools.open = false;
    });
    document.addEventListener("keydown",event => {
      if (event.key === "Escape") document.querySelector("details.tools").open = false;
    });
    connect();
    setTimeout(() => { if (!live) refresh(); },1800);
  }
  const ackLabel = "Acknowledged – Ingestion Unverified";
  function statusOf(event) {
    return event.event_type === "ACKNOWLEDGED" ? ackLabel : event.status;
  }
  function eventMark(event) {
    const type = event.event_type;
    const warning = /FAULT|MISSED|BLOCKED|SEQUENCE_REVIEW|EMERGENCY_ACTIVE|EMPTY/.test(type);
    const ok = /ACKNOWLEDGED|RESOLVED|PASSAGE|REFILLED/.test(type);
    const icon = /DISCONNECT|NETWORK|WS_/.test(type+" "+event.message) ? "wifi" :
      warning ? "warn" : type==="STOCK_REFILLED" ? "cube" :
      type==="REMINDER_ACTIVE" ? "bell" : /PASSAGE|DISPENSED/.test(type) ? "pill" :
      ok ? "check" : "pulse";
    return `<span class="event-icon ${warning?"warn":ok?"ok":""}" aria-hidden="true"><svg class="icon"><use href="/static/img/icons.svg#${icon}"/></svg></span>`;
  }
  function stockChange(event) {
    const n = Number(event.stock_delta);
    return n ? ` · ${n>0?"+":""}${n} tablet${Math.abs(n)===1?"":"s"}` : "";
  }
  return {pid, scoped, start, request, actions, statusOf, ackLabel, eventMark, stockChange};
})();
