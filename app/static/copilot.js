// hPa -> inHg (pour les altimètres gradués en pouces de mercure)
const inHg = (hpa) => (Number(hpa) * 0.0295300).toFixed(2);
"use strict";
/* Carnet de vol – copilote : vue « En vol » (phase, instruments, rappels, checklist), note d'atterrissage,
   vérification de la configuration, sauvegardes. */

const cop = { timer: null, st: null, live: null, liveAt: 0, phase: null, airborne: false, landedAt: null,
  fuelHist: [], cruiseAlt: 0, checks: {}, tab: null, wake: null, lastLanding: null };

/* ------------------------------------------------------------------ outils */
const nmBetween = (a, b, c, d) => gcNm(a, b, c, d);
const fmtAltFt = (a) => a == null ? "–" : a >= 18000 ? `FL${String(Math.round(a / 100)).padStart(3, "0")}` : `${fmtNum(Math.round(a / 10) * 10)} ft`;
const sgn = (v) => (v > 0 ? "+" : v < 0 ? "−" : "") + fmtNum(Math.abs(v));

function transitionAlt(icao) {
  const c = (icao || "").toUpperCase();
  if (/^[KCP]/.test(c)) return 18000;           // Amérique du Nord
  if (/^LF/.test(c)) return 5000;                // France : en général 5 000 ft (vérifie la carte)
  if (/^EG/.test(c)) return 6000;
  if (/^ED/.test(c)) return 5000;
  return 6000;
}

/* ------------------------------------------------------------------ phase de vol */
const PHASES = {
  off: { label: "Simulateur non connecté", icon: "⏻", list: null },
  parked: { label: "Au parking", icon: "🅿", list: "before" },
  startup: { label: "Mise en route", icon: "🔑", list: "start" },
  taxi_out: { label: "Roulage au départ", icon: "🚕", list: "taxi" },
  takeoff: { label: "Décollage", icon: "🛫", list: "takeoff" },
  climb: { label: "Montée", icon: "⬆", list: "climb" },
  cruise: { label: "Croisière", icon: "➡", list: "cruise" },
  descent: { label: "Descente", icon: "⬇", list: "descent" },
  approach: { label: "Approche", icon: "🛬", list: "approach" },
  rollout: { label: "Atterrissage", icon: "🛬", list: "after" },
  taxi_in: { label: "Roulage à l'arrivée", icon: "🚕", list: "after" },
  shutdown: { label: "Arrêt", icon: "🅿", list: "shutdown" },
};

function detectPhase(st, distNm) {
  if (!st || !st.connected || !st.position) return "off";
  const p = st.position, f = st.fl || {};
  const gs = p.gs || 0, vs = f.vs ?? 0, agl = f.agl ?? (p.on_ground ? 0 : 3000);
  // nouveau vol : on oublie l'atterrissage du vol précédent (page restée ouverte entre deux vols)
  const jumped = cop.lastPos && p.on_ground && distNmLL(cop.lastPos, p) > 10;          // avion déplacé dans le simulateur
  const restarted = cop.phase === "shutdown" && f.eng === true;                         // moteurs relancés après l'arrêt
  if ((st.session != null && cop.session != null && st.session !== cop.session) || jumped || restarted) {
    cop.airborne = false; cop.landedAt = null;
  }
  if (st.session != null) cop.session = st.session;
  cop.lastPos = { lat: p.lat, lon: p.lon };
  if (p.on_ground) {
    if (cop.airborne && !cop.landedAt) cop.landedAt = Date.now();
    const arrived = !!cop.landedAt;
    if (gs > 35) return arrived ? "rollout" : "takeoff";
    if (gs >= 3) return arrived ? "taxi_in" : "taxi_out";
    if (f.eng === false) return arrived ? "shutdown" : "parked";
    return arrived ? "taxi_in" : (f.eng ? "startup" : "parked");
  }
  cop.airborne = true; cop.landedAt = null;          // en l'air : l'arrivée précédente ne compte plus
  if (agl < 1500 && vs > 200 && cop.phase !== "approach" && cop.phase !== "descent" && cop.phase !== "cruise") return "takeoff";
  if (vs > 400) return "climb";
  const near = distNm != null && distNm < 30;
  if (vs < -400) return near || agl < 3000 ? "approach" : "descent";
  if (cop.phase === "climb" && vs > 150) return "climb";
  if ((agl < 3000 && near) || (cop.phase === "approach" && agl < 4000)) return "approach";
  if (cop.phase === "descent" && vs < -150) return "descent";
  return "cruise";
}

function distNmLL(a, b) {
  const r = Math.PI / 180, x = (b.lon - a.lon) * r * Math.cos((a.lat + b.lat) / 2 * r), y = (b.lat - a.lat) * r;
  return Math.sqrt(x * x + y * y) * 3440.065;
}

/* ------------------------------------------------------------------ checklist */
// auto : (fl, ctx) => true/false ; absent = case à cocher à la main
const CHECKLIST = {
  before: { title: "Avant la mise en route", items: [
    ["Plan de vol chargé dans le GPS / FMS (fichier .pln ou SimBrief)"],
    ["Clairance reçue (en IFR) ou départ préparé (en VFR)"],
    ["ATIS écoutée : piste en service, QNH, lettre d'information"],
    ["Altimètre réglé sur le QNH du départ", (f, c) => c.depQnh ? Math.abs((f.baro || 0) - c.depQnh) <= 1 : null],
    ["Transpondeur réglé sur le code donné par l'ATC", (f, c) => c.atcSqk ? f.xpdr === c.atcSqk : null],
    ["Frein de parking serré", (f) => f.pbrake],
    ["Feu anticollision (beacon) allumé avant de démarrer", (f) => f.lights && f.lights.beacon],
  ] },
  start: { title: "Après la mise en route", items: [
    ["Moteur(s) en marche", (f) => f.eng],
    ["Volets en position de décollage (selon l'avion)"],
    ["Commandes libres et dans le bon sens"],
    ["Phare de roulage allumé", (f) => f.lights && f.lights.taxi],
    ["Autorisation de roulage reçue (ou annonce sur UNICOM)"],
  ] },
  taxi: { title: "Roulage", items: [
    ["Frein de parking desserré", (f) => !f.pbrake],
    ["Vitesse de roulage raisonnable (moins de 20 kt en ligne droite)", (f, c) => (c.gs || 0) <= 25],
    ["Arrêt au point d'attente, avant la ligne jaune"],
    ["Briefing départ : cap et altitude après le décollage, SID"],
  ] },
  takeoff: { title: "Alignement et décollage", items: [
    ["Autorisation de décoller reçue (« cleared for takeoff »)"],
    ["Feux à éclats (strobes) allumés", (f) => f.lights && f.lights.strobe],
    ["Phares d'atterrissage allumés", (f) => f.lights && f.lights.landing],
    ["Transpondeur actif (mode ALT / TA-RA)"],
    ["Volets de décollage sortis", (f) => (f.flaps || 0) > 0 ? true : null],
  ] },
  climb: { title: "Après le décollage et en montée", items: [
    ["Train rentré", (f) => f.gear_retract ? !f.gear : null],
    ["Volets rentrés", (f) => (f.flaps || 0) === 0],
    ["Vitesse : 250 kt maximum sous le FL100", (f, c) => c.alt < 10000 ? (f.ias || 0) <= 255 : null],
    ["Altimètre en standard (1013 hPa / 29.92 inHg) au-dessus de l'altitude de transition", (f, c) => c.alt > c.ta + 300 ? Math.abs((f.baro || 0) - 1013.2) < 0.6 : null],
    ["Phares d'atterrissage éteints au-dessus de 10 000 ft", (f, c) => c.alt > 10500 ? !(f.lights && f.lights.landing) : null],
  ] },
  cruise: { title: "Croisière", items: [
    ["Carburant suffisant jusqu'à destination + 30 min", (f, c) => c.enduranceMin != null && c.etaMin != null ? c.enduranceMin >= c.etaMin + 30 : null],
    ["ATIS de destination écoutée (piste, QNH)"],
    ["Arrivée (STAR) et approche chargées dans le FMS"],
    ["Briefing approche : altitudes, minimums, remise des gaz"],
    ["Point de début de descente repéré (voir ci-dessus)"],
  ] },
  descent: { title: "Descente", items: [
    ["QNH de destination réglé sous le niveau de transition", (f, c) => c.alt < c.ta + 1000 && c.arrQnh ? Math.abs((f.baro || 0) - c.arrQnh) <= 1 : null],
    ["Phares d'atterrissage allumés sous 10 000 ft", (f, c) => c.alt < 9500 ? !!(f.lights && f.lights.landing) : null],
    ["250 kt maximum sous le FL100", (f, c) => c.alt < 10000 ? (f.ias || 0) <= 255 : null],
    ["Fréquence de l'approche ou de la tour préparée"],
  ] },
  approach: { title: "Approche et atterrissage", items: [
    ["Train sorti", (f) => f.gear_retract && (f.agl ?? 0) < 2500 ? !!f.gear : (f.gear ? true : null)],
    ["Volets d'atterrissage sortis", (f) => (f.flaps || 0) >= 50 ? true : null],
    ["Autorisation d'atterrir reçue (« cleared to land »)"],
    ["Stabilisé à 1 000 ft : bonne vitesse, bonne pente, dans l'axe"],
    ["Prêt à remettre les gaz si ce n'est pas stable"],
  ] },
  after: { title: "Après l'atterrissage", items: [
    ["Piste dégagée, puis arrêt pour la suite"],
    ["Volets rentrés", (f) => (f.flaps || 0) === 0],
    ["Feux à éclats éteints", (f) => !(f.lights && f.lights.strobe)],
    ["Phares d'atterrissage éteints, phare de roulage allumé", (f) => !!(f.lights && !f.lights.landing && f.lights.taxi)],
    ["Contact avec le sol (Ground) pour le roulage"],
  ] },
  shutdown: { title: "Arrêt", items: [
    ["Frein de parking serré", (f) => f.pbrake],
    ["Moteur(s) coupé(s)", (f) => f.eng === false],
    ["Feu anticollision éteint", (f) => !(f.lights && f.lights.beacon)],
    ["Déconnexion de VATSIM après avoir prévenu si besoin"],
    ["Note ton vol dans le journal (météo, contrôleurs, atterrissage)"],
  ] },
};
const LIST_ORDER = ["before", "start", "taxi", "takeoff", "climb", "cruise", "descent", "approach", "after", "shutdown"];

