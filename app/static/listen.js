"use strict";
/* Carnet de vol – écoute ATC : ce que le contrôleur a dit, si c'est pour toi, ce que ça veut dire, ce que tu répètes.
   La transcription vient du pont (Whisper sur ton PC). Rien n'est jamais émis sur VATSIM : c'est toi qui parles. */

/* ------------------------------------------------------------------ nombres dits en mots -> chiffres */
const NUM = {
  zero: "0", "zéro": "0", one: "1", two: "2", three: "3", tree: "3", four: "4", fower: "4", five: "5", fife: "5", six: "6",
  seven: "7", eight: "8", nine: "9", niner: "9",
  un: "1", deux: "2", trois: "3", quatre: "4", cinq: "5", sept: "7", huit: "8", neuf: "9",
};
const TENS = {
  ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19,
  twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90,
  dix: 10, onze: 11, douze: 12, treize: 13, quatorze: 14, quinze: 15, seize: 16, vingt: 20, trente: 30, quarante: 40,
  cinquante: 50, soixante: 60,
};
const MULT = { hundred: 100, cent: 100, cents: 100, thousand: 1000, mille: 1000 };
const DECIMAL = new Set(["decimal", "décimal", "décimale", "point", "virgule"]);
const AMBIGUOUS = new Set(["un", "point", "cent"]);         // ne comptent que collés à d'autres nombres
const PHONETIC = { alpha: "A", alfa: "A", bravo: "B", charlie: "C", delta: "D", echo: "E", foxtrot: "F", fox: "F", golf: "G",
  hotel: "H", india: "I", juliett: "J", juliet: "J", kilo: "K", lima: "L", mike: "M", november: "N", oscar: "O", papa: "P",
  quebec: "Q", romeo: "R", sierra: "S", tango: "T", uniform: "U", victor: "V", whiskey: "W", whisky: "W", "x-ray": "X",
  xray: "X", yankee: "Y", zulu: "Z" };

const isNumTok = (t) => /^\d+(\.\d+)?$/.test(t) || t in NUM || t in TENS || t in MULT;

function runValue(run) {
  const words = run.filter((t) => t !== ".");
  const compo = words.some((t) => t in TENS || t in MULT);
  if (!compo) return words.map((t) => NUM[t] ?? t).join("");
  let total = 0, cur = 0, digits = "", lastTens = false;
  for (const t of words) {
    if (t in MULT) {
      if (MULT[t] === 1000) { total += (cur || 1) * 1000; cur = 0; } else cur = (cur || 1) * 100;
      digits = ""; lastTens = false;
    } else if (t in TENS) {
      cur += TENS[t]; digits = ""; lastTens = true;
    } else {
      const d = NUM[t] ?? t;
      if (lastTens && d.length === 1 && cur % 10 === 0) { cur += Number(d); lastTens = false; }
      else if (cur && cur % 100 === 0 && !digits) { cur += Number(d); }
      else { digits += d; cur = Number(digits); }
    }
  }
  return String(total + cur);
}

