"use strict";
/* Carnet de vol – fiche radio : ce que tu dis, ce que le contrôleur répond, ce que tu répètes. */

const TELEPHONY = {
  AFR: "Air France", EZY: "Easy", EJU: "Alpine", EZS: "Topswiss", BAW: "Speedbird", DLH: "Lufthansa", KLM: "KLM", UAE: "Emirates",
  RYR: "Ryanair", IBE: "Iberia", TAP: "Air Portugal", SWR: "Swiss", AUA: "Austrian", AAL: "American", DAL: "Delta", UAL: "United",
  QFA: "Qantas", JAL: "Japan Air", ANA: "All Nippon", SAA: "Springbok", TVF: "France Soleil", HOP: "Air Hop", VLG: "Vueling",
  AEA: "Europa", ITY: "Itarrow", SAS: "Scandinavian", FIN: "Finnair", THY: "Turkish", QTR: "Qatari", ETD: "Etihad", ACA: "Air Canada",
  CPA: "Cathay", SIA: "Singapore", KAL: "Korean Air", CCA: "Air China", WZZ: "Wizz Air", TRA: "Transavia", BEL: "Beeline",
  CFG: "Condor", EWG: "Eurowings", ICE: "Iceair", LOT: "Lot", AZA: "Alitalia", CRL: "Corsair", AIB: "Airbus", FDX: "Fedex", UPS: "UPS",
};
const PHON = { A: "Alpha", B: "Bravo", C: "Charlie", D: "Delta", E: "Echo", F: "Foxtrot", G: "Golf", H: "Hotel", I: "India", J: "Juliett",
  K: "Kilo", L: "Lima", M: "Mike", N: "November", O: "Oscar", P: "Papa", Q: "Quebec", R: "Romeo", S: "Sierra", T: "Tango", U: "Uniform",
  V: "Victor", W: "Whiskey", X: "X-ray", Y: "Yankee", Z: "Zulu" };
const ex = (t) => `⟦${t}⟧`;                        // valeur d'exemple : écoute la vraie
const rx = (s) => esc(s).replace(/⟦(.*?)⟧/g, `<mark class="ex" title="${typeof tr === "function" ? tr("Exemple : le contrôleur te donnera la vraie valeur") : "Exemple : le contrôleur te donnera la vraie valeur"}">$1</mark>`);
const plainTxt = (s) => s.replace(/[⟦⟧]/g, "");

const RADIO_NAMES = { LFPG: "De Gaulle", LFPO: "Orly", LFPB: "Le Bourget", LFLL: "Lyon", LFML: "Marseille", LFMN: "Nice", LFBO: "Toulouse",
  LFBD: "Bordeaux", LFRS: "Nantes", LFSB: "Basel", LFST: "Strasbourg", LFLC: "Clermont", LFMT: "Montpellier", LFKJ: "Ajaccio", LFKB: "Bastia",
  LFRB: "Brest", LFQQ: "Lille", LFMD: "Cannes", EGLL: "Heathrow", EGKK: "Gatwick", EGSS: "Stansted", EHAM: "Schiphol", EBBR: "Brussels",
  LSGG: "Geneva", LSZH: "Zurich", LEBL: "Barcelona", LEMD: "Madrid", LIRF: "Roma", LIMC: "Malpensa", EDDM: "Munich", KJFK: "Kennedy",
  KLAX: "Los Angeles", KSFO: "San Francisco" };