/* ------------------------------------------------------------------ rappels */
function reminders(st, c) {
  const out = [];
  if (!st || !st.connected) return out;
  const f = st.fl || {}, p = st.position;
  const add = (level, text, tip = "") => out.push({ level, text, tip });
  if (!p.on_ground) {
    if (c.todNm != null && c.dist != null && c.phase !== "takeoff") {
      const left = c.dist - c.todNm;
      if (left <= 0 && c.vs > -250 && cop.closing !== false) add("warn", "Commence ta descente maintenant", `Taux conseillé : environ ${fmtNum(Math.round((p.gs || 250) * 5 / 100) * 100)} ft/min (vitesse sol × 5).`);
      else if (left > 0 && left < 30 && ["cruise", "climb"].includes(c.phase) && cop.closing !== false) add("info", `Début de descente dans ${fmtNum(Math.round(left))} NM`, `Vers ${new Date(Date.now() + left / Math.max(p.gs, 60) * 3600000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })}. Si tu es sur VATSIM, c'est le contrôleur qui te donne la descente : demande-la (« request descent ») si elle tarde.`);
    }
    const asp = cop.sit && cop.sit.airspace, nx = asp && asp.available && asp.next;
    if (nx && nx.advice && nx.advice.contact && nx.in_min <= 4) add("warn", `${nx.space ? nx.space.name : "Espace"} (classe ${nx.cls}) dans ${fmtNum(nx.in_nm)} NM`,
      `${nx.advice.text}${asp.radio && asp.radio.frequency ? ` Radio : ${asp.radio.frequency} ${asp.radio.name || ""}.` : ""}`);
    if ((!c.dest || c.dist == null) && ["cruise", "climb"].includes(c.phase)) add("info", "Destination inconnue : pas de rappel de descente", "Saisis l'aéroport d'arrivée en haut de la page pour savoir quand descendre.");
    if (f.baro != null) {
      if (c.alt > c.ta + 500 && c.vs >= -300 && Math.abs(f.baro - 1013.2) > 0.6) add("warn", "Passe l'altimètre en standard (1013 hPa · 29.92 inHg)", `Tu es au-dessus de l'altitude de transition (${fmtNum(c.ta)} ft) : appuie sur STD.`);
      if (c.alt < c.ta + 1000 && c.vs < -300 && Math.abs(f.baro - 1013.2) < 0.6 && c.arrQnh && Math.abs(c.arrQnh - 1013) > 1) add("warn", `Règle le QNH de destination : ${c.arrQnh} hPa · ${inHg(c.arrQnh)} inHg`, "Sous le niveau de transition, l'altimètre doit afficher l'altitude réelle.");
    }
    if (c.alt < 10000 && (f.ias || 0) > 258 && c.phase !== "cruise") add("warn", "Vitesse : 250 kt maximum sous le FL100", `Tu es à ${f.ias} kt.`);
    if (f.lights && c.alt < 9000 && (c.phase === "descent" || c.phase === "approach") && !f.lights.landing) add("info", "Allume les phares d'atterrissage", "Sous 10 000 ft, pour être vu.");
    if (f.gear_retract && !f.gear && (f.agl ?? 9999) < 1800 && c.vs < -300 && c.phase === "approach") add("danger", "Sors le train !", `${fmtNum(f.agl)} ft au-dessus du sol en descente.`);
    if (c.enduranceMin != null && c.etaMin != null && c.enduranceMin < c.etaMin + 30) add("danger", "Carburant juste", `Autonomie ${Math.round(c.enduranceMin)} min pour ${Math.round(c.etaMin)} min de vol restant. Prévois un dégagement.`);
  } else {
    if (f.pbrake && (p.gs || 0) > 4) add("warn", "Frein de parking serré pendant que tu roules !", "");
    if (f.eng && f.lights && !f.lights.beacon) add("info", "Allume le feu anticollision (beacon)", "Il doit être allumé dès que les moteurs tournent.");
    if ((p.gs || 0) > 26 && (c.phase === "taxi_out" || c.phase === "taxi_in")) add("info", "Roulage rapide", "Ralentis sous 20 kt, et 10 kt dans les virages.");
  }
  if (c.atcSqk && f.xpdr && f.xpdr !== c.atcSqk) add("warn", `Transpondeur : affiche ${c.atcSqk}`, `Le contrôleur a donné ${c.atcSqk}, ton transpondeur affiche ${f.xpdr}.`);
  const sit = cop.sit;
  const destA = sit && (sit.airports || []).find((a) => a.code === copDest());
  if (destA && !p.on_ground && (c.dist == null || c.dist < 120)) {
    const ac = flyAircraft();
    const fits = (destA.runways || []).map((rw) => ({ rw, fit: runwayFit(rw, ac) }));
    const good = fits.filter((x) => x.fit.lvl === "ok");
    const recId = cop.live && cop.live.destination && cop.live.destination.recommended && cop.live.destination.recommended.ident;
    const rec = recId && fits.find((x) => x.rw.ends.some((e) => e.ident === recId));
    if (fits.length && !good.length) add(fits.some((x) => x.fit.lvl === "bad") ? "danger" : "warn", `Pistes de ${destA.code} à risque pour ton avion`, fits.map((x) => `${x.rw.id} : ${x.fit.why.join(", ")}`).join(" · ") + ". Envisage un terrain de dégagement.");
    else if (rec && rec.fit.lvl !== "ok") add("warn", `Piste ${recId} : attention`, `${rec.fit.why.join(", ")}. ${good.length ? `Piste mieux adaptée : ${good.map((x) => x.rw.id).join(", ")}.` : ""}`);
  }
  const wantCom = sit && (sit.contact ? sit.contact.frequency : sit.advisory && sit.advisory.frequency);
  if (wantCom && f.com1 && Math.abs(parseFloat(f.com1) - parseFloat(wantCom)) > 0.004) {
    const who = sit.contact ? `${sit.contact.name} (${sit.contact.callsign})` : sit.advisory.name;
    add(sit.contact ? "warn" : "info", `Radio : règle COM1 sur ${wantCom}`, `${who}. Ta radio est sur ${f.com1}${f.com1_stby && Math.abs(parseFloat(f.com1_stby) - parseFloat(wantCom)) < 0.004 ? " : la bonne fréquence est déjà en attente, il suffit d'appuyer sur l'inverseur ⇆" : ""}. Sur VATSIM, c'est vPilot qui suit la radio COM1 de l'avion.`);
  }
  return out;
}

/* ------------------------------------------------------------------ vue « En vol » */
function ensureFlyView() {
  if ($("#view-fly")) return;
  const sec = document.createElement("section");
  sec.className = "view";
  sec.id = "view-fly";
  $("main").appendChild(sec);
}

function copDest() {
  // la destination la plus fiable d'abord : saisie à la main pour ce vol, plan VATSIM déposé, planificateur,
  // dernier plan (moins de 12 h), dernier plan SimBrief ; les vieilles saisies ne passent qu'en dernier
  const H12 = 12 * 3600 * 1000, now = Date.now();
  const man = store.get("copDest") || "", manTs = +(store.get("copDestTs") || 0);
  let last = null;
  try { last = JSON.parse(store.get("lastPlanRules") || "null"); } catch { /* ignore */ }
  const lastArr = last && last.arr && now - (last.ts || 0) < H12 ? last.arr : "";
  const cands = [
    man && now - manTs < H12 ? man : "",
    cop.vatArr || "",
    (typeof plan !== "undefined" && plan && plan.arr) || "",
    lastArr, cop.ofpDest || "", man,
    (typeof liveDest !== "undefined" && liveDest) || "",
  ];
  return (cands.find((x) => x) || "").toUpperCase();
}

async function copTick() {
  clearTimeout(cop.timer);
  if (state.view !== "fly") return;
  try {
    const s = await api("/api/status");
    cop.st = s.sim;
    const lp = s.live && s.live.online && s.live.position;
    cop.vatArr = lp && lp.arr && /^[A-Z0-9-]{2,8}$/i.test(lp.arr) && lp.arr.toUpperCase() !== "ZZZZ" ? lp.arr.toUpperCase() : "";
  } catch { cop.st = null; }
  const dest = copDest();
  const di = $("#fly-dest input");
  if (di && document.activeElement !== di && di.value !== dest) di.value = dest;
  if (dest && (Date.now() - cop.liveAt > 30000 || (cop.live && cop.live._dest !== dest))) {
    cop.liveAt = Date.now();
    try { cop.live = await api(`/api/flight/live?${new URLSearchParams({ dest })}`); cop.live._dest = dest; } catch {}
    try {
      const a = await api(`/api/airport/${encodeURIComponent(dest)}`);
      cop.destApt = a;
    } catch { cop.destApt = null; }
  }
  if (cop.st && cop.st.connected) await fetchSituation(flyContextLite());
  renderFly();
  cop.timer = setTimeout(copTick, 2000);
}

function flyContextLite() {
  return { p: cop.st && cop.st.position, dest: copDest(), phase: cop.phase || "parked" };
}

