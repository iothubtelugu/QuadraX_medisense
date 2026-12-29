# MediSense AI 3.0 — Multi-patient medication monitoring
## Intelligent medication dispenser and caregiver platform

> **NEXITH '26 – 24-Hour Hackathon · 100% Software-Only Offline Healthcare Digital Twin**  
> Tagline: **Smarter Medication, Safer Living.**  
> Team: B. Revanth (Team Leader), K. Jagadeeshwar (Hardware Lead), G. Sukitha (Software Lead), P. Varshitha (Design & QA)  
> Department of ECE, Rajiv Gandhi University of Knowledge Technologies – Andhra Pradesh, R K Valley Institute

MediSense AI simulates a dispenser, wearable and caregiver screen on a local network. A reminder alone leaves the caregiver unsure whether the dispenser opened, whether a tablet passed the sensor and whether the patient responded. The digital twin records those steps separately.

**For demonstration with simulated data only.** Acknowledgement never proves ingestion. SOS alerts stay on the laptop and connected dashboards. They do not contact emergency services. The demo opens unlocked and permits judge quick-login. The lock is shared across screens. It does not provide individual user authorization. Use a trusted private network.

## Run the demo

Use Python 3.10+ and a recent browser. The launchers look for installed dependencies in the project virtual environment and on the system. They do not download anything. On a fresh computer, bring a local directory containing compatible wheels for all dependencies and their dependencies. For example, from this directory on Windows run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --find-links D:\wheels -r requirements.txt
```

1. In this directory run `.\run_demo.bat` on Windows or `bash run_demo.sh` on Linux. Keep the terminal open. Use Ctrl+C in the server terminal to stop. Run a single server process against a given data directory.
2. Open the [introduction](http://127.0.0.1:8000/), [virtual dispenser](http://127.0.0.1:8000/device) or [caregiver dashboard](http://127.0.0.1:8000/dashboard). If the demo session has locked, use [demo access](http://127.0.0.1:8000/login). Default demo credentials are `caregiver` and `2026`. The server accepts overrides via `MEDISENSE_DEMO_USER` and `MEDISENSE_DEMO_PIN`.
3. On the same Wi-Fi, scan the QR code below the dispenser or type `http://<LAPTOP_IP>:8000/dashboard` using the laptop's Wi-Fi IPv4 address. The loopback address opens the current device. If the link fails, check private-network firewall access for Python on TCP 8000, VPN routing and Wi-Fi client isolation. The laptop must stay awake. Internet access is unnecessary.
4. Check the connection badges on both screens. To hear alerts, enable sound in the browser. Use the preferences control for text size, contrast and language. Telugu coverage is partial.

## Multi-patient controls and rehearsal

Open **All patients** to search, add, edit or deactivate synthetic profiles. To remove one, deactivate it, reopen Edit profile and confirm its ID. This archives the profile and keeps its records. Keep at least one active patient. A new registration starts with fixed schedules disabled. The three bundled patients have synthetic example schedules.

Each detail view binds to one stable ID. Choose the same ID on both devices or use the dispenser QR code. The patient watch, TFT and all actions on that page follow the chosen ID. A phone can continue monitoring Alpha while the laptop demonstrates Beta. The **Care watch** and SOS banner monitor everyone.

Under **Schedules**, edit the three meal times. Select **＋ Sequence**. Choose the loaded medicine and compartment, quantity, anchor, relation and offset or exact time for each step. Add steps in chronological order. Require prior ACK only when prescribed. Preview checks the combined plan before saving. Disabling fixed times leaves enabled sequence steps in place. The editor binds the name to the selected compartment so the same supply cannot represent two medicines.

The TFT uses a 480 × 320 canvas on the model and an enlarged touch surface. Tap the display or **TFT**, then use the seven buttons (`Home`, `Dose`, `Meals`, `Stock`, `Env`, `Alerts`, `SOS`) or the on-screen navigation. SOS stays visible until resolved. Use the caregiver crown with the mouse wheel, a vertical drag, or arrow keys. Press to open. Acknowledging a watch alert leaves resolution to the detailed dashboard. The motion selector applies across connected views. The operating system can further limit movement.