function tokenize(text) {
  const t = String(text || "").toLowerCase().replace(/[’`]/g, "'")
    .replace(/(\d)\s*-\s*(?=\d)/g, "$1 ").replace(/([a-zé])-(?=[a-zé])/g, (m, a) => `${a} `)
    .replace(/(\d{1,2}),(\d{3})(?!\d)/g, "$1$2")            // 1,013 -> 1013
    .replace(/(\d{3}),(\d{1,3})(?!\d)/g, "$1.$2");          // 118,725 -> 118.725 (fréquence à la française)
  return t.match(/\d+(?:\.\d+)?|[\p{L}']+|[,.;:!?]/gu) || [];
}

/** Texte « nettoyé » : nombres en chiffres, pistes (27L), lettres après un chiffre (OPALE 1A). */
function normalizeAtc(text) {
  const tk = tokenize(text);
  const out = [];
  for (let i = 0; i < tk.length;) {
    const ok = (j) => j >= 0 && j < tk.length && (isNumTok(tk[j]) && !AMBIGUOUS.has(tk[j]));
    const numAt = (j) => isNumTok(tk[j]) && (!AMBIGUOUS.has(tk[j]) || ok(j - 1) || ok(j + 1));
    if (!numAt(i)) { out.push(tk[i]); i++; continue; }
    const left = [];
    while (i < tk.length && numAt(i)) { left.push(tk[i]); i++; }
    let val = runValue(left);
    if (i + 1 < tk.length && DECIMAL.has(tk[i]) && isNumTok(tk[i + 1])) {
      i++;
      const right = [];
      while (i < tk.length && isNumTok(tk[i]) && !(tk[i] in MULT)) { right.push(NUM[tk[i]] ?? tk[i]); i++; }
      val = `${val}.${right.join("")}`;
    }
    out.push(val);
  }
  let s = out.join(" ").replace(/\s+([,.;:!?])/g, "$1");
  s = s.replace(/\b(runway|piste|rwy)\s+(\d{1,2})\s*(left|right|center|centre|gauche|droite|l|r|c)\b/g,
    (m, w, n, side) => `${w} ${n.padStart(2, "0")}${{ left: "L", gauche: "L", l: "L", right: "R", droite: "R", r: "R" }[side] || "C"}`);
  s = s.replace(/\b(\d)\s+(alpha|alfa|bravo|charlie|delta|echo|foxtrot|golf|hotel|india|juliett?|kilo|lima|mike|november|oscar|papa|quebec|romeo|sierra|tango|uniform|victor|whiske?y|x-?ray|yankee|zulu)\b/g,
    (m, d, w) => d + PHONETIC[w]);
  s = s.replace(/\b([a-z]{3,6})\s+(\d)\s?([a-z])\b(?!['\p{L}])/giu, (m, w, d, l) => `${w.toUpperCase()} ${d}${l.toUpperCase()}`);   // opale 1a -> OPALE 1A
  return s;
}

/* ------------------------------------------------------------------ indicatif : est-ce pour moi ? */
const compact = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
function lettersOf(norm) {           // « fox hotel alpha bravo charlie » -> « fhabc »
  return norm.split(/[\s,.;]+/).map((w) => (PHONETIC[w] || (/^[a-z]$/.test(w) ? w.toUpperCase() : (/^\d$/.test(w) ? w : "|"))))
    .join("").toLowerCase();
}
function dist(a, b) {
  const d = Array.from({ length: a.length + 1 }, (_, i) => [i]);
  for (let j = 1; j <= b.length; j++) d[0][j] = j;
  for (let i = 1; i <= a.length; i++) for (let j = 1; j <= b.length; j++)
    d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
  return d[a.length][b.length];
}

function addressee(norm, cs) {
  const c = (cs || "").toUpperCase().replace(/\s+/g, "");
  const flat = compact(norm);
  if (/all stations|à toutes les stations|toutes stations/.test(norm)) return "all";
  if (!c) return "unknown";
  const m = c.match(/^([A-Z]{3})(\d+[A-Z]{0,2})$/);
  if (m) {
    const names = [TELEPHONY[m[1]], m[1]].filter(Boolean).map(compact);
    const num = m[2].toLowerCase();
    for (const n of names) {
      const re = new RegExp(`${n.split("").join("\\s*")}\\s*(\\d+(?:\\s?[a-z]{1,2}\\b)?)`, "g");
      let hit, other = null, maybe = false;
      while ((hit = re.exec(norm))) {
        const got = hit[1].replace(/\s/g, "");
        if (got === num) return "me";
        if (dist(got, num) <= 1) maybe = true; else other = got;
      }
      if (maybe) return "maybe";
      if (other) return "other";
      if (flat.includes(n)) return "maybe";
    }
  } else {
    const reg = c.replace("-", "").toLowerCase();
    const letters = lettersOf(norm);
    const short = reg[0] + reg.slice(-2);
    if (letters.includes(reg) || flat.includes(reg)) return "me";
    if (letters.includes(short)) return "me";
    if (dist(letters.slice(0, reg.length), reg) <= 1 && letters.length >= 3) return "maybe";
  }
  // un indicatif d'autre avion : nom de compagnie suivi d'un numéro
  const known = Object.values(TELEPHONY).map(compact).find((n) => new RegExp(`${n}\\d+`).test(flat));
  if (known) return "other";
  return "unknown";
}

/* ------------------------------------------------------------------ consignes */
const FREQ_RE = /\b(1[1-3]\d(?:\.\d{1,3})?|1[1-3]\d{4})\b/;
const fmtFreq = (f) => { const s = /^\d{6}$/.test(f) ? `${f.slice(0, 3)}.${f.slice(3)}` : f; const [a, b = ""] = s.split("."); return `${a}.${(b + "000").slice(0, 3)}`; };
const flOf = (n) => String(Number(n)).padStart(3, "0");
const title = (s) => s.replace(/(^|\s)(\p{L})/gu, (m, a, c) => a + c.toUpperCase());
const fmtAlt = (n) => nf.format(Number(n));

const REPORT_FR = { established: "établi sur l'axe d'approche", "field in sight": "terrain en vue", "runway in sight": "piste en vue",
  "airport in sight": "terrain en vue", downwind: "en vent arrière", "left downwind": "en vent arrière main gauche",
  "right downwind": "en vent arrière main droite", base: "en étape de base", final: "en finale", "long final": "en longue finale",
  ready: "prêt", "vent arrière": "en vent arrière", "étape de base": "en étape de base", "base": "en étape de base",
  "finale": "en finale", "longue finale": "en longue finale", "prêt": "prêt", "piste en vue": "piste en vue", "terrain en vue": "terrain en vue", "ready for departure": "prêt au départ", "passing": "en passant", "leaving": "en quittant",
  "localizer established": "établi sur le localizer", "fully established": "établi sur l'ILS", "vacated": "piste dégagée" };

function vertical(cl, i) {
  const verb = cl.match(/\b(climb(?:ing)?|descend(?:ing)?|maintain|montez|montée|monter|descendez|descente|descendre|maintenez)\b/);
  if (!verb) return null;
  const v = verb[1];
  const kind = /^(climb|mont)/.test(v) ? "climb" : /^desc/.test(v) ? "descend" : "maintain";
  const after = cl.slice(verb.index);
  let m = after.match(/\b(?:flight level|level|niveau|fl)\s*(\d{2,3})\b/);
  if (m) return { t: kind, fl: Number(m[1]), i };
  m = after.match(/\b(?:altitude\s*)?(\d{3,5})\s*(?:feet|ft|pieds?)\b/) || after.match(/\b(?:altitude|to|à)\s*(\d{4,5})\b/)
    || after.match(/^\S+\s+(\d{4,5})\b/);
  if (m && Number(m[1]) >= 500) return { t: kind, alt: Number(m[1]), i };
  if (kind === "climb" && /\bvia (?:the )?(?:sid|departure)\b/.test(after)) return { t: "climbsid", i };
  if (kind === "descend" && /\bvia (?:the )?(?:star|arrival)\b/.test(after)) return { t: "descstar", i };
  return null;
}

function parseAtc(text) {
  const norm = normalizeAtc(text);
  const items = [];
  const fr = /\b(montez|descendez|piste|autorisé|autorisee|roulez|contactez|rappelez|niveau|cap|virez|maintenez|alignez|atterrissage|décollage|transpondeur|affichez)\b/.test(norm);
  const PH = Object.keys(PHONETIC).join("|");
  const joined = norm.replace(new RegExp(`\\b(via|par)((?:\\s+(?:${PH}|[a-z]\\d?)(?:,|\\s+and|\\s+et)?)+)`, "g"), (m) => m.replace(/,|\s+and\b|\s+et\b/g, ""));
  const clauses = joined.split(/[,;!?]|\.(?!\d)/).map((c) => c.trim()).filter(Boolean);
  let rwyLast = null;
  clauses.forEach((cl, i) => {
    const rw = cl.match(/\b(?:runway|piste|rwy)\s+(\d{2}[LRC]?)\b/i);
    if (rw) rwyLast = rw[1].toUpperCase();
    const runway = rw ? rw[1].toUpperCase() : null;
    let m;
    // clairance IFR
    if ((m = cl.match(/\bcleared to\s+([a-zà-ÿ ]+?)(?:\s+airport)?(?:\s+via\s+(.+?))?(?:\s+departure)?$/)) && !/approach|land|take ?off/.test(cl)) {
      const via = m[2] ? m[2].replace(/\s*departure$/, "").toUpperCase() : null;
      items.push({ t: "clearance", dest: title(m[1].trim()), via, i });
    } else if ((m = cl.match(/\bautorisée? (?:à destination de|vers|jusqu'à)\s+([a-zà-ÿ ]+?)(?:\s+(?:via|par)\s+(?:le départ\s+)?(.+?))?$/))) {
      items.push({ t: "clearance", dest: title(m[1].trim()), via: m[2] ? m[2].toUpperCase() : null, i });
    }
    if ((m = cl.match(/\binitial(?:ly)? climb[^0-9]*?(?:flight level|level|fl)\s*(\d{2,3})/))) items.push({ t: "initial", fl: Number(m[1]), i });
    else if ((m = cl.match(/\binitial(?:ly)? climb[^0-9]*?(\d{3,5})/)) || (m = cl.match(/\bmontée initiale[^0-9]*?(\d{3,5})/))) items.push({ t: "initial", alt: Number(m[1]), i });
    else { const v = vertical(cl, i); if (v) items.push(v); }
    if ((m = cl.match(/\b(?:turn|virez|tournez)\s+(left|right|à gauche|à droite|gauche|droite)\b[^0-9]*?(?:heading|cap)?\s*(\d{3})\b/))) {
      items.push({ t: "heading", hdg: m[2], dir: /left|gauche/.test(m[1]) ? "L" : "R", i });
    } else if ((m = cl.match(/\b(?:fly |continue |maintain |maintenez |prenez (?:le )?|au )?(?:heading|cap)\s*(\d{3})\b/))) {
      items.push({ t: "heading", hdg: m[1], i });
    }
    if ((m = cl.match(/\b(?:reduce|increase|réduisez|reduisez|augmentez)?\s*(?:speed|vitesse)\s*(?:to\s*|à\s*)?(\d{3})\b/))
      || (m = cl.match(/\b(?:reduce|increase|maintain)\s+(?:to\s+)?(\d{3})\s*(?:knots|kt)\b/))) items.push({ t: "speed", kt: Number(m[1]), i });
    if (/\bno speed restrictions?\b|\bplus de restriction de vitesse\b/.test(cl)) items.push({ t: "nospeed", i });
    if ((m = cl.match(/\b(?:squawk|transpondeur|affichez|code)\s*(\d{4})\b/))) items.push({ t: "squawk", code: m[1], i });
    else if (/\bsquawk ident\b/.test(cl)) items.push({ t: "ident", i });
    else if (/\bsquawk vfr\b/.test(cl)) items.push({ t: "squawk", code: "7000", i });
    if ((m = cl.match(/\b(?:qnh|altimeter|calage)\s*(\d{4}|\d{2}\.\d{2}|\d{3})\b/))) items.push({ t: "qnh", v: m[1], i });
    if ((m = cl.match(/\b(contact|monitor|contactez|rappelez|écoutez)\s+(.*?)\s*(?:on\s+|sur\s+)?(?:frequency\s+|fréquence\s+)?(1[1-3]\d(?:\.\d{1,3})?|1[1-3]\d{4})\b/))) {
      items.push({ t: "contact", monitor: /monitor|écoutez/.test(m[1]), station: title(m[2].replace(/\b(on|sur|frequency|fréquence)\b/g, "").trim()), freq: fmtFreq(m[3]), i });
    } else if ((m = cl.match(/\b(contact|monitor|contactez)\s+([\p{L} ]+)$/u))) {
      items.push({ t: "contact", monitor: /monitor/.test(m[1]), station: title(m[2].trim()), freq: null, i });
    }
    if ((m = cl.match(/\b(?:proceed |fly |route |continuez |procédez )?direct(?:ement)?(?: to| vers| sur)?\s+([a-z]{2,5}\d{0,2}[a-z]?)\b/i)) && !/^(to|vers|sur|the|le)$/.test(m[1])) {
      items.push({ t: "direct", fix: m[1].toUpperCase(), i });
    }
    if (/\bcleared for take ?off\b|\bautorisée? (?:au )?décollage\b|\bautorisée? à décoller\b/.test(cl)) items.push({ t: "takeoff", rwy: runway || rwyLast, i });
    if (/\bcleared to land\b|\bautorisée? (?:à l'|à )?atterri(?:ssage|r)\b/.test(cl)) items.push({ t: "land", rwy: runway || rwyLast, i });
    if (/\bcleared (?:for )?(?:the )?touch and go\b|\bautorisée? touch(?:er)? (?:et|and) go\b/.test(cl)) items.push({ t: "touchgo", rwy: runway || rwyLast, i });
    if (/\bline ?up(?: and wait)?\b|\balignez[- ]?vous\b/.test(cl)) items.push({ t: "lineup", rwy: runway || rwyLast, i });
    if ((m = cl.match(/\b(taxi|roulez|roulage)\b(.*)$/))) {
      const rest = m[2];
      const via = rest.match(/\b(?:via|par)\s+(.+)$/);
      const viaList = via ? via[1].replace(/\b(hold short.*|and|et)\b/g, " ").trim().split(/\s+/).map((w) => PHONETIC[w] || w.toUpperCase()).filter((w) => /^[A-Z]\d?$/.test(w)) : [];
      const hp = /holding point|point d'arrêt|point d'attente/.test(rest);
      const stand = rest.match(/\b(?:to )?(?:stand|gate|parking|poste)\s*(\w+)/);
      items.push({ t: "taxi", rwy: runway, hp, via: viaList, stand: stand ? stand[1].toUpperCase() : null, i });
    } else if ((m = cl.match(/^via\s+(.+)$/)) && items.some((x) => x.t === "taxi")) {
      const tx = items.find((x) => x.t === "taxi");
      tx.via = m[1].split(/\s+/).map((w) => PHONETIC[w] || w.toUpperCase()).filter((w) => /^[A-Z]\d?$/.test(w));
    }
    if ((m = cl.match(/\bhold(?:ing)? short(?: of)?(?: runway)?\s*(\d{2}[LRC]?)?/i)) || (m = cl.match(/\bmaintenez avant(?: la)?(?: piste)?\s*(\d{2}[LRC]?)?/i))) {
      items.push({ t: "holdshort", rwy: (m[1] || runway || "").toUpperCase() || rwyLast, i });
    }
    if (/\bhold position\b|\bmaintenez position\b/.test(cl)) items.push({ t: "holdpos", i });
    if ((m = cl.match(/\bcross(?:ing)? runway\s+(\d{2}[LRC]?)/i)) || (m = cl.match(/\btraversez (?:la )?piste\s+(\d{2}[LRC]?)/i))) items.push({ t: "cross", rwy: m[1].toUpperCase(), i });
    if (/\bpush(?: ?back)?(?: and start(?: ?up)?)? approved\b|\bstart ?up(?: and push ?back)? approved\b|\b(?:mise en route|repoussage)[^.]*approuvée?s?\b/.test(cl)) {
      items.push({ t: "push", start: /start|mise en route/.test(cl), push: /push|repoussage/.test(cl), i });
    }
    if ((m = cl.match(/\bexpect\s+(ils|rnav|rnp|vor|ndb|loc|visual|gls)(?:\s+(?:z|y|x))?(?:\s+approach)?(?:\s+runway\s+(\d{2}[LRC]?))?/i))
      || (m = cl.match(/\b(?:prévoyez|attendez-vous à)\s+(?:une\s+)?(?:approche\s+)?(ils|rnav|rnp|vor|ndb|loc|à vue|visuelle)(?:\s+piste\s+(\d{2}[LRC]?))?/i))) {
      items.push({ t: "expect", app: m[1].toUpperCase(), rwy: (m[2] || runway || "").toUpperCase() || null, i });
    }
    if ((m = cl.match(/\bcleared(?: for)?(?: the)?\s+(ils|rnav|rnp|vor|ndb|loc|visual|gls)(?:\s+(?:z|y|x))?\s*(?:approach)?(?:\s+runway\s+(\d{2}[LRC]?))?/i))
      || (m = cl.match(/\bautorisée? (?:pour l')?(?:approche\s+)?(ils|rnav|rnp|vor|ndb|à vue)(?:\s+piste\s+(\d{2}[LRC]?))?/i))) {
      if (!/land|take ?off/.test(cl)) items.push({ t: "approach", app: m[1].toUpperCase(), rwy: (m[2] || runway || "").toUpperCase() || null, i });
    }
    if ((m = cl.match(/\breport\s+(.+)$/)) || (m = cl.match(/\b(?:rappelez|signalez)\s+(?!sur\b)(.+)$/))) {
      if (!/1[1-3]\d/.test(m[1])) items.push({ t: "report", what: m[1].trim(), i });
    }
    if (/\bgo around\b|\bremettez les gaz\b/.test(cl)) items.push({ t: "goaround", i });
    if (/\bradar contact\b|\bcontact radar\b|\bidentified\b|\bidentifiée?\b/.test(cl)) items.push({ t: "radar", i });
    if (/\bresume own navigation\b|\breprenez (?:votre )?navigation\b/.test(cl)) items.push({ t: "ownnav", i });
    if (/\bstand ?by\b|\bne quittez pas\b/.test(cl)) items.push({ t: "standby", i });
    if (/\bsay again\b|\brépétez\b/.test(cl)) items.push({ t: "sayagain", i });
    if (/\bgo ahead\b|\bpass your message\b|\bjE vous écoute\b|\bparlez\b/i.test(cl)) items.push({ t: "goahead", i });
    if ((m = cl.match(/\binformation\s+([a-z]+)\b/)) && PHONETIC[m[1]]) items.push({ t: "atis", letter: PHONETIC[m[1]], i });
    if ((m = cl.match(/\bwind\s+(\d{3}|calm|variable)(?:\s+degrees)?(?:\s*(?:at\s*)?(\d{1,2})\s*(?:knots|kt))?/)) || (m = cl.match(/\bvent\s+(\d{3}|calme|variable)(?:\s+degrés)?(?:\s*(\d{1,2})\s*nœuds)?/))) {
      items.push({ t: "wind", dir: m[1], kt: m[2] || null, i });
    }
  });
  // un départ de clairance est souvent dicté sans « cleared » : « via OPALE 1A departure »
  if (!items.some((x) => x.t === "clearance")) {
    const sid = norm.match(/\bvia\s+([A-Z]{3,6} \d[A-Z])(?:\s+departure)?/);
    if (sid) items.push({ t: "clearance", dest: null, via: sid[1], i: 0 });
  }
  items.sort((a, b) => a.i - b.i);
  return { norm, items, fr };
}

/* ------------------------------------------------------------------ explication en français et collation */
function explain(it) {
  const alt = (x) => x.fl ? `niveau de vol ${x.fl} (FL${flOf(x.fl)})` : `${fmtAlt(x.alt)} pieds`;
  switch (it.t) {
    case "clearance": return ["📋", `Clairance IFR : autorisé${it.dest ? ` vers ${it.dest}` : ""}${it.via ? `, départ ${it.via}` : ""}.`, "Vérifie que la SID est bien celle de ton plan (sinon, modifie-la dans le FMS)."];
    case "initial": return ["⬆", `Montée initiale : ${alt(it)}.`, "Règle cette valeur sur le pilote automatique avant le décollage."];
    case "climb": return ["⬆", `Monte et maintiens ${alt(it)}.`, "Affiche la valeur sur le pilote automatique, puis lance la montée."];
    case "descend": return ["⬇", `Descends et maintiens ${alt(it)}.`, it.alt ? "Pense au calage altimétrique (QNH) sous l'altitude de transition." : ""];
    case "maintain": return ["➡", `Maintiens ${alt(it)}.`, ""];
    case "climbsid": return ["⬆", "Monte en suivant les altitudes de la SID.", ""];
    case "descstar": return ["⬇", "Descends en suivant les altitudes de la STAR.", ""];
    case "heading": return ["↪", `${it.dir ? `Tourne à ${it.dir === "L" ? "gauche" : "droite"}, ` : "Prends le "}cap ${it.hdg}°.`, "Le contrôleur te guide (vecteurs) : quitte la route du FMS et suis ce cap."];
    case "speed": return ["⏱", `Vitesse ${it.kt} nœuds.`, ""];
    case "nospeed": return ["⏱", "Plus de restriction de vitesse.", ""];
    case "squawk": return ["📟", `Affiche ${it.code} sur le transpondeur.`, it.code === "7000" ? "7000 = code VFR." : ""];
    case "ident": return ["📟", "Appuie sur le bouton IDENT du transpondeur.", ""];
    case "qnh": { const n = Number(it.v); const hp = n > 900 ? n : n > 100 ? n / 100 * 33.8639 : n * 33.8639; const ih = (hp * 0.02953).toFixed(2); return ["🧭", `Calage altimétrique : ${Math.round(hp)} hPa = ${ih} inHg.`, "Règle-le sur l'altimètre (bouton BARO) — en hPa ou en inHg selon ton avion."]; }
    case "contact": return ["📻", it.monitor ? `Écoute ${it.station || "la fréquence"}${it.freq ? ` sur ${it.freq}` : ""} sans appeler.` : `Change de fréquence : appelle ${it.station || "la station suivante"}${it.freq ? ` sur ${it.freq}` : ""}.`, it.monitor ? "« Monitor » : tu écoutes, c'est lui qui t'appellera." : "Après la collation, change de fréquence puis annonce-toi (indicatif + niveau)."];
    case "direct": return ["➜", `Va directement vers le point ${it.fix}.`, "Dans le FMS : DIR TO ce point."];
    case "takeoff": return ["🛫", `Autorisé à décoller${it.rwy ? ` piste ${it.rwy}` : ""}.`, "Tu peux mettre les gaz."];
    case "land": return ["🛬", `Autorisé à atterrir${it.rwy ? ` piste ${it.rwy}` : ""}.`, ""];
    case "touchgo": return ["🛬", `Autorisé pour un « touch and go »${it.rwy ? ` piste ${it.rwy}` : ""} : tu touches et tu redécolles.`, ""];
    case "lineup": return ["⏸", `Aligne-toi${it.rwy ? ` sur la piste ${it.rwy}` : ""} et attends.`, "Ne décolle pas : attends « cleared for takeoff »."];
    case "holdshort": return ["✋", `Arrête-toi avant la piste${it.rwy ? ` ${it.rwy}` : ""} : ne la traverse pas.`, "Arrête-toi à la ligne jaune (point d'attente)."];
    case "holdpos": return ["✋", "Reste où tu es.", ""];
    case "cross": return ["↔", `Traverse la piste ${it.rwy}.`, ""];
    case "taxi": return ["🚕", `Roule${it.hp || it.rwy ? ` jusqu'au point d'attente${it.rwy ? ` de la piste ${it.rwy}` : ""}` : it.stand ? ` jusqu'au parking ${it.stand}` : ""}${it.via && it.via.length ? ` par ${it.via.join(", ")}` : ""}.`, it.via && it.via.length ? "Ce sont les noms des voies de circulation (panneaux jaunes)." : ""];
    case "push": return ["🛞", `${[it.push && "Repoussage", it.start && "mise en route"].filter(Boolean).join(" et ") || "Demande"} approuvé${it.push && it.start ? "s" : ""}.`, ""];
    case "expect": return ["📌", `Prévois une approche ${it.app}${it.rwy ? ` piste ${it.rwy}` : ""}.`, "Prépare-la dans le FMS ; ce n'est pas encore l'autorisation."];
    case "approach": return ["✅", `Autorisé pour l'approche ${it.app}${it.rwy ? ` piste ${it.rwy}` : ""}.`, "Tu peux armer l'approche (APPR) sur le pilote automatique."];
    case "report": { const k = Object.keys(REPORT_FR).find((r) => it.what.startsWith(r)); return ["🗣", `Signale-toi quand tu seras ${k ? REPORT_FR[k] : `: « ${it.what} »`}.`, "Réponds « wilco » (« je le ferai »)."]; }
    case "goaround": return ["↺", "Remise des gaz immédiate !", "Pleine puissance, cabre, rentre le train, puis suis la procédure."];
    case "radar": return ["📡", "Il te voit au radar.", "Rien à faire."];
    case "ownnav": return ["🧭", "Reprends ta propre navigation (route du FMS).", ""];
    case "standby": return ["⏳", "Attends : il te rappellera.", "Ne réponds pas, ou juste ton indicatif."];
    case "sayagain": return ["❓", "Il n'a pas compris : répète ton dernier message.", ""];
    case "goahead": return ["🎙", "Il t'écoute : donne ta demande.", ""];
    case "atis": return ["ℹ", `Information ATIS ${it.letter} (${Object.keys(PHONETIC).find((k) => PHONETIC[k] === it.letter && k.length > 3) || ""}).`, ""];
    case "wind": return ["🌬", `Vent ${it.dir === "calm" || it.dir === "calme" ? "calme" : `${it.dir}°`}${it.kt ? `, ${it.kt} nœuds` : ""}.`, ""];
    default: return ["•", it.t, ""];
  }
}

function readbackPart(it, fr) {
  const a = (x) => x.fl ? (fr ? `niveau ${x.fl}` : `flight level ${flOf(x.fl)}`) : (fr ? `${x.alt} pieds` : `${x.alt} feet`);
  const rw = (r) => r ? (fr ? ` piste ${r}` : ` runway ${r}`) : "";
  switch (it.t) {
    case "clearance": return fr ? `autorisé${it.dest ? ` ${it.dest}` : ""}${it.via ? ` départ ${it.via}` : ""}` : `cleared to ${it.dest || "destination"}${it.via ? ` via ${it.via} departure` : ""}`;
    case "initial": return fr ? `montée initiale ${a(it)}` : `initial climb ${a(it)}`;
    case "climb": return fr ? `montée ${a(it)}` : `climb ${a(it)}`;
    case "descend": return fr ? `descente ${a(it)}` : `descend ${a(it)}`;
    case "maintain": return fr ? `maintient ${a(it)}` : `maintain ${a(it)}`;
    case "climbsid": return fr ? "montée via la SID" : "climb via SID";
    case "descstar": return fr ? "descente via la STAR" : "descend via STAR";
    case "heading": return fr ? `${it.dir ? `à ${it.dir === "L" ? "gauche" : "droite"} ` : ""}cap ${it.hdg}` : `${it.dir ? `turn ${it.dir === "L" ? "left" : "right"} ` : ""}heading ${it.hdg}`;
    case "speed": return fr ? `vitesse ${it.kt} nœuds` : `speed ${it.kt} knots`;
    case "nospeed": return fr ? "pas de restriction de vitesse" : "no speed restriction";
    case "squawk": return fr ? `transpondeur ${it.code}` : `squawk ${it.code}`;
    case "qnh": return `QNH ${it.v}`;
    case "contact": return it.monitor ? (fr ? `écoute ${it.station}${it.freq ? ` ${it.freq}` : ""}` : `monitor ${it.station}${it.freq ? ` ${it.freq}` : ""}`)
      : (fr ? `${it.station}${it.freq ? ` ${it.freq}` : ""}` : `${it.station ? `${it.station} ` : ""}${it.freq || ""}`.trim());
    case "direct": return fr ? `direct ${it.fix}` : `direct ${it.fix}`;
    case "takeoff": return fr ? `${rw(it.rwy).trim()}, autorisé décollage` : `${rw(it.rwy).trim()}, cleared for takeoff`;
    case "land": return fr ? `${rw(it.rwy).trim()}, autorisé atterrissage` : `${rw(it.rwy).trim()}, cleared to land`;
    case "touchgo": return fr ? `${rw(it.rwy).trim()}, autorisé touch and go` : `${rw(it.rwy).trim()}, cleared touch and go`;
    case "lineup": return fr ? `alignement et attente${rw(it.rwy)}` : `line up and wait${rw(it.rwy)}`;
    case "holdshort": return fr ? `maintiens avant${rw(it.rwy)}` : `holding short${rw(it.rwy)}`;
    case "holdpos": return fr ? "maintiens position" : "holding position";
    case "cross": return fr ? `traverse${rw(it.rwy)}` : `crossing${rw(it.rwy)}`;
    case "taxi": return fr ? `roule${it.hp || it.rwy ? ` point d'arrêt${rw(it.rwy)}` : it.stand ? ` parking ${it.stand}` : ""}${it.via && it.via.length ? ` via ${it.via.join(", ")}` : ""}`
      : `taxi${it.hp || it.rwy ? ` holding point${rw(it.rwy)}` : it.stand ? ` to stand ${it.stand}` : ""}${it.via && it.via.length ? ` via ${it.via.join(", ")}` : ""}`;
    case "push": return fr ? `${[it.push && "repoussage", it.start && "mise en route"].filter(Boolean).join(" et ")} approuvé${it.push && it.start ? "s" : ""}`
      : `${[it.push && "push", it.start && "start"].filter(Boolean).join(" and ")} approved`;
    case "expect": return fr ? `prévoit ${it.app}${rw(it.rwy)}` : `expect ${it.app}${rw(it.rwy)}`;
    case "approach": return fr ? `autorisé ${it.app}${rw(it.rwy)}` : `cleared ${it.app} approach${rw(it.rwy)}`;
    case "report": return fr ? `rappellerai ${it.what}` : "wilco";
    case "goaround": return fr ? "remise de gaz" : "going around";
    case "ownnav": return fr ? "reprend la navigation" : "resuming own navigation";
    case "sayagain": return null;
    default: return null;                    // vent, radar, attente… : pas de collation
  }
}

function readback(items, fr, csSay) {
  const parts = items.map((it) => readbackPart(it, fr)).filter(Boolean);
  const uniq = parts.filter((p, i) => parts.indexOf(p) === i);
  if (!uniq.length) {
    if (items.some((x) => x.t === "radar" || x.t === "wind" || x.t === "atis")) return fr ? `${csSay}` : `${csSay}`;
    return null;
  }
  return `${uniq.join(", ")}, ${csSay}`;
}

/* prononciation : chiffres un par un, « niner », milliers pour les altitudes */
const SAY = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "niner"];
const SAY_LETTER = { A: "Alpha", B: "Bravo", C: "Charlie", D: "Delta", E: "Echo", F: "Foxtrot", G: "Golf", H: "Hotel", I: "India",
  J: "Juliett", K: "Kilo", L: "Lima", M: "Mike", N: "November", O: "Oscar", P: "Papa", Q: "Quebec", R: "Romeo", S: "Sierra",
  T: "Tango", U: "Uniform", V: "Victor", W: "Whiskey", X: "X-ray", Y: "Yankee", Z: "Zulu" };