function flyContext() {
  const st = cop.st, p = st && st.position, f = (st && st.fl) || {};
  const dest = copDest(), da = cop.destApt;
  let dist = null;
  if (p && da && da.lat != null) dist = nmBetween(p.lat, p.lon, da.lat, da.lon);
  const alt = p ? p.alt : 0;
  if (p && !p.on_ground && Math.abs(f.vs || 0) < 300) cop.cruiseAlt = Math.max(cop.cruiseAlt, alt);
  // carburant : consommation mesurée sur les 10 dernières minutes
  if (f.fuel != null && p && !p.on_ground) {
    const now = (st.sim_ts || st.last || Date.now() / 1000) * 1000;      // heure du simulateur (compatible vol accéléré)
    if (!cop.fuelHist.length || now - cop.fuelHist[cop.fuelHist.length - 1][0] > 15000) cop.fuelHist.push([now, f.fuel]);
    cop.fuelHist = cop.fuelHist.filter((x) => now - x[0] < 600000 && x[0] <= now);
  }
  let burn = null, enduranceMin = null;
  if (cop.fuelHist.length > 3) {
    const [t0, f0] = cop.fuelHist[0], [t1, f1] = cop.fuelHist[cop.fuelHist.length - 1];
    if (t1 - t0 > 120000 && f0 > f1 && p && !p.on_ground) { burn = (f0 - f1) / ((t1 - t0) / 60000); enduranceMin = f.fuel / burn; }
  }
  // on se rapproche de la destination ? (évite « descends » juste après le décollage d'un vol local)
  if (dist != null) {
    const now = Date.now();
    if (!cop.distRef || now - cop.distRef.t > 20000 || cop.distRef.dest !== dest) {
      cop.closing = cop.distRef && cop.distRef.dest === dest ? dist < cop.distRef.d + 0.1 : null;
      cop.distRef = { t: now, d: dist, dest };
    }
  } else cop.closing = null;
  const destElev = da ? da.elev || 0 : 0;
  // point de descente : 3 NM par 1 000 ft à perdre, jusqu'au tour de piste (VFR, 1 000 ft sol, 3 NM avant)
  // ou jusqu'à 3 000 ft au-dessus du terrain pour l'approche (IFR, 10 NM de marge)
  const vfr = flyRules() === "VFR";
  const tgtAlt = destElev + (vfr ? 1000 : 3000);
  const todNm = p && !p.on_ground && alt > tgtAlt + 500 ? (alt - tgtAlt) / 1000 * 3 + (vfr ? 3 : 10) : null;
  const etaMin = dist != null && p && p.gs > 50 ? dist / p.gs * 60 : null;
  const met = cop.live && cop.live.destination && cop.live.destination.metar;
  const arrQnh = met && met.qnh ? Math.round(met.qnh) : null;
  const depQnh = st && st.wx && st.wx.qnh_hpa;
  const atcSqk = typeof listen !== "undefined" && listen.current && listen.current.sqk || null;
  const phase = detectPhase(st, dist);
  cop.phase = phase;
  return { st, p, f, dest, da, dist, alt, vs: f.vs || 0, gs: p ? p.gs : 0, burn, enduranceMin, todNm, etaMin, arrQnh, depQnh, atcSqk,
    ta: transitionAlt(dest), phase };
}

function inst(label, value, sub = "", cls = "") {
  return `<div class="inst ${cls}"><span>${label}</span><b>${value}</b>${sub ? `<small>${sub}</small>` : ""}</div>`;
}

function flySkeleton(box) {
  box.innerHTML = `
  <div class="fly">
    <div class="fly-top">
      <div id="fly-phase"></div>
      <form id="fly-dest" class="row"><label class="muted">Destination</label><input type="text" class="mono up" maxlength="8" placeholder="Code"><button class="btn" type="submit">OK</button></form>
      <div class="fly-btns">
        <button class="btn" type="button" id="fly-atc">Écoute ATC</button>
        <button class="btn" type="button" id="fly-full" title="Plein écran, l'écran reste allumé">Planchette</button>
      </div>
    </div>
    <ol class="phase-bar" id="fly-phasebar" aria-label="Phases du vol"></ol>
    <div id="fly-off"></div>
    <div class="insts" id="fly-insts"></div>
    <div class="fly-main">
      <div class="card fly-mapcard">
        <div class="fly-maphead"><h2>Situation</h2>
          <div class="seg" id="fly-zoom"><button type="button" data-z="plane" class="on">✈ Suivre</button><button type="button" data-z="dep">Départ</button><button type="button" data-z="arr">Arrivée</button><button type="button" data-z="all">Tout</button></div></div>
        <div id="fly-map"></div>
        <div class="fly-taxi" id="fly-taxi" hidden></div>
        <div id="fly-rwy"></div>
      </div>
      <div class="fly-side"><div class="card" id="fly-radio"></div><div class="card checklist" id="fly-check"></div></div>
    </div>
    <div class="fly-cols"><div id="fly-left"></div></div>
  </div>`;
  const inp = $("#fly-dest input");
  inp.value = copDest();
  $("#fly-dest").onsubmit = (e) => { e.preventDefault(); store.set("copDest", inp.value.trim().toUpperCase()); store.set("copDestTs", String(Date.now())); cop.liveAt = 0; cop.sitAt = 0; copTick(); };
  $("#fly-atc").onclick = () => toggleListen(true);
  $("#fly-full").onclick = toggleKneeboard;
  $$("#fly-zoom button").forEach((b) => b.onclick = () => flyZoom(b.dataset.z));
  initFlyMap();
}

function renderFly() {
  const box = $("#view-fly");
  if (!box) return;
  if (!$("#fly-map")) flySkeleton(box);
  const c = flyContext(), f = c.f, p = c.p;
  if (c.phase !== cop.prevPhase) { if (c.phase === "rollout" || c.phase === "taxi_in") cop.landingsAt = 0; cop.prevPhase = c.phase; cop.sitAt = 0; }
  const ph = PHASES[c.phase];
  const listKey = cop.tab || ph.list || "before";
  const list = CHECKLIST[listKey];
  const rem = reminders(c.st, c);
  const done = cop.checks[listKey] || (cop.checks[listKey] = {});
  const rows = list.items.map(([txt, auto], i) => {
    const a = auto && c.st && c.st.connected ? auto(f, c) : null;
    const ok = a === true || (a == null && done[i]);
    return `<li class="${ok ? "ok" : a === false ? "bad" : ""}" data-i="${i}">
      <span class="box">${ok ? "✓" : a === false ? "!" : ""}</span><span>${esc(txt)}</span>${a != null ? '<em title="Vérifié automatiquement dans le simulateur">auto</em>' : ""}</li>`;
  }).join("");
  const atc = typeof listen !== "undefined" ? listen.current : {};
  const atcTiles = [["Altitude", atc.alt], ["Cap", atc.hdg], ["Vitesse", atc.spd], ["Transpondeur", atc.sqk], ["Fréquence", atc.freq], ["Piste", atc.rwy]].filter((x) => x[1]);
  const tod = ["descent", "approach"].includes(c.phase) ? "en cours" : c.todNm != null && c.dist != null ? (c.dist - c.todNm > 0 ? `${fmtNum(Math.round(c.dist - c.todNm))} NM` : "Descends") : "–";
  const met = cop.live && cop.live.destination;
  const sit = cop.sit;
  const xpdrWant = c.atcSqk || null;                 // seul un code donné par le contrôleur est une erreur s'il diffère
  const xpdrHint = !c.atcSqk && sit && sit.transponder && !sit.contact ? sit.transponder.code : null;
  $("#fly-phase").innerHTML = `<div class="phase ${c.phase}"><span class="ic">${ph.icon}</span><div><small>Phase du vol</small><b>${ph.label}</b></div></div>`;
  const STEPS = [["Parking", ["parked", "startup"]], ["Roulage", ["taxi_out"]], ["Décollage", ["takeoff"]], ["Montée", ["climb"]],
    ["Croisière", ["cruise"]], ["Descente", ["descent"]], ["Approche", ["approach"]], ["Atterrissage", ["rollout"]], ["Arrivée", ["taxi_in", "shutdown"]]];
  const cur = STEPS.findIndex(([, k]) => k.includes(c.phase));
  $("#fly-phasebar").innerHTML = STEPS.map(([l], i) => `<li class="${i < cur ? "done" : i === cur ? "now" : ""}"${i === cur ? ' aria-current="step"' : ""}>${l}</li>`).join("");
  $("#fly-off").innerHTML = !c.st || !c.st.connected ? `<div class="card fly-off"><b>Le simulateur n'est pas connecté.</b> Lance <span class="mono">lancer_pont.bat</span> sur ton PC, puis démarre un vol : cette page suit tout automatiquement. Pour essayer sans le simulateur : <span class="mono">lancer_pont_demo.bat</span>.</div>` : "";
  $("#fly-insts").innerHTML = `
      ${inst("Altitude", p ? fmtAltFt(p.alt) : "–", f.agl != null && p && !p.on_ground ? `${fmtNum(f.agl)} ft sol` : "")}
      ${inst("Vario", f.vs != null ? `${sgn(Math.round(f.vs / 10) * 10)}` : "–", "ft/min", f.vs > 300 ? "up" : f.vs < -300 ? "down" : "")}
      ${inst("Vitesse", f.ias != null ? `${f.ias} kt` : "–", p ? `sol ${p.gs} kt` : "")}
      ${inst("Cap", p ? `${hdg3(p.hdg)}°` : "–", "vrai")}
      ${inst("Reste", c.dist != null ? `${fmtNum(Math.round(c.dist))} NM` : "–", c.etaMin != null ? `arrivée ${new Date(Date.now() + c.etaMin * 60000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })}` : "")}
      ${inst("Descente", tod, c.todNm != null ? (c.dist - c.todNm > 0 ? `encore avant de descendre` : `à ${fmtNum(Math.round(c.todNm))} NM de l'arrivée`) : "règle des 3 NM / 1 000 ft", c.todNm != null && c.dist != null && c.dist <= c.todNm && c.phase === "cruise" ? "warn" : "")}
      ${inst("Carburant", f.fuel != null ? `${fmtNum(Math.round(f.fuel))} kg` : "–", c.enduranceMin != null ? `${Math.floor(c.enduranceMin / 60)} h ${String(Math.round(c.enduranceMin % 60)).padStart(2, "0")} d'autonomie` : "autonomie calculée en vol")}
      ${inst("Altimètre", f.baro != null ? `${Math.abs(f.baro - 1013.2) < 0.6 ? "STD" : Math.round(f.baro)}` : "–", [f.baro != null ? `${Math.abs(f.baro - 1013.2) < 0.6 ? "29.92" : inHg(f.baro)} inHg` : "", c.arrQnh ? `QNH arr. ${c.arrQnh} / ${inHg(c.arrQnh)}` : c.depQnh ? `QNH sim ${Math.round(c.depQnh)} / ${inHg(c.depQnh)}` : ""].filter(Boolean).join(" · "))}
      ${inst("Transpondeur", f.xpdr || "–", xpdrWant ? (f.xpdr && f.xpdr !== xpdrWant ? `à afficher : ${xpdrWant}` : "code ATC ✓") : xpdrHint && f.xpdr !== xpdrHint ? `sans code ATC : ${xpdrHint}` : "", xpdrWant && f.xpdr && f.xpdr !== xpdrWant ? "warn" : "")}`;
  $("#fly-radio").innerHTML = radioCard(c);
  $$("#fly-radio [data-copy]").forEach((b) => b.onclick = async (e) => { e.stopPropagation(); toast(await copyText(b.dataset.copy) ? "Phrase copiée" : "Copie bloquée : sélectionne le texte."); });
  $("#fly-left").innerHTML = `
        ${justLanded(c) ? landingCard(justLanded(c), "Ton atterrissage") : ""}
        <div class="card"><h2>Rappels</h2>
          ${rem.length ? `<ul class="rem">${rem.map((r) => `<li class="${r.level}"><b>${esc(r.text)}</b>${r.tip ? `<small>${esc(r.tip)}</small>` : ""}</li>`).join("")}</ul>` : `<div class="muted">${c.st && c.st.connected ? "Rien à signaler. Les rappels apparaissent ici au bon moment (calage altimétrique, phares, vitesse, train, carburant, descente…)." : "Les rappels apparaîtront pendant le vol."}</div>`}
        </div>
        ${atcTiles.length ? `<div class="card"><h2>Consignes ATC en cours</h2><div class="atc-cur"><div class="tiles">${atcTiles.map(([k, v]) => `<div><span>${k}</span><b>${esc(v)}</b></div>`).join("")}</div></div></div>` : ""}
        ${met ? `<div class="card"><h2>Arrivée ${esc(met.code || c.dest)}</h2>${typeof wxBlock === "function" ? wxBlock(met, "fly", met.recommended ? met.recommended.ident : "") : ""}</div>` : ""}
        <div class="card" id="fly-landings"></div>`;
  $("#fly-check").innerHTML = `
        <h2>Checklist <span class="muted">· ${esc(list.title)}</span></h2>
        <div class="cl-tabs">${LIST_ORDER.map((k) => `<button type="button" data-k="${k}" class="${k === listKey ? "on" : ""} ${k === ph.list ? "now" : ""}">${esc(CHECKLIST[k].title.split(" ")[0] === "Après" ? CHECKLIST[k].title.replace("Après la ", "Après ").replace("Après le ", "Après ").replace("Après l'", "Après ") : CHECKLIST[k].title.split(" et ")[0])}</button>`).join("")}</div>
        <ul class="cl">${rows}</ul>
        <div class="muted" style="font-size:12px">Les lignes « auto » sont vérifiées dans le simulateur. Les autres se cochent d'un clic. La liste suit la phase du vol ; ${cop.tab ? '<a href="#" id="cl-follow">revenir à la phase en cours</a>' : "clique sur un onglet pour en voir une autre"}. Ces listes sont génériques : celle de ton avion prime.</div>`;
  $$(".cl-tabs button", box).forEach((b) => b.onclick = () => { cop.tab = b.dataset.k === ph.list ? null : b.dataset.k; renderFly(); });
  $$(".cl li", box).forEach((li) => li.onclick = () => { const i = li.dataset.i; done[i] = !done[i]; renderFly(); });
  const fol = $("#cl-follow");
  if (fol) fol.onclick = (e) => { e.preventDefault(); cop.tab = null; renderFly(); };
  renderLandingList();
  updateFlyMap(c);
  $("#fly-rwy").innerHTML = runwayReport(c);
  if (typeof updateFlyTaxi === "function") updateFlyTaxi(c).catch(() => {});
}

