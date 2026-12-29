# MediSense AI · implementation audit

Reviewed the supplied 2.1 tree on 28 December 2026. There is no Git history, so attribution of individual Antigravity edits is unavailable. The current files include the landing and demo access pages, backup and restore, patient overview, alert filters, reports and replay. The actual dashboard has five destinations. The dispenser has four command tabs.

## Subsequent 360° upgrade

The fixed-view limitation below applies to the earlier build and to fallback mode. The current /device page uses local Three.js r174, a full orbit camera, zoom and pan, clickable meshes, live LCD and servo geometry, and per-slot IR passage animations. This change updates README.md, static/device.html, static/css/device.css and static/js/device.js. It adds static/js/dispenser.js, static/vendor/three-174.min.js and static/vendor/three-LICENSE.txt. No backend changes.

All 38 Python cases passed again. Node syntax checks passed for the changed scripts. Browser tests in the sibling review folder (orbit-flows.cjs and verify-orbit.cjs) exercised a disposable local server on 8017. Verified 360° rotation without unintended SOS, zoom, ray picking for all four bins, ACK and SOS, cross-screen events, reconnect, five viewport sizes and fallback when WebGL was unavailable. Physical touch devices were not tested. The vendor bundle uses the exports listed in ../medisense-review/vendor.js and esbuild with --bundle --minify --global-name=TwinGL.

## Baseline

The untouched source and data are archived in ../medisense-review/pre-upgrade.zip (79 files verified byte for byte). A separate copy ran on port 8011. Python 3.10.11, 24 tests passed in 4.32 s, one AnyIO pytest deprecation warning. See ../medisense-review/baseline-tests.txt and before/ Chrome captures there. No baseline API mutations targeted project data.

Keep the eight dose and emergency states, four independent slots, separate IR and ACK, missed and fault deadlines, local-only SOS, deterministic adherence, JSON history, QR, local access, accessibility controls, camera hotspots, watch, scenarios, time machine, diagnostics, backup, replay, CSV and printing. Treat every acknowledgement as ingestion unverified.

## Priorities

1. **State integrity**. Demo reset resolves emergency alerts. Repeated SOS creates duplicate episodes. A slot can be renamed during a dose. Unscoped actions can affect a different slot than the one shown. Scheduled deduplication is lost on restart. Invalid JSON can be silently overwritten. Time jumps evaluate the end before intermediate events and truncate long ranges.
2. **Synchronization**. Both clients swallow errors and reconnect at a fixed interval. The clock, counts and countdown freeze between events. Schedule forms ignore remote edits. Scenario updates broadcast before the corresponding action. Each snapshot rereads backup files and computes diagnostics twice.
3. **Presentation**. Mixed 2.0 and 2.1 labels, duplicate attention rules, heavy banners, too many header actions and a boxed product image obscure the task. The 360 px dispenser exceeds the viewport by 28 px. The 360 px dashboard header occupies 198 px and the bottom tabs clip. Current camera presets tilt a single product rendering. Two tablets fall before IR confirmation. Watch, guide and backend select different slots when multiple doses are active.
4. **Secondary workflows**. Correct the cancelled resolution prompt, date inputs, stale replay, missing chart legend, false zeros for weeks without evidence, and inaccessible mobile tables. Preserve the demo-only access model and use simulation by default.

## Delivery

