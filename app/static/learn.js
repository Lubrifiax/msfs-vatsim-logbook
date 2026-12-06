"use strict";
/* Carnet de vol – apprendre : parcours débutant, entraînement radio (hors VATSIM), où voler maintenant. */

/* ------------------------------------------------------------------ outils */
const pick = (a) => a[Math.floor(Math.random() * a.length)];
const rnd = (a, b) => a + Math.floor(Math.random() * (b - a + 1));
const learnStore = {
  get: () => { try { return JSON.parse(store.get("learn") || "{}"); } catch { return {}; } },
  set: (v) => store.set("learn", JSON.stringify(v)),
};

/* ------------------------------------------------------------------ parcours */
const MISSIONS = [
  { id: "first", title: "Premier vol dans le carnet", why: "Le point de départ : un vol volé et enregistré.",
    how: "Lance le pont, fais un vol dans le simulateur : il apparaît seul dans le journal.", test: (d) => [d.fl.length, 1] },
  { id: "circuit", title: "Un tour de piste", why: "La base du pilotage : décoller, faire le circuit rectangulaire autour de la piste, se poser.",
    how: "Planifier › un aéroport › « Pistes et tour de piste » montre le circuit pas à pas. Décolle et reviens te poser au même terrain.",
    test: (d) => [d.fl.filter((f) => f.dep && f.dep === f.arr && (f.duration_s || 0) < 45 * 60).length, 1] },
  { id: "soft", title: "Un atterrissage doux", why: "Un toucher sous 200 ft/min, dans l'axe, au bon endroit.",
    how: "Stabilise la finale (vitesse et pente constantes), vise les grands rectangles blancs, réduis les gaz et cabre doucement vers 20 ft.",
    test: (d) => [d.ld.filter((l) => l.score >= 80).length, 1] },
  { id: "vfr", title: "Une navigation à vue", why: "Aller d'un terrain à un autre, entre 30 et 200 NM, en VFR.",
    how: "Planifier › choisis un petit avion et « VFR » : l'appli propose des destinations et la météo.",
    test: (d) => [d.fl.filter((f) => f.dep && f.arr && f.dep !== f.arr && (f.distance_nm || 0) >= 30 && (f.distance_nm || 0) <= 200).length, 1] },
  { id: "radio", title: "20 exercices de radio réussis", why: "Comprendre et répéter les consignes avant de parler sur VATSIM.",
    how: "Plus bas sur cette page : écoute le contrôleur et tape ta collation.",
    test: (d) => [d.lr.ok || 0, 20] },
  { id: "ifr", title: "Un vol IFR préparé avec SimBrief", why: "Plan de vol complet, SID, croisière, STAR et approche.",
    how: "Planifier › un trajet précis › « Route officielle dans SimBrief », puis charge le plan dans le simulateur.",
    test: (d) => [d.fl.filter((f) => f.ofp_id).length, 1] },
  { id: "vatsim", title: "Premier vol sur VATSIM", why: "Voler avec de vrais contrôleurs.",
    how: "Choisis un terrain où l'ATC est en ligne (Planifier › « Où voler maintenant ? »), ouvre la fiche radio et l'écoute ATC.",
    test: (d) => [d.fl.filter((f) => f.kind === "vatsim" || f.session_id).length, 1] },
  { id: "steady", title: "3 bons atterrissages d'affilée", why: "La régularité : la marque d'un pilote qui maîtrise sa finale.",
    how: "Note sur 100 dans la fiche de chaque vol. Vise 75 ou plus trois fois de suite.",
    test: (d) => { let best = 0, cur = 0; [...d.ld].reverse().forEach((l) => { cur = l.score >= 75 ? cur + 1 : 0; best = Math.max(best, cur); }); return [best, 3]; } },
  { id: "ten", title: "10 atterrissages", why: "Le geste devient naturel.", how: "Les tours de piste comptent !", test: (d) => [Math.max(d.ld.length, d.fl.length), 10] },
  { id: "hours", title: "10 heures de vol", why: "De l'expérience, tout simplement.", how: "Toutes les heures du carnet comptent.",
    test: (d) => [Math.floor(d.fl.reduce((a, f) => a + (f.duration_s || 0), 0) / 3600), 10] },
  { id: "airports", title: "5 aéroports différents", why: "Chaque terrain apprend quelque chose : pistes, relief, procédures.",
    how: "Planifier propose en priorité des terrains que tu n'as pas encore visités.",
    test: (d) => [new Set(d.fl.flatMap((f) => [f.dep, f.arr]).filter(Boolean)).size, 5] },
  { id: "long", title: "Un vol de plus de 1 000 NM", why: "Gérer le carburant, la croisière et la fatigue.",
    how: "Un avion de ligne, un plan SimBrief, et la vue « En vol » pour les rappels.",
    test: (d) => [d.fl.filter((f) => (f.distance_nm || 0) >= 1000).length, 1] },
];