// sigles qui se disent tels quels (ou lettre par lettre sans alphabet) : on ne les épelle pas
const SAY_KEEP = new Set(["ILS", "QNH", "QFE", "VOR", "NDB", "DME", "RNP", "RNAV", "GPS", "ATIS", "VFR", "IFR", "UTC", "SID", "STAR",
  "TCAS", "VMC", "IMC", "CTAF", "UNICOM", "FMS", "LOC", "GS", "FL", "VATSIM", "ATC", "OK"]);
/* points de navigation, aéroports et noms de procédures épelés à l'alphabet OACI : MOKIP → Mike Oscar Kilo India Papa */
function spellFix(w) {
  return w.split("").map((c) => SAY_LETTER[c] || SAY[c] || c).join(" ");
}
function sayEn(txt) {
  return txt
    .replace(/\b([A-Z])-([A-Z]{2,5})\b/g, (m, a, r) => spellFix(a + r))
    .replace(/\b(?=[A-Z0-9]*[A-Z]{2})[A-Z][A-Z0-9]{1,6}\b(?!-)/g, (w) => SAY_KEEP.has(w) || /^\d{2}[LRC]$/.test(w) ? w : spellFix(w))
    .replace(/\b(\d{1,2})000 feet\b/g, (m, a) => `${a.split("").map((d) => SAY[d]).join(" ")} thousand feet`)
    .replace(/\b(\d{1,2})(\d)00 feet\b/g, (m, a, b) => `${a.split("").map((d) => SAY[d]).join(" ")} thousand ${SAY[b]} hundred feet`)
    .replace(/\b(\d{2})([LRC])\b/g, (m, n, s) => `${n.split("").map((d) => SAY[d]).join(" ")} ${{ L: "left", R: "right", C: "center" }[s]}`)
    .replace(/\b(\d)([A-Z])\b/g, (m, d, l) => `${SAY[d]} ${SAY_LETTER[l] || l}`)
    .replace(/\b([A-Z])\b(?!-)/g, (m, l) => SAY_LETTER[l] || l)
    .replace(/\d+(?:\.\d+)?/g, (n) => n.split("").map((d) => d === "." ? "decimal" : SAY[d]).join(" "));
}