function cityOf(a) {
  if (a && RADIO_NAMES[a.code]) return RADIO_NAMES[a.code];
  const raw = (a && (a.city || a.name)) || (a && a.code) || "";
  return raw.split(/[\/(,-]/)[0].trim();
}

function callsignInfo(cs) {
  const c = (cs || "").toUpperCase().replace(/\s+/g, "");
  const m = c.match(/^([A-Z]{3})(\d+[A-Z]{0,2})$/);
  if (m && TELEPHONY[m[1]]) return { full: `${TELEPHONY[m[1]]} ${m[2]}`, short: `${TELEPHONY[m[1]]} ${m[2]}`, airline: true };
  const reg = c.replace("-", "");
  if (/^[A-Z][A-Z0-9]{3,5}$/.test(reg)) {
    const say = (s) => s.split("").map((x) => PHON[x] || x).join(" ");
    const short = `${reg[0]}-${reg.slice(-2)}`;
    return { full: c.includes("-") ? c : `${reg[0]}-${reg.slice(1)}`, short, sayFull: say(reg), sayShort: say(reg[0] + reg.slice(-2)), airline: false };
  }
  return { full: c || "TON INDICATIF", short: c || "TON INDICATIF", airline: !!m };
}

const T = {
  EN: { DEL: "Delivery", GND: "Ground", TWR: "Tower", APP: "Approach", DEP: "Departure", CTR: "Control", UNICOM: "Traffic" },
  FR: { DEL: "Prévol", GND: "Sol", TWR: "Tour", APP: "Approche", DEP: "Départ", CTR: "Contrôle", UNICOM: "Traffic" },
};
const ORDER = ["DEL", "GND", "TWR", "APP", "CTR"];

// Station qui répond : la position demandée si elle est en ligne, sinon la première au-dessus (sur VATSIM, la position
// supérieure assure les services des positions fermées), sinon UNICOM.
function stationFor(apt, online, wanted, lang) {
  const city = cityOf(apt);
  const st = (online && online.stations) || [];
  const idx = ORDER.indexOf(wanted === "DEP" ? "APP" : wanted);
  const last = wanted === "CTR" ? ORDER.length : ORDER.indexOf("APP") + 1;   // un centre ne couvre pas forcément ce terrain
  for (let i = idx; i < last; i++) {
    const hit = ORDER[i] === "CTR" ? (online && online.centres || [])[0] : st.find((s) => s.type === ORDER[i]);
    if (hit) {
      const kind = ORDER[i] === "APP" && wanted === "DEP" ? "DEP" : ORDER[i];
      return { name: ORDER[i] === "CTR" ? `${hit.callsign.split("_")[0]} ${T[lang].CTR}` : `${city} ${T[lang][kind]}`,
        freq: hit.frequency, online: true, callsign: hit.callsign, covering: ORDER[i] !== (wanted === "DEP" ? "APP" : wanted) };
    }
  }
  return { name: wanted === "CTR" ? T[lang].CTR : `${city} ${T[lang][wanted]}`, freq: null, online: false };
}

function atisOf(online) {
  const a = online && online.atis && online.atis[0];
  return a ? { letter: a.code ? PHON[a.code.toUpperCase()] || a.code : null, code: a.code, freq: a.frequency, text: a.text, runways: a.runways } : null;
}

function windTxtLang(w, lang) {
  if (!w || w.wspd == null) return ex(lang === "EN" ? "wind 250 degrees, 10 knots" : "vent 250 degrés, 10 nœuds");
  if (w.variable || w.wdir == null) return lang === "EN" ? `wind variable, ${w.wspd} knots` : `vent variable, ${w.wspd} nœuds`;
  const d = String(w.wdir).padStart(3, "0");
  return lang === "EN" ? `wind ${d} degrees, ${w.wspd} knots` : `vent ${d} degrés, ${w.wspd} nœuds`;
}

function flTxt(alt, lang) {
  if (alt >= 6000 && alt % 1000 === 0 || alt >= 10000) {
    const n = String(Math.round(alt / 100)).padStart(3, "0");
    return lang === "EN" ? `flight level ${n}` : `niveau ${Number(n)}`;
  }
  return lang === "EN" ? `altitude ${fmtNum(alt)} feet` : `altitude ${fmtNum(alt)} pieds`;
}

function buildRadio(ctx) {
  const { lang, rules, cs, ac, dep, arr, onD, onA } = ctx;
  const EN = lang === "EN";
  const C = cs.full, Cs = cs.short;
  const atD = atisOf(onD), atA = atisOf(onA);
  const letD = atD && atD.letter ? atD.letter : ex(EN ? "Alpha" : "Alpha");
  const letA = atA && atA.letter ? atA.letter : ex("Bravo");
  const rwD = dep.rwy || ex("27"), rwA = arr.rwy || ex("04");
  const qnhA = arr.qnh ? String(Math.round(arr.qnh)) : ex("1013");
  const qnhD = dep.qnh ? String(Math.round(dep.qnh)) : ex("1013");
  const cityD = cityOf(dep.apt), cityA = cityOf(arr.apt);
  const type = ac.name.replace(/\s*\(.*\)/, "");
  const sid = ctx.sid || null, star = ctx.star || null, app = ctx.approach || null;
  const cruise = flTxt(ctx.cruise || 10000, lang);
  const st = (apt, on, k) => stationFor(apt, on, k, lang);
  const nobodyD = !(onD && onD.stations.length);
  const nobodyA = !(onA && onA.stations.length);
  const P = [];
  const add = (o) => P.push(o);

  add({ title: EN ? "Before anything: listen to the ATIS" : "Avant tout : écoute l'ATIS", fr: "Avant de parler, écoute l'ATIS",
    station: atD ? { name: `ATIS ${dep.apt.code}`, freq: atD.freq, online: true } : { name: `ATIS ${dep.apt.code}`, freq: null, online: false },
    tip: atD ? `ATIS en ligne : information ${atD.code}${atD.runways.length ? `, piste ${atD.runways.join(", ")}` : ""}. Note la lettre, la piste en service et le QNH : tu les annonces au premier contact. Texte : ${atD.text.slice(0, 260)}${atD.text.length > 260 ? "…" : ""}`
      : "L'ATIS est un message enregistré (météo, piste en service, QNH) identifié par une lettre. S'il n'y en a pas sur VATSIM, utilise le METAR du carnet et dis simplement que tu as la météo." });

  if (rules === "IFR") {
    const sD = st(dep.apt, onD, "DEL");
    add({ title: EN ? "1 · IFR clearance" : "1 · Clairance IFR", station: sD,
      me: EN ? `${sD.name}, ${C}, good ${ex("morning")}, ${type} at stand ${ex("A12")}, information ${letD}, request IFR clearance to ${cityA}.`
        : `${sD.name}, ${C}, bonjour, ${type} au poste ${ex("A12")}, information ${letD}, demandons la clairance IFR pour ${cityA}.`,
      atc: EN ? `${C}, cleared to ${cityA} via ${sid || ex("OPAL7A")} departure, runway ${rwD}, climb ${ex("flight level 60")}, squawk ${ex("4521")}.`
        : `${C}, autorisé ${cityA} via le départ ${sid || ex("OPAL7A")}, piste ${rwD}, montée ${ex("niveau 60")}, transpondeur ${ex("4521")}.`,
      rb: EN ? `Cleared to ${cityA} via ${sid || ex("OPAL7A")} departure, runway ${rwD}, climb ${ex("flight level 60")}, squawk ${ex("4521")}, ${C}.`
        : `Autorisé ${cityA} via ${sid || ex("OPAL7A")}, piste ${rwD}, montée ${ex("niveau 60")}, transpondeur ${ex("4521")}, ${C}.`,
      tip: "La clairance est l'autorisation de faire ton vol IFR. Répète tout : destination, SID, piste, altitude, code transpondeur. Écris le code transpondeur et affiche-le tout de suite dans l'avion." });
    const sG = st(dep.apt, onD, "GND");
    add({ title: EN ? "2 · Pushback and start-up" : "2 · Repoussage et mise en route", station: sG,
      me: EN ? `${sG.name}, ${C}, stand ${ex("A12")}, request pushback and start-up.` : `${sG.name}, ${C}, poste ${ex("A12")}, demandons repoussage et mise en route.`,
      atc: EN ? `${C}, pushback and start-up approved, facing ${ex("east")}.` : `${C}, repoussage et mise en route approuvés, face à ${ex("l'est")}.`,
      rb: EN ? `Pushback and start-up approved, facing ${ex("east")}, ${C}.` : `Repoussage et mise en route approuvés, face à ${ex("l'est")}, ${C}.`,
      tip: "Si tu es sur un parking où l'on sort tout seul (petit avion), demande simplement la mise en route." });
    add({ title: EN ? "3 · Taxi" : "3 · Roulage", station: sG,
      me: EN ? `${C}, request taxi.` : `${C}, demandons le roulage.`,
      atc: EN ? `${C}, taxi to holding point runway ${rwD} via ${ex("A, B")}.` : `${C}, roulez point d'arrêt piste ${rwD} via ${ex("A, B")}.`,
      rb: EN ? `Taxi to holding point runway ${rwD} via ${ex("A, B")}, ${C}.` : `Point d'arrêt piste ${rwD} via ${ex("A, B")}, ${C}.`,
      tip: "Ne traverse jamais une piste sans autorisation et arrête-toi au point d'arrêt (les barres jaunes au sol). Les noms des taxiways sont sur la carte de l'aéroport." });
    const sT = st(dep.apt, onD, "TWR");
    add({ title: EN ? "4 · Take-off" : "4 · Décollage", station: sT,
      me: EN ? `${sT.name}, ${C}, holding point runway ${rwD}, ready for departure.` : `${sT.name}, ${C}, point d'arrêt piste ${rwD}, prêt au départ.`,
      atc: EN ? `${C}, ${windTxtLang(dep.wind, lang)}, runway ${rwD}, cleared for take-off.` : `${C}, ${windTxtLang(dep.wind, lang)}, piste ${rwD}, autorisé décollage.`,
      rb: EN ? `Runway ${rwD}, cleared for take-off, ${C}.` : `Piste ${rwD}, autorisé décollage, ${C}.`,
      tip: "« Line up and wait » (« alignez-vous et attendez ») veut dire : entre sur la piste mais ne décolle pas encore. Ne décolle qu'après « cleared for take-off »." });
    const sDep = st(dep.apt, onD, "DEP");
    add({ title: EN ? "5 · After take-off: departure" : "5 · Après le décollage : départ", station: sDep,
      me: EN ? `${sDep.name}, ${C}, passing ${ex("2,000 feet")}, climbing ${ex("flight level 60")}, ${sid || ex("OPAL7A")} departure.`
        : `${sDep.name}, ${C}, passant ${ex("2 000 pieds")}, en montée ${ex("niveau 60")}, départ ${sid || ex("OPAL7A")}.`,
      atc: EN ? `${C}, radar contact, climb ${ex("flight level 240")}.` : `${C}, contact radar, montez ${ex("niveau 240")}.`,
      rb: EN ? `Climb ${ex("flight level 240")}, ${C}.` : `Montons ${ex("niveau 240")}, ${C}.`,
      tip: "La tour te dit « contact Departure + fréquence » après le décollage : répète la fréquence, change-la, puis appelle avec ton altitude actuelle et celle autorisée." });
    const sC = st(dep.apt, onD, "CTR");
    add({ title: EN ? "6 · En route" : "6 · En croisière", station: sC,
      me: EN ? `${sC.name}, ${C}, ${ex("flight level 240")}, climbing ${cruise}.` : `${sC.name}, ${C}, ${ex("niveau 240")}, en montée ${cruise}.`,
      atc: EN ? `${C}, identified, climb ${cruise}.` : `${C}, identifié, montez ${cruise}.`,
      rb: EN ? `Climb ${cruise}, ${C}.` : `Montons ${cruise}, ${C}.`,
      extra: { atc: EN ? `${C}, contact ${ex("Marseille Control")} ${ex("127.2")}.` : `${C}, contactez ${ex("Marseille Contrôle")} ${ex("127,2")}.`,
        rb: EN ? `${ex("127.2")}, ${C}.` : `${ex("127,2")}, ${C}.` },
      tip: "À chaque changement de secteur, répète la fréquence, change-la et appelle le nouveau contrôleur avec ton niveau. Pense à demander la descente si on ne te l'a pas donnée vers 30 NM par 10 000 ft à perdre." });
    const sCA = st(arr.apt, onA, "CTR");
    add({ title: EN ? "7 · Descent and arrival" : "7 · Descente et arrivée", station: sCA,
      me: EN ? `${C}, request descent.` : `${C}, demandons la descente.`,
      atc: EN ? `${C}, descend ${ex("flight level 110")}, ${star || ex("MTL1A")} arrival, runway ${rwA}.` : `${C}, descendez ${ex("niveau 110")}, arrivée ${star || ex("MTL1A")}, piste ${rwA}.`,
      rb: EN ? `Descend ${ex("flight level 110")}, ${star || ex("MTL1A")} arrival, runway ${rwA}, ${C}.` : `Descendons ${ex("niveau 110")}, arrivée ${star || ex("MTL1A")}, piste ${rwA}, ${C}.`,
      tip: `Avant de descendre, écoute l'ATIS de ${arr.apt.code}${atA ? ` (en ligne : information ${atA.code}${atA.runways.length ? `, piste ${atA.runways.join(", ")}` : ""})` : ""} et prépare l'approche (${app || "ILS"}) dans le FMS.` });
    const sA = st(arr.apt, onA, "APP");
    add({ title: EN ? "8 · Approach" : "8 · Approche", station: sA,
      me: EN ? `${sA.name}, ${C}, descending ${ex("flight level 110")}, information ${letA}.` : `${sA.name}, ${C}, en descente ${ex("niveau 110")}, information ${letA}.`,
      atc: EN ? `${C}, expect ${app || "ILS"} runway ${rwA}, descend altitude ${ex("4,000 feet")}, QNH ${qnhA}.` : `${C}, prévoyez ${app || "ILS"} piste ${rwA}, descendez altitude ${ex("4 000 pieds")}, QNH ${qnhA}.`,
      rb: EN ? `Descend altitude ${ex("4,000 feet")}, QNH ${qnhA}, expect ${app || "ILS"} runway ${rwA}, ${C}.` : `Descendons altitude ${ex("4 000 pieds")}, QNH ${qnhA}, ${app || "ILS"} piste ${rwA}, ${C}.`,
      extra: { atc: EN ? `${C}, turn left heading ${ex("060")}, cleared ${app || "ILS"} runway ${rwA}, report established.` : `${C}, virez à gauche cap ${ex("060")}, autorisé ${app || "ILS"} piste ${rwA}, rappelez établi.`,
        rb: EN ? `Left heading ${ex("060")}, cleared ${app || "ILS"} runway ${rwA}, wilco, ${C}.` : `Gauche cap ${ex("060")}, autorisé ${app || "ILS"} piste ${rwA}, on rappelle, ${C}.` },
      tip: "Dès qu'on te donne une « altitude » (et plus un « niveau »), règle l'altimètre sur le QNH. « Wilco » veut dire « compris, je le ferai »." });
    const sTA = st(arr.apt, onA, "TWR");
    add({ title: EN ? "9 · Landing" : "9 · Atterrissage", station: sTA,
      me: EN ? `${sTA.name}, ${C}, established ${app || "ILS"} runway ${rwA}.` : `${sTA.name}, ${C}, établi ${app || "ILS"} piste ${rwA}.`,
      atc: EN ? `${C}, ${windTxtLang(arr.wind, lang)}, runway ${rwA}, cleared to land.` : `${C}, ${windTxtLang(arr.wind, lang)}, piste ${rwA}, autorisé atterrissage.`,
      rb: EN ? `Runway ${rwA}, cleared to land, ${C}.` : `Piste ${rwA}, autorisé atterrissage, ${C}.`,
      tip: "Sans « cleared to land » au plus tard vers 1 NM de la piste, rappelle la tour ; si tu n'as toujours rien, remets les gaz (« going around »)." });
    const sGA = st(arr.apt, onA, "GND");
    add({ title: EN ? "10 · Taxi to the gate" : "10 · Roulage au parking", station: sGA,
      me: EN ? `${sGA.name}, ${C}, runway vacated via ${ex("B2")}.` : `${sGA.name}, ${C}, piste dégagée par ${ex("B2")}.`,
      atc: EN ? `${C}, taxi to stand ${ex("12")} via ${ex("B, C")}.` : `${C}, roulez au poste ${ex("12")} via ${ex("B, C")}.`,
      rb: EN ? `Taxi to stand ${ex("12")} via ${ex("B, C")}, ${C}.` : `Poste ${ex("12")} via ${ex("B, C")}, ${C}.`,
      tip: "Une fois au parking et moteurs coupés, tu peux te déconnecter de VATSIM." });
  } else {
    // ---------------------------------------------------------------- VFR
    const sG = st(dep.apt, onD, "GND");
    add({ title: EN ? "1 · Start-up and taxi" : "1 · Mise en route et roulage", station: sG,
      me: EN ? `${sG.name}, ${C}, good ${ex("morning")}, ${type} at ${ex("the general aviation apron")}, information ${letD}, VFR to ${cityA}, request taxi.`
        : `${sG.name}, ${C}, bonjour, ${type} au ${ex("parking aviation générale")}, information ${letD}, vol VFR à destination de ${cityA}, demandons le roulage.`,
      atc: EN ? `${Cs}, taxi to holding point runway ${rwD}, QNH ${qnhD}.` : `${Cs}, roulez point d'arrêt piste ${rwD}, QNH ${qnhD}.`,
      rb: EN ? `Holding point runway ${rwD}, QNH ${qnhD}, ${Cs}.` : `Point d'arrêt piste ${rwD}, QNH ${qnhD}, ${Cs}.`,
      tip: "Au premier contact on donne l'indicatif complet ; ensuite le contrôleur l'abrège (F-BC) et tu fais pareil. Fais tes essais moteur au point d'arrêt avant d'annoncer « prêt »." });
    const sT = st(dep.apt, onD, "TWR");
    add({ title: EN ? "2 · Take-off" : "2 · Décollage", station: sT,
      me: EN ? `${Cs}, holding point runway ${rwD}, ready for departure.` : `${Cs}, point d'arrêt piste ${rwD}, prêt au départ.`,
      atc: EN ? `${Cs}, ${windTxtLang(dep.wind, lang)}, runway ${rwD}, cleared for take-off, report leaving the zone via ${ex("November")}.`
        : `${Cs}, ${windTxtLang(dep.wind, lang)}, piste ${rwD}, autorisé décollage, rappelez sortie par ${ex("November")}.`,
      rb: EN ? `Runway ${rwD}, cleared for take-off, wilco ${ex("November")}, ${Cs}.` : `Piste ${rwD}, autorisé décollage, on rappellera ${ex("November")}, ${Cs}.`,
      tip: "Les points d'entrée et de sortie (N, S, E, W…) sont sur la carte VAC du terrain." });
    add({ title: EN ? "3 · Leaving the zone" : "3 · Sortie de zone", station: sT,
      me: EN ? `${Cs}, ${ex("November")}, ${ex("2,500 feet")}.` : `${Cs}, ${ex("November")}, ${ex("2 500 pieds")}.`,
      atc: EN ? `${Cs}, leaving frequency approved, goodbye.` : `${Cs}, quittez la fréquence, au revoir.`,
      rb: EN ? `Leaving frequency, goodbye, ${Cs}.` : `On quitte, au revoir, ${Cs}.`,
      tip: "Ensuite, en VFR, tu peux contacter un service d'information de vol, ou simplement écouter la fréquence du secteur traversé." });
    const sTA = st(arr.apt, onA, "TWR");
    add({ title: EN ? "4 · Arrival call" : "4 · Appel d'arrivée", station: sTA,
      me: EN ? `${sTA.name}, ${C}, good ${ex("afternoon")}, ${type}, ${ex("10 NM north-west")}, ${ex("2,500 feet")}, information ${letA}, for landing.`
        : `${sTA.name}, ${C}, bonjour, ${type}, ${ex("10 NM au nord-ouest")}, ${ex("2 500 pieds")}, information ${letA}, pour atterrissage.`,
      atc: EN ? `${Cs}, join left-hand downwind runway ${rwA}, QNH ${qnhA}, report downwind.` : `${Cs}, rappelez vent arrière main gauche piste ${rwA}, QNH ${qnhA}.`,
      rb: EN ? `Join left-hand downwind runway ${rwA}, QNH ${qnhA}, wilco, ${Cs}.` : `Vent arrière main gauche piste ${rwA}, QNH ${qnhA}, on rappellera, ${Cs}.`,
      tip: "Appelle 10 à 15 NM avant le terrain. Le contrôleur te fera rejoindre le tour de piste : ouvre la vue « Pistes et tour de piste » pour voir le circuit.", apt: arr.apt.code, rw: arr.rwy });
    add({ title: EN ? "5 · Downwind" : "5 · Vent arrière", station: sTA,
      me: EN ? `${Cs}, left-hand downwind runway ${rwA}.` : `${Cs}, vent arrière main gauche piste ${rwA}.`,
      atc: EN ? `${Cs}, number ${ex("one")}, report final.` : `${Cs}, numéro ${ex("1")}, rappelez en finale.`,
      rb: EN ? `Number ${ex("one")}, wilco, ${Cs}.` : `Numéro ${ex("1")}, on rappellera en finale, ${Cs}.`,
      tip: "« Numéro 2 » veut dire qu'un avion est devant toi : cherche-le et suis-le." });
    add({ title: EN ? "6 · Final" : "6 · Finale", station: sTA,
      me: EN ? `${Cs}, final runway ${rwA}.` : `${Cs}, en finale piste ${rwA}.`,
      atc: EN ? `${Cs}, ${windTxtLang(arr.wind, lang)}, runway ${rwA}, cleared to land.` : `${Cs}, ${windTxtLang(arr.wind, lang)}, piste ${rwA}, autorisé atterrissage.`,
      rb: EN ? `Runway ${rwA}, cleared to land, ${Cs}.` : `Piste ${rwA}, autorisé atterrissage, ${Cs}.`,
      tip: "Sans autorisation d'atterrir, remets les gaz et refais un tour de piste." });
    add({ title: EN ? "7 · Runway vacated" : "7 · Piste dégagée", station: st(arr.apt, onA, "GND"),
      me: EN ? `${Cs}, runway vacated.` : `${Cs}, piste dégagée.`,
      atc: EN ? `${Cs}, taxi to ${ex("the general aviation apron")}.` : `${Cs}, roulez au ${ex("parking aviation générale")}.`,
      rb: EN ? `Taxi to ${ex("the apron")}, ${Cs}.` : `Parking, ${Cs}.` });
  }

  // terrain sans contrôleur : autoinformation sur UNICOM
  if (nobodyD || nobodyA) {
    const where = [nobodyD ? dep.apt.code : null, nobodyA ? arr.apt.code : null].filter(Boolean).join(" et ");
    const tc = (city) => `${city} traffic`;
    add({ title: "Sans contrôleur : autoinformation sur UNICOM 122.800", station: { name: "UNICOM", freq: "122.800", online: true },
      tip: `Aucun contrôleur d'aéroport n'est en ligne pour ${where}. Si un centre en ligne couvre la zone (regarde sa zone sur la carte VATSIM), appelle-le ; sinon, annonce tes intentions sur UNICOM 122.800, en anglais, en commençant et en finissant par le nom du terrain. Personne ne te répond : c'est pour informer les autres pilotes.`,
      list: rules === "IFR" ? [
        `${tc(cityD)}, ${C}, pushing back from stand ${ex("A12")}, ${cityD}.`,
        `${tc(cityD)}, ${C}, taxiing to runway ${rwD}, ${cityD}.`,
        `${tc(cityD)}, ${C}, departing runway ${rwD}, ${sid || "straight out"}, ${cityD}.`,
        `${tc(cityA)}, ${C}, ${ex("15 miles")} ${ex("north-west")}, ${app || "ILS"} runway ${rwA}, ${cityA}.`,
        `${tc(cityA)}, ${C}, final runway ${rwA}, ${cityA}.`,
        `${tc(cityA)}, ${C}, clear of runway ${rwA}, ${cityA}.`,
      ] : [
        `${tc(cityD)}, ${C}, taxiing to runway ${rwD}, ${cityD}.`,
        `${tc(cityD)}, ${C}, departing runway ${rwD}, ${ex("to the north")}, ${cityD}.`,
        `${tc(cityA)}, ${C}, ${ex("10 miles")} ${ex("north-west")}, ${ex("2,500 feet")}, joining left-hand downwind runway ${rwA}, ${cityA}.`,
        `${tc(cityA)}, ${C}, left-hand downwind runway ${rwA}, ${cityA}.`,
        `${tc(cityA)}, ${C}, left base runway ${rwA}, ${cityA}.`,
        `${tc(cityA)}, ${C}, final runway ${rwA}, ${cityA}.`,
        `${tc(cityA)}, ${C}, clear of runway ${rwA}, ${cityA}.`,
      ] });
  }
  return P;
}

function sayBox(kind, label, text) {
  return `<div class="say ${kind}"><small>${label}</small><span data-notr>${rx(text)}</span><button class="cp" type="button" data-copy="${esc(plainTxt(text))}">Copier</button></div>`;
}

let radioState = null;
async function openRadio() {
  if (!plan) { toast("Prépare d'abord un vol dans Planifier."); return; }
  const r = plan.data, opt = r.options[plan.choice];
  const air = (pf().airline.value || "").trim().toUpperCase();
  const cs = store.get("callsign") || (air ? `${air}${Math.floor(100 + Math.random() * 899)}` : "F-HCDV");
  radioState = { lang: store.get("radioLang") || (r.rules === "VFR" ? "FR" : "EN"), cs, online: null };
  $("#radio-modal").hidden = false;
  renderRadio();
  try {
    radioState.online = (await api(`/api/vatsim/atc?ids=${r.departure.code},${r.arrival.code}`)).airports;
  } catch { radioState.online = {}; radioState.offline = true; }
  renderRadio();
}

function renderRadio() {
  const r = plan.data, opt = r.options[plan.choice], s = radioState;
  const on = s.online || {};
  const onD = on[r.departure.code], onA = on[r.arrival.code];
  const wD = r.weather && r.weather.departure, wA = r.weather && r.weather.arrival;
  const appSel = r.procedures && r.procedures.arrival ? (plan.approach || (r.procedures.arrival.approach || {}).name) : null;
  const ctx = {
    lang: s.lang, rules: r.rules, cs: callsignInfo(s.cs), ac: r.aircraft,
    dep: { apt: r.departure, rwy: chosenRunway("departure") || r.dep_rwy, qnh: wD && wD.metar && wD.metar.qnh, wind: wD && wD.conditions },
    arr: { apt: r.arrival, rwy: chosenRunway("arrival") || r.arr_rwy, qnh: wA && wA.metar && wA.metar.qnh, wind: wA && wA.conditions },
    onD, onA, sid: opt.sid, star: opt.star, approach: appSel, cruise: opt.cruise_alt,
  };
  const phases = buildRadio(ctx);
  if (typeof shareFlightContext === "function") shareFlightContext({ ...ctx, csRaw: s.cs }, opt, phases);
  const onlineBox = (apt, o) => {
    if (!s.online) return `<div class="wx"><b>${esc(apt.code)}</b><div class="muted" style="font-size:12px">Recherche des contrôleurs VATSIM…</div></div>`;
    if (s.offline) return `<div class="wx"><b>${esc(apt.code)}</b><div class="muted" style="font-size:12px">Flux VATSIM indisponible : les fréquences sont à vérifier sur la carte.</div></div>`;
    const st = (o && o.stations) || [], at = (o && o.atis) || [], ce = (o && o.centres) || [];
    return `<div class="wx"><div class="wx-top"><b>${esc(apt.code)}</b><span class="muted" style="font-size:12px">${st.length + ce.length ? "en ligne sur VATSIM" : "personne en ligne"}</span></div>
      ${at.map((a) => `<div class="st-line"><span>ATIS ${a.code ? `<b>${esc(a.code)}</b>` : ""}${a.runways.length ? ` · piste ${esc(a.runways.join(", "))}` : ""}</span><span class="f">${esc(a.frequency || "")}</span></div>`).join("")}
      ${st.map((x) => `<div class="st-line"><span>${esc(x.callsign)}</span><span class="f">${esc(x.frequency)}</span></div>`).join("")}
      ${ce.length ? `<div class="muted" style="font-size:11px;margin-top:4px">Centres en ligne dans la région (vérifie s'ils couvrent ce terrain) :</div>` : ""}
      ${ce.slice(0, 3).map((x) => `<div class="st-line"><span>${esc(x.callsign)}</span><span class="f">${esc(x.frequency)}</span></div>`).join("")}
      ${!st.length && !ce.length ? '<div class="st-line"><span>UNICOM (autoinformation)</span><span class="f">122.800</span></div>' : ""}</div>`;
  };
  const stn = (x) => x ? `<span class="stn">${esc(x.name)}<br>${x.freq ? `<span class="f">${esc(x.freq)}</span>${x.covering ? " (couvre la position)" : ""}` : '<span class="off">hors ligne</span>'}</span>` : "";
  $("#radio-body").innerHTML = `
    <h2>Fiche radio · ${esc(r.departure.code)} → ${esc(r.arrival.code)}</h2>
    <div class="muted">${esc(r.aircraft.name)} · ${r.rules} · ${opt.sid ? `SID ${esc(opt.sid)} · ` : ""}${opt.star ? `STAR ${esc(opt.star)} · ` : ""}pistes ${esc(ctx.dep.rwy || "?")} → ${esc(ctx.arr.rwy || "?")}</div>
    <div class="radio-tools">
      <div class="field"><label>Ton indicatif</label><input type="text" id="radio-cs" class="mono up" value="${esc(s.cs)}" placeholder="AFR123 ou F-HABC"></div>
      <div class="field"><label>Langue</label><div class="seg-row" style="width:220px">
        <button type="button" data-lang="EN" class="${s.lang === "EN" ? "on" : ""}">English</button><button type="button" data-lang="FR" class="${s.lang === "FR" ? "on" : ""}">Français</button></div></div>
      <button class="btn" type="button" id="radio-print">Imprimer</button>
      <button class="btn" type="button" id="radio-refresh">↻ Contrôleurs en ligne</button>
      <button class="btn" type="button" id="radio-listen">🎧 Écoute ATC</button>
    </div>
    <div class="muted" style="font-size:12px;margin-bottom:10px">Indicatif radio : <b style="color:var(--text)">${esc(ctx.cs.full)}</b>${ctx.cs.sayFull ? ` (« ${esc(ctx.cs.sayFull)} »)` : ""}${ctx.cs.short !== ctx.cs.full ? ` · forme courte après le premier contact : <b style="color:var(--text)">${esc(ctx.cs.short)}</b>${ctx.cs.sayShort ? ` (« ${esc(ctx.cs.sayShort)} »)` : ""}` : ""}.
      Les chiffres se disent un par un (piste 27L = « two seven left », 9 = « niner »). En anglais partout sur VATSIM ; le français est accepté sur les terrains français.</div>
    <div class="online">${onlineBox(r.departure, onD)}${onlineBox(r.arrival, onA)}</div>
    ${typeof airspaceBlock === "function" ? airspaceBlock(opt.airspaces).replace("Espaces aériens traversés", "Espaces aériens traversés · réglages radio à prévoir") : ""}
    <div class="radio-legend"><span><mark class="ex">en violet</mark> = exemple : écoute la vraie valeur donnée par le contrôleur</span><span>🟧 toi</span><span>🟦 contrôleur</span><span>🟩 ta collation (ce que tu répètes)</span></div>
    ${phases.map((p, i) => `<details class="phase" ${i < 2 ? "open" : ""}><summary><b>${esc(p.title)}</b>${stn(p.station)}</summary><div class="inner">
      ${p.me ? sayBox("me", "Toi", p.me) : ""}${p.atc ? sayBox("atc", "Contrôleur (exemple)", p.atc) : ""}${p.rb ? sayBox("rb", "Ta collation", p.rb) : ""}
      ${p.extra ? sayBox("atc", "Ensuite, par exemple", p.extra.atc) + sayBox("rb", "Ta collation", p.extra.rb) : ""}
      ${p.list ? p.list.map((t) => sayBox("me", "Annonce", t)).join("") : ""}
      ${p.tip ? `<div class="tip">💡 ${esc(p.tip)}</div>` : ""}
      ${p.apt ? `<div><button class="btn mini" type="button" data-apt="${esc(p.apt)}" data-aptrw="${esc(p.rw || "")}">✈ Voir les pistes et le tour de piste</button> <button class="btn mini" type="button" data-taxi="${esc(p.apt)}" data-taxirw="${esc(p.rw || "")}">🛞 Plan de roulage</button></div>` : ""}
    </div></details>`).join("")}
    <div class="tip">Rappel : sur VATSIM, c'est toi qui parles au contrôleur (le code de conduite n'autorise que la parole non modifiée). Si tu ne comprends pas, dis simplement « say again » ou demande en texte : les contrôleurs sont des bénévoles et aident volontiers les débutants. Pense à indiquer /R/ (réception voix seulement) ou /T/ (texte) dans ton plan de vol si tu n'es pas à l'aise.</div>`;
  $("#radio-cs").addEventListener("change", (e) => { s.cs = e.target.value.trim().toUpperCase(); store.set("callsign", s.cs); renderRadio(); });
  $$("#radio-body [data-lang]").forEach((b) => b.addEventListener("click", () => { s.lang = b.dataset.lang; store.set("radioLang", s.lang); renderRadio(); }));
  $("#radio-print").addEventListener("click", () => { $$("#radio-body details").forEach((d) => { d.open = true; }); try { window.print(); } catch { toast("Impression indisponible ici."); } });
  $("#radio-listen").addEventListener("click", () => { $("#radio-modal").hidden = true; if (typeof toggleListen === "function") toggleListen(true); });
  $("#radio-refresh").addEventListener("click", async () => {
    try { s.online = (await api(`/api/vatsim/atc?ids=${r.departure.code},${r.arrival.code}`)).airports; s.offline = false; } catch { s.offline = true; }
    renderRadio();
  });
}

document.addEventListener("click", async (e) => {
  const c = e.target.closest && e.target.closest("[data-copy]");
  if (c) { toast(await copyText(c.dataset.copy) ? "Copié" : "Copie bloquée par le navigateur : sélectionne le texte puis Ctrl+C."); return; }
  if (e.target.closest && e.target.closest("[data-radio]")) openRadio();
});
$("#radio-close").addEventListener("click", () => { $("#radio-modal").hidden = true; });
$("#radio-modal").addEventListener("click", (e) => { if (e.target.id === "radio-modal") $("#radio-modal").hidden = true; });