async function renderPath() {
  const el = $("#learn-path");
  let fl = [], ld = [];
  try { fl = (await api("/api/flights")).filter((f) => f.counted); } catch {}
  try { ld = (await api("/api/landings?limit=200")).items; } catch {}
  const d = { fl, ld, lr: learnStore.get() };
  const rows = MISSIONS.map((m) => { const [v, goal] = m.test(d); return { ...m, v: Math.min(v, goal), goal, done: v >= goal }; });
  const n = rows.filter((r) => r.done).length;
  const next = rows.find((r) => !r.done);
  el.innerHTML = `<div class="path-head"><div class="score-ring good" style="--p:${Math.round(n / rows.length * 100)}"><b>${n}</b><small>/${rows.length}</small></div>
      <div><b>${n === rows.length ? "Parcours terminé, bravo !" : `Prochaine étape : ${esc(next.title)}`}</b><div class="muted" style="font-size:13px">${n === rows.length ? "Tu peux viser le premier grade pilote VATSIM (voir plus bas)." : esc(next.how)}</div></div></div>
    <ol class="missions">${rows.map((r) => `<li class="${r.done ? "done" : r === next ? "next" : ""}">
      <span class="mk">${r.done ? "✓" : ""}</span>
      <div><b>${esc(r.title)}</b><small>${esc(r.why)}</small>${!r.done ? `<em>${esc(r.how)}</em>` : ""}
        ${r.goal > 1 ? `<div class="bar"><i style="width:${r.v / r.goal * 100}%"></i></div><small>${r.v} / ${r.goal}</small>` : ""}</div></li>`).join("")}</ol>`;
}

/* ------------------------------------------------------------------ entraînement radio */
const SID_NAMES = ["OPALE 1A", "LANVI 5B", "ERIXU 3H", "MOKIP 2D", "NURMO 7A"];
const WPTS = ["MOKIP", "LUSAR", "BALSI", "ADEKA", "GIPNO", "RESMI", "VEDUS"];
const STATIONS = ["Paris Control", "Marseille Control", "Reims Control", "Brest Control", "de Gaulle Departure", "Nice Approach", "Lyon Tower"];
const freq = () => { const k = rnd(0, 759) * 0.025 + 118; return k.toFixed(3).replace(/0$/, "").replace(/0$/, ""); };
const sqk = () => Array.from({ length: 4 }, () => rnd(0, 7)).join("");
const rwy = () => `${String(rnd(1, 36)).padStart(2, "0")}${pick(["", "", "L", "R"])}`;
const rwSay = (r) => r.replace(/^(\d)(\d)/, "$1 $2").replace(/L$/, " left").replace(/R$/, " right");
const flv = (up) => `${rnd(up ? 8 : 6, up ? 38 : 30)}0`;