/* ------------------------------------------------------------------ situation : qui appeler, transpondeur, phrases */
/* Règle de vol du vol en cours : choix fait dans l'onglet En vol, sinon le dernier vol préparé dans Planifier,
   sinon devinée d'après l'avion (petit avion de tourisme → VFR). */
function flyRules() {
  const man = store.get("flyRulesManual");
  if (man === "VFR" || man === "IFR") return man;
  if (typeof plan !== "undefined" && plan && plan.data && plan.data.rules) return plan.data.rules;
  try {
    const last = JSON.parse(store.get("lastPlanRules") || "null");
    if (last && last.rules && Date.now() - (last.ts || 0) < 12 * 3600 * 1000) return last.rules;
  } catch { /* ignore */ }
  const t = ((cop.st && cop.st.title) || "").toLowerCase();
  if (/cessna|\bc1[5-8]\d|skyhawk|skylane|piper|\bpa-?(18|28|32|44)|cub|robin|dr ?400|diamond|\bda ?(20|40)|cirrus|\bsr2|extra|savage|icon|zlin|kitfox|husky|vl3|bristell|aquila|tecnam|cap ?10|cap ?232|grob|socata|tb ?(10|20)|rallye|jodel/.test(t)) return "VFR";
  return "IFR";
}

async function fetchSituation(c) {
  const p = c.p;
  if (!p || (cop.sitAt && Date.now() - cop.sitAt < 15000)) return;
  cop.sitAt = Date.now();
  const rules = flyRules();
  try {
    cop.sit = await api(`/api/flight/situation?${new URLSearchParams({ lat: p.lat, lon: p.lon, alt: Math.round(p.alt || 0), ground: !!p.on_ground,
      rules, dep: flyDep(), arr: c.dest || "", phase: c.phase, hdg: p.hdg || 0, gs: Math.round(p.gs || 0), vs: Math.round((c.f && c.f.vs) || 0),
      ...(c.f && c.f.agl != null ? { agl: Math.round(c.f.agl) } : {}) })}`);
  } catch { /* le carnet ou VATSIM ne répond pas : on garde la dernière situation */ }
}

function flyDep() {
  return ((typeof plan !== "undefined" && plan && plan.data && plan.data.departure && plan.data.departure.code) || (cop.ofp && cop.ofp.origin) || "").toUpperCase();
}

const CARD = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ouest", "ouest", "nord-ouest"];
const CARD_EN = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];
function bearingFrom(a, lat, lon) {
  const r = Math.PI / 180;
  const y = Math.sin((lon - a.lon) * r) * Math.cos(lat * r);
  const x = Math.cos(a.lat * r) * Math.sin(lat * r) - Math.sin(a.lat * r) * Math.cos(lat * r) * Math.cos((lon - a.lon) * r);
  return (Math.atan2(y, x) / r + 360) % 360;
}