/* ------------------------------------------------------------------ panneau */
const listen = { open: false, items: [], lastId: 0, ctx: {}, listener: null, unread: 0, timer: null, beep: store.get("atcBeep") !== "0",
  showOthers: store.get("atcOthers") === "1", current: {} };

function csSayForms() {
  const cs = listen.ctx.callsign || store.get("callsign") || "";
  const info = callsignInfo(cs);
  return { cs, full: info.full, short: info.short, info };
}

function updateCurrent(entry) {
  const cur = listen.current;
  for (const it of entry.p.items) {
    if (["climb", "descend", "maintain", "initial"].includes(it.t)) cur.alt = it.fl ? `FL${flOf(it.fl)}` : `${fmtAlt(it.alt)} ft`;
    if (it.t === "heading") cur.hdg = `${it.hdg}°`;
    if (it.t === "direct") { cur.hdg = `→ ${it.fix}`; }
    if (it.t === "ownnav") cur.hdg = "navigation FMS";
    if (it.t === "speed") cur.spd = `${it.kt} kt`;
    if (it.t === "nospeed") cur.spd = "libre";
    if (it.t === "squawk") cur.sqk = it.code;
    if (it.t === "qnh") cur.qnh = it.v;
    if (it.t === "contact" && it.freq) cur.freq = `${it.freq}${it.station ? ` · ${it.station}` : ""}`;
    if (["takeoff", "land", "lineup", "holdshort", "touchgo"].includes(it.t) && it.rwy) cur.rwy = it.rwy;
    if (it.t === "taxi" && it.rwy) cur.rwy = it.rwy;
    if (it.t === "approach" || it.t === "expect") cur.app = `${it.app}${it.rwy ? ` ${it.rwy}` : ""}${it.t === "expect" ? " (prévue)" : ""}`;
    if (it.t === "clearance" && it.via) cur.sid = it.via;
  }
}