const DRILLS = [
  (cs) => `${cs}, climb flight level ${flv(true)}.`,
  (cs) => `${cs}, descend flight level ${flv(false)}.`,
  (cs) => `${cs}, turn ${pick(["left", "right"])} heading ${String(rnd(1, 36) * 10).padStart(3, "0")}.`,
  (cs) => `${cs}, squawk ${sqk()}.`,
  (cs) => `${cs}, contact ${pick(STATIONS)} ${freq()}.`,
  (cs) => `${cs}, descend altitude ${rnd(3, 7)}000 feet, QNH ${rnd(995, 1030)}.`,
  (cs) => { const r = rwy(); return `${cs}, taxi to holding point runway ${rwSay(r)} via ${pick(["Alpha", "Bravo", "Charlie", "November"])}, ${pick(["Echo", "Golf", "Kilo", "Sierra"])}.`; },
  (cs) => { const r = rwy(); return `${cs}, wind ${String(rnd(1, 36) * 10).padStart(3, "0")} degrees ${rnd(3, 18)} knots, runway ${rwSay(r)}, cleared for takeoff.`; },
  (cs) => { const r = rwy(); return `${cs}, runway ${rwSay(r)}, cleared to land, wind ${String(rnd(1, 36) * 10).padStart(3, "0")} degrees ${rnd(3, 15)} knots.`; },
  (cs) => `${cs}, proceed direct ${pick(WPTS)}.`,
  (cs) => `${cs}, reduce speed ${pick([250, 220, 210, 180, 160])} knots.`,
  (cs) => { const r = rwy(); return `${cs}, line up and wait runway ${rwSay(r)}.`; },
  (cs) => `${cs}, hold short runway ${rwSay(rwy())}.`,
  (cs) => `${cs}, cleared to ${pick(["Nice", "Lyon", "Toulouse", "Geneva", "Bordeaux"])} via ${pick(SID_NAMES)} departure, climb altitude ${rnd(4, 7)}000 feet, squawk ${sqk()}.`,
  (cs) => `${cs}, climb flight level ${flv(true)}, turn ${pick(["left", "right"])} heading ${String(rnd(1, 36) * 10).padStart(3, "0")}.`,
  (cs) => `${cs}, descend flight level ${flv(false)}, reduce speed ${pick([250, 280, 270])} knots.`,
  (cs) => `${cs}, expect ILS approach runway ${rwSay(rwy())}.`,
  (cs) => `${cs}, cleared ILS approach runway ${rwSay(rwy())}, descend altitude ${rnd(3, 5)}000 feet, QNH ${rnd(995, 1030)}.`,
];

const drill = { cur: null, level: Number(store.get("drillLevel") || 1), shown: false, result: null, rec: null };

function drillCallsign() {
  const cs = store.get("callsign") || "AFR123";
  const i = callsignInfo(cs);
  return { cs, full: i.full, short: i.short, say: i.sayFull || i.full };
}

function speak(text, rate) {
  if (!("speechSynthesis" in window)) { toast("La synthèse vocale n'est pas disponible dans ce navigateur."); return; }
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(sayEn(text).replace(/\bniner\b/g, "niner"));
  const voices = speechSynthesis.getVoices();
  const v = voices.find((x) => /en[-_]GB/i.test(x.lang)) || voices.find((x) => /^en/i.test(x.lang));
  if (v) u.voice = v;
  u.lang = v ? v.lang : "en-GB";
  u.rate = rate;
  speechSynthesis.speak(u);
}

function newDrill() {
  const c = drillCallsign();
  const n = drill.level >= 3 ? 1 : 0;
  const gens = DRILLS.filter((g, i) => drill.level >= 3 ? true : i < 14 || i === 16);
  const text = pick(gens)(c.full);
  drill.cur = { text, cs: c, extra: n };
  drill.shown = drill.level === 1;
  drill.result = null;
  renderDrill();
  setTimeout(() => speak(text, drill.level >= 3 ? 1.1 : 0.92), 150);
}

const VALUE_KEYS = ["fl", "alt", "hdg", "code", "freq", "v", "rwy", "fix", "kt", "app", "via"];
function itemKey(it) { return VALUE_KEYS.filter((k) => it[k] != null).map((k) => `${k}=${String(it[k]).toUpperCase()}`).join(" "); }

/** Mots que la reconnaissance vocale écrit mal : « niner » → nine, « Nina » → nine, « tree » → three… */
function spokenFix(t) {
  return String(t || "")
    .replace(/\b(niner|nina|nyner|niener|9er)\b/gi, "nine").replace(/\btree\b/gi, "three").replace(/\bfife\b/gi, "five")
    .replace(/\bflight ?level\b/gi, "flight level").replace(/\bF\.? ?L\.? ?(\d)/g, "flight level $1")
    .replace(/\bwill co\b/gi, "wilco").replace(/\b(\d)\s*-\s*(\d)/g, "$1 $2");
}