function sayNow(c, toCtl = true) {
  const sit = cop.sit, p = c.p;
  if (!p) return [];
  const csRaw = store.get("callsign") || (c.st && c.st.position && c.st.position.atc_id) || "";
  const ci = callsignInfo(csRaw);
  const C = ci.full, Cs = ci.short;
  const rules = flyRules();
  const ifr = rules === "IFR";
  const da = cop.destApt, arrCity = da ? cityOf(da) : (c.dest || "destination");
  const near = sit && sit.airports && sit.airports.find((a) => sit.nearest && a.code === sit.nearest.code);
  const hereCity = near ? cityOf(near) : arrCity;
  const rwArr = (cop.live && cop.live.destination && cop.live.destination.recommended && cop.live.destination.recommended.ident) || ex("RWY");
  const rwDep = (typeof plan !== "undefined" && plan && plan.over && plan.over.dep_rwy) || (plan && plan.data && plan.data.dep_rwy) || ex("RWY");
  const altSay = (a) => a >= 18000 ? `flight level ${Math.round(a / 100)}` : `${fmtNum(Math.round(a / 100) * 100)} feet`;
  const contact = toCtl ? sit && sit.contact : null;
  const out = [];
  const add = (when, en, fr) => out.push({ when, en, fr });
  const atisL = "information " + ex("Alpha");
  if (contact) {
    const S = contact.name;
    switch (c.phase) {
      case "parked":
        if (ifr) add("Demande de clairance", `${S}, ${C}, ${atisL}, request IFR clearance to ${arrCity}.`, `${S}, ${C}, avec l'information, demande la clairance IFR pour ${arrCity}.`);
        else add("Premier contact (VFR)", `${S}, ${C}, ${ex("Cessna 172")} at the apron, VFR flight to ${arrCity}, ${atisL}, request start-up.`, `${S}, ${C}, au parking, vol VFR vers ${arrCity}, avec l'information, demande la mise en route.`);
        break;
      case "startup": add("Roulage", `${S}, ${C}, request taxi.`, `${S}, ${C}, demande le roulage.`); break;
      case "taxi_out": add("Au point d'arrêt", `${S}, ${C}, holding point runway ${rwDep}, ready for departure.`, `${S}, ${C}, au point d'arrêt piste ${rwDep}, prêt au départ.`); break;
      case "takeoff": case "climb":
        add("Premier contact après une nouvelle fréquence", `${S}, ${C}, passing ${altSay(p.alt)}, climbing ${ex("flight level 100")}.`, `${S}, ${C}, en passant ${altSay(p.alt)}, en montée vers le niveau autorisé.`);
        break;
      case "cruise":
        add("Premier contact sur une nouvelle fréquence", `${S}, ${C}, ${altSay(p.alt)}.`, `${S}, ${C}, au niveau ${altSay(p.alt)}.`);
        if (c.todNm != null && c.dist != null && c.dist - c.todNm < 30) add("Avant le début de descente", `${S}, ${C}, request descent.`, `${S}, ${C}, demande la descente.`);
        break;
      case "descent":
        add("Premier contact avec l'approche", `${S}, ${C}, descending ${altSay(p.alt)}, ${atisL}.`, `${S}, ${C}, en descente, avec l'information.`);
        break;
      case "approach":
        if (contact.type === "TWR") add("À la tour, en finale", `${S}, ${C}, ${ifr ? `established ILS runway ${rwArr}` : `final runway ${rwArr}`}.`, `${S}, ${C}, ${ifr ? "établi sur l'ILS" : "en finale"} piste ${rwArr}.`);
        else add("Établi sur l'approche", `${S}, ${C}, established ${ex("ILS")} runway ${rwArr}.`, `${S}, ${C}, établi sur l'approche piste ${rwArr}.`);
        break;
      case "rollout": case "taxi_in":
        add("Piste dégagée", `${S}, ${C}, runway vacated, request taxi to ${ex("stand")}.`, `${S}, ${C}, piste dégagée, demande le roulage vers le parking.`);
        break;
      default: break;
    }
    out.forEach((x) => { x.station = `${contact.name} · ${contact.frequency}`; });
    return out;
  }
  // personne : autoinformation, en commençant et en finissant par le nom du terrain
  const T = (city) => `${city} traffic`;
  const pos = da && !p.on_ground ? (() => {
    const d = Math.round(gcNm(da.lat, da.lon, p.lat, p.lon));
    const i = Math.round(bearingFrom(da, p.lat, p.lon) / 45) % 8;
    return { en: `${d} miles ${CARD_EN[i]}`, fr: `${d} NM au ${CARD[i]}` };
  })() : null;
  switch (c.phase) {
    case "parked": case "startup":
      add("Avant de rouler", `${T(hereCity)}, ${C}, ${ex("at the apron")}, taxiing to runway ${rwDep}, ${hereCity}.`, `${hereCity} traffic, ${C}, je roule vers la piste ${rwDep}, ${hereCity}.`);
      break;
    case "taxi_out":
      add("Avant d'entrer sur la piste", `${T(hereCity)}, ${C}, lining up and departing runway ${rwDep}, ${ifr ? `IFR to ${arrCity}` : `VFR to ${arrCity}`}, ${hereCity}.`, `${hereCity} traffic, ${C}, je m'aligne et décolle piste ${rwDep}, vers ${arrCity}, ${hereCity}.`);
      break;
    case "takeoff": case "climb": case "cruise":
      add("En route", `Pas d'annonce obligatoire : écoute ${sit && sit.advisory ? sit.advisory.frequency : "122.800"} et réponds si un autre pilote t'appelle.`, "");
      if (c.phase === "cruise" && c.todNm != null && c.dist != null && c.dist - c.todNm < 30)
        add("Bientôt la descente", `${T(arrCity)}, ${C}, ${pos ? pos.en + ", " : ""}${altSay(p.alt)}, descending for ${ifr ? `the ${ex("ILS")}` : "the circuit"} runway ${rwArr}, ${arrCity}.`, `${arrCity} traffic, ${C}, ${pos ? pos.fr + ", " : ""}je commence la descente pour la piste ${rwArr}, ${arrCity}.`);
      break;
    case "descent":
      add("Annonce d'arrivée (vers 20 NM)", `${T(arrCity)}, ${C}, ${pos ? pos.en + ", " : ""}descending through ${altSay(p.alt)}, inbound ${ifr ? `${ex("ILS")} runway ${rwArr}` : `to join the circuit runway ${rwArr}`}, ${arrCity}.`, `${arrCity} traffic, ${C}, ${pos ? pos.fr + ", " : ""}en descente, j'arrive pour la piste ${rwArr}, ${arrCity}.`);
      break;
    case "approach":
      if (!ifr) add("Vent arrière", `${T(arrCity)}, ${C}, downwind runway ${rwArr}, ${arrCity}.`, `${arrCity} traffic, ${C}, en vent arrière piste ${rwArr}, ${arrCity}.`);
      add("En finale", `${T(arrCity)}, ${C}, ${ifr ? "on final" : "final"} runway ${rwArr}, ${arrCity}.`, `${arrCity} traffic, ${C}, en finale piste ${rwArr}, ${arrCity}.`);
      break;
    case "rollout": case "taxi_in":
      add("Piste dégagée", `${T(hereCity)}, ${C}, clear of runway ${rwArr}, taxiing to the apron, ${hereCity}.`, `${hereCity} traffic, ${C}, piste dégagée, je roule vers le parking, ${hereCity}.`);
      break;
    default: break;
  }
  out.forEach((x) => { x.station = sit && sit.advisory ? `${sit.advisory.name} · ${sit.advisory.frequency}` : "UNICOM · 122.800"; });
  return out;
}

function radioCard(c) {
  const sit = cop.sit, f = c.f;
  if (!c.p) return `<h2>Radio et réglages</h2><div class="muted">Les fréquences, le code transpondeur et les phrases à dire s'afficheront dès que le simulateur enverra la position.</div>`;
  if (!sit) return `<h2>Radio et réglages</h2><div class="muted">Recherche des contrôleurs autour de toi…</div>`;
  const cont = sit.contact, adv = sit.advisory, x = sit.transponder || {};
  const want = c.atcSqk || (cont ? null : x.code);
  const baro = f.baro != null ? (Math.abs(f.baro - 1013.2) < 0.6 ? "STD (1013 hPa · 29.92 inHg)" : `${Math.round(f.baro)} hPa · ${inHg(f.baro)} inHg`) : "–";
  const wantHpa = c.alt > c.ta + 500 ? 1013.25 : (c.arrQnh && c.dist != null && c.dist < 60 ? c.arrQnh : c.depQnh ? Math.round(c.depQnh) : null);
  const baroWant = c.alt > c.ta + 500 ? "STD" : wantHpa ? `QNH ${wantHpa}` : "QNH local";
  const baroAlt = c.alt > c.ta + 500 ? "1013 hPa = 29.92 inHg" : wantHpa ? `${wantHpa} hPa = ${inHg(wantHpa)} inHg` : "";
  const advF = adv ? adv.frequency : "122.800", advN = adv ? adv.name : "UNICOM";
  const near = (a, b) => a && b && Math.abs(parseFloat(a) - parseFloat(b)) < 0.004;
  // contrôleur facultatif : on suit ce qui est réglé sur COM 1 (contrôleur ou autoinformation)
  const onCtl = !!cont && (!sit.contact_optional || near(f.com1, cont.frequency));
  const groups = [];
  if (cont) groups.push({ kind: "ctl", tag: "Contrôleur", station: cont.name, freq: cont.frequency, items: sayNow(c, true),
    note: sit.contact_optional ? (onCtl ? "facultatif · réglé sur COM 1" : "facultatif") : "" });
  if (!cont || sit.contact_optional) groups.push({ kind: "uni", tag: "Autoinformation", station: advN, freq: advF, items: sayNow(c, false),
    note: cont ? (onCtl ? "si tu restes en autoinformation" : near(f.com1, advF) ? "réglé sur COM 1" : "") : "" });
  if (cont && sit.contact_optional && !onCtl) groups.reverse();
  const com = onCtl ? { f: cont.frequency, n: `${esc(cont.name)} <span class="muted">(${esc(cont.callsign)})</span>`, k: "on" } : { f: advF, n: esc(advN), k: "adv" };
  const sayGroup = (g, i) => {
    const items = g.items.map((s) => `<div class="say-item"><div class="lbl">${esc(s.when)}</div>
      <div class="en">${rx(s.en)} ${s.fr ? `<button class="btn mini" type="button" data-copy="${esc(plainTxt(s.en))}">Copier</button>` : ""}</div>${s.fr ? `<div class="fr">${esc(plainTxt(s.fr))}</div>` : ""}</div>`).join("")
      || `<div class="muted say-empty">Rien à annoncer pour l'instant.</div>`;
    const head = `<span class="say-tag">${g.tag}</span><b data-notr>${esc(g.station)}</b> <span class="say-freq">${esc(g.freq)}</span>${g.note ? ` <span class="say-note">${g.note}</span>` : ""}`;
    return i === 0 ? `<div class="say-group ${g.kind}"><div class="say-head">${head}</div>${items}</div>`
      : `<details class="say-group ${g.kind} alt" ${cop.sayAlt ? "open" : ""}><summary class="say-head">${head}<span class="say-more">voir les phrases</span></summary>${items}</details>`;
  };
  const R = flyRules(), manual = !!store.get("flyRulesManual");
  return `<h2>Radio et réglages <span class="muted">· maintenant</span>
      <span class="rules-pick" title="${manual ? "Choisi à la main" : "Choisi automatiquement (vol préparé ou type d'avion)"}">${["VFR", "IFR"].map((r) => `<button type="button" data-rules="${r}" class="${r === R ? "on" : ""}">${r}</button>`).join("")}</span></h2>
    <div class="fly-sub">Réglages</div>
    <div class="set-grid">
      <div class="set ${com.k} ${!sit.contact_optional && f.com1 && !near(f.com1, com.f) ? "bad" : ""}"><span>COM 1</span><b>${esc(com.f)}</b>
        <small>${com.n}${f.com1 ? ` · réglée : ${esc(f.com1)}` : ""}${sit.contact_optional ? `<br>${onCtl ? `ou ${esc(advF)} ${esc(advN)}` : `contrôleur facultatif : ${esc(cont.frequency)}`}` : ""}</small></div>
      <div class="set ${c.atcSqk && f.xpdr && f.xpdr !== c.atcSqk ? "bad" : ""}"><span>Transpondeur</span><b>${esc(want || (cont ? "code ATC" : "–"))}</b>
        <small>${c.atcSqk ? "code donné par le contrôleur" : cont ? "le contrôleur te donnera un code" : "si aucun contrôleur ne t'a donné de code"} · mode ALT</small></div>
      <div class="set ${f.baro != null && baroWant.startsWith("STD") !== (Math.abs((f.baro || 0) - 1013.2) < 0.6) ? "bad" : ""}"><span>Altimètre</span><b>${esc(baroWant)}</b><small>${baroAlt ? `<b class="inhg">${esc(baroAlt)}</b>` : ""}réglé : ${esc(baro)}</small></div>
    </div>
    <div class="set-why">${cont ? `${sit.contact_optional ? "Contrôleur joignable" : "Tu es dans la zone de"} <b>${esc(cont.name)}</b> (${esc(cont.callsign)}, à ${cont.distance_nm} NM).${sit.covering.length > 1 ? ` Autres positions : ${sit.covering.slice(1, 4).map((s) => `${esc(s.callsign)} ${esc(s.frequency)}`).join(", ")}.` : ""}${sit.contact_optional ? `<br>${esc(sit.optional_why || "")}` : ""}`
      : `${esc(adv ? adv.why : "")} ${esc(x.why || "")}${sit.optional ? `<br><span class="muted">Facultatif en l'air : ${esc(sit.optional.name)} ${esc(sit.optional.frequency)}.</span>` : ""}`}</div>
    ${sit.airspace && (sit.airspace.available || sit.airspace.why) ? `<div class="fly-sub">Espace aérien</div>${airspaceNow(sit.airspace)}` : ""}
    <div class="fly-sub">À dire maintenant</div>
    <div class="say-now">${groups.map(sayGroup).join("")}</div>
    <div class="muted" style="font-size:11.5px;margin-top:6px">Les mots surlignés sont des exemples à remplacer (lettre ATIS, poste…). Urgences : ${(x.emergency || []).map(([k, v]) => `<b>${k}</b> ${v}`).join(" · ")}.</div>`;
}