Each patient also has an independent **Virtual DHT11** chamber environmental monitor (software-simulated, `0–50°C`, `20–90% RH`, ~2s sampling interval). Open the **Environment** tab on the dashboard to inspect live gauges and gap-aware trend charts, configure manufacturer-specified chamber or per-slot storage limits, run simulation presets (`temp_increasing`, `humidity_increasing`, `sensor_disconnected`, `stale_reading`, `invalid_reading`, `restore_normal`), and export the **Environmental Monitoring Report** as CSV/PDF. Environmental readings never declare medicines safe/unsafe and never auto-clear an active Emergency SOS.

For an isolated, repeatable presentation, run `python rehearse.py --prepared`. This uses temporary data on port 8010 with all clocks paused at noon. Omit `--prepared` to enter the sequence live. Close the rehearsal with Ctrl+C. [Five-minute demo, API, migration, architecture and validation](V3.md).

## Original feature walkthrough

Use a separate data directory for a rehearsal if you want to keep the original history unchanged. Set `$env:MEDISENSE_DATA_DIR = Join-Path $env:TEMP 'medisense-rehearsal'` in a fresh PowerShell session before starting the server. A new directory starts with default schedules.

1. **Overview and Schedules**. Show the next medication, patient attention reasons and four slot cards. Change a scheduled time in an idle slot and watch the laptop update. The time uses the server's virtual local clock.
2. **Dispenser**. Choose a numbered slot. Switch between Perspective, Front, Rear and Cutaway. Drag or use arrow keys to orbit. Scroll or pinch to zoom. Shift-drag or use two fingers to pan while zoomed. Reset the camera with the curved arrow. Rear and free orbit require WebGL. Trigger IR passage before the fault timer expires. Press ACK on the watch and check the caregiver feed. Press the crown to review notifications.
3. **Judge demo**. Try a missed dose and a jam. A missing IR signal leads to a dispensing fault. Passage with no acknowledgement leads to a missed dose. Resolve the relevant fault before trying that slot again.
4. **Time machine and Diagnostics**. Pause, jump to the next scheduled dose and advance past a deadline. Rewinding skips scheduled occurrences already recorded in retained history. Inject and clear a simulated fault, then return to real time. Review unresolved alerts separately.
5. **SOS and review**. Trigger watch SOS. On the dashboard, review the local emergency and explicitly resolve it after the simulated safety check. Resetting a demo leaves SOS active. Review the timeline and replay in Adherence, export a report from Reports and open Alerts for history, settings and backups.

## Tablet inventory

Each slot starts with 12 simulated tablets when there is no recorded count. Capacity is 36. The slot count stays with the compartment when a medicine label changes. Only confirmed IR passage deducts the full configured quantity once. A single simulated IR confirmation represents passage of the whole dose. A jam, a repeated passage request, ACK, a timeout after passage or a demo reset cannot deduct a second tablet. A compartment cannot dispense a partial dose. An insufficient count raises a high-priority alert even below the configured warning threshold.

In Schedules, choose **Add time** for additional daily times. Enter **Tablets** beside each time (1–36). The daily total updates as you edit. The scheduled quantity is fixed when the gate opens, including through the ensuing passage and ACK. Manual tests use the next scheduled quantity for that compartment. Save before testing. Existing single-time records default to one tablet. A second scheduled dose is blocked if the previous episode is still active. Review blocked events in history.

POST /api/schedule accepts a slot record such as `{"slot":1,"medicine":"Demo A","times":["08:00","20:00"],"quantities":{"08:00":2,"20:00":1},"enabled":true}`. Times use the virtual clock. The legacy time field mirrors the first time. Older schedules using tablets_per_dose keep that quantity at each time. A quantities map must contain exactly the times listed.

Forecasts subtract the quantity for each upcoming time in order until the first dose that cannot be filled. Days of supply equal the number of complete doses divided by daily times. For example, 10 tablets at 3 per dose twice daily cover 3 doses or 1.5 days. The remaining tablet cannot supply a fourth dose. Each card shows the date the count should reach its threshold and the first scheduled dose the remaining supply cannot cover. Dates use the virtual clock, skipping already processed occurrences. Disabled schedules show no estimate. Faults and extra manual doses can change future consumption. Estimates update after each confirmed passage, refill or schedule change.