function gradeAnswer(answer) {
  answer = spokenFix(answer);
  const atc = parseAtc(drill.cur.text);
  const me = parseAtc(answer);
  const needs = atc.items.filter((it) => readbackPart(it, false));
  const res = needs.map((it) => {
    const mine = me.items.filter((x) => x.t === it.t || (it.t === "initial" && x.t === "climb") || (it.t === "climb" && x.t === "initial"));
    const want = itemKey(it);
    const ok = mine.some((x) => {
      if (it.t === "contact") return x.freq === it.freq;
      if (it.t === "clearance") return !it.via || (x.via || "").replace(/\s/g, "") === it.via.replace(/\s/g, "");
      if (it.t === "taxi") return x.rwy === it.rwy;
      return itemKey(x) === want || (!want && true);
    });
    // une collation peut omettre le verbe (« Marseille Control 135.125 ») : les valeurs suffisent
    const vals = VALUE_KEYS.filter((k) => it[k] != null && k !== "via").map((k) => String(k === "freq" ? it[k].replace(/0+$/, "") : it[k]).toUpperCase());
    const text = ` ${me.norm.toUpperCase().replace(/[,;]/g, " ")} `;
    const byValue = vals.length > 0 && vals.every((v) => new RegExp(`[\\s]${v.replace(".", "\\.")}(?:0*)[\\s.]`).test(text));
    return { it, ok: ok || byValue, label: explain(it)[1] };
  });
  const csOk = addressee(me.norm, drill.cur.cs.cs) === "me";
  const ok = res.every((r) => r.ok) && csOk;
  return { res, csOk, ok, answer, score: res.filter((r) => r.ok).length + (csOk ? 1 : 0) };
}

function checkAnswer(answer) {
  const g = gradeAnswer(answer);
  const { ok } = g;
  drill.result = g;
  const L = learnStore.get();
  L.done = (L.done || 0) + 1;
  if (ok) L.ok = (L.ok || 0) + 1;
  L.streak = ok ? (L.streak || 0) + 1 : 0;
  learnStore.set(L);
  drill.shown = true;
  renderDrill();
  if (ok && [1, 5, 10, 20].includes(L.ok)) renderPath();
}