/* espace aérien où se trouve l'avion, le prochain droit devant, et le réglage radio à prévoir */
function airspaceNow(a) {
  if (!a) return "";
  if (!a.available) return a.why ? `<div class="muted" style="font-size:12px;margin:6px 0"><span>Espace aérien :</span> <span>${esc(a.why)}</span></div>` : "";
  const cur = a.current, nx = a.next, sp = cur.space, r = a.radio || {};
  const special = (cur.special || []).map((x) => `<br><span class="as-sp">⚠ <span>Dans</span> <span>${esc(x.name)}</span> (<span>${esc(x.limits)}</span>)</span>`).join("");
  const title = sp ? `<span data-notr>${esc(sp.name)}</span> · <span>classe ${cur.cls}</span>` : `<span>Espace non contrôlé · classe G</span>`;
  return `<div class="as-now"><span class="as-badge ${cur.cls}">${cur.cls}</span><div>
      <b>${title}</b>${sp ? ` <span class="muted">(<span>${esc(sp.limits)}</span>)</span>` : ""}
      <small><span>${esc(cur.advice.text)}</span></small>${special}
      ${nx ? `<small style="margin-top:4px"><span>Ensuite, dans ${fmtNum(nx.in_nm)} NM (≈ ${fmtNum(Math.max(1, Math.round(nx.in_min)))} min) :</span>
        <span class="as-badge ${nx.cls}" style="height:18px;min-width:18px;font-size:11px">${nx.cls}</span>
        <b>${nx.space ? `<span data-notr>${esc(nx.space.name)}</span> (<span>${esc(nx.space.limits)}</span>)` : "<span>sortie vers la classe G</span>"}</b><br><span>${esc(nx.advice.text)}</span></small>` : ""}
      ${r.frequency ? `<small style="margin-top:4px"><span>Radio à prévoir :</span> <b>${esc(r.frequency)}</b> <span data-notr>${esc(r.name || "")}</span>${r.squawk ? ` · <span>transpondeur ${esc(r.squawk)} si aucun code donné</span>` : ""}<br><span>${esc(r.why || "")}</span></small>` : ""}
    </div></div>`;
}

/* ------------------------------------------------------------------ carte de situation (relief) */
function initFlyMap() {
  if (cop.map) { cop.map.remove(); cop.map = null; }
  const m = L.map("fly-map", { zoomControl: true, worldCopyJump: true, attributionControl: true }).setView([46.5, 2.5], 6);
  setupBasemap(m, { control: true, storeKey: "flyBase", def: "relief" });
  airspaceOverlay(m, { storeKey: "airspaceFly" });
  cop.map = m;
  cop.mapLayer = L.layerGroup().addTo(m);
  cop.aptLayer = L.layerGroup().addTo(m);
  cop.follow = true;
  cop.track = [];
  cop.trackLine = L.polyline([], { color: COLORS.cyan, weight: 3, opacity: 0.9 }).addTo(m);
  m.on("dragstart", () => { cop.follow = false; $$("#fly-zoom button").forEach((b) => b.classList.toggle("on", false)); });
  setTimeout(() => m.invalidateSize(), 200);
}

function flyZoom(z) {
  const m = cop.map, p = cop.st && cop.st.position;
  if (!m) return;
  $$("#fly-zoom button").forEach((b) => b.classList.toggle("on", b.dataset.z === z));
  cop.follow = z === "plane";
  const apt = (code) => (cop.sit && cop.sit.airports || []).find((a) => a.code === code) || (code === copDest() ? cop.destApt : null);
  if (z === "plane" && p) m.setView([p.lat, p.lon], Math.max(m.getZoom(), p.on_ground ? 14 : 10));
  if (z === "arr" || z === "dep") {
    const a = apt(z === "arr" ? copDest() : flyDep());
    if (a) m.setView([a.lat, a.lon], 14); else toast(z === "arr" ? "Indique la destination en haut." : "Départ inconnu : prépare le vol dans Planifier.");
  }
  if (z === "all") {
    const pts = [...cop.track.map((x) => [x[0], x[1]]), ...(cop.routePts || [])];
    if (p) pts.push([p.lat, p.lon]);
    if (pts.length > 1) m.fitBounds(L.latLngBounds(pts).pad(0.1));
  }
}

const SURF_FR = { ASP: "asphalte", ASPH: "asphalte", CON: "béton", CONC: "béton", GRS: "herbe", GRASS: "herbe", TURF: "gazon", GRE: "herbe", GRV: "gravier", GRAVEL: "gravier",
  DIRT: "terre", DRT: "terre", SAND: "sable", WATER: "eau", SNOW: "neige", ICE: "glace", CLAY: "argile", COP: "enrobé", PEM: "enrobé", BIT: "bitume", MAT: "plaques", PSP: "plaques métalliques", UNK: "inconnu" };
const surfFr = (s) => { const k = String(s || "").toUpperCase().replace(/[^A-Z]/g, " ").trim().split(" ")[0]; return SURF_FR[k] || (s ? s.toLowerCase() : "revêtement inconnu"); };

function flyAircraft() {
  return (typeof plan !== "undefined" && plan && plan.data && plan.data.aircraft) || cop.ofpAircraft || null;
}

/** Une piste convient-elle à l'avion ? niveau : ok / warn / bad, avec les raisons. */
function runwayFit(rw, ac) {
  const why = [];
  let lvl = "ok";
  const need = ac && ac.runway_ft;
  if (need && rw.length_ft && rw.length_ft < need) { lvl = rw.length_ft < need * 0.8 ? "bad" : "warn"; why.push(`courte : ${fmtNum(rw.length_ft)} ft pour ~${fmtNum(need)} ft conseillés`); }
  if (!rw.hard) {
    const hardNeeded = ac && (ac.hard || ["ligne", "affaires", "regional", "militaire"].includes(ac.cat));
    if (hardNeeded) { lvl = "bad"; why.push(`non revêtue (${surfFr(rw.surface)}) : interdite pour cet avion`); }
    else { if (lvl === "ok") lvl = "warn"; why.push(`non revêtue (${surfFr(rw.surface)}) : plus de distance au décollage, attention aux bosses`); }
  }
  if (rw.width_ft && rw.width_ft < (ac && ["ligne", "militaire"].includes(ac.cat) ? 100 : 40)) { if (lvl === "ok") lvl = "warn"; why.push(`étroite : ${rw.width_ft} ft de large`); }
  const h = new Date().getHours();
  if (!rw.lighted && (h >= 18 || h < 8)) { if (lvl === "ok") lvl = "warn"; why.push("pas de balisage lumineux (dangereux de nuit)"); }
  return { lvl, why };
}

