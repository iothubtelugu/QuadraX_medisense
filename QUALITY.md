# MediSense AI · Visual quality and verification

29 December 2026 · Windows · FastAPI and local Chrome

[Prioritized audit](../medisense-review/quality/AUDIT.md) · [Interactive comparisons](../medisense-review/quality/index.html) · [Raw measurements](../medisense-review/quality/metrics.json)

## Design system

Shared styles live in static/css/app.css. Route styles adapt the same typography, local SVG symbols, focus outlines, button states and semantic badges. Navy #102A43 and secondary #173B57 carry headings. The caregiver workspace uses #F4F8FC with white panels. The dispenser uses #0B1726 and lighter blue panels for instrument contrast. Blue #1976D2 marks navigation and primary actions, teal #10B8A6 active telemetry. Success #159B70, warning #E9A23B and critical #DC4545 combine with explicit text and icons. Filled controls use darker variants for white text. Spacing steps are 4, 8, 12, 16 and 24 px. Default controls target 44 px, with compact variants. Reduced motion, safe-area offsets and high contrast are supported.

## Implementation and review

- The introduction pairs product imagery with two launch actions. Follow the feature grid through the problem, workflow, local network diagram and team. Compact navigation keeps login on one line at 360 px.
- The caregiver screen separates current dose, daily outcomes and historical attention. Inventory buttons reveal counts, thresholds, next consumption, supply and refill projections. Editing a time preserves its tablet quantity. Save before test dispensing. The calendar supports tapping and report previews separate simulated data, totals and event details.
- The existing Three.js model keeps full orbit, zoom, pan, ray selection, tablet lanes and state-driven dispensing. Added rear view, eased transitions, gate detailing, LEDs, tray trim and LCD surround. Camera motion respects reduced motion. The watch and diagnostics share a darker stage. Rechecked the fault heading and fallback bin labels after adjusting contrast and spacing.
- SOS interrupts inventory dialogs. Explicit resolution is still required. Dose ACK displays “Acknowledged – Ingestion Unverified” in reports including legacy events. Alert acknowledgement remains separate. No stored events were rewritten.
- Compared all 94 prior gallery assets, then captured 11 views at each of 360 × 800, 390 × 844, 768 × 1024, 1366 × 768 and 1920 × 1080. Reviewed viewport and full-page contact sheets with targeted detail checks, including lower sections and print CSS. Final gallery includes 55 pairs and 38 additional details. No document-level horizontal overflow in these captures. Local width diagnostics flagged the decorative hero, hidden sound text, watch hit areas and mobile table internals. Full-page captures can show the fixed tab bar partway down a page. Scrolled screenshots show the actual viewport.

## Executed checks

- Python 3.10, python -m pytest -q --tb=short. Baseline 52 passed in 6.67 s. Final 54 passed in 7.44 s, including two new legacy report cases. Both runs had one AnyIO pytest deprecation warning. Coverage includes API, scheduling, slot isolation, insufficient stock, persistence, state transitions, reports, monitoring and reliability.
- Node syntax checks passed for seven application scripts and the inline scripts in the introduction and login.
- Chrome Playwright in the sibling review directory. workflows.cjs verified live updates, conflicts, camera views, IR, watch ACK and history, socket reconnect, jam handling, SOS during refill, explicit resolution, replay, CSV, clock, missed dose, diagnostics and larger high-contrast layouts. variable.cjs verified one tablet at 20:00 and two at 08:00, paired edits and stock from 18 to 17 to 15. The server returned 5.5 then 5 days of supply. inventory.cjs verified 6 to 5 after passage, low-stock alert, phone refill to 14, dispenser top-up to 36, reload and a threshold edit to 8. A first run of the refill test targeted the hidden threshold form. Scoping it to the open dialog fixed the test.
- Tests used disposable data directories. Run browser mutation scripts only against fresh test copies. The workflow, variable and inventory runs used port 8024 in that order. Capture and performance used 8023 with a separate copy. Seven original data and backup files matched the preserved archive byte for byte before launch. No new application dependencies.
- No console errors or external page requests observed on the tested paths. Capture blocked non-loopback HTTP. The two live pages each created one socket per viewport. No repeated request URL appeared during the initial 480 ms post-navigation sampling windows. With WebGL disabled the fallback showed live sync and hid Rear.

## Performance sample

Navigation load event in milliseconds across five viewport sessions, rounded. The first device navigation was the slowest. Load event timing excludes later WebSocket readiness.

| View | Min | Max |
|---|---:|---:|
| Introduction | 60 | 103 |
| Dashboard | 67 | 91 |
| Dispenser | 266 | 894 |
| Login | 32 | 48 |

Headless Chrome at 1366 × 768 used Intel UHD via ANGLE D3D11. During 90 keyboard orbit steps the browser delivered 142 animation callbacks/s. This measures scheduling during interaction, not displayed GPU frames. JS heap rose from 9.82 to 13.89 MB across orbit and API sampling, without forced garbage collection. For 25 sequential local /api/state reads including JSON parsing, median was 17.5 ms and p95 was 29.2 ms. One open socket received seven frames without disconnect during this short probe. Forced reconnect was separately exercised.

## Limits

No physical phone, long soak, network congestion, cross-browser certification, physical printing or clinical validation. Real frame pacing and loading depend on the device. The fallback uses a static product image with interactive controls and lacks WebGL orbit. The introductory render is illustrative. Telugu translation is partial. Demo sign-in is shared, so use simulated data on a trusted private network. SOS remains local. One simulated IR confirmation represents a complete dose. ACK cannot establish ingestion.

## File inventory

Modified README.md, backend/reports.py, static/{index,login,dashboard,device}.html, static/css/{app,index,dashboard,device}.css and static/js/{live,inventory,dashboard,device,dispenser}.js. Added tests/test_quality.py and QUALITY.md. The separate medisense-review/quality directory holds the audit, pre-edit backup, comparison gallery, scripts, logs, screenshots and local package. The original review gallery is unchanged.