function renderDrill() {
  const el = $("#learn-drill");
  if (!el) return;
  const L = learnStore.get();
  const d = drill.cur;
  const pcDictate = typeof listen !== "undefined" && listen.listener && listen.listener.online && !(listen.listener.info && listen.listener.info.demo);
  const browserDictate = !!(window.SpeechRecognition || window.webkitSpeechRecognition) && window.isSecureContext;
  const canDictate = pcDictate || browserDictate;
  const expected = d ? readback(parseAtc(d.text).items, false, d.cs.short) : "";
  el.innerHTML = `
    <div class="drill-top">
      <div class="seg" role="group" aria-label="Niveau">${[[1, "Texte + voix"], [2, "Voix seule"], [3, "Voix rapide"]].map(([n, l]) => `<button type="button" data-l="${n}" class="${drill.level === n ? "on" : ""}">${l}</button>`).join("")}</div>
      <span class="muted">${L.done ? `${L.ok || 0} réussis sur ${L.done}${L.streak > 1 ? ` · série de ${L.streak}` : ""}` : "Ton indicatif : " + esc(drillCallsign().full)}</span>
    </div>
    ${!d ? `<p class="muted">Le contrôleur te donne une consigne (voix de synthèse anglaise). Tu tapes ta collation comme tu la dirais au micro, puis l'appli corrige. C'est un exercice : rien n'est envoyé sur VATSIM.</p>
      <button class="btn primary" type="button" id="drill-start">▶ Premier message</button>`
    : `<div class="drill-atc"><button class="btn" type="button" id="drill-play" title="Réécouter">🔊 Réécouter</button>
        <div class="txt">${drill.shown ? `« ${esc(d.text)} »` : '<span class="muted">Texte masqué : écoute bien. </span><a href="#" id="drill-show">afficher</a>'}</div></div>
      <form id="drill-form" class="row">
        <input type="text" id="drill-ans" placeholder="Ta collation, ex. : climb flight level 340, ${esc(d.cs.short)}" autocomplete="off" spellcheck="false" ${drill.result ? "disabled" : ""}>
        ${canDictate && !drill.result ? `<button class="btn ${drill.dict ? "rec" : ""}" type="button" id="drill-mic" title="${pcDictate ? "Dicter avec le micro du PC (Whisper)" : "Dicter avec le navigateur"}">🎙</button>` : ""}
        ${drill.result ? '<button class="btn primary" type="button" id="drill-next">Suivant ▶</button>' : '<button class="btn primary" type="submit">Vérifier</button>'}
      </form>
      ${!drill.result ? `<div class="muted dict-hint">${drill.dict ? esc(drill.dict) : pcDictate ? "🎙 Dictée par le micro de ton PC, avec Whisper (précis, vocabulaire radio). Le résultat est corrigé tout seul."
        : browserDictate ? "🎙 Dictée par le navigateur. Pour une dictée plus précise, lance <b>ecouter_atc.bat</b> sur le PC : le carnet utilisera son micro et Whisper."
        : "Astuce : dis ta collation à voix haute avant de la taper. Pour dicter, lance <b>ecouter_atc.bat</b> sur le PC (micro du casque + Whisper)."}</div>` : ""}
      ${drill.result ? `<div class="drill-res ${drill.result.ok ? "good" : "bad"}">
        <b>${drill.result.ok ? "✓ Collation correcte !" : "Presque : voici ce qui manque."}</b>
        <ul>${drill.result.res.map((r) => `<li class="${r.ok ? "ok" : "ko"}">${r.ok ? "✓" : "✗"} ${esc(r.label)}</li>`).join("")}
          <li class="${drill.result.csOk ? "ok" : "ko"}">${drill.result.csOk ? "✓" : "✗"} Ton indicatif à la fin (${esc(d.cs.short)})</li></ul>
        <div class="atc-rb"><div class="lbl">Collation type</div><div class="rb">${esc(expected || `${d.cs.short}`)}</div><div class="say">se prononce : ${esc(sayEn(expected || d.cs.short))}</div></div>
      </div>` : ""}`}`;
  $$(".seg button", el).forEach((b) => b.onclick = () => { drill.level = Number(b.dataset.l); store.set("drillLevel", drill.level); if (drill.cur && !drill.result) drill.shown = drill.level === 1; renderDrill(); });
  const st = $("#drill-start"); if (st) st.onclick = newDrill;
  const pl = $("#drill-play"); if (pl) pl.onclick = () => speak(d.text, drill.level >= 3 ? 1.1 : 0.92);
  const sh = $("#drill-show"); if (sh) sh.onclick = (e) => { e.preventDefault(); drill.shown = true; renderDrill(); };
  const fm = $("#drill-form"); if (fm) fm.onsubmit = (e) => { e.preventDefault(); const v = $("#drill-ans").value.trim(); if (v) checkAnswer(v); };
  const nx = $("#drill-next"); if (nx) nx.onclick = newDrill;
  const mic = $("#drill-mic");
  if (mic) mic.onclick = () => (drill.dict ? null : pcDictate ? dictatePC() : dictateBrowser());
  const inp = $("#drill-ans"); if (inp && !drill.result) inp.focus({ preventScroll: true });
}

/* ------------------------------------------------------------------ dictée */
function setDict(msg) {
  drill.dict = msg;
  const h = $(".dict-hint");
  if (h) h.textContent = msg || "";
  const b = $("#drill-mic");
  if (b) b.classList.toggle("rec", !!msg);
}