function updateFlyMap(c) {
  const m = cop.map;
  if (!m) return;
  const p = c.p, sit = cop.sit, ac = flyAircraft();
  // trajectoire volée
  if (p) {
    const last = cop.track[cop.track.length - 1];
    if (!last || gcNm(last[0], last[1], p.lat, p.lon) > 0.15) { cop.track.push([p.lat, p.lon]); cop.track = cop.track.slice(-2000); cop.trackLine.setLatLngs(cop.track); }
    const icon = L.divIcon({ className: "", html: `<div class="plane-ico" style="transform:translate(-50%,-50%) rotate(${(p.hdg || 0) - 45}deg)">✈</div>`, iconSize: [0, 0] });
    if (!cop.plane) cop.plane = L.marker([p.lat, p.lon], { icon, zIndexOffset: 1000 }).addTo(m);
    else { cop.plane.setLatLng([p.lat, p.lon]); cop.plane.setIcon(icon); }
    cop.plane.bindTooltip(`${fmtAltFt(p.alt)} · ${p.gs} kt sol · cap ${hdg3(p.hdg)}°`);
    if (cop.follow) {
      // zoom adapté à la phase : pistes au sol, terrain en approche, vue large en croisière
      const z = { parked: 15, startup: 15, taxi_out: 15, taxi_in: 15, shutdown: 15, rollout: 14, takeoff: 12, approach: 11, climb: 9, descent: 9, cruise: 8 }[c.phase] || 10;
      if (!cop.followed || c.phase !== cop.zoomPhase) { m.setView([p.lat, p.lon], z); cop.followed = true; cop.zoomPhase = c.phase; }
      else m.panTo([p.lat, p.lon], { animate: true, duration: 0.5 });
    }
  }
  // route prévue
  const r = typeof plan !== "undefined" && plan && plan.data;
  const wps = r ? r.options[plan.choice].waypoints : (cop.ofp && cop.ofp.waypoints) || null;
  const key = wps ? wps.map((w) => w.ident).join(",") : "";
  if (key !== cop.routeKey) {
    cop.routeKey = key;
    if (cop.routeLine) cop.routeLine.remove();
    cop.routePts = wps ? unwrapPts(wps.map((w) => [w.lat, w.lon])) : [];
    if (wps) cop.routeLine = L.polyline(cop.routePts, { color: COLORS.amber, weight: 2.5, dashArray: "8 6", opacity: 0.9 }).bindTooltip("Route prévue").addTo(m);
  }
  // terrains et pistes autour (mis à jour avec la situation)
  if (sit && sit !== cop.drawnSit) {
    cop.drawnSit = sit;
    cop.aptLayer.clearLayers();
    for (const a of sit.airports || []) {
      for (const rw of a.runways || []) {
        const poly = runwayPolygon(rw);
        if (!poly) continue;
        const fit = runwayFit(rw, ac);
        const col = { ok: "#4ade80", warn: "#f5b041", bad: "#f87171" }[fit.lvl];
        L.polygon(poly, { color: col, weight: 2, fillColor: rw.hard ? "#2b2f36" : "#5b7a3a", fillOpacity: 0.95 })
          .bindTooltip(`<b>${esc(a.code)} · piste ${esc(rw.id)}</b><br>${fmtNum(rw.length_ft)} × ${fmtNum(rw.width_ft)} ft · ${esc(surfFr(rw.surface))}${rw.lighted ? " · balisée" : ""}${fit.why.length ? `<br>⚠ ${fit.why.map(esc).join("<br>⚠ ")}` : "<br>✓ convient à l'avion"}`).addTo(cop.aptLayer);
        rw.ends.forEach((e) => {
          if (e.lat == null) return;
          const q = movePt(e.lat, e.lon, e.heading + 180, 0.08);
          L.marker(q, { icon: L.divIcon({ className: "", html: `<span class="rw-label">${esc(e.ident)}</span>`, iconSize: [0, 0] }), interactive: false }).addTo(cop.aptLayer);
        });
      }
      for (const cr of a.closed_runways || []) {
        const [e1, e2] = cr.ends;
        L.polyline([[e1.lat, e1.lon], [e2.lat, e2.lon]], { color: "#f87171", weight: 5, opacity: 0.8, dashArray: "4 6" })
          .bindTooltip(`${esc(a.code)} · piste ${esc(cr.id)} FERMÉE`).addTo(cop.aptLayer);
      }
      L.marker([a.lat, a.lon], { icon: L.divIcon({ className: "", html: `<span class="apt-tag">${esc(a.code)}</span>`, iconSize: [0, 0] }) })
        .bindTooltip(`${esc(a.name)} · ${a.distance_nm} NM`).addTo(cop.aptLayer);
    }
  }
}

function runwayReport(c) {
  const sit = cop.sit, ac = flyAircraft();
  if (!sit || !sit.airports || !sit.airports.length) return "";
  const dest = copDest();
  const low = c.p && (c.p.on_ground || (c.f.agl ?? 99999) < 5000 || ["takeoff", "approach"].includes(c.phase));
  const focus = sit.airports.filter((a) => a.code === dest || (low && sit.nearest && a.code === sit.nearest.code && a.distance_nm < 15)).slice(0, 2);
  if (!focus.length) return "";
  return focus.map((a) => {
    const rws = (a.runways || []).map((rw) => ({ rw, fit: runwayFit(rw, ac) }));
    const bad = rws.filter((x) => x.fit.lvl !== "ok");
    return `<div class="rwy-rep"><b>${esc(a.code)}</b> <span class="muted">${esc(a.name)} · ${a.distance_nm} NM</span>
      <ul>${rws.map(({ rw, fit }) => `<li class="${fit.lvl}"><span class="dot"></span>Piste ${esc(rw.id)} · ${fmtNum(rw.length_ft)} ft · ${esc(surfFr(rw.surface))}${fit.why.length ? ` — ${esc(fit.why.join(" ; "))}` : " — convient"}</li>`).join("")}
      ${(a.closed_runways || []).map((cr) => `<li class="bad"><span class="dot"></span>Piste ${esc(cr.id)} fermée</li>`).join("")}</ul>
      ${!ac ? '<div class="muted" style="font-size:11.5px">Prépare le vol dans Planifier (ou charge ton plan SimBrief) pour juger les pistes selon ton avion.</div>' : bad.length ? "" : ""}</div>`;
  }).join("");
}

function justLanded(c) {
  const l = cop.landings && cop.landings[0];
  if (!l || !["rollout", "taxi_in", "shutdown"].includes(c.phase)) return null;
  const now = c.st && (c.st.sim_ts || c.st.last) ? (c.st.sim_ts || c.st.last) : Date.now() / 1000;
  return now - l.ts < 1200 ? l : null;
}

async function renderLandingList() {
  const el = $("#fly-landings");
  if (!el) return;
  if (!cop.landings || Date.now() - cop.landingsAt > 20000) {
    cop.landingsAt = Date.now();
    try { cop.landings = (await api("/api/landings?limit=8")).items; } catch { cop.landings = []; }
  }
  const l = cop.landings || [];
  if (!$("#fly-landings")) return;
  const avg = l.length ? Math.round(l.reduce((a, x) => a + x.score, 0) / l.length) : null;
  $("#fly-landings").innerHTML = `<h2>Mes derniers atterrissages${avg != null ? ` <span class="muted">· moyenne ${avg}/100</span>` : ""}</h2>
    ${l.length ? `<ul class="land-list">${l.map((x) => `<li><span class="sc ${scoreClass(x.score)}">${x.score}</span><span><b>${esc(x.airport || "?")}${x.runway ? ` · piste ${esc(x.runway)}` : ""}</b><small>${new Date(x.ts * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short" })} · ${x.vs_fpm != null ? `${Math.round(x.vs_fpm)} ft/min` : "?"} · ${esc(x.verdict)}${x.estimated ? " (estimé)" : ""}</small></span></li>`).join("")}</ul>`
      : '<div class="muted">Chaque atterrissage sera noté ici : taux de descente au toucher, axe, distance du seuil.</div>'}`;
}

/* ------------------------------------------------------------------ planchette : plein écran, écran allumé */
async function toggleKneeboard() {
  const on = !document.fullscreenElement;
  try {
    if (on) await document.documentElement.requestFullscreen();
    else await document.exitFullscreen();
  } catch {}
  document.body.classList.toggle("kneeboard", on);
  try {
    if (on && navigator.wakeLock) cop.wake = await navigator.wakeLock.request("screen");
    else if (cop.wake) { cop.wake.release(); cop.wake = null; }
  } catch {}
}
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement) document.body.classList.remove("kneeboard"); });

/* ------------------------------------------------------------------ note d'atterrissage (fiche d'un vol) */
const scoreClass = (s) => s >= 85 ? "good" : s >= 65 ? "ok" : s >= 40 ? "meh" : "bad";

function runwaySvg(l) {
  // piste vue de dessus : seuil à gauche, zone d'aboutissement, point de toucher
  const W = 320, H = 70, len = Math.max(6000, (l.along_ft || 0) + 1500);
  const x = (ft) => 20 + ft / len * (W - 40);
  const y = (off) => H / 2 + Math.max(-28, Math.min(28, (off || 0) / 75 * 22));
  return `<svg viewBox="0 0 ${W} ${H}" class="rwy-svg" role="img" aria-label="Point de toucher sur la piste">
    <rect x="${x(0)}" y="${H / 2 - 22}" width="${x(len) - x(0)}" height="44" rx="2" fill="#2b3446"/>
    <line x1="${x(0)}" x2="${x(len)}" y1="${H / 2}" y2="${H / 2}" stroke="#cbd5e1" stroke-width="1" stroke-dasharray="8 7"/>
    <rect x="${x(0)}" y="${H / 2 - 22}" width="3" height="44" fill="#e2e8f0"/>
    <rect x="${x(1000)}" y="${H / 2 - 16}" width="${x(1150) - x(1000)}" height="8" fill="#e2e8f0"/><rect x="${x(1000)}" y="${H / 2 + 8}" width="${x(1150) - x(1000)}" height="8" fill="#e2e8f0"/>
    <rect x="${x(500)}" y="${H / 2 - 21}" width="${x(2000) - x(500)}" height="42" fill="rgba(74,222,128,.10)" stroke="rgba(74,222,128,.35)" stroke-dasharray="3 3"/>
    ${l.along_ft != null ? `<circle cx="${x(Math.max(-500, l.along_ft))}" cy="${y(-(l.offset_ft || 0))}" r="6" fill="${COLORS.amber}" stroke="#111" stroke-width="1.5"/>` : ""}
    <text x="${x(0)}" y="${H - 2}" fill="#8a99b8" font-size="10">seuil</text>
    <text x="${x(1250)}" y="${H - 2}" fill="#8a99b8" font-size="10" text-anchor="middle">zone idéale</text>
  </svg>`;
}