function addEntries(rows) {
  const forms = csSayForms();
  for (const r of rows) {
    const p = parseAtc(r.text);
    const to = addressee(p.norm, forms.cs);
    const e = { ...r, p, to };
    if (to === "me" || to === "maybe") {
      e.rb = readback(p.items, p.fr, forms.info.airline ? forms.short : (p.fr ? forms.short : forms.info.sayShort || forms.short));
      updateCurrent(e);
    }
    listen.items.push(e);
    listen.lastId = Math.max(listen.lastId, r.id || 0);
  }
  listen.items = listen.items.slice(-80);
}

function beep() {
  if (!listen.beep) return;
  try {
    const ac = beep.ac || (beep.ac = new (window.AudioContext || window.webkitAudioContext)());
    const o = ac.createOscillator(), g = ac.createGain();
    o.frequency.value = 880; g.gain.value = 0.06;
    o.connect(g); g.connect(ac.destination);
    o.start(); o.stop(ac.currentTime + 0.15);
  } catch {}
}

async function pollListen() {
  try {
    const r = await api(`/api/atc/transcripts?since_id=${listen.lastId}&limit=60`);
    listen.listener = r.listener;
    if (r.items.length) {
      const before = listen.items.length;
      addEntries(r.items);
      const mine = listen.items.slice(before).filter((e) => e.to === "me" || e.to === "maybe");
      if (mine.length && listen.lastId && pollListen.primed) { beep(); if (!listen.open) listen.unread += mine.length; }
    }
    pollListen.primed = true;
    renderListenPill();
    if (listen.open) renderListen();
  } catch { /* le Carnet redémarre peut-être */ }
  clearTimeout(listen.timer);
  listen.timer = setTimeout(pollListen, listen.open ? 2000 : 6000);
}