/** Micro du PC + Whisper (via le pont d'écoute) : précis et adapté à la phraséologie. */
async function dictatePC() {
  setDict("Connexion au micro du PC…");
  let id;
  try { id = (await api("/api/atc/dictate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lang: "en" }) })).id; }
  catch (e) { setDict(""); toast(e.message); return; }
  const t0 = Date.now();
  while (Date.now() - t0 < 30000) {
    await new Promise((r) => setTimeout(r, 300));
    let d;
    try { d = await api(`/api/atc/dictate/${id}`); } catch { continue; }
    if (d.status === "listening") setDict("🔴 Parle maintenant dans le micro du casque… (arrêt automatique après un court silence)");
    else if (d.status === "transcribing") setDict("Transcription par Whisper…");
    else if (d.status === "done") {
      setDict("");
      if (!d.text) { toast("Rien compris : réessaie en parlant un peu plus fort."); return; }
      $("#drill-ans").value = d.text;
      checkAnswer(d.text);
      return;
    } else if (d.status === "error") { setDict(""); toast(d.error || "Dictée impossible."); return; }
  }
  setDict("");
  toast("Pas de réponse du PC : ecouter_atc.bat est-il lancé ?");
}

/** Reconnaissance du navigateur : résultats en direct, plusieurs hypothèses, on garde celle qui colle le mieux. */
function dictateBrowser() {
  const R = window.SpeechRecognition || window.webkitSpeechRecognition;
  const rec = new R();
  rec.lang = store.get("dictLang") || "en-GB";
  rec.interimResults = true;
  rec.continuous = false;
  rec.maxAlternatives = 5;
  try { if ("processLocally" in rec) rec.processLocally = true; } catch { /* reconnaissance sur l'appareil si le navigateur sait faire */ }
  const inp = $("#drill-ans");
  let best = "";
  setDict("🔴 Parle maintenant…");
  rec.onresult = (ev) => {
    const r = ev.results[ev.results.length - 1];
    if (!r.isFinal) { inp.value = r[0].transcript; return; }
    const alts = Array.from({ length: r.length }, (_, i) => r[i].transcript);
    best = alts.map((a) => ({ a, g: gradeAnswer(a) })).sort((x, y) => y.g.score - x.g.score || y.a.length - x.a.length)[0].a;
    inp.value = best;
  };
  rec.onerror = (ev) => { setDict(""); if (ev.error !== "no-speech" && ev.error !== "aborted") toast(`Dictée : ${ev.error}`); };
  rec.onend = () => { setDict(""); if (best) checkAnswer(best); };
  rec.start();
}

/* ------------------------------------------------------------------ vue « Apprendre » */
function ensureLearnView() {
  if ($("#view-learn")) return;
  const sec = document.createElement("section");
  sec.className = "view";
  sec.id = "view-learn";
  sec.innerHTML = `<div class="learn">
      <div class="card learn-drill"><h2>Entraînement radio</h2><div id="learn-drill"></div></div>
      <div class="card learn-path"><h2>Mon parcours de pilote</h2><div id="learn-path" class="muted">Chargement…</div></div>
      <div class="card learn-grades"><h2>Et ensuite : les grades VATSIM</h2>
        <p style="margin-top:0">Sur VATSIM, tu peux voler sans grade. Pour progresser, le réseau propose une formation pilote avec des grades successifs (P1, P2…). Le premier porte sur les bases : plan de vol, radio, procédures au sol et en vol.</p>
        <p class="muted" style="font-size:13px">Les modalités changent de temps en temps : regarde la rubrique formation pilote sur vatsim.net ou le site de VATSIM France. Ce parcours et l'entraînement radio te préparent aux mêmes notions.</p>
      </div>
      <div class="card learn-lex"><h2>Petit lexique radio</h2>
        <dl class="lex">
          <dt>Roger</dt><dd>« Reçu ». Ce n'est pas une collation : les consignes se répètent.</dd>
          <dt>Wilco</dt><dd>« Je vais le faire » (réponse à « report… »).</dd>
          <dt>Say again</dt><dd>« Répétez ». À utiliser sans gêne dès que tu as un doute.</dd>
          <dt>Standby</dt><dd>« Attendez » : le contrôleur te rappellera.</dd>
          <dt>Squawk</dt><dd>Code à afficher sur le transpondeur.</dd>
          <dt>QNH</dt><dd>Calage altimétrique : l'altimètre affiche l'altitude au-dessus de la mer.</dd>
          <dt>Flight level</dt><dd>Niveau de vol, en centaines de pieds avec le calage standard 1013 : FL340 = 34 000 ft.</dd>
          <dt>Hold short</dt><dd>S'arrêter avant la piste, ne pas la traverser.</dd>
          <dt>Line up and wait</dt><dd>S'aligner sur la piste et attendre : pas encore de décollage.</dd>
          <dt>Niner, tree, fife</dt><dd>9, 3, 5 prononcés à la façon radio, pour éviter les confusions.</dd>
        </dl>
      </div>
  </div>`;
  $("main").appendChild(sec);
}

/* ------------------------------------------------------------------ où voler maintenant (Planifier) */
async function renderNowCard() {
  const side = $("#view-plan .plan-side");
  if (!side) return;
  let card = $("#now-card");
  if (!card) {
    card = document.createElement("div");
    card.className = "card";
    card.id = "now-card";
    side.appendChild(card);
  }
  if (renderNowCard._at && Date.now() - renderNowCard._at < 120000 && card.innerHTML) return;
  renderNowCard._at = Date.now();
  card.innerHTML = '<h2>Où voler maintenant ?</h2><div class="muted">Recherche des contrôleurs en ligne…</div>';
  const ac = ($("#plan-ac") && $("#plan-ac").value) || "";
  const base = (store.get("liveDest") || ($("#plan-dep") && $("#plan-dep").value) || "").toUpperCase();
  let r;
  try { r = await api(`/api/vatsim/now?${new URLSearchParams({ aircraft: ac, base })}`); } catch (e) { card.innerHTML = `<h2>Où voler maintenant ?</h2><div class="muted">${esc(e.message)}</div>`; return; }
  const types = (t) => t.map((x) => `<span class="pos ${x}">${x}</span>`).join("");
  const when = (e) => {
    const s = new Date(e.start * 1000), now = Date.now() / 1000;
    if (e.start <= now) return "en cours";
    return s.toLocaleString(LOCALE, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  };
  card.innerHTML = `<h2>Où voler maintenant ?</h2>
    <p class="muted" style="margin:-6px 0 10px;font-size:12px">Voler avec des contrôleurs en ligne est bien plus formateur. Clique sur une liaison pour l'analyser.</p>
    ${r.errors.feed ? `<div class="muted">Flux VATSIM indisponible.</div>` : ""}
    ${r.pairs.length ? `<h4>Liaisons contrôlées aux deux bouts</h4><ul class="now-list">${r.pairs.map((p) => `<li><button type="button" class="linkish" data-dep="${p.dep}" data-arr="${p.arr}"><b class="mono">${p.dep} → ${p.arr}</b></button><span>${types(p.dep_types)} → ${types(p.arr_types)}</span><span class="muted">${fmtNum(p.distance_nm)} NM</span></li>`).join("")}</ul>`
      : r.airports.length ? "" : '<div class="muted">Aucun terrain contrôlé pour le moment (les soirées et week-ends sont plus animés).</div>'}
    ${r.from_base.length ? `<h4>Depuis ${esc(r.base)}</h4><ul class="now-list">${r.from_base.map((a) => `<li><button type="button" class="linkish" data-dep="${r.base}" data-arr="${a.code}"><b class="mono">${a.code}</b></button><span>${esc(a.name || "")} ${types(a.types)}</span><span class="muted">${fmtNum(a.distance_nm)} NM</span></li>`).join("")}</ul>` : ""}
    ${r.airports.length ? `<h4>Terrains contrôlés (${r.airports.length})</h4><div class="chips now-apts">${r.airports.slice(0, 18).map((a) => `<button type="button" class="chip" data-apt="${a.code}" title="${esc(a.name || "")}">${a.code} ${types(a.types)}</button>`).join("")}</div>` : ""}
    ${r.events.length ? `<h4>Événements VATSIM</h4><ul class="evt-list">${r.events.slice(0, 6).map((e) => `<li><b>${esc(e.name)}</b><small>${when(e)} · ${e.airports.map(esc).join(", ")}</small>${e.link ? `<a href="${esc(e.link)}" target="_blank" rel="noopener">détails ↗</a>` : ""}</li>`).join("")}</ul>` : ""}
    <div class="muted" style="font-size:11px;margin-top:8px">Mis à jour ${new Date(r.updated * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })} · liaisons de ${r.range[0]} à ${Math.round(r.range[1])} NM pour l'avion choisi.</div>`;
  $$("button[data-dep]", card).forEach((b) => b.onclick = () => {
    const f = $("#route-form");
    f.querySelector("[name=dep]").value = b.dataset.dep;
    f.querySelector("[name=arr]").value = b.dataset.arr;
    f.requestSubmit();
  });
}

/* ------------------------------------------------------------------ branchements */
VIEW_HOOKS.learn = () => { ensureLearnView(); renderPath(); renderDrill(); };
VIEW_HOOKS.plan = () => renderNowCard();
ensureLearnView();
if ("speechSynthesis" in window) speechSynthesis.getVoices();