- Retained the original five dashboard destinations and four device tabs. Added the shared local icon set, branded introduction, responsive daily overview, slot stages, alert details, mobile reports, clearer chart labels and explicit emergency resolution. The original product render remains in Perspective. Front and Cutaway are fixed CSS views with live state overlays. The watch has separate live and history views.
- The server owns the clock, dose transitions and outcomes. IR passage drives the tablet drop. ACK remains distinct from ingestion. SOS stays active through reset and restart. The scheduler checks retained events when it encounters an already used time. Time jumps process intermediate deadlines. Each slot has independent fault and passage checks.
- Shared HTTP and WebSocket handling coordinates timeouts, reconnect, status, fallback polling and full state refresh. Draft schedules report conflicts. Server validation rejects invalid batches and active-slot edits. JSON writes use same-directory replacement. A failed write leaves the corresponding in-memory event or error history unchanged. Backup restore validates content and takes a recovery snapshot first.
- Kept the original data, firmware sources and dependencies. The demo stays in software simulation. Verified all seven original data files, including the stored backup, against the pre-upgrade archive after startup. At review time one historical simulated Slot 1 IR alert was still open. It was left for caregiver review.

## Verification

[Visual review and full-size captures](../medisense-review/index.html) · [Python log](../medisense-review/tests.txt) · [Chrome workflow log](../medisense-review/browser-tests.txt)

| Check | Observed result |
| --- | --- |
| Python 3.10.11, python -m pytest -q --tb=short | 38 passed in 5.66 s, including 14 added cases. One AnyIO pytest deprecation warning, also present at baseline. |
| JavaScript | node --check passed for five static JS files and the inline scripts on the introduction and login pages. |
| Chrome viewport pass | 11 views at 1920 × 1080, 1366 × 768, 768 × 1024, 390 × 844 and 360 × 800. No page-level horizontal overflow, browser errors or external requests observed. 22 baseline captures at laptop and small phone widths. |
| Two Chrome pages, laptop and emulated touch phone | Schedule sync, conflicting draft, camera changes, passage and watch ACK, crown history, WebSocket interruption and reconnect, jam and resolution, cancel, SOS, replay, CSV download, missed dose, time controls, fault injection and clearing, accessibility settings. Flows were exercised on test data. |
| Local operation | Windows launcher with installed packages and no auto-open. Live WebSocket badges on both pages with external browser requests blocked. HTTP checks on the laptop for all four pages, QR and LAN dashboard. Linux launcher checked with bash -n only. |

Browser harness files in the sibling review folder use Playwright and installed Chrome for QA only. To repeat the workflow test, run a second server on an unused port with MEDISENSE_DATA_DIR set to a disposable absolute path. From the review folder run `node flows.cjs 8015` if using port 8015. This mutates the test instance. Use `node shots.cjs 8015 inspection 1920 1366 768 390 360` for read-only screenshot checks.

## Limits

Chrome emulation does not verify a separate physical phone, firewall or Wi-Fi configuration. The LAN demo has shared access and no clinical authentication. SOS is local only. The model has fixed camera presets. The Telugu translation is partial. Per-file atomic writes do not make a multi-file restore transactional. Live dispensing phases are in memory and the event history is bounded. This is a software demonstration using simulated data.

## File inventory

Runtime caches excluded. No original project files removed.

### Modified

- `README.md`
- `app.py`
- `backend/alert_manager.py`
- `backend/auth.py`
- `backend/demo_scenarios.py`
- `backend/diagnostics.py`
- `backend/event_manager.py`
- `backend/hardware_adapter.py`
- `backend/monitoring.py`
- `backend/reliability.py`
- `backend/replay.py`
- `backend/reports.py`
- `backend/scheduler.py`
- `backend/state_machine.py`
- `backend/storage.py`
- `backend/virtual_clock.py`
- `backend/websocket_manager.py`
- `config.py`
- `run_demo.bat`
- `run_demo.sh`
- `static/css/app.css`
- `static/dashboard.html`
- `static/device.html`
- `static/img/favicon.svg`
- `static/img/logo.svg`
- `static/index.html`
- `static/js/audio.js`
- `static/js/dashboard.js`
- `static/js/device.js`
- `static/js/i18n.js`
- `static/login.html`

### Added

- `AUDIT.md`
- `static/css/dashboard.css`
- `static/css/device.css`
- `static/css/index.css`
- `static/img/icons.svg`
- `static/js/live.js`
- `tests/test_reliability_upgrade.py`
