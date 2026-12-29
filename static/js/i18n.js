/**
 * MediSense AI 2.0 — Offline Localization (English & Telugu) & Accessibility Helper
 * All strings are stored locally; Telugu uses locally installed system/browser fallback fonts.
 */
(function () {
  const DICT = {
    en: {
      brandSubDevice: "Virtual dispenser",
      brandSubDash: "Caregiver dashboard",
      caregiverView: "Dashboard",
      dispenserView: "Dispenser",
      enableSound: "Sound",
      soundOn: "Sound On",
      alertSound: "Sound",
      sosTitle: "EMERGENCY SOS ACTIVE",
      resolveEmergency: "Resolve Emergency",
      step1: "Dispense Dose",
      step2: "IR Passage / Jam",
      step3: "Patient ACK",
      tabControls: "Dispenser",
      tabDemo: "Judge demo",
      tabClock: "Time machine",
      tabDiag: "Diagnostics",
      tabOverview: "Overview",
      tabSchedules: "Schedules",
      tabEnvironment: "Environment",
      tabAdherence: "Adherence",
      tabReports: "Reports",
      tabAlerts: "Alerts",
      envTitle: "Virtual DHT11 Chamber Monitor",
      envTempChart: "Temperature history (°C)",
      envHumChart: "Humidity history (% RH)",
      envSimTitle: "Simulation controls",
      envLimitsTitle: "Configurable storage limits",
      greenAck: "ACK",
      redSos: "SOS",
      simIr: "IR passage",
      simJam: "Simulate jam",
      resetDemo: "Reset Demo",
      patientWatch: "Patient watch",
      watchSub: "Press the crown for history",
      tapAck: "Tap to ACK",
      watchSos: "Watch SOS",
      systemReady: "System Ready",
      scheduled: "Scheduled",
      acknowledged: "Acknowledged",
      pending: "Pending",
      missed: "Missed",
      saveAll: "Save All Changes",
      saveSettings: "Save Settings",
      allPatients: "All patients",
      careWatch: "Care watch",
      nextMedication: "Next medication",
      doseInProgress: "Dose in progress",
      todayActivity: "Today’s activity",
      medCompartments: "Medication compartments",
      dailySchedule: "Daily schedule",
      liveActivity: "Live activity",
      fixedTimes: "Fixed medication times",
      adherenceOverview: "Adherence overview",
      eventReplay: "Event replay",
      activityHistory: "Activity history",
      reportsExports: "Reports & exports",
      alertCentre: "Alert centre",
      systemHealth: "System health & backups",
      virtualDispenser: "Virtual dispenser",
      touchDisplay: "Touch display",
      judgeDemoTitle: "Judge Demo Control Centre",
      virtualClockTitle: "Virtual time machine",
      diagnosticsTitle: "Digital twin diagnostics",
      safetyNote: "Clinical Accuracy: Dispensing ≠ Passage Detection ≠ Patient Acknowledgement ≠ Confirmed Ingestion. Every acknowledged dose is logged as \"Acknowledged – Ingestion Unverified\".",
    },
    te: {
      brandSubDevice: "3D మందుల డిస్పెన్సర్ & స్మార్ట్‌వాచ్",
      brandSubDash: "కేర్‌గివర్ డ్యాష్‌బోర్డ్",
      caregiverView: "కేర్‌గివర్ వీక్షణ",
      dispenserView: "డిస్పెన్సర్ వీక్షణ",
      enableSound: "శబ్దం ప్రారంభించు",
      soundOn: "శబ్దం ఆన్",
      alertSound: "అలర్ట్ శబ్దం",
      sosTitle: "అత్యవసర SOS యాక్టివ్",
      resolveEmergency: "అత్యవసర పరిస్థితి పరిష్కరించు",
      step1: "మందు విడుదల",
      step2: "IR తనిఖీ / జామ్",
      step3: "రోగి నిర్ధారణ (ACK)",
      tabControls: "నియంత్రణలు & QR",
      tabDemo: "జడ్జ్ డెమో సెంటర్",
      tabClock: "వర్చువల్ టైమ్ మెషిన్",
      tabDiag: "డిజిటల్ ట్విన్ డయాగ్నస్టిక్స్",
      tabOverview: "సారాంశం",
      tabSchedules: "సమయ పట్టిక",
      tabEnvironment: "వాతావరణం",
      tabAdherence: "నియమితత & రీప్లే",
      tabReports: "నివేదికలు",
      tabAlerts: "అలర్ట్‌లు & సెట్టింగ్స్",
      envTitle: "వర్చువల్ DHT11 చాంబర్ మానిటర్",
      envTempChart: "ఉష్ణోగ్రత చరిత్ర (°C)",
      envHumChart: "తేమ చరిత్ర (% RH)",
      envSimTitle: "సిమ్యులేషన్ నియంత్రణలు",
      envLimitsTitle: "నిల్వ పరిమితుల సెట్టింగ్స్",
      greenAck: "గ్రీన్ ACK",
      redSos: "రెడ్ SOS",
      simIr: "IR పాసేజ్ సిమ్యులేట్",
      simJam: "డిస్పెన్సర్ జామ్ సిమ్యులేట్",
      resetDemo: "డెమో రీసెట్",
      patientWatch: "రోగి స్మార్ట్‌వాచ్",
      watchSub: "వర్చువల్ సహాయక డిస్‌ప్లే · లోకల్ WebSocket",
      tapAck: "ACK నొక్కండి",
      watchSos: "వాచ్ SOS",
      systemReady: "సిస్టమ్ సిద్ధంగా ఉంది",
      scheduled: "షెడ్యూల్ చేయబడినవి",
      acknowledged: "నిర్ధారించబడినవి",
      pending: "పెండింగ్",
      missed: "తప్పిపోయినవి",
      saveAll: "అన్నీ సేవ్ చేయండి",
      saveSettings: "సెట్టింగ్స్ సేవ్ చేయండి",
      allPatients: "అన్ని రోగులు",
      careWatch: "కేర్ వాచ్",
      nextMedication: "తదుపరి మందు",
      doseInProgress: "మందు విడుదలలో ఉంది",
      todayActivity: "నేటి కార్యాచరణ",
      medCompartments: "మందుల కంపార్ట్‌మెంట్లు",
      dailySchedule: "రోజువారీ షెడ్యూల్",
      liveActivity: "లైవ్ కార్యాచరణ",
      fixedTimes: "నిర్ణీత మందుల సమయాలు",
      adherenceOverview: "నియమితత సారాంశం",
      eventReplay: "ఈవెంట్ రీప్లే",
      activityHistory: "కార్యాచరణ చరిత్ర",
      reportsExports: "నివేదికలు & ఎగుమతి",
      alertCentre: "అలర్ట్ కేంద్రం",
      systemHealth: "సిస్టమ్ ఆరోగ్యం & బ్యాకప్‌లు",
      virtualDispenser: "వర్చువల్ డిస్పెన్సర్",
      touchDisplay: "కలర్ టచ్ డిస్‌ప్లే",
      judgeDemoTitle: "జడ్జ్ డెమో కంట్రోల్ సెంటర్",
      virtualClockTitle: "వర్చువల్ టైమ్ మెషిన్",
      diagnosticsTitle: "డిజిటల్ ట్విన్ డయాగ్నస్టిక్స్",
      safetyNote: "వైద్య ఖచ్చితత్వం: మందు విడుదల ≠ IR గుర్తింపు ≠ రోగి నిర్ధారణ ≠ మందు తీసుకున్నట్లు నిర్ధారణ కాదు. ప్రతి నిర్ధారణ \"Acknowledged – Ingestion Unverified\" గా నమోదవుతుంది.",
    },
  };

  function applyPreferences(settings) {
    const lang = settings && settings.language === "te" ? "te" : "en";
    const largeFont = Boolean(settings && settings.large_font);
    const highContrast = Boolean(settings && settings.high_contrast);

    document.documentElement.lang = lang;
    document.body.classList.toggle("a11y-large", largeFont);
    document.body.classList.toggle("a11y-contrast", highContrast);

    const strings = DICT[lang] || DICT.en;
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.closest("#audioToggleBtn") && window.mediSenseAudio?.enabled ? "soundOn" : el.dataset.i18n;
      if (strings[key]) {
        el.textContent = strings[key];
      }
    });

    const langBtn = document.getElementById("langToggleBtn");
    if (langBtn) langBtn.textContent = lang === "te" ? "English" : "తెలుగు";
    const fontBtn = document.getElementById("fontToggleBtn");
    if (fontBtn) fontBtn.classList.toggle("btn-primary", largeFont);
    const contrastBtn = document.getElementById("contrastToggleBtn");
    if (contrastBtn) contrastBtn.classList.toggle("btn-primary", highContrast);
  }

  function t(key, lang = null) {
    const active = lang || document.documentElement.lang || "en";
    return (DICT[active] && DICT[active][key]) || DICT.en[key] || key;
  }

  window.mediSenseI18n = { DICT, applyPreferences, t };
})();
