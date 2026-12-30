/**
 * Complete Telugu (te) and Kannada (kn) UI strings, farm profile options, and helpers.
 */

export const CROP_OPTIONS = [
  { id: "paddy", te: "వరి", kn: "ಭತ್ತ" },
  { id: "cotton", te: "పత్తి", kn: "ಹತ್ತಿ" },
  { id: "chilli", te: "మిరప", kn: "ಮೆಣಸಿನಕಾಯಿ" },
  { id: "maize", te: "మొక్కజొన్న", kn: "ಮೆಕ್ಕೆಜೋಳ" },
  { id: "groundnut", te: "వేరుశెనగ", kn: "ಶೇಂಗಾ" },
  { id: "redgram", te: "కంది", kn: "ತೊಗರಿ" },
  { id: "sugarcane", te: "చెరుకు", kn: "ಕಬ್ಬು" },
  { id: "tomato", te: "టమాట", kn: "ಟೊಮೇಟೊ" },
];

export const SOIL_OPTIONS = [
  { id: "black", te: "నల్లరేగడి", kn: "ಕಪ್ಪು ಮಣ್ಣು", color: "#2d2a26" },
  { id: "red", te: "ఎర్ర మట్టి", kn: "ಕೆಂಪು ಮಣ್ಣು", color: "#a64b2a" },
  { id: "loam", te: "ఒండ్రు", kn: "ಗೋಡು ಮಣ್ಣು", color: "#8b6343" },
  { id: "sandy", te: "ఇసుక", kn: "ಮರಳು ಮಣ್ಣು", color: "#c9a66b" },
];

export const WATER_OPTIONS = [
  { id: "high", te: "నీటి వసతి (కాలువ/బోరు)", kn: "ನೀರಾವರಿ (ಕಾಲುವೆ/ಬೋರ್)" },
  { id: "low", te: "వర్షాధారం", kn: "ಮಳೆಯಾಶ್ರಿತ" },
];

export const STAGE_OPTIONS = [
  { id: "basal", te: "దుక్కి", kn: "ನಾಟಿ / ಬಿತ್ತನೆ" },
  { id: "tillering", te: "పిలక దశ", kn: "ಕವಲು ಒಡೆಯುವ ಹಂತ" },
  { id: "panicle_initiation", te: "చిరుపొట్ట", kn: "ತೆನೆ ಬರುವ ಹಂತ" },
  { id: "vegetative", te: "పెరుగుదల దశ", kn: "ಬೆಳವಣಿಗೆ ಹಂತ" },
  { id: "flowering", te: "పూత దశ", kn: "ಹೂವು ಬಿಡುವ ಹಂತ" },
];

export function getTimeOfDay() {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 11) return "morning";
  if (hour >= 11 && hour < 17) return "day";
  return "evening";
}