function landingCard(l, title = "Atterrissage") {
  const ring = `<div class="score-ring ${scoreClass(l.score)}" style="--p:${l.score}"><b>${l.score}</b><small>/100</small></div>`;
  return `<div class="card landing">
    <h2>${title}${l.airport ? ` · ${esc(l.airport)}${l.runway ? ` piste ${esc(l.runway)}` : ""}` : ""}</h2>
    <div class="land-top">${ring}
      <div class="land-facts">
        <div><span>Toucher</span><b>${l.vs_fpm != null ? `${Math.round(l.vs_fpm)} ft/min` : "–"}</b><small>${esc(l.verdict)}${l.estimated ? " · estimé (mets à jour le pont)" : ""}</small></div>
        <div><span>Accélération</span><b>${l.g != null ? `${String(l.g).replace(".", DEC)} G` : "–"}</b><small>${l.bounces ? `${l.bounces} rebond(s)` : "sans rebond"}</small></div>
        <div><span>Axe</span><b>${l.offset_ft != null ? `${Math.round(Math.abs(l.offset_ft))} ft` : "–"}</b><small>${l.offset_ft != null ? (Math.abs(l.offset_ft) < 5 ? "pile dans l'axe" : l.offset_ft > 0 ? "à droite" : "à gauche") : ""}</small></div>
        <div><span>Après le seuil</span><b>${l.along_ft != null ? `${fmtNum(Math.round(l.along_ft))} ft` : "–"}</b><small>${l.along_ft != null ? `${fmtNum(Math.round(l.along_ft * 0.3048))} m` : ""}</small></div>
      </div>
    </div>
    ${l.along_ft != null ? runwaySvg(l) : ""}
    ${l.notes && l.notes.length ? `<ul class="land-notes">${l.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : `<div class="muted" style="font-size:13px">Bel atterrissage. Rien à corriger.</div>`}
  </div>`;
}

function renderLandingBlock(f) {
  const el = $("#landing-block");
  if (!el) return;
  const ls = f.landings || [];
  el.innerHTML = ls.map((l, i) => landingCard(l, ls.length > 1 ? `Atterrissage ${i + 1}` : "Note d'atterrissage")).join("");
}

/* ------------------------------------------------------------------ vérifier ma configuration (Réglages) */
function ensureDiagCard() {
  const view = $("#set-col-b") || $("#view-settings .settings") || $("#view-settings");
  if (!view || $("#diag-card")) return;
  const card = document.createElement("div");
  card.className = "card";
  card.id = "diag-card";
  card.innerHTML = `<h2>Vérifier ma configuration</h2>
    <p class="muted" style="margin-top:0">Teste chaque lien : comptes, accès Internet, pont du PC, données de navigation, écoute ATC, sauvegardes.</p>
    <button class="btn primary" type="button" id="diag-run">▶ Lancer la vérification</button>
    <div id="diag-out"></div>
    <h3 style="margin:18px 0 6px">Journal du pont</h3>
    <div id="diag-log" class="muted">–</div>
    <h3 style="margin:18px 0 6px">Sauvegardes</h3>
    <p class="muted" style="margin:0 0 8px;font-size:13px">Une copie de la base est faite chaque jour dans le dossier <span class="mono">data/sauvegardes</span> (les 14 dernières sont gardées).</p>
    <div id="diag-bk"></div>
    <button class="btn" type="button" id="bk-now">Sauvegarder maintenant</button>
    <h3 style="margin:18px 0 6px">Version</h3>
    <div id="diag-ver" class="ver-line muted">–</div>`;
  view.appendChild(card);
  showVersionLine();
  $("#diag-run").onclick = runDiag;
  $("#bk-now").onclick = async () => { try { const r = await api("/api/backups", { method: "POST" }); toast(`Sauvegarde ${r.name} faite.`); } catch (e) { toast(e.message); } loadDiagSide(); };
  loadDiagSide();
}

/* version installée, liée au tag du même nom sur GitHub, et signalement de bug pré-rempli */
async function showVersionLine() {
  const el = $("#diag-ver");
  if (!el) return;
  let st;
  try { st = await api("/api/status"); } catch { return; }
  const repo = st.repo || "Lubrifiax/msfs-vatsim-logbook";
  const v = st.version || "?";
  const body = window.LANG === "en"
    ? `Version: ${v}\nBrowser: ${navigator.userAgent}\nLanguage: en\n\nWhat happens:\n\nWhat I expected:\n\nSteps to reproduce:\n`
    : `Version : ${v}\nNavigateur : ${navigator.userAgent}\nLangue : fr\n\nCe qui se passe :\n\nCe que j'attendais :\n\nÉtapes pour reproduire :\n`;
  el.innerHTML = `<b class="mono">v${esc(v)}</b>
    · <a href="https://github.com/${repo}/blob/main/CHANGELOG.md#${encodeURIComponent(v.replace(/\./g, ""))}" target="_blank" rel="noopener">Notes de version</a>
    · <a href="https://github.com/${repo}/blob/main/CHANGELOG.md" target="_blank" rel="noopener">Historique</a>
    · <a href="https://github.com/${repo}/issues/new?body=${encodeURIComponent(body)}" target="_blank" rel="noopener">Signaler un problème</a>`;
}

async function loadDiagSide() {
  try {
    const lg = (await api("/api/logs")).items;
    $("#diag-log").innerHTML = lg.length
      ? `<div class="log-box">${lg.slice(0, 40).map((l) => `<div class="${l.level}"><span class="mono">${new Date(l.ts * 1000).toLocaleString(LOCALE, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</span> <b>${esc(l.source)}</b> ${esc(l.msg)}</div>`).join("")}</div>
         <div class="row" style="margin-top:8px"><button class="btn mini" type="button" id="log-copy">Copier le journal</button><button class="btn mini" type="button" id="log-clear">Vider</button></div>`
      : "Aucun message : le pont n'a signalé aucun problème.";
    const cp = $("#log-copy");
    if (cp) cp.onclick = async () => {
      const ok = await copyText(lg.map((l) => `${new Date(l.ts * 1000).toISOString()} [${l.source}] ${l.level}: ${l.msg}`).join("\n"));
      if (ok) toast("Journal copié."); else { selectElement($(".log-box")); toast("Journal sélectionné : appuie sur Ctrl+C."); }
    };
    const cl = $("#log-clear");
    if (cl) cl.onclick = async () => { await api("/api/logs", { method: "DELETE" }); loadDiagSide(); };
  } catch {}
  try {
    const bk = (await api("/api/backups")).items;
    $("#diag-bk").innerHTML = bk.length ? `<ul class="bk-list">${bk.slice(0, 5).map((b) => `<li><a href="/api/backups/${encodeURIComponent(b.name)}">${esc(b.name)}</a> <span class="muted">${fmtNum(Math.round(b.size / 1024))} Ko</span></li>`).join("")}</ul>` : '<div class="muted" style="margin-bottom:8px">Pas encore de sauvegarde.</div>';
  } catch {}
}

async function runDiag() {
  const out = $("#diag-out");
  out.innerHTML = '<div class="muted" style="margin:12px 0">Vérification en cours… (quelques secondes)</div>';
  let r;
  try { r = await api("/api/diagnostic"); } catch (e) { out.innerHTML = `<div class="tip">${esc(e.message)}</div>`; return; }
  const groups = [...new Set(r.checks.map((c) => c.group))];
  const bad = r.checks.filter((c) => c.ok === false).length;
  out.innerHTML = `<div class="diag-sum ${bad ? "bad" : "good"}">${bad ? `${bad} point(s) à corriger` : "Tout est en ordre ✓"} <span class="muted">· version ${esc(r.version)} · base ${String(r.db_mb).replace(".", DEC)} Mo</span></div>
    ${groups.map((g) => `<div class="diag-group"><h4>${esc(g)}</h4>${r.checks.filter((c) => c.group === g).map((c) => `
      <div class="diag ${c.ok === true ? "ok" : c.ok === false ? "bad" : "warn"}"><span class="st">${c.ok === true ? "✓" : c.ok === false ? "✗" : "–"}</span>
        <div><b>${esc(c.label)}</b><small>${esc(c.detail)}</small>${c.fix ? `<em>${esc(c.fix)}</em>` : ""}</div></div>`).join("")}</div>`).join("")}`;
  loadDiagSide();
}

/* ------------------------------------------------------------------ branchements */
VIEW_HOOKS.fly = async () => {
  ensureFlyView();
  if (cop.map) setTimeout(() => cop.map.invalidateSize(), 150);
  if (cop.ofp === undefined) {
    cop.ofp = null;
    try { cop.ofp = await api("/api/ofps/latest"); } catch {}
    if (cop.ofp && cop.ofp.aircraft_icao) {
      try { cop.ofpAircraft = ((await api("/api/aircraft")).aircraft || []).find((x) => (x.icao || "").toUpperCase() === cop.ofp.aircraft_icao.toUpperCase()) || null; } catch {}
    }
  }
  cop.liveAt = 0;
  if (cop.ofpDest === undefined) {          // par défaut : destination du dernier plan SimBrief
    cop.ofpDest = null;
    try { const o = await api("/api/ofps/latest"); cop.ofpDest = o && o.dest || null; } catch {}
  }
  copTick();
};
VIEW_HOOKS.settings = () => ensureDiagCard();
ensureFlyView();

// phrases de l'autre station (contrôleur facultatif) : garde l'état ouvert/fermé entre deux rafraîchissements
document.addEventListener("toggle", (e) => {
  if (e.target.matches && e.target.matches("details.say-group.alt")) cop.sayAlt = e.target.open;
}, true);

// choix VFR / IFR dans la carte radio
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-rules]");
  if (!b) return;
  store.set("flyRulesManual", b.dataset.rules);
  cop.sitAt = 0;                        // nouvelle demande de situation avec la bonne règle
  if (typeof renderFly === "function") renderFly();
});
