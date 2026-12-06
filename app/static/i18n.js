// Langue de l'interface : français (source) ou anglais.
// Le texte est écrit en français dans le code ; en anglais, chaque texte affiché est remplacé
// à la volée grâce au dictionnaire i18n-en.js (phrases exactes + modèles avec {0}, {1}…).
(function () {
  "use strict";
  let lang = "fr";
  try { lang = localStorage.getItem("lang") === "en" ? "en" : "fr"; } catch { /* stockage indisponible */ }
  window.LANG = lang;
  window.LOCALE = lang === "en" ? "en-GB" : "fr-FR";
  window.DEC = lang === "en" ? "." : ",";
  document.documentElement.lang = lang;

  const norm = (s) => s.replace(/\s+/g, " ").trim();
  // reste-t-il du français dans ce morceau ?
  const FRISH = /[àâçéèêëîïôûùüœ]|\b(le|la|les|des|du|une|et|pour|avec|sur|dans|pas|est|tu|ton|ta|de|au|aux|ou|ne|en|piste|vol)\b/i;
  const exact = new Map();
  const buckets = new Map(); // premier mot -> modèles
  const star = [];           // modèles qui commencent par une valeur
  const cache = new Map();

  function compile(fr, en) {
    const parts = fr.split(/\{(\d+)\}/);
    let re = "^", order = [];
    for (let i = 0; i < parts.length; i++) {
      if (i % 2 === 0) re += parts[i].replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      else { re += "([\\s\\S]*?)"; order.push(+parts[i]); }
    }
    const lead = parts[0].slice(0, 2).toLowerCase();
    const lit = parts.filter((_, i) => i % 2 === 0).join("");
    const p = { re: new RegExp(re + "$"), order, en, lit: lit.length,
      // modèle « passe-plat » : il ne fait que traduire les morceaux ({0} · {1}, {0}, {1}…)
      generic: en.replace(/\s/g, "") === fr.replace(/\s/g, "") };
    if (parts[0].length >= 2) {
      if (!buckets.has(lead)) buckets.set(lead, []);
      buckets.get(lead).push(p);
    } else star.push(p);
  }

  function load(dict) {
    if (lang !== "en") return;
    for (const [fr, en] of Object.entries(dict.exact)) exact.set(fr, en);
    for (const [fr, en] of dict.pats) compile(fr, en);
    const byLit = (a, b) => b.lit - a.lit;  // le modèle le plus précis d'abord
    star.sort(byLit); buckets.forEach((l) => l.sort(byLit));
  }

  function trCore(s, depth) {
    if (exact.has(s)) return exact.get(s);
    const r = tryPats(s, depth, false);
    if (r != null) return r;
    if (depth === 0) {
      // symboles en tête (▶, ↻, 📻…) ou ponctuation française en fin (« : »)
      let m = /^([^A-Za-zÀ-ÿ0-9«(“"'{]+)(.+)$/.exec(s);
      if (m) { const t = trCore(m[2], 1); if (t != null) return m[1] + t; }
      m = /^(.+?)\s*([:?!])$/.exec(s);
      if (m) { const t = trCore(m[1], 1); if (t != null) return t + m[2]; }
      m = /^(.+?)(\s*[↗▶▾…]+)$/.exec(s);
      if (m) { const t = trCore(m[1], 1); if (t != null) return t + m[2]; }
    }
    const g = tryPats(s, depth, true);
    if (g != null) return g;
    return depth < 4 ? splitTr(s, depth) : null;
  }

  // Dernier recours : phrases ou morceaux mis bout à bout (« a ; b », « a — b », « Phrase. Phrase. »)
  const SEPS = [/(?<=[.!?])\s+(?=[A-ZÀ-Ý«])/, / ; /, / — /, / : /];
  const JOIN = [" ", "; ", " — ", ": "];
  function splitTr(s, depth) {
    for (let i = 0; i < SEPS.length; i++) {
      const parts = s.split(SEPS[i]);
      if (parts.length < 2) continue;
      let changed = false, ok = true;
      const outp = parts.map((x) => {
        const t = x.trim() ? trCore(x.trim(), depth + 1) : null;
        if (t != null) { changed = true; return t; }
        if (FRISH.test(x)) ok = false;
        return x;
      });
      if (changed && ok) return outp.join(JOIN[i]);
    }
    return null;
  }

  function tryPats(s, depth, generic) {
    const lead = s.slice(0, 2).toLowerCase();
    const lists = [buckets.get(lead), star];
    for (const l of lists) {
      if (!l) continue;
      for (const p of l) {
        if (p.generic !== generic) continue;
        const m = p.re.exec(s);
        if (!m) continue;
        const vals = [];
        p.order.forEach((k, i) => { vals[k] = m[i + 1]; });
        // une valeur est courte (nombre, code, nom) : une longue phrase capturée signale un faux ami
        if (!p.generic && p.lit < 14 && vals.some((v) => v && v.split(" ").length > 6)) continue;
        let changed = false;
        const okv = [];
        const out = p.en.replace(/\{(\d+)\}/g, (_, k) => {
          const v = vals[+k] ?? "";
          if (depth > 3 || !/[a-zàâçéèêëîïôûùü]{2}/i.test(v)) return v;
          const t = trCore(v.trim(), depth + 1);
          if (t == null) return v;
          changed = true; okv[+k] = true;
          return v.replace(v.trim(), t);
        });
        if (p.generic && (!changed || vals.some((v, k) => v && FRISH.test(v) && !okv[k]))) continue;
        return out;
      }
    }
    return null;
  }

  // Traduit une chaîne entière ; renvoie la chaîne d'origine si rien ne correspond.
  function tr(s) {
    if (lang !== "en" || s == null) return s;
    s = String(s);
    const key = norm(s);
    if (!key || !/[A-Za-zÀ-ÿ]/.test(key)) return s;
    let out = cache.get(key);
    if (out === undefined) {
      out = trCore(key, 0);
      if (cache.size > 5000) cache.clear();
      cache.set(key, out);
    }
    if (out == null) return s;
    const lead = s.match(/^\s*/)[0], trail = s.match(/\s*$/)[0];
    return lead + out + trail;
  }
  window.tr = tr;

  // ---------- traduction du DOM ----------
  const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "CODE", "PRE", "SELECT"]);
  const ATTRS = ["placeholder", "title", "aria-label", "alt"];
  const done = new WeakMap();

  function skipped(el) {
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      if (SKIP.has(e.tagName) && e.tagName !== "SELECT") return true;
      if (e.hasAttribute && e.hasAttribute("data-notr")) return true;
    }
    return false;
  }
  function doText(n) {
    if (done.get(n) === n.data) return;
    const p = n.parentElement;
    if (!p || skipped(p)) return;
    const t = tr(n.data);
    if (t !== n.data) n.data = t;
    done.set(n, n.data);
  }
  function doAttrs(el) {
    for (const a of ATTRS) {
      const v = el.getAttribute(a);
      if (v) { const t = tr(v); if (t !== v) el.setAttribute(a, t); }
    }
    if (el.tagName === "INPUT" && (el.type === "button" || el.type === "submit") && el.value) el.value = tr(el.value);
  }
  function walk(root) {
    if (root.nodeType === 3) { doText(root); return; }
    if (root.nodeType !== 1 || root.hasAttribute("data-notr")) return;
    if (SKIP.has(root.tagName) && root.tagName !== "SELECT" && root.tagName !== "INPUT") { if (root.tagName === "TEXTAREA") doAttrs(root); return; }
    doAttrs(root);
    if (root.tagName === "INPUT") return;
    const it = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode: (n) => {
        if (n.nodeType !== 1) return NodeFilter.FILTER_ACCEPT;
        if (n.hasAttribute("data-notr")) return NodeFilter.FILTER_REJECT;
        if (SKIP.has(n.tagName) && n.tagName !== "SELECT" && n.tagName !== "INPUT") { if (n.tagName === "TEXTAREA") doAttrs(n); return NodeFilter.FILTER_REJECT; }
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    let n;
    while ((n = it.nextNode())) {
      if (n.nodeType === 3) doText(n);
      else doAttrs(n);
    }
  }

  if (lang === "en") {
    const obs = new MutationObserver((muts) => {
      for (const m of muts) {
        if (m.type === "childList") m.addedNodes.forEach(walk);
        else if (m.type === "characterData") doText(m.target);
        else if (m.type === "attributes" && m.target.nodeType === 1) doAttrs(m.target);
      }
    });
    obs.observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    const ta = document.querySelector("title");
    document.addEventListener("DOMContentLoaded", () => { walk(document.body); document.title = tr(document.title); });
    // boîtes de dialogue du navigateur
    const _alert = window.alert.bind(window), _confirm = window.confirm.bind(window), _prompt = window.prompt.bind(window);
    window.alert = (m) => _alert(tr(m));
    window.confirm = (m) => _confirm(tr(m));
    window.prompt = (m, d) => _prompt(tr(m), d);
    void ta;
  }

  // Chart.js dessine dans un canvas : on traduit ses libellés avant chaque mise à jour.
  window.i18nChartPlugin = {
    id: "i18n",
    beforeUpdate(chart) {
      if (lang !== "en") return;
      const d = chart.data;
      if (Array.isArray(d.labels)) d.labels = d.labels.map((l) => typeof l === "string" ? tr(l) : l);
      (d.datasets || []).forEach((ds) => { if (typeof ds.label === "string") ds.label = tr(ds.label); });
      const o = chart.options || {};
      const t = o.plugins && o.plugins.title;
      if (t && typeof t.text === "string") t.text = tr(t.text);
      Object.values(o.scales || {}).forEach((sc) => { if (sc && sc.title && typeof sc.title.text === "string") sc.title.text = tr(sc.title.text); });
      const cb = o.plugins && o.plugins.tooltip && o.plugins.tooltip.callbacks;
      if (cb && !cb.__i18n) {
        for (const k of Object.keys(cb)) {
          const f = cb[k];
          if (typeof f === "function") cb[k] = function (...a) { const r = f.apply(this, a); return Array.isArray(r) ? r.map(tr) : typeof r === "string" ? tr(r) : r; };
        }
        cb.__i18n = true;
      }
    },
  };

  window.setLang = (l) => {
    try { localStorage.setItem("lang", l); } catch { /* ignore */ }
    location.reload();
  };
  window.i18nLoad = load;
})();

// Sélecteur de langue (drapeau en haut à droite)
document.addEventListener("DOMContentLoaded", () => {
  const btn = document.getElementById("lang-btn"), menu = document.getElementById("lang-menu");
  if (!btn || !menu) return;
  const cur = menu.querySelector(`[data-setlang="${window.LANG}"] svg`);
  if (cur) document.getElementById("lang-cur").innerHTML = cur.outerHTML.replace(/gb([st])1/g, "gb$10");
  menu.querySelectorAll("[data-setlang]").forEach((b) => b.classList.toggle("on", b.dataset.setlang === window.LANG));
  const close = () => { menu.hidden = true; btn.setAttribute("aria-expanded", "false"); };
  btn.addEventListener("click", (e) => { e.stopPropagation(); menu.hidden = !menu.hidden; btn.setAttribute("aria-expanded", String(!menu.hidden)); });
  document.addEventListener("click", (e) => { if (!menu.hidden && !e.target.closest(".lang-pick")) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  menu.querySelectorAll("[data-setlang]").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.setlang === window.LANG) { close(); return; }
    window.setLang(b.dataset.setlang);
  }));
});

// Fichiers du PC de jeu dans la langue de l'interface, avec un lien vers l'autre langue
document.addEventListener("DOMContentLoaded", () => {
  const link = document.getElementById("pont-link");
  if (!link) return;
  link.href = "/api/bridge/pont.zip?lang=" + window.LANG;
  const alt = document.getElementById("pont-alt");
  if (!alt) return;
  const other = window.LANG === "en" ? "fr" : "en";
  alt.setAttribute("data-notr", "");
  alt.innerHTML = ` <small class="muted">(<a href="/api/bridge/pont.zip?lang=${other}" download>${other === "fr" ? "version française" : "English version"}</a>)</small>`;
});