function renderListenPill() {
  const p = $("#atc-pill");
  if (!p) return;
  const on = listen.listener && listen.listener.online;
  p.classList.toggle("on", !!on);
  $("#atc-badge").hidden = !listen.unread;
  $("#atc-badge").textContent = listen.unread;
  p.title = on ? "Écoute ATC active : clique pour voir les messages" : "Écoute ATC (le pont d'écoute n'est pas lancé)";
}

async function loadListenCtx() {
  try { listen.ctx = await api("/api/atc/context"); } catch { listen.ctx = {}; }
}

async function saveListenCtx(extra) {
  try { listen.ctx = await api("/api/atc/context", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(extra) }); } catch {}
}

/** Appelée par la fiche radio : donne à Whisper le vocabulaire du vol (indicatif, SID, points, pistes, villes). */
function shareFlightContext(ctx, opt, phases) {
  const info = ctx.cs;
  const say = (info.sayFull || info.full);
  const wps = (opt.waypoints || []).map((w) => w.ident).filter((x) => x && !/^[A-Z]{4}$/.test(x));
  saveListenCtx({
    callsign: ctx.csRaw, say, say_short: info.sayShort || info.short, lang: ctx.lang,
    airports: [ctx.dep.apt.code, ctx.arr.apt.code], cities: [cityOf(ctx.dep.apt), cityOf(ctx.arr.apt)],
    runways: [ctx.dep.rwy, ctx.arr.rwy].filter(Boolean),
    procedures: [ctx.sid, ctx.star, ctx.approach].filter(Boolean),
    waypoints: wps.slice(0, 30),
    stations: [...new Set(phases.map((p) => p.station && p.station.name).filter(Boolean))],
  });
}