export const UI_STRINGS = {
  te: {
    app_title: "కిసాన్ వాయిస్",
    app_subtitle: "మీ తెలుగు వ్యవసాయ సహాయకుడు",
    page_title: "కిసాన్ వాయిస్ — రైతు సహాయకుడు",
    db_ready: "DB సిద్ధం",
    db_offline: "ఆఫ్‌లైన్",
    greeting_morning: "శుభోదయం రైతు మిత్రమా!",
    greeting_day: "నమస్కారం రైతు మిత్రమా!",
    greeting_evening: "శుభ సాయంత్రం రైతు మిత్రమా!",
    hub_hint: "మైక్ నొక్కి అడగండి లేదా కింది ఎంపికను నొక్కండి",

    tiles: [
      {
        id: "weather",
        icon: "weather",
        title: "వాతావరణం",
        subtitle: "రేపు వర్షమా?",
        prompt: "రేపు వర్షం పడుతుందా?",
      },
      {
        id: "fertilizer",
        icon: "fertilizer",
        title: "ఎరువు మోతాదు",
        subtitle: "NPK ఎంత వేయాలి?",
        prompt: "రెండు ఎకరాల వరి పిలక దశకు ఎంత ఎరువు వేయాలి?",
      },
      {
        id: "crop",
        icon: "crop",
        title: "పంట సలహా",
        subtitle: "ఏ పంట మంచిది?",
        prompt: "మా ప్రాంతంలో ఏ పంట వేయడం మంచిది?",
      },
      {
        id: "web",
        icon: "web",
        title: "మార్కెట్ & పథకాలు",
        subtitle: "కంది ధర / సబ్సిడీ",
        prompt: "ఈరోజు కంది మార్కెట్ ధర ఎంత?",
      },
    ],
    scan_cta_title: "పంట ఆకు స్కాన్ చేయండి",
    scan_cta_sub: "ఫోటో తీసి రోగం లేదా పురుగును వెంటనే తెలుసుకోండి",

    // Status & voice
    stage_transcribing: "మాటలను రాస్తోంది...",
    stage_thinking: "సమాధానం సిద్ధం చేస్తోంది...",
    stage_analyzing_photo: "ఆకు ఫోటోను పరిశీలిస్తోంది...",
    scanning_badge: "ఆకును పరిశీలిస్తోంది...",
    mic_idle: "మాట్లాడండి",
    mic_listening: "వింటోంది...",
    mic_processing: "ప్రాసెస్ అవుతోంది...",
    mic_aria_start: "మాట్లాడండి",
    mic_aria_stop: "రికార్డింగ్ ఆపండి",
    mic_unsupported: "ఈ బ్రౌజర్‌లో మైక్రోఫోన్ సపోర్ట్ లేదు.",
    mic_permission: "మైక్రోఫోన్ అనుమతి ఇవ్వండి (HTTPS అవసరం).",
    sec_suffix: "సె",

    // Photo & text input
    photo_alt: "పంట ఫోటో",
    photo_aria: "పంట ఫోటో తీయండి",
    photo_title: "పంట ఫోటో",
    photo_remove: "ఫోటో తొలగించు",
    photo_hint: "మాట్లాడండి లేదా ఫోటోను పంపండి",
    photo_send: "ఫోటో పంపండి",
    photo_error: "ఫోటో ప్రాసెస్ చేయడంలో లోపం జరిగింది.",
    kbd_open: "టైప్ చేయండి",
    kbd_close: "కీబోర్డ్ మూసివేయి",
    text_placeholder: "మీ ప్రశ్నను టైప్ చేయండి...",
    send: "పంపండి",
    label_voice: "వాయిస్ ప్రశ్న...",
    label_voice_photo: "వాయిస్ + పంట ఫోటో...",
    label_photo: "పంట ఫోటో...",
    no_answer: "సమాధానం రాలేదు.",
    server_error: "సర్వర్‌లో లోపం జరిగింది.",
    network_error: "నెట్‌వర్క్ లోపం. దయచేసి మళ్లీ ప్రయత్నించండి.",

    // Playback & sources
    listen: "వినండి",
    stop: "ఆపండి",
    sources: "మూలాలు:",
    topics: {
      weather: "వాతావరణం",
      fertilizer: "ఎరువు",
      crop: "పంట సలహా",
      doctor: "పంట డాక్టర్",
      web: "మార్కెట్ / వెబ్",
    },

    // Weather card
    spray_safe: "పిచికారీకి అనుకూలం",
    avoid_spray: "ఈరోజు పిచికారీ వద్దు",
    heavy_rain: "భారీ వర్షం హెచ్చరిక",
    heat_stress: "అధిక ఎండ — నీరు పెట్టండి",
    rain_label: "వర్షం",
    wind_label: "గాలి",
    humidity_label: "తేమ",
    rain_chance: "వర్షం అవకాశం",
    next_days: "వచ్చే {n} రోజులు",
    rainy_days: "{n} రోజులు వర్షం",
    today: "ఈరోజు",
    tomorrow: "రేపు",
    rain_windows: {
      morning: "ఉదయం",
      afternoon: "మధ్యాహ్నం",
      evening: "సాయంత్రం",
      night: "రాత్రి",
    },
    unit_mm: "మి.మీ.",
    unit_kmh: "కి.మీ./గం",
    unit_kg: "కి.గ్రా",

    // Fertilizer card
    n_label: "నత్రజని",
    p_label: "భాస్వరం",
    k_label: "పొటాష్",
    acres_unit: "ఎకరాలు",
    acre_single: "ఎకరం",
    per_acre: "ఎకరాకు",
    verified: "ధృవీకరించబడింది",
    verify_officer: "వ్యవసాయ అధికారిని సంప్రదించండి",
    bags_section_title: "బస్తాల ప్రకారం (50 కి.గ్రా బస్తా)",
    urea_label: "యూరియా",
    dap_label: "డిఏపి",
    mop_label: "పొటాష్ (MOP)",
    bag_unit: "బస్తా",
    bags_unit: "బస్తాలు",
    das_pill: "{n} రోజులు",
    sowing_date_label: "విత్తిన తేదీ (ఐచ్ఛికం)",
    local_guide_badge: "స్థానిక గైడ్",

    // Doctor card
    doctor_issue: "గమనించిన సమస్య",
    confidence_label: "నమ్మకం",
    confidence: {
      low: "తక్కువ",
      medium: "మధ్యస్థం",
      high: "ఎక్కువ",
    },
    next_step: "తదుపరి చర్య",
    retake_title: "ఫోటో స్పష్టంగా లేదు",
    retake_tips: ["మంచి వెలుతురు", "దగ్గరి నుండి", "కదలకుండా"],
    retake_btn: "మళ్లీ ఫోటో తీయండి",

    // Crop advisor card
    crop_recs_title: "సూచించిన పంటలు",
    water_need: {
      low: "తక్కువ నీరు",
      medium: "మధ్యస్థం",
      high: "ఎక్కువ నీరు",
    },

    // Follow-up chips
    followup_stage_hint: "దశను ఎంచుకోండి:",
    followup_crop_hint: "పంటను ఎంచుకోండి:",

    // Farm profile drawer
    set_village: "గ్రామం సెట్ చేయండి",
    edit: "మార్చు",
    close: "మూసివేయి",
    gps_fetching: "ఖచ్చితమైన GPS తీసుకుంటోంది...",
    gps_improving: "GPS మెరుగుపడుతోంది (±{acc} మీ.)...",
    gps_none: "ఖచ్చితమైన GPS సిగ్నల్ రాలేదు. దయచేసి మీ గ్రామం పేరు టైప్ చేయండి.",
    gps_unsupported: "ఈ ఫోన్‌లో GPS అందుబాటులో లేదు.",
    gps_denied: "GPS అనుమతి రాలేదు. దయచేసి మీ గ్రామం పేరు టైప్ చేయండి.",
    gps_saved: "లొకేషన్ సేవ్ అయింది.",
    gps_saved_acc: "లొకేషన్ సేవ్ అయింది (±{acc} మీ.).",
    gps_saved_low: "లొకేషన్ సేవ్ అయింది (±{acc} మీ.). బహిరంగ ప్రదేశంలో మళ్లీ GPS నొక్కండి.",
    profile_saved: "పొలం వివరాలు సేవ్ అయ్యాయి.",
    farm_title: "నా పొలం వివరాలు",
    village_ph: "గ్రామం పేరు (ఉదా: రాయచూరు)",
    district_ph: "జిల్లా (ఐచ్ఛికం)",
    acres_label: "పొలం విస్తీర్ణం (ఎకరాలు)",
    crop_label: "ప్రస్తుత పంట",
    soil_label: "మట్టి రకం",
    water_label: "నీటి వసతి",
    save_btn: "సేవ్ చేయండి",
    decrease_acres: "ఎకరాలు తగ్గించు",
    increase_acres: "ఎకరాలు పెంచు",
  },

  kn: {
    app_title: "ಕಿಸಾನ್ ವಾಯ್ಸ್",
    app_subtitle: "ನಿಮ್ಮ ಕೃಷಿ ಸಹಾಯಕ",
    page_title: "ಕಿಸಾನ್ ವಾಯ್ಸ್ — ರೈತ ಸಹಾಯಕ",
    db_ready: "DB ಸಿದ್ಧ",
    db_offline: "ಆಫ್‌ಲೈನ್",
    greeting_morning: "ಶುಭೋದಯ ರೈತ ಮಿತ್ರರೇ!",
    greeting_day: "ನಮಸ್ಕಾರ ರೈತ ಮಿತ್ರರೇ!",
    greeting_evening: "ಶುಭ ಸಂಜೆ ರೈತ ಮಿತ್ರರೇ!",
    hub_hint: "ಮೈಕ್ ಒತ್ತಿ ಮಾತನಾಡಿ ಅಥವಾ ಕೆಳಗಿನ ಆಯ್ಕೆಯನ್ನು ಒತ್ತಿ",

    tiles: [
      {
        id: "weather",
        icon: "weather",
        title: "ಹವಾಮಾನ",
        subtitle: "ನಾಳೆ ಮಳೆ ಬರುತ್ತಾ?",
        prompt: "ನಾಳೆ ಮಳೆ ಬರುತ್ತದೆಯೇ?",
      },
      {
        id: "fertilizer",
        icon: "fertilizer",
        title: "ಗೊಬ್ಬರ ಪ್ರಮಾಣ",
        subtitle: "NPK ಎಷ್ಟು ಹಾಕಬೇಕು?",
        prompt: "ಎರಡು ಎಕರೆ ಭತ್ತಕ್ಕೆ ಎಷ್ಟು ಗೊಬ್ಬರ ಹಾಕಬೇಕು?",
      },
      {
        id: "crop",
        icon: "crop",
        title: "ಬೆಳೆ ಸಲಹೆ",
        subtitle: "ಯಾವ ಬೆಳೆ ಉತ್ತಮ?",
        prompt: "ನಮ್ಮ ಪ್ರದೇಶದಲ್ಲಿ ಯಾವ ಬೆಳೆ ಬೆಳೆಯುವುದು ಒಳ್ಳೆಯದು?",
      },
      {
        id: "web",
        icon: "web",
        title: "ಮಾರುಕಟ್ಟೆ & ಯೋಜನೆ",
        subtitle: "ತೊಗರಿ ಬೆಲೆ / ಸಬ್ಸಿಡಿ",
        prompt: "ಇಂದು ತೊಗರಿ ಮಾರುಕಟ್ಟೆ ಬೆಲೆ ಎಷ್ಟು?",
      },
    ],
    scan_cta_title: "ಬೆಳೆ ಎಲೆ ಸ್ಕ್ಯಾನ್ ಮಾಡಿ",
    scan_cta_sub: "ಫೋಟೋ ತೆಗೆದು ರೋಗ ಅಥವಾ ಕೀಟವನ್ನು ತಕ್ಷಣ ತಿಳಿಯಿರಿ",

    stage_transcribing: "ಮಾತು ಬರೆಯುತ್ತಿದೆ...",
    stage_thinking: "ಉತ್ತರ ಸಿದ್ಧಪಡಿಸುತ್ತಿದೆ...",
    stage_analyzing_photo: "ಎಲೆ ಫೋಟೋ ಪರಿಶೀಲಿಸುತ್ತಿದೆ...",
    scanning_badge: "ಎಲೆ ಪರಿಶೀಲಿಸುತ್ತಿದೆ...",
    mic_idle: "ಮಾತನಾಡಿ",
    mic_listening: "ಕೇಳುತ್ತಿದೆ...",
    mic_processing: "ಪ್ರಕ್ರಿಯೆ...",
    mic_aria_start: "ಮಾತನಾಡಿ",
    mic_aria_stop: "ರೆಕಾರ್ಡಿಂಗ್ ನಿಲ್ಲಿಸಿ",
    mic_unsupported: "ಈ ಬ್ರೌಸರ್‌ನಲ್ಲಿ ಮೈಕ್ರೋಫೋನ್ ಬೆಂಬಲ ಇಲ್ಲ.",
    mic_permission: "ಮೈಕ್ರೋಫೋನ್ ಅನುಮತಿ ನೀಡಿ (HTTPS ಅಗತ್ಯ).",
    sec_suffix: "ಸೆ",

    photo_alt: "ಬೆಳೆ ಫೋಟೋ",
    photo_aria: "ಬೆಳೆ ಫೋಟೋ ತೆಗೆಯಿರಿ",
    photo_title: "ಬೆಳೆ ಫೋಟೋ",
    photo_remove: "ಫೋಟೋ ತೆಗೆದುಹಾಕಿ",
    photo_hint: "ಮಾತನಾಡಿ ಅಥವಾ ಫೋಟೋ ಕಳುಹಿಸಿ",
    photo_send: "ಫೋಟೋ ಕಳುಹಿಸಿ",
    photo_error: "ಫೋಟೋ ಪ್ರಕ್ರಿಯೆಯಲ್ಲಿ ದೋಷವಾಗಿದೆ.",
    kbd_open: "ಟೈಪ್ ಮಾಡಿ",
    kbd_close: "ಕೀಬೋರ್ಡ್ ಮುಚ್ಚಿ",
    text_placeholder: "ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ಟೈಪ್ ಮಾಡಿ...",
    send: "ಕಳುಹಿಸಿ",
    label_voice: "ಧ್ವನಿ ಪ್ರಶ್ನೆ...",
    label_voice_photo: "ಧ್ವನಿ + ಬೆಳೆ ಫೋಟೋ...",
    label_photo: "ಬೆಳೆ ಫೋಟೋ...",
    no_answer: "ಉತ್ತರ ಬಂದಿಲ್ಲ.",
    server_error: "ಸರ್ವರ್ ದೋಷ ಸಂಭವಿಸಿದೆ.",
    network_error: "ನೆಟ್‌ವರ್ಕ್ ದೋಷ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",

    listen: "ಕೇಳಿ",
    stop: "ನಿಲ್ಲಿಸಿ",
    sources: "ಮೂಲಗಳು:",
    topics: {
      weather: "ಹವಾಮಾನ",
      fertilizer: "ಗೊಬ್ಬರ",
      crop: "ಬೆಳೆ ಸಲಹೆ",
      doctor: "ಬೆಳೆ ವೈದ್ಯ",
      web: "ಮಾರುಕಟ್ಟೆ / ವೆಬ್",
    },

    spray_safe: "ಸಿಂಪಡಣೆಗೆ ಸೂಕ್ತ",
    avoid_spray: "ಇಂದು ಸಿಂಪಡಣೆ ಬೇಡ",
    heavy_rain: "ಭಾರಿ ಮಳೆ ಎಚ್ಚರಿಕೆ",
    heat_stress: "ಹೆಚ್ಚು ಬಿಸಿಲು — ನೀರು ಕೊಡಿ",
    rain_label: "ಮಳೆ",
    wind_label: "ಗಾಳಿ",
    humidity_label: "ತೇವಾಂಶ",
    rain_chance: "ಮಳೆ ಸಾಧ್ಯತೆ",
    next_days: "ಮುಂದಿನ {n} ದಿನಗಳು",
    rainy_days: "{n} ದಿನ ಮಳೆ",
    today: "ಇಂದು",
    tomorrow: "ನಾಳೆ",
    rain_windows: {
      morning: "ಬೆಳಿಗ್ಗೆ",
      afternoon: "ಮಧ್ಯಾಹ್ನ",
      evening: "ಸಂಜೆ",
      night: "ರಾತ್ರಿ",
    },
    unit_mm: "ಮಿ.ಮೀ.",
    unit_kmh: "ಕಿ.ಮೀ/ಗಂ",
    unit_kg: "ಕೆ.ಜಿ",

    n_label: "ಸಾರಜನಕ",
    p_label: "ರಂಜಕ",
    k_label: "ಪೊಟ್ಯಾಷ್",
    acres_unit: "ಎಕರೆ",
    acre_single: "ಎಕರೆ",
    per_acre: "ಎಕರೆಗೆ",
    verified: "ದೃಢೀಕರಿಸಲಾಗಿದೆ",
    verify_officer: "ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಸಂಪರ್ಕಿಸಿ",
    bags_section_title: "ಚೀಲಗಳ ಪ್ರಕಾರ (50 ಕೆ.ಜಿ ಚೀಲ)",
    urea_label: "ಯೂರಿಯಾ",
    dap_label: "ಡಿಎಪಿ",
    mop_label: "ಪೊಟ್ಯಾಷ್ (MOP)",
    bag_unit: "ಚೀಲ",
    bags_unit: "ಚೀಲಗಳು",
    das_pill: "{n} ದಿನ",
    sowing_date_label: "ಬಿತ್ತನೆ ದಿನಾಂಕ (ಐಚ್ಛಿಕ)",
    local_guide_badge: "ಸ್ಥಳೀಯ ಮಾರ್ಗದರ್ಶಿ",

    doctor_issue: "ಕಂಡುಬಂದ ಸಮಸ್ಯೆ",
    confidence_label: "ವಿಶ್ವಾಸ",
    confidence: {
      low: "ಕಡಿಮೆ",
      medium: "ಮಧ್ಯಮ",
      high: "ಹೆಚ್ಚು",
    },
    next_step: "ಮುಂದಿನ ಕ್ರಮ",
    retake_title: "ಫೋಟೋ ಸ್ಪಷ್ಟವಾಗಿಲ್ಲ",
    retake_tips: ["ಒಳ್ಳೆಯ ಬೆಳಕು", "ಹತ್ತಿರದಿಂದ", "ಅಲುಗಾಡಿಸದೆ"],
    retake_btn: "ಮತ್ತೆ ಫೋಟೋ ತೆಗೆಯಿರಿ",

    crop_recs_title: "ಸೂಚಿಸಿದ ಬೆಳೆಗಳು",
    water_need: {
      low: "ಕಡಿಮೆ ನೀರು",
      medium: "ಮಧ್ಯಮ",
      high: "ಹೆಚ್ಚು ನೀರು",
    },

    followup_stage_hint: "ಹಂತವನ್ನು ಆಯ್ಕೆಮಾಡಿ:",
    followup_crop_hint: "ಬೆಳೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ:",

    set_village: "ಗ್ರಾಮ ಹೊಂದಿಸಿ",
    edit: "ಬದಲಿಸಿ",
    close: "ಮುಚ್ಚಿ",
    gps_fetching: "ನಿಖರ GPS ಪಡೆಯುತ್ತಿದೆ...",
    gps_improving: "GPS ಸುಧಾರಿಸುತ್ತಿದೆ (±{acc} ಮೀ.)...",
    gps_none: "GPS ಸಿಗ್ನಲ್ ಸಿಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಗ್ರಾಮದ ಹೆಸರು ಟೈಪ್ ಮಾಡಿ.",
    gps_unsupported: "ಈ ಫೋನ್‌ನಲ್ಲಿ GPS ಲಭ್ಯವಿಲ್ಲ.",
    gps_denied: "GPS ಅನುಮತಿ ಸಿಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಗ್ರಾಮದ ಹೆಸರು ಟೈಪ್ ಮಾಡಿ.",
    gps_saved: "ಸ್ಥಳ ಉಳಿಸಲಾಗಿದೆ.",
    gps_saved_acc: "ಸ್ಥಳ ಉಳಿಸಲಾಗಿದೆ (±{acc} ಮೀ.).",
    gps_saved_low: "ಸ್ಥಳ ಉಳಿಸಲಾಗಿದೆ (±{acc} ಮೀ.). ಬಯಲು ಪ್ರದೇಶದಲ್ಲಿ ಮತ್ತೆ GPS ಒತ್ತಿ.",
    profile_saved: "ಹೊಲದ ವಿವರಗಳನ್ನು ಉಳಿಸಲಾಗಿದೆ.",
    farm_title: "ನನ್ನ ಹೊಲದ ವಿವರಗಳು",
    village_ph: "ಗ್ರಾಮದ ಹೆಸರು (ಉದಾ: ರಾಯಚೂರು)",
    district_ph: "ಜಿಲ್ಲೆ (ಐಚ್ಛಿಕ)",
    acres_label: "ಹೊಲದ ವಿಸ್ತೀರ್ಣ (ಎಕರೆ)",
    crop_label: "ಪ್ರಸ್ತುತ ಬೆಳೆ",
    soil_label: "ಮಣ್ಣಿನ ವಿಧ",
    water_label: "ನೀರಿನ ಸೌಲಭ್ಯ",
    save_btn: "ಉಳಿಸಿ",
    decrease_acres: "ಎಕರೆ ಕಡಿಮೆ ಮಾಡಿ",
    increase_acres: "ಎಕರೆ ಹೆಚ್ಚಿಸಿ",
  },
};

export function t(lang, key, vars = null) {
  const dict = UI_STRINGS[lang] || UI_STRINGS.te;
  let val = dict[key];
  if (val === undefined) val = UI_STRINGS.te[key];
  if (typeof val === "string" && vars) {
    for (const [k, v] of Object.entries(vars)) {
      val = val.replaceAll(`{${k}}`, String(v));
    }
  }
  return val;
}

export function getCropLabel(cropId, lang = "te") {
  if (!cropId) return "";
  const norm = String(cropId).trim().toLowerCase();
  const hit = CROP_OPTIONS.find((c) => c.id === norm);
  return hit ? hit[lang] || hit.te : cropId;
}

export function getStageLabel(stageId, lang = "te") {
  if (!stageId) return "";
  const norm = String(stageId).trim().toLowerCase();
  const hit = STAGE_OPTIONS.find((s) => s.id === norm);
  return hit ? hit[lang] || hit.te : stageId;
}