Select the stock meter on either screen to review available tablets, percent full, next scheduled quantity, complete doses, estimated supply and both refill dates. A new SOS closes the stock dialog so that the emergency stays visible.

Use **Edit** beside a compartment reminder to change its threshold from 0 (insufficient stock only) to 35 tablets. The default is 5. The setting persists independently for each slot. POST /api/inventory/threshold accepts slot, threshold and expected (the previous threshold). Actual low-stock alerts follow the confirmed inventory count and stay open until it exceeds the threshold and covers a full dose. An empty bin raises its priority. Choose **Refill** on a compartment card on either screen or in the caregiver alert. Enter the number added, check the projected count and confirm. Refills are blocked during an active dose. If someone changed stock or renamed the medicine, reopen the form.

GET /api/patients/{id}/state and /ws/{id} include slots[].inventory. The short API paths below refer to MED-001. Replace /api/ with /api/patients/{id}/ for another patient. POST /api/inventory/refill takes slot, quantity, expected (the current count) and medicine. The event journal saves the four counts with each event, so the corresponding passage and stock change commit together. A backup containing stock restores its recorded counts.

## How the digital twin works

FastAPI serves the static pages and JSON API. Each patient has a scheduler and a virtual clock. Manual and scheduled actions use the same patient state machine. The dispenser uses a locally bundled Three.js r174 WebGL 2 model. Drag to orbit 360°, pinch or scroll to zoom, then Shift-drag or use two fingers to pan. Keyboard users can focus the canvas and use arrows and +/−. Reset restores the initial view. Click a compartment, ACK or SOS directly on the model. Each 3D capsule represents one tablet in the simulated inventory. The original rendered image and CSS views remain available automatically when WebGL 2 is unavailable. Each screen receives the same backend snapshots over a local WebSocket and can poll via REST during reconnection. All assets are local. The legacy firmware files are archived project material. This build runs in simulation mode only.

```text
SCHEDULED → REMINDER_ACTIVE → DISPENSED → PASSAGE_DETECTED → ACKNOWLEDGED
                                 |                 |
                           DISPENSE_FAULT      MISSED_DOSE

EMERGENCY_ACTIVE    separate SOS state requiring explicit resolution
```

| Task | Local interface |
| --- | --- |
| Snapshot and stream | GET /api/state, WebSocket /ws |
| Four daily schedules and preferences | GET or POST /api/schedule, /api/settings |
| Simulate a slot | POST /api/demo/trigger, /api/demo/ir-passage, /api/demo/jam |
| Patient and caregiver actions | POST /api/device/ack, /api/device/emergency, /api/device/resolve |
| Guided scenarios and reset | GET or POST /api/demo/scenarios, POST /api/demo/reset |
| Clock and diagnostics | GET or POST /api/clock, GET /api/diagnostics, POST /api/diagnostics/fault |
| Alert centre | GET /api/alerts, POST /api/alerts/{alert_id}/transition |
| History, adherence and replay | GET /api/events, /api/analytics, /api/replay |
| Reports | GET /api/reports, /api/reports/export.csv |
| System | GET /api/health, /api/qr, /api/system/backups |
| Save or restore | POST /api/system/backup, /api/system/restore |

## Persistence and recovery

At first launch the server saves any previous JSON files in `data/before-v3.zip` before assigning MED-001. Back up the complete directory before manual changes. The default `data/` directory holds schedules, alerts, event history, preferences, system records and backups. Each JSON replacement is atomic. Multiple files do not form one transaction. Backups include schedules, history, alerts and settings. Restore validates the snapshot and saves a pre-restore backup. Event history is bounded to 3,000 entries. Finish active dispensing before stopping the server. The live actuator phase and virtual time are in memory. Unresolved emergencies and fault alerts persist.

A degraded health status can reflect an unresolved historical alert even when the simulated device currently passes its checks. Review Alerts before clearing anything. If startup reports a damaged JSON file, stop the server, preserve a copy of the directory and recover the affected file from a known good copy.

Run `python -m pytest -q` from this directory to exercise the Python tests. See [the 3.0 release report](V3.md), [the previous quality report](QUALITY.md), [visual comparisons](../medisense-review/quality/index.html) and [prioritized audit](../medisense-review/quality/AUDIT.md). The review links require the sibling review folder. The [earlier audit](AUDIT.md) remains available for historical context.