/* chiffres dictés un par un regroupés pour la lecture : « QNH 1 0 1 3 » -> « QNH 1013 » */
const displayText = (t) => String(t).replace(/\b\d(?:[ -]\d\b)+/g, (m) => m.replace(/[ -]/g, ""))
  .replace(/\b(\d+) (decimal|point|virgule) (\d+)\b/gi, "$1.$3");

function entryHtml(e) {
  const mine = e.to === "me" || e.to === "maybe";
  const tag = { me: '<span class="to me">POUR TOI</span>', maybe: '<span class="to maybe">PEUT-ÊTRE POUR TOI</span>',
    all: '<span class="to all">À TOUS</span>', other: '<span class="to other">autre avion</span>', unknown: '<span class="to unk">indicatif non reconnu</span>' }[e.to];
  const low = e.conf != null && e.conf < 0.55;
  const time = new Date(e.ts * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const show = mine || e.to === "all" || e.to === "unknown";
  const ex = show ? e.p.items.map((it) => { const [ic, txt, tip] = explain(it); return `<li><span class="ic">${ic}</span><span>${esc(txt)}${tip ? `<small>${esc(tip)}</small>` : ""}</span></li>`; }).join("") : "";
  return `<div class="atc-msg ${mine ? "mine" : ""} ${e.to}">
    <div class="atc-head">${tag}<span class="muted">${time}${e.source === "demo" ? " · démo" : ""}</span>${low ? '<span class="low" title="Whisper n\'est pas sûr de lui">⚠ peu sûr</span>' : ""}</div>
    <div class="atc-text">« ${esc(displayText(e.text))} »</div>
    ${ex ? `<ul class="atc-ex">${ex}</ul>` : ""}
    ${mine && e.rb ? `<div class="atc-rb"><div class="lbl">À répéter <button class="btn mini" type="button" data-copy="${esc(e.rb)}">Copier</button></div>
      <div class="rb">${esc(e.rb)}</div>${!e.p.fr ? `<div class="say">se prononce : ${esc(sayEn(e.rb))}</div>` : ""}</div>` : ""}
    ${mine && !e.p.items.length ? `<div class="tip">Message pour toi sans consigne reconnue : relis la phrase, et en cas de doute réponds « say again ».</div>` : ""}
    ${mine && low ? `<div class="tip">Transcription peu sûre : si tu as un doute, demande « say again » (ou « répétez »). C'est normal et bien vu.</div>` : ""}
  </div>`;
}

function renderListen() {
  const box = $("#atc-panel");
  if (!box) return;
  const L = listen.listener || {};
  const forms = csSayForms();
  const c = listen.current;
  const tiles = [["Altitude", c.alt], ["Cap / route", c.hdg], ["Vitesse", c.spd], ["Transpondeur", c.sqk], ["QNH", c.qnh],
    ["Prochaine fréquence", c.freq], ["Piste", c.rwy], ["Départ", c.sid], ["Approche", c.app]].filter((t) => t[1]);
  const list = listen.items.filter((e) => listen.showOthers || e.to !== "other").slice().reverse();
  const ago = L.seen ? Math.round(Date.now() / 1000 - L.seen) : null;
  box.innerHTML = `
    <div class="atc-top">
      <h3>🎧 Écoute ATC</h3>
      <button class="apt-close" id="atc-close" aria-label="Fermer">×</button>
    </div>
    <div class="atc-status ${L.online ? "on" : ""}"><span class="dot"></span><span>${L.online ? `Le pont écoute vPilot${L.info && L.info.demo ? " (démonstration)" : ""}${L.info && L.info.model ? ` · Whisper ${esc(L.info.model)}` : ""}`
      : `Pont d'écoute non lancé${ago != null && ago < 86400 * 30 ? ` (dernier signe il y a ${ago < 120 ? `${ago} s` : `${Math.round(ago / 60)} min`})` : ""} : lance <b>ecouter_atc.bat</b> sur ton PC (Réglages › Flight Simulator).`}</span></div>
    <div class="atc-cs">
      <label>Ton indicatif</label>
      <input type="text" id="atc-cs" class="mono up" value="${esc(forms.cs)}" placeholder="AFR123 ou F-HABC">
      <span class="muted">${forms.cs ? `on écoute « ${esc(forms.info.sayFull || forms.full)} »${forms.short !== forms.full ? ` et « ${esc(forms.info.sayShort || forms.short)} »` : ""}` : "indique-le pour savoir quels messages sont pour toi"}</span>
    </div>
    ${tiles.length ? `<div class="atc-cur"><div class="lbl">Consignes en cours</div><div class="tiles">${tiles.map(([k, v]) => `<div><span>${k}</span><b>${esc(v)}</b></div>`).join("")}</div></div>` : ""}
    <div class="atc-opts">
      <label><input type="checkbox" id="atc-beep" ${listen.beep ? "checked" : ""}> bip quand c'est pour toi</label>
      <label><input type="checkbox" id="atc-others" ${listen.showOthers ? "checked" : ""}> voir les messages aux autres avions</label>
      <button class="btn mini" type="button" id="atc-clear">Effacer</button>
    </div>
    <div class="atc-list">${list.length ? list.map(entryHtml).join("") : `<div class="muted atc-empty">Aucun message pour l'instant. Les messages des contrôleurs apparaîtront ici, le plus récent en haut.</div>`}</div>
    <div class="tip">Rappel : sur VATSIM, c'est toi qui parles. La transcription peut se tromper (accent, micro, chiffres) : en cas de doute, demande « say again ».</div>`;
  $("#atc-close").onclick = () => toggleListen(false);
  $("#atc-cs").onchange = (ev) => {
    const v = ev.target.value.trim().toUpperCase();
    store.set("callsign", v);
    const info = callsignInfo(v);
    saveListenCtx({ callsign: v, say: info.sayFull || info.full, say_short: info.sayShort || info.short }).then(() => {
      const raw = listen.items.map(({ id, ts, text, conf, duration, source }) => ({ id, ts, text, conf, duration, source }));
      listen.items = []; listen.current = {}; addEntries(raw); renderListen();
    });
  };
  $("#atc-beep").onchange = (ev) => { listen.beep = ev.target.checked; store.set("atcBeep", listen.beep ? "1" : "0"); if (listen.beep) beep(); };
  $("#atc-others").onchange = (ev) => { listen.showOthers = ev.target.checked; store.set("atcOthers", listen.showOthers ? "1" : "0"); renderListen(); };
  $("#atc-clear").onclick = async () => { try { await api("/api/atc/transcripts", { method: "DELETE" }); } catch {} listen.items = []; listen.current = {}; renderListen(); };
}

async function toggleListen(force) {
  listen.open = force ?? !listen.open;
  $("#atc-panel").hidden = !listen.open;
  document.body.classList.toggle("atc-open", listen.open);
  if (listen.open) {
    listen.unread = 0;
    await loadListenCtx();
    renderListen();
    renderListenPill();
    pollListen();
  }
  if (typeof map !== "undefined" && map.invalidateSize) setTimeout(() => map.invalidateSize(), 220);
}

$("#atc-pill").addEventListener("click", () => toggleListen());
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && listen.open && $("#radio-modal").hidden && $("#apt-modal").hidden) toggleListen(false); });
loadListenCtx().then(pollListen);
if (location.hash === "#ecoute") toggleListen(true);
