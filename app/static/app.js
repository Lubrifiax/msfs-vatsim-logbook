"use strict";
/* Carnet de vol – interface */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = new Intl.NumberFormat(LOCALE);
let regionNames;
try { regionNames = new Intl.DisplayNames([LANG], { type: "region" }); } catch { regionNames = null; }

/* couleurs lues dans le thème (clair ou sombre) au moment où on dessine */
const cssv = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const COLORS = {
  get amber() { return cssv("--accent"); }, get cyan() { return cssv("--cyan"); }, get violet() { return cssv("--violet"); },
  get muted() { return cssv("--muted"); }, get line() { return cssv("--line"); }, get grey() { return cssv("--line-strong"); },
  get sea() { return cssv("--map-sea"); }, get panel() { return cssv("--panel"); },
};
const TILE_URL = "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png";
const TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>';

const state = { flights: [], mapData: null, view: "map", charts: {}, settings: null };

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
}

/** Copie dans le presse-papiers, y compris quand le carnet est ouvert en http:// sur le réseau local
    (le navigateur y refuse l'API moderne) : on passe alors par une zone de texte temporaire. */
async function copyText(text) {
  text = String(text ?? "");
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); return true; } catch { /* on tente l'autre méthode */ }
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;";
  document.body.appendChild(ta);
  ta.focus({ preventScroll: true });
  ta.select();
  ta.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { ok = false; }
  ta.remove();
  return ok;
}

/** Sélectionne le contenu d'un élément : si la copie automatique échoue, il reste Ctrl+C. */
function selectElement(el) {
  if (!el) return;
  const r = document.createRange();
  r.selectNodeContents(el);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(r);
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove("show"), 3500);
}

/* ---------- formats */
const fmtDur = (s) => {
  if (s == null) return "–";
  const m = Math.round(s / 60);
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
};
const fmtDate = (ts, withTime = false) => ts ? new Date(ts * 1000).toLocaleDateString(LOCALE,
  withTime ? { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }
           : { day: "numeric", month: "short", year: "numeric" }) : "–";
const fmtNum = (n) => n == null ? "–" : nf.format(Math.round(n));
const flag = (iso) => iso && iso.length === 2 ? String.fromCodePoint(...[...iso.toUpperCase()].map((c) => 0x1f1a5 + c.charCodeAt(0))) : "";
const country = (iso) => { try { return regionNames ? regionNames.of(iso) : iso; } catch { return iso; } };
const yearOf = (ts) => ts ? new Date(ts * 1000).getFullYear() : null;
const fl = (alt) => alt ? (alt >= 10000 ? `FL${String(Math.round(alt / 100)).padStart(3, "0")}` : `${fmtNum(alt)} ft`) : "–";

/* ---------- navigation */
const VIEW_HOOKS = {};       // vues ajoutées par copilot.js et learn.js
function show(view) {
  state.view = view;
  $$("nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  if (view === "map") { setTimeout(() => { map.invalidateSize(); updateLiveCard(); }, 50); }
  if (view === "log") renderLog();
  if (view === "stats") loadStats();
  if (view === "settings") loadSettings();
  if (view === "plan") initPlanner();
  if (VIEW_HOOKS[view]) VIEW_HOOKS[view]();
  history.replaceState(null, "", `#${view}`);
}
$$("nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));


/* ---------- fonds de carte */
const BASEMAPS = {
  monde: { label: "Monde (intégré, sans Internet)" },
  sombre: { label: "Sombre détaillé", url: TILE_URL, opts: { subdomains: "abcd", maxZoom: 18, attribution: TILE_ATTR } },
  satellite: { label: "Satellite", url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", opts: { maxZoom: 18, attribution: "Imagerie &copy; Esri" } },
  relief: { label: "Relief (OpenTopoMap)", url: "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", opts: { subdomains: "abc", maxZoom: 17, attribution: 'Relief &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA), &copy; OpenStreetMap' } },
  plan: { label: "Plan OpenStreetMap", url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png", opts: { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' } },
};
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch {} },
};
const WORLD_STYLE = {
  get land() { return cssv("--map-land"); }, get visited() { return cssv("--map-visited"); },
  get border() { return cssv("--map-border"); }, get grid() { return cssv("--map-grid"); },
};
const WORLD_MAPS = [];
let worldPromise = null, isoNum = {};
function loadWorld() {
  if (!worldPromise) {
    worldPromise = Promise.all([
      fetch("/static/vendor/countries-50m.json").then((r) => r.json()),
      fetch("/static/vendor/iso-numeric.json").then((r) => r.json()),
    ]).then(([topo, iso]) => {
      isoNum = iso;
      const geo = topojson.feature(topo, topo.objects.countries);
      // rend les contours continus quand ils longent l'antiméridien (Russie, Fidji, Antarctique…)
      const fixRing = (ring) => {
        for (let i = 1; i < ring.length; i++) {
          while (ring[i][0] - ring[i - 1][0] > 180) ring[i][0] -= 360;
          while (ring[i][0] - ring[i - 1][0] < -180) ring[i][0] += 360;
        }
      };
      for (const f of geo.features) {
        const g = f.geometry;
        if (!g) continue;
        if (g.type === "Polygon") g.coordinates.forEach(fixRing);
        if (g.type === "MultiPolygon") g.coordinates.forEach((p) => p.forEach(fixRing));
      }
      return geo;
    });
  }
  return worldPromise;
}

function setupBasemap(m, { control = false, storeKey = "basemap", def = "monde" } = {}) {
  m.createPane("world");
  m.getPane("world").style.zIndex = 150; // sous les tuiles éventuelles
  m.attributionControl && m.attributionControl.addAttribution("Pays : Natural Earth");
  loadWorld().then((geo) => {
    m._worldLayers = [-360, 0, 360].map((off) => L.geoJSON(geo, {
      pane: "world", interactive: false,
      coordsToLatLng: (c) => L.latLng(c[1], c[0] + off),
      style: { color: WORLD_STYLE.border, weight: 0.7, fillColor: WORLD_STYLE.land, fillOpacity: 1 },
    }).addTo(m));
    if (m._visited) paintVisited(m, m._visited);
  }).catch(() => {});
  const grid = [];
  for (let lat = -60; lat <= 60; lat += 30) grid.push([[lat, -540], [lat, 540]]);
  for (let lon = -540; lon <= 540; lon += 30) grid.push([[-85, lon], [85, lon]]);
  m._grid = L.polyline(grid, { pane: "world", color: WORLD_STYLE.grid, weight: 1, interactive: false }).addTo(m);
  WORLD_MAPS.push(m);

  const layers = {};
  for (const b of Object.values(BASEMAPS)) layers[b.label] = b.url ? L.tileLayer(b.url, b.opts) : L.layerGroup();
  const chosen = BASEMAPS[store.get(storeKey)] ? store.get(storeKey) : def;
  layers[BASEMAPS[chosen].label].addTo(m);
  if (control) {
    L.control.layers(layers, null, { position: "topright", collapsed: true }).addTo(m);
    m.on("baselayerchange", (e) => {
      const k = Object.keys(BASEMAPS).find((x) => BASEMAPS[x].label === e.name);
      store.set(storeKey, k);
    });
  }
}

/* ---------- espaces aériens (classes A à G) en surimpression, données Little Navmap envoyées par le pont */
const AS_STYLE = {
  A: { color: "#e5484d", label: "Classe A · IFR seulement" }, B: { color: "#d6409f", label: "Classe B · clairance" },
  C: { color: "#8e4ec6", label: "Classe C · clairance" }, D: { color: "#3e8ee8", label: "Classe D · clairance" },
  E: { color: "#30a46c", label: "Classe E · contrôlé IFR" }, F: { color: "#8b8d98", label: "Classe F" },
  G: { color: "#8b8d98", label: "Classe G · libre" }, R: { color: "#f76b15", label: "Zone réglementée" },
  P: { color: "#e5484d", label: "Zone interdite" }, Q: { color: "#f5a524", label: "Zone dangereuse" },
};
function airspaceOverlay(m, { minZoom = 6, storeKey = "airspaceOn", position = "topleft" } = {}) {
  m.createPane("airspace");
  m.getPane("airspace").style.zIndex = 380;
  const layer = L.layerGroup();
  let on = store.get(storeKey) !== "0", timer = null, lastKey = "", seq = 0;
  const ctl = L.control({ position });
  ctl.onAdd = () => {
    const d = L.DomUtil.create("div", "as-ctl leaflet-bar");
    d.innerHTML = `<label title="Espaces aériens (classes A à G)"><input type="checkbox" ${on ? "checked" : ""}> Espaces</label><div class="as-msg"></div>`;
    L.DomEvent.disableClickPropagation(d);
    d.querySelector("input").onchange = (e) => {
      on = e.target.checked; store.set(storeKey, on ? "1" : "0");
      if (on) { layer.addTo(m); lastKey = ""; refresh(); } else { m.removeLayer(layer); msg(""); }
    };
    return d;
  };
  ctl.addTo(m);
  const msg = (t) => { const e = ctl.getContainer() && ctl.getContainer().querySelector(".as-msg"); if (e) e.textContent = t; };
  if (on) layer.addTo(m);
  async function refresh() {
    if (!on) return;
    if (m.getZoom() < minZoom) { layer.clearLayers(); lastKey = ""; msg("zoome pour les voir"); return; }
    const b = m.getBounds().pad(0.15), w = b.getWest(), e = b.getEast();
    const q = { minlat: b.getSouth().toFixed(2), maxlat: b.getNorth().toFixed(2), minlon: (((w + 540) % 360) - 180).toFixed(2), maxlon: (((w + 540) % 360) - 180 + (e - w)).toFixed(2) };
    const key = Object.values(q).join(",");
    if (key === lastKey) return;
    lastKey = key;
    const my = ++seq;
    let geo;
    try { geo = await api(`/api/airspace/bbox?${new URLSearchParams(q)}`); } catch { return; }
    if (my !== seq) return;
    layer.clearLayers();
    if (!geo.features.length) { msg(geo.too_wide ? "zoome pour les voir" : "aucune donnée ici (pont + Little Navmap)"); return; }
    msg("");
    const shift = Math.round((m.getCenter().lng - (+q.minlon + +q.maxlon) / 2) / 360) * 360;
    // les grands espaces d'abord, les petits (CTR) par-dessus pour rester cliquables
    const isBig = (f) => { const c = f.geometry.coordinates[0], xs = c.map((x) => x[0]), ys = c.map((x) => x[1]);
      return Math.max(...xs) - Math.min(...xs) > 4 || Math.max(...ys) - Math.min(...ys) > 3; };
    geo.features.sort((a, b2) => "GFEDCBA".indexOf(a.properties.cls) - "GFEDCBA".indexOf(b2.properties.cls));
    L.geoJSON(geo, {
      pane: "airspace",
      coordsToLatLng: (c) => L.latLng(c[1], c[0] + shift),
      style: (f) => {
        const st = AS_STYLE[f.properties.cls] || AS_STYLE.G, big = isBig(f);
        return { color: st.color, weight: big ? 1 : 1.6, opacity: big ? 0.55 : 0.85, fillColor: st.color, fillOpacity: big ? 0 : 0.07,
          dashArray: "RPQE".includes(f.properties.cls) ? "5 4" : null, interactive: !big };
      },
      onEachFeature: (f, l) => {
        if (isBig(f)) return;               // les très grands espaces (régions, FIR) : contour seul, pas d'infobulle partout
        const p = f.properties, st = AS_STYLE[p.cls] || AS_STYLE.G;
        l.bindTooltip(`<b data-notr>${esc(p.name)}</b><br><span>${esc(st.label)}</span><br><span>${esc(p.limits)}</span>${p.freq ? `<br><span data-notr>${esc(p.freq_name || "")} ${p.freq.toFixed(3)}</span>` : ""}`, { sticky: true });
      },
    }).addTo(layer);
  }
  const later = () => { clearTimeout(timer); timer = setTimeout(refresh, 350); };
  m.on("moveend zoomend", later);
  later();
  return { layer, refresh: () => { lastKey = ""; refresh(); } };
}

function paintVisited(m, isoSet) {
  m._visited = isoSet;
  if (!m._worldLayers) return;
  const nums = new Set([...isoSet].map((c) => isoNum[c]).filter(Boolean));
  m._worldLayers.forEach((l) => l.setStyle((f) => ({ fillColor: nums.has(f.id) ? WORLD_STYLE.visited : WORLD_STYLE.land })));
}

/* ---------- thème clair / sombre / auto (suit le système) */
const THEMES = ["auto", "light", "dark"], THEME_TXT = { auto: "Thème : auto", light: "Thème : clair", dark: "Thème : sombre" };
function applyTheme(t, redraw = true) {
  if (t === "light" || t === "dark") document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  const txt = document.getElementById("theme-txt");
  if (txt) txt.textContent = THEME_TXT[t] || THEME_TXT.auto;
  if (!redraw) return;
  for (const m of WORLD_MAPS) {
    (m._worldLayers || []).forEach((l) => l.setStyle({ color: WORLD_STYLE.border }));
    if (m._visited) paintVisited(m, m._visited); else (m._worldLayers || []).forEach((l) => l.setStyle({ fillColor: WORLD_STYLE.land }));
    if (m._grid) m._grid.setStyle({ color: WORLD_STYLE.grid });
  }
  if (typeof Chart !== "undefined") { Chart.defaults.color = COLORS.muted; Chart.defaults.borderColor = COLORS.line; }
  try { if (state.flights.length) drawMap(); } catch { /* carte pas prête */ }
  try { if (state.view === "stats") loadStats(); } catch { /* ignore */ }
  document.dispatchEvent(new CustomEvent("themechange"));
}
applyTheme(store.get("theme") || "auto", false);
document.getElementById("theme-btn")?.addEventListener("click", () => {
  const cur = store.get("theme") || "auto", next = THEMES[(THEMES.indexOf(cur) + 1) % THEMES.length];
  store.set("theme", next);
  applyTheme(next);
});
matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => { if ((store.get("theme") || "auto") === "auto") applyTheme("auto"); });

/* ---------- carte principale */
const map = L.map("map", { worldCopyJump: true, zoomControl: false, minZoom: 2 }).setView([35, 5], 3);
L.control.zoom({ position: "topright" }).addTo(map);
setupBasemap(map, { control: true });
airspaceOverlay(map, { storeKey: "airspaceMain", position: "topright" });
const flightLayer = L.layerGroup().addTo(map);
const airportLayer = L.layerGroup().addTo(map);
const liveLayer = L.layerGroup().addTo(map);

function planeIcon(hdg, cls = "") {
  return L.divIcon({
    className: `plane-icon ${cls}`, iconSize: [28, 28], iconAnchor: [14, 14],
    html: `<svg width="28" height="28" viewBox="0 0 24 24" style="transform:rotate(${hdg || 0}deg)"><path fill="currentColor" d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5z"/></svg>`,
  });
}

function drawMap() {
  const d = state.mapData;
  if (!d) return;
  const year = $("#map-year").value;
  const list = d.flights.filter((f) => !year || String(yearOf(f.date)) === year);
  flightLayer.clearLayers();
  airportLayer.clearLayers();
  const bounds = [];
  const visits = {};
  let hours = 0, dist = 0;
  for (const f of list) {
    hours += (f.duration_s || 0) / 3600;
    dist += f.distance_nm || 0;
    const p = f.paths;
    let pts = p.track || p.planned || p.gc;
    if (!pts) continue;
    const color = f.status === "inflight" ? "#f472b6" : p.track ? COLORS.cyan : f.status === "offline" ? COLORS.violet : COLORS.amber;
    const line = L.polyline(pts, { color, weight: 2, opacity: 0.75, smoothFactor: 1.5 })
      .bindTooltip(`<b class="mono">${esc(f.dep || "?")} → ${esc(f.arr || "?")}</b><br>${esc(f.callsign || "")} · ${esc(f.aircraft || "")}<br>${fmtDate(f.date)}`, { sticky: true })
      .on("mouseover", (e) => e.target.setStyle({ weight: 4, opacity: 1 }))
      .on("mouseout", (e) => e.target.setStyle({ weight: 2, opacity: 0.75 }))
      .on("click", () => openFlight(f.id));
    line.addTo(flightLayer);
    bounds.push(...pts);
    for (const side of ["dep", "arr"]) if (f[side]) visits[f[side]] = (visits[f[side]] || 0) + 1;
  }
  const visitedCountries = new Set();
  for (const a of d.airports) {
    const n = visits[a.code];
    if (!n) continue;
    if (a.country) visitedCountries.add(a.country);
    L.circleMarker([a.lat, a.lon], {
      radius: Math.min(14, 3 + Math.sqrt(n) * 2), color: "#fff", weight: 1, fillColor: COLORS.amber, fillOpacity: 0.85,
    }).bindPopup(`<b class="mono">${esc(a.code)}</b> ${flag(a.country)}<br>${esc(a.name || "")}<br><span class="muted">${n} passage${n > 1 ? "s" : ""}</span><br><button class="btn mini" style="margin-top:6px" data-apt="${esc(a.code)}">Pistes et tour de piste</button> <button class="btn mini" style="margin-top:6px" data-taxi="${esc(a.code)}">Plan de roulage</button>`)
      .addTo(airportLayer);
  }
  // bout de trace sans aérodrome reconnu (posé hors terrain, vol interrompu) : on marque quand même le point
  const known = new Set(d.airports.map((a) => a.code));
  for (const f of list) {
    const pts = f.paths.track;
    if (!pts || pts.length < 2) continue;
    for (const side of ["dep", "arr"]) {
      if (side === "arr" && f.status === "inflight") continue;
      if (f[side] && known.has(f[side])) continue;
      const pt = side === "dep" ? pts[0] : pts[pts.length - 1];
      L.circleMarker(pt, { radius: 5, color: COLORS.amber, weight: 2, fillColor: COLORS.sea, fillOpacity: 1, dashArray: "2 2" })
        .bindTooltip(side === "dep" ? "Départ : aucun aérodrome reconnu à moins de 8 NM"
          : f.status === "incomplete" ? "Fin de la trace : vol interrompu avant l'atterrissage"
            : "Arrivée : aucun aérodrome reconnu à moins de 8 NM")
        .on("click", () => openFlight(f.id))
        .addTo(airportLayer);
    }
  }
  $("#mk-flights").textContent = fmtNum(list.length);
  $("#mk-hours").textContent = fmtNum(hours);
  $("#mk-dist").textContent = fmtNum(dist);
  $("#mk-airports").textContent = fmtNum(Object.keys(visits).length);
  if (bounds.length && !drawMap._fitted) {
    map.fitBounds(L.latLngBounds(bounds).pad(0.15), { maxZoom: 7 });
    drawMap._fitted = true;
  }
  paintVisited(map, visitedCountries);
  drawLive(d.live, d.sim);
  updateLiveCard();
}

function drawLive(live, simSt) {
  liveLayer.clearLayers();
  const sp = $("#sim-pill");
  if (simSt && simSt.connected && simSt.position) {
    const p = simSt.position;
    sp.hidden = false;
    sp.classList.add("on");
    $("#sim-txt").textContent = `MSFS · ${p.atc_id || "avion"} · ${p.on_ground ? "au sol" : fl(p.alt)}`;
    L.marker([p.lat, p.lon], { icon: planeIcon(p.hdg, "sim"), zIndexOffset: 900 })
      .bindPopup(`<b>Flight Simulator</b><br>${esc(simSt.title || "")}<br>${p.on_ground ? "Au sol" : `${fl(p.alt)} · ${p.gs} kt`}`)
      .addTo(liveLayer);
  } else {
    sp.hidden = true;
    sp.classList.remove("on");
  }
  const pill = $("#live-pill");
  if (live && live.online && live.position) {
    const p = live.position;
    pill.classList.add("on");
    $("#live-txt").textContent = `${live.callsign} · ${p.dep || "?"}→${p.arr || "?"} · ${fl(p.alt)}`;
    L.marker([p.lat, p.lon], { icon: planeIcon(p.hdg), zIndexOffset: 1000 })
      .bindPopup(`<b>${esc(live.callsign)}</b> en ligne<br>${esc(p.aircraft || "")} · ${fl(p.alt)} · ${p.gs} kt`)
      .addTo(liveLayer);
  } else {
    pill.classList.remove("on");
    $("#live-txt").textContent = live && live.message && live.message.startsWith("Erreur") ? "Suivi en erreur" : "Hors ligne";
  }
}

$("#map-year").addEventListener("change", () => { drawMap._fitted = false; drawMap(); });
$("#sim-pill").addEventListener("click", () => {
  const s = state.mapData && state.mapData.sim;
  if (s && s.connected && s.position) { show("map"); map.flyTo([s.position.lat, s.position.lon], 8); }
});
$("#live-pill").addEventListener("click", () => {
  const live = state.mapData && state.mapData.live;
  if (live && live.online && live.position) { show("map"); map.flyTo([live.position.lat, live.position.lon], 7); }
});

/* ---------- données */
async function loadAll() {
  const [flights, mapData] = await Promise.all([api("/api/flights?include_hidden=true"), api("/api/map")]);
  state.flights = flights;
  state.mapData = mapData;
  fillYears();
  drawMap();
  if (state.view === "log") renderLog();
  if (!flights.length) maybeOnboard();
}

function fillYears() {
  const years = [...new Set(state.flights.map((f) => yearOf(f.date)).filter(Boolean))].sort((a, b) => b - a);
  for (const id of ["#map-year", "#log-year", "#stats-year"]) {
    const sel = $(id);
    const cur = sel.value;
    const first = sel.options[0].outerHTML;
    sel.innerHTML = first + years.map((y) => `<option value="${y}">${y}</option>`).join("");
    sel.value = cur;
  }
}

async function maybeOnboard() {
  const s = await api("/api/settings");
  if (!s.simbrief_username && !s.simbrief_userid && !s.vatsim_cid) {
    toast("Bienvenue ! Commence par renseigner tes comptes dans Réglages.");
    show("settings");
  }
}

/* ---------- journal */
// explication de la distance affichée dans le journal
function distTitle(f) {
  if (!f.distance_nm) return "Distance inconnue : aérodromes absents de la base et pas de trace enregistrée";
  if (f.local) return "Vol local (départ = arrivée) : distance parcourue d'après la trace";
  if (f.distance_src === "trace") return "* Distance parcourue d'après la trace (aérodrome absent de la base)";
  if (f.distance_src === "plan") return "* Distance de la route du plan de vol (aérodrome absent de la base)";
  return "Distance directe entre les deux aérodromes";
}

const logSel = new Set();
function logSelBar() {
  const bar = $("#log-selbar");
  if (!bar) return;
  const n = logSel.size;
  bar.hidden = !n;
  $("#log-selcount").textContent = `${n} vol${n > 1 ? "s" : ""} sélectionné${n > 1 ? "s" : ""}`;
  const all = $("#log-all");
  if (all) {
    const boxes = $$("#log-table tbody .log-check");
    const on = boxes.filter((b) => b.checked).length;
    all.checked = boxes.length > 0 && on === boxes.length;
    all.indeterminate = on > 0 && on < boxes.length;
  }
}
async function deleteFlights(ids) {
  if (!ids.length) return;
  const one = ids.length === 1;
  if (!confirm(one
    ? "Supprimer définitivement ce vol du carnet ?\n\nLa trace, les atterrissages, le plan SimBrief associé et tes notes seront effacés. Il ne sera pas réimporté depuis VATSIM ou SimBrief."
    : `Supprimer définitivement ces ${ids.length} vols du carnet ?\n\nLeurs traces, atterrissages, plans SimBrief associés et notes seront effacés. Ils ne seront pas réimportés depuis VATSIM ou SimBrief.`)) return false;
  let r;
  try {
    r = await api("/api/flights/delete", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }),
    });
  } catch (e) { toast(e.message); return false; }
  ids.forEach((id) => logSel.delete(id));
  toast(r.deleted === 1 ? "Vol supprimé" : `${r.deleted} vols supprimés`
    + (r.skipped ? ` · ${r.skipped} ignoré${r.skipped > 1 ? "s" : ""} (vol en cours)` : ""));
  await loadAll();
  return true;
}

function renderLog() {
  const q = $("#log-search").value.trim().toLowerCase();
  const year = $("#log-year").value;
  const showPlanned = $("#log-planned").checked;
  const showHidden = $("#log-hidden").checked;
  const list = state.flights.filter((f) => {
    if (f.hidden && !showHidden) return false;
    if (f.status === "planned" && !showPlanned) return false;
    if (year && String(yearOf(f.date)) !== year) return false;
    if (q) {
      const hay = [f.dep, f.arr, f.dep_name, f.arr_name, f.dep_city, f.arr_city, f.callsign, f.aircraft,
        f.aircraft_name, f.airline, f.registration, f.notes].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const counted = list.filter((f) => f.counted);
  $("#log-count").textContent = `${list.length} ligne${list.length > 1 ? "s" : ""} · ${fmtNum(counted.reduce((a, f) => a + (f.duration_s || 0), 0) / 3600)} h de vol`;
  if (!list.length) {
    $("#log-table").innerHTML = `<div class="empty"><b>Aucun vol à afficher</b>${state.flights.length ? "Essaie d'élargir les filtres." : "Renseigne tes comptes dans Réglages ou importe des OFP SimBrief."}</div>`;
    logSel.clear();
    logSelBar();
    return;
  }
  const rows = list.map((f) => {
    const tags = [];
    if (f.kind === "vatsim") tags.push('<span class="tag vatsim">VATSIM</span>');
    if (f.ofp_id) tags.push('<span class="tag simbrief">SimBrief</span>');
    if (f.kind === "sim" || f.sim_session) tags.push('<span class="tag sim">MSFS</span>');
    if (f.has_track) tags.push('<span class="tag track">Trace</span>');
    if (f.status === "inflight") tags.push('<span class="tag inflight">En vol</span>');
    if (f.status === "incomplete") tags.push('<span class="tag planned">Incomplet</span>');
    if (f.status === "planned") tags.push('<span class="tag planned">Planifié</span>');
    if (f.status === "offline") tags.push('<span class="tag offline">Hors ligne</span>');
    if (f.hidden) tags.push('<span class="tag hidden">Masqué</span>');
    return `<tr data-id="${esc(f.id)}" class="${f.counted ? "" : "dim"}${logSel.has(f.id) ? " sel" : ""}">
      <td class="cb"><input type="checkbox" class="log-check" aria-label="Sélectionner" ${logSel.has(f.id) ? "checked" : ""} ${f.status === "inflight" ? "disabled" : ""}></td>
      <td>${fmtDate(f.date)}<br><small class="muted">${f.date ? new Date(f.date * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) : ""}</small></td>
      <td class="mono hide-xs">${esc(f.callsign || "–")}</td>
      <td><div class="route-cell">
        <div><span class="icao">${esc(f.dep || "????")}</span><small>${flag(f.dep_country)} ${esc(f.dep_city || f.dep_name || "")}</small></div>
        <span class="muted">→</span>
        <div><span class="icao">${esc(f.arr || "????")}</span><small>${flag(f.arr_country)} ${esc(f.arr_city || f.arr_name || "")}</small></div>
      </div></td>
      <td class="mono">${esc(f.aircraft || "–")}</td>
      <td class="num">${fmtDur(f.duration_s ?? f.planned_ete_s)}</td>
      <td class="num hide-sm" title="${esc(distTitle(f))}">${f.distance_nm ? fmtNum(f.distance_nm) + " NM" + (f.distance_src === "trace" || f.distance_src === "plan" ? "*" : "") : "–"}</td>
      <td class="hide-sm">${tags.join("")}</td>
    </tr>`;
  }).join("");
  $("#log-table").innerHTML = `<table class="log"><thead><tr><th class="cb"><input type="checkbox" id="log-all" aria-label="Tout sélectionner"></th><th>Date</th><th class="hide-xs">Indicatif</th><th>Trajet</th><th>Avion</th>
    <th class="num">Durée</th><th class="num hide-sm">Distance</th><th class="hide-sm">Sources</th></tr></thead><tbody>${rows}</tbody></table>`;
  $$("#log-table tbody tr").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.closest(".cb")) return;
    openFlight(tr.dataset.id);
  }));
  $$("#log-table tbody .log-check").forEach((cb) => cb.addEventListener("change", () => {
    const tr = cb.closest("tr");
    if (cb.checked) logSel.add(tr.dataset.id); else logSel.delete(tr.dataset.id);
    tr.classList.toggle("sel", cb.checked);
    logSelBar();
  }));
  $$("#log-table tbody td.cb").forEach((td) => td.addEventListener("click", (e) => {
    if (e.target.tagName !== "INPUT") { const cb = $("input", td); if (!cb.disabled) { cb.checked = !cb.checked; cb.dispatchEvent(new Event("change")); } }
  }));
  $("#log-all").addEventListener("change", (e) => {
    $$("#log-table tbody .log-check").forEach((cb) => {
      if (cb.disabled) return;
      cb.checked = e.target.checked;
      const tr = cb.closest("tr");
      if (cb.checked) logSel.add(tr.dataset.id); else logSel.delete(tr.dataset.id);
      tr.classList.toggle("sel", cb.checked);
    });
    logSelBar();
  });
  // la sélection ne garde que les vols encore affichés
  const shown = new Set(list.map((f) => f.id));
  [...logSel].forEach((id) => { if (!shown.has(id)) logSel.delete(id); });
  logSelBar();
}
$("#log-seldel").addEventListener("click", () => deleteFlights([...logSel]));
$("#log-selclear").addEventListener("click", () => {
  logSel.clear();
  $$("#log-table tbody .log-check").forEach((cb) => { cb.checked = false; cb.closest("tr").classList.remove("sel"); });
  logSelBar();
});
["#log-search", "#log-year", "#log-planned", "#log-hidden"].forEach((s) => $(s).addEventListener("input", renderLog));

/* ---------- détail d'un vol */
let detailMap = null;
function closeDrawer() {
  $("#drawer").classList.remove("open");
  $("#drawer-bg").classList.remove("open");
  if (detailMap) { detailMap.remove(); detailMap = null; }
  if (state.charts.profile) { state.charts.profile.destroy(); state.charts.profile = null; }
}
$("#drawer-bg").addEventListener("click", closeDrawer);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });

async function openFlight(id) {
  let f;
  try { f = await api(`/api/flights/${encodeURIComponent(id)}`); } catch (e) { toast(e.message); return; }
  closeDrawer();
  const d = $("#drawer");
  const statusOpts = f.kind === "simbrief"
    ? [["", "Planifié (non compté)"], ["flown", "Volé hors ligne (compté)"], ["hidden", "Masqué"]]
    : f.kind === "sim"
      ? [["", "Automatique (compté une fois posé)"], ["flown", "Toujours compter ce vol"], ["hidden", "Masqué"]]
      : [["", "Compté dans les statistiques"], ["hidden", "Masqué"]];
  const curStatus = f.override_status || "";
  const diff = f.duration_s && f.planned_ete_s && f.kind === "vatsim" ? Math.round((f.duration_s - f.planned_ete_s) / 60) : null;
  const facts = [
    ["Avion", `${esc(f.aircraft || "–")}`, esc(f.aircraft_name || "")],
    ["Immatriculation", esc(f.registration || "–"), ""],
    ["Durée", fmtDur(f.duration_s), f.kind === "vatsim" ? "connexion VATSIM" : f.kind === "sim" ? "décollage → atterrissage" : "estimée"],
    ["Durée prévue", fmtDur(f.planned_ete_s), diff != null ? `${diff > 0 ? "+" : ""}${diff} min d'écart` : ""],
    [f.distance_src === "trace" ? "Distance parcourue" : f.distance_src === "plan" ? "Distance (plan)" : "Distance directe",
      f.distance_nm ? `${fmtNum(f.distance_nm)} NM` : "–",
      f.local ? "vol local (départ = arrivée), d'après la trace" : f.planned_distance_nm && f.distance_src !== "plan" ? `route : ${fmtNum(f.planned_distance_nm)} NM` : ""],
    ["Croisière", fl(f.cruise_alt), ""],
    ["Carburant bloc", f.block_fuel ? `${fmtNum(f.block_fuel)} ${esc(f.fuel_units || "")}` : "–", f.trip_fuel ? `trajet : ${fmtNum(f.trip_fuel)}` : ""],
    ["Passagers", f.pax != null ? fmtNum(f.pax) : "–", ""],
  ];
  d.innerHTML = `
    <div class="d-head">
      <button class="close" aria-label="Fermer">×</button>
      <div class="d-route">
        <div class="ap"><b>${esc(f.dep || "????")}</b><span>${flag(f.dep_country)} ${esc(f.dep_name || "")}</span></div>
        <div class="mid"><span>${f.distance_nm ? fmtNum(f.distance_nm) + " NM" : ""}</span></div>
        <div class="ap" style="text-align:right"><b>${esc(f.arr || "????")}</b><span>${flag(f.arr_country)} ${esc(f.arr_name || "")}</span></div>
      </div>
      <div class="d-sub"><span class="mono">${esc(f.callsign || "")}</span> · ${fmtDate(f.date, true)} ${f.end ? "→ " + new Date(f.end * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) : ""}
        &nbsp;${f.kind === "vatsim" ? '<span class="tag vatsim">VATSIM</span>' : ""}${f.kind === "sim" || f.sim_session ? '<span class="tag sim">MSFS</span>' : ""}${f.status === "inflight" ? '<span class="tag inflight">En vol</span>' : ""}${f.ofp_id ? '<span class="tag simbrief">SimBrief</span>' : ""}${f.has_track ? '<span class="tag track">Trace</span>' : ""}</div>
    </div>
    <div class="d-body">
      <div id="detail-map"></div>
      <div id="landing-block"></div>
      <div class="card" id="profile-card" style="display:none"><h2 id="profile-title">Profil</h2><div class="chart-box" style="height:180px"><canvas id="ch-profile"></canvas></div></div>
      <div class="facts">${facts.map(([k, v, s]) => `<div class="fact"><span>${k}</span><b>${v}</b>${s ? `<br><small>${s}</small>` : ""}</div>`).join("")}</div>
      ${f.route ? `<div><div class="muted" style="margin-bottom:6px;font-size:12px">ROUTE</div><div class="route-str">${esc(f.route)}</div></div>` : ""}
      ${(f.downloads || []).length ? `<div><div class="muted" style="margin-bottom:6px;font-size:12px">FICHIERS SIMBRIEF${f.dep_rwy ? ` · PISTES ${esc(f.dep_rwy)} → ${esc(f.arr_rwy || "?")}` : ""}</div><div class="dl-list">${f.downloads.filter((d) => /mfs|msfs/i.test(d.code) || /MSFS|FS20|Microsoft/i.test(d.name)).concat(f.downloads.filter((d) => !(/mfs|msfs/i.test(d.code) || /MSFS|FS20|Microsoft/i.test(d.name))).slice(0, 4)).map((d) => `<a class="btn" href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.name)}</a>`).join("")}</div></div>` : ""}
      <div class="card d-actions">
        <h2 style="margin:0">Mon carnet</h2>
        <select id="d-status">${statusOpts.map(([v, l]) => `<option value="${v}" ${v === curStatus ? "selected" : ""}>${l}</option>`).join("")}</select>
        <textarea id="d-notes" placeholder="Notes : météo, atterrissage, contrôleurs…">${esc(f.notes || "")}</textarea>
        <div style="display:flex;gap:10px;justify-content:space-between">
          <button class="btn primary" id="d-save">Enregistrer</button>
          ${f.status === "inflight" ? "" : `<button class="btn danger" id="d-del">${f.kind === "simbrief" ? "Supprimer ce plan" : "Supprimer ce vol"}</button>`}
        </div>
      </div>
    </div>`;
  d.classList.add("open");
  $("#drawer-bg").classList.add("open");
  $(".close", d).addEventListener("click", closeDrawer);
  $("#d-save").addEventListener("click", async () => {
    await api(`/api/flights/${encodeURIComponent(f.id)}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: $("#d-status").value || null, notes: $("#d-notes").value }),
    });
    toast("Vol mis à jour");
    closeDrawer();
    await loadAll();
  });
  const del = $("#d-del");
  if (del) del.addEventListener("click", async () => {
    closeDrawer();
    await deleteFlights([f.id]);
  });

  setTimeout(() => drawDetail(f), 240); // après l'animation du panneau
}

function drawDetail(f) {
  detailMap = L.map("detail-map", { zoomControl: true, attributionControl: false });
  setupBasemap(detailMap);
  const p = f.paths;
  const all = [];
  if (p.gc) { L.polyline(p.gc, { color: COLORS.grey, weight: 1, dashArray: "2 6" }).addTo(detailMap); all.push(...p.gc); }
  if (p.planned) {
    L.polyline(p.planned.map((x) => [x[0], x[1]]), { color: COLORS.amber, weight: 2, dashArray: "6 6", opacity: 0.9 }).addTo(detailMap);
    p.planned.forEach((x, i) => {
      if (i === 0 || i === p.planned.length - 1 || !x[3]) return;
      L.circleMarker([x[0], x[1]], { radius: 2, color: COLORS.amber, weight: 1, fillOpacity: 1 })
        .bindTooltip(`${esc(x[3])} · ${fl(x[2])}`).addTo(detailMap);
    });
    all.push(...p.planned);
  }
  if (p.track) { L.polyline(p.track.map((x) => [x[0], x[1]]), { color: COLORS.cyan, weight: 3 }).addTo(detailMap); all.push(...p.track); }
  for (const side of ["dep", "arr"]) {
    if (f[`${side}_lat`] != null) {
      const pt = side === "dep" ? (all[0] || [f.dep_lat, f.dep_lon]) : (all[all.length - 1] || [f.arr_lat, f.arr_lon]);
      const lon = f[`${side}_lon`] + 360 * Math.round((pt[1] - f[`${side}_lon`]) / 360);
      L.circleMarker([f[`${side}_lat`], lon],
        { radius: 6, color: "#fff", weight: 2, fillColor: COLORS.amber, fillOpacity: 1 })
        .bindTooltip(`<b>${esc(f[side])}</b>`, { permanent: true, direction: side === "dep" ? "left" : "right", className: "" }).addTo(detailMap);
    }
  }
  if (all.length) detailMap.fitBounds(L.latLngBounds(all.map((x) => [x[0], x[1]])).pad(0.2));
  else detailMap.setView([46, 2], 4);

  // profil d'altitude en fonction de la distance : prévu (OFP) et réellement volé, superposés
  const cumul = (pts) => { let c = 0; return pts.map((x, i) => { if (i) { const a = pts[i - 1]; c += gcNm(a[0], a[1], x[0], x[1]); } return { x: Math.round(c * 10) / 10, y: x[2] }; }); };
  const sets = [];
  if (p.planned && p.planned.length > 3) sets.push({ label: "Prévu", data: cumul(p.planned), borderColor: COLORS.amber, borderDash: [6, 4], backgroundColor: "transparent", fill: false, pointRadius: 0, borderWidth: 2, tension: 0.15 });
  if (p.track && p.track.length > 5) sets.push({ label: "Volé", data: cumul(p.track), borderColor: COLORS.cyan, backgroundColor: "rgba(69,208,200,.12)", fill: true, pointRadius: 0, borderWidth: 2, tension: 0.2 });
  if (sets.length) {
    $("#profile-card").style.display = "";
    $("#profile-title").textContent = sets.length === 2 ? "Profil prévu et volé (altitude en ft, distance en NM)" : sets[0].label === "Volé" ? "Profil volé (altitude en ft, distance en NM)" : "Profil prévu (altitude en ft, distance en NM)";
    const o = chartOpts({ legend: sets.length > 1, xTicks: 8 });
    o.scales.x = { type: "linear", grid: { display: false }, ticks: { maxTicksLimit: 8 }, title: { display: false } };
    o.interaction = { mode: "nearest", axis: "x", intersect: false };
    o.plugins.tooltip = { callbacks: { title: (it) => `${fmtNum(Math.round(it[0].parsed.x))} NM`, label: (it) => `${it.dataset.label} : ${fmtNum(it.parsed.y)} ft` } };
    state.charts.profile = new Chart($("#ch-profile"), { type: "line", data: { datasets: sets }, options: o });
  }
  if (typeof renderLandingBlock === "function") renderLandingBlock(f);
}

function gcNm(la1, lo1, la2, lo2) {
  const r = Math.PI / 180, dla = (la2 - la1) * r, dlo = (lo2 - lo1) * r;
  const a = Math.sin(dla / 2) ** 2 + Math.cos(la1 * r) * Math.cos(la2 * r) * Math.sin(dlo / 2) ** 2;
  return 2 * 3440.065 * Math.asin(Math.min(1, Math.sqrt(a)));
}

/* ---------- statistiques */
Chart.defaults.color = COLORS.muted;
Chart.defaults.locale = LOCALE;
if (window.i18nChartPlugin) Chart.register(window.i18nChartPlugin);
Chart.defaults.borderColor = COLORS.line;
Chart.defaults.font.family = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif";

function chartOpts({ legend = true, xTicks = 12, stacked = false } = {}) {
  return {
    responsive: true, maintainAspectRatio: false, animation: { duration: 400 },
    interaction: { mode: "index", intersect: false },
    plugins: { legend: { display: legend, labels: { boxWidth: 12 } } },
    scales: {
      x: { grid: { display: false }, ticks: { maxTicksLimit: xTicks, autoSkip: true, maxRotation: 0 }, stacked },
      y: { beginAtZero: true, grid: { color: "rgba(34,48,79,.6)" }, stacked },
    },
  };
}

function setChart(key, canvas, config) {
  if (state.charts[key]) state.charts[key].destroy();
  state.charts[key] = new Chart(canvas, config);
}

function rank(el, items, labelFn, valFn, subFn) {
  if (!items.length) { el.innerHTML = '<li class="muted">Pas encore de données</li>'; return; }
  const max = Math.max(...items.map(valFn));
  el.innerHTML = items.map((it) => `<li><span class="lbl" title="${esc(subFn ? subFn(it) : "")}">${esc(labelFn(it))}</span>
    <div><div class="bar"><i style="width:${(valFn(it) / max) * 100}%"></i></div>${subFn ? `<small>${esc(subFn(it))}</small>` : ""}</div>
    <span class="val">${valFn(it)}</span></li>`).join("");
}

async function loadStats() {
  const year = $("#stats-year").value;
  const s = await api(`/api/stats${year ? `?year=${year}` : ""}`);
  const t = s.totals;
  const kpi = (v, l, sub = "") => `<div class="kpi"><b>${v}</b><span>${l}</span>${sub ? `<small>${sub}</small>` : ""}</div>`;
  $("#kpis").innerHTML = [
    kpi(fmtNum(t.flights), "vols", `${t.vatsim_flights} VATSIM · ${t.sim_flights} suivis MSFS · ${t.offline_flights} hors ligne`),
    kpi(fmtNum(t.hours), "heures de vol", `moyenne ${fmtDur(t.avg_duration_min * 60)}`),
    kpi(fmtNum(t.distance_nm), "milles nautiques", `${(t.distance_nm / 21600).toFixed(2).replace(".", DEC)} tour(s) du monde`),
    kpi(fmtNum(t.airports), "aéroports"),
    kpi(fmtNum(t.countries), "pays", `${t.continents} continent${t.continents > 1 ? "s" : ""}`),
    kpi(fmtNum(t.aircraft_types), "types d'avions"),
    kpi(s.planned_vs_actual.avg_diff_min != null ? `${s.planned_vs_actual.avg_diff_min > 0 ? "+" : ""}${String(s.planned_vs_actual.avg_diff_min).replace(".", DEC)} min` : "–",
      "écart réel / prévu", `sur ${s.planned_vs_actual.count} vol${s.planned_vs_actual.count > 1 ? "s" : ""} VATSIM + SimBrief`),
  ].join("");

  const mLabels = s.monthly.map((m) => new Date(m.month + "-01T00:00:00").toLocaleDateString(LOCALE, { month: "short", year: "2-digit" }));
  setChart("monthly", $("#ch-monthly"), {
    data: {
      labels: mLabels,
      datasets: [
        { type: "bar", label: "Heures", data: s.monthly.map((m) => m.hours), backgroundColor: COLORS.amber, borderRadius: 4, yAxisID: "y" },
        { type: "line", label: "Vols", data: s.monthly.map((m) => m.flights), borderColor: COLORS.cyan, backgroundColor: COLORS.cyan, pointRadius: 2, tension: 0.3, yAxisID: "y1" },
      ],
    },
    options: { ...chartOpts(), scales: { ...chartOpts().scales, y1: { position: "right", beginAtZero: true, grid: { display: false }, ticks: { precision: 0 } } } },
  });
  const days = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];
  setChart("weekday", $("#ch-weekday"), {
    type: "bar", data: { labels: days, datasets: [{ data: s.weekday, backgroundColor: COLORS.cyan, borderRadius: 4 }] },
    options: { ...chartOpts({ legend: false }), scales: { ...chartOpts().scales, y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "rgba(34,48,79,.6)" } } } },
  });
  setChart("hour", $("#ch-hour"), {
    type: "bar", data: { labels: s.hour.map((_, i) => `${i}h`), datasets: [{ data: s.hour, backgroundColor: COLORS.violet, borderRadius: 3 }] },
    options: { ...chartOpts({ legend: false, xTicks: 12 }), scales: { ...chartOpts().scales, y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "rgba(34,48,79,.6)" } } } },
  });

  rank($("#rk-aircraft"), s.top_aircraft, (a) => a.code, (a) => a.count, (a) => `${String(a.hours).replace(".", DEC)} h`);
  rank($("#rk-airports"), s.top_airports, (a) => a.code, (a) => a.count, (a) => a.name || "");
  rank($("#rk-airlines"), s.top_airlines, (a) => a.code, (a) => a.count);
  rank($("#rk-routes"), s.top_routes, (a) => a.route.replace("-", " → "), (a) => a.count);

  const rec = (r, label, val) => r ? `<div class="record" data-id="${esc(r.id)}"><div><b class="mono">${esc(r.dep)} → ${esc(r.arr)}</b><br><span>${label} · ${fmtDate(r.date)} · ${esc(r.aircraft || "")}</span></div><b>${val}</b></div>` : "";
  const R = s.records;
  $("#records").innerHTML = (rec(R.longest_distance, "Plus long vol en distance", R.longest_distance && fmtNum(R.longest_distance.distance_nm) + " NM")
    + rec(R.longest_duration, "Plus long vol en durée", R.longest_duration && fmtDur(R.longest_duration.duration_s))
    + rec(R.shortest_distance, "Plus court saut", R.shortest_distance && fmtNum(R.shortest_distance.distance_nm) + " NM")) || '<div class="muted">Pas encore de données</div>';
  $$("#records .record").forEach((el) => el.addEventListener("click", () => openFlight(el.dataset.id)));

  $("#countries").innerHTML = s.countries.length
    ? s.countries.map((c) => `<span>${flag(c.code)} ${esc(country(c.code))} <small class="muted">${c.count}</small></span>`).join("")
    : '<span class="muted" style="border:0;background:none">Pas encore de données</span>';

  const icons = { first: "✈", long: "🌍", ulr: "🌏", world: "🌐", moon: "🌙", night: "🦉", vatsim: "📡", cont: "🗺" };
  $("#badges").innerHTML = s.badges.map((b) => `<div class="badge ${b.achieved ? "ok" : ""}" title="${esc(b.desc)}">
    <div class="medal">${icons[b.id] || "★"}</div>
    <div style="flex:1;min-width:0"><b>${esc(b.title)}</b><small>${esc(b.desc)}</small>
    <div class="prog"><i style="width:${b.progress * 100}%"></i></div></div></div>`).join("");
}
$("#stats-year").addEventListener("change", loadStats);

/* ---------- réglages */
async function loadSettings() {
  const s = await api("/api/settings");
  state.settings = s;
  const form = $("#settings-form");
  for (const el of form.elements) {
    if (!el.name || el.name === "vatsim_api_key") continue;
    if (s[el.name] != null) el.value = s[el.name];
  }
  $("#bridge-url").textContent = location.origin;
  $("#apikey-hint").textContent = s.has_vatsim_api_key
    ? "Une clé est enregistrée. Laisse vide pour la conserver."
    : "Seulement si VATSIM refuse l'accès à l'historique.";
  await refreshStatus();
}

$("#settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(e.target).entries());
  await api("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  toast("Réglages enregistrés. Synchronisation en cours…");
  e.target.elements.vatsim_api_key.value = "";
  await Promise.allSettled([syncNow("simbrief", true), syncNow("vatsim", true)]);
  await loadSettings();
  await loadAll();
});

function syncRow(key, title, st, hint) {
  const cls = st.ok === true ? "st-ok" : st.ok === false ? "st-err" : "";
  const when = st.last ? `${new Date(st.last * 1000).toLocaleString(LOCALE, { dateStyle: "short", timeStyle: "short" })} · ` : "";
  return `<div class="sync-item"><div><b>${title}</b><small class="${cls}">${esc(when + (st.message || hint))}</small></div>
    <button class="btn" data-sync="${key}">Synchroniser</button></div>`;
}

async function refreshStatus() {
  const st = await api("/api/status");
  const c = st.counts;
  const ap = st.airports;
  $("#sync-list").innerHTML =
    syncRow("simbrief", `SimBrief <span class="muted">(${c.ofps} plans archivés)</span>`, st.simbrief, "Jamais synchronisé")
    + syncRow("vatsim", `Historique VATSIM <span class="muted">(${c.sessions} sessions)</span>`, st.vatsim, "Jamais synchronisé")
    + syncRow("live", `Suivi en direct <span class="muted">(${c.tracks} traces, ${fmtNum(c.points)} points)</span>`,
      { ok: st.live.online ? true : null, last: st.live.last_check, message: st.live.message }, "En attente")
    + `<div class="sync-item"><div><b>Flight Simulator <span class="muted">(${c.sim_flights} vol${c.sim_flights > 1 ? "s" : ""}, ${fmtNum(c.sim_points)} points)</span></b>
        <small class="${st.sim.connected ? "st-ok" : ""}">${st.sim.connected ? `Connecté · ${esc(st.sim.title || "")}` : st.sim.last ? `Dernier signal : ${new Date(st.sim.last * 1000).toLocaleString(LOCALE, { dateStyle: "short", timeStyle: "short" })}` : "Pont pas encore lancé"}</small></div></div>`
    + (() => {
      const n = st.nav || {};
      const msg = n.airports || n.airways
        ? `${n.airports} aéroport${n.airports > 1 ? "s" : ""} avec procédures · ${fmtNum(n.airways)} segments d'airways${n.airways_source ? ` · ${n.airways_source}` : ""}${n.pending && n.pending.length ? ` · en attente : ${n.pending.join(", ")}` : ""}`
        : n.bridge_seen ? "Pont connecté, aucune procédure reçue pour l'instant" : "Lance le pont pour recevoir les SID, STAR, approches et airways de MSFS 2024";
      return `<div class="sync-item"><div><b>SID, STAR et airways</b><small class="${n.airports ? "st-ok" : ""}">${esc(msg)}</small></div></div>`;
    })()
    + syncRow("airports", "Données aéronautiques OurAirports",
      { ok: ap.error ? false : ap.count ? true : null, last: ap.updated, message: ap.error || (ap.count ? `${fmtNum(ap.count)} aéroports · ${fmtNum(ap.runways)} pistes · ${fmtNum(ap.navaids)} balises` : "Téléchargement en cours…") }, "");
  $$("#sync-list [data-sync]").forEach((b) => b.addEventListener("click", () => syncNow(b.dataset.sync)));
}

async function syncNow(what, quiet = false) {
  const btn = $(`#sync-list [data-sync="${what}"]`);
  if (btn) { btn.disabled = true; btn.textContent = "…"; }
  try {
    await api(`/api/sync/${what}`, { method: "POST" });
    if (!quiet) { toast("Synchronisation terminée"); await refreshStatus(); await loadAll(); }
  } catch (e) {
    toast(`Erreur : ${e.message}`);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Synchroniser"; }
  }
}

/* ---------- import */
const drop = $("#drop"), fileInput = $("#file-input");
drop.addEventListener("click", () => fileInput.click());
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload(e.dataTransfer.files); });
fileInput.addEventListener("change", () => upload(fileInput.files));

async function upload(files) {
  if (!files || !files.length) return;
  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  $("#import-results").innerHTML = '<div class="muted">Import en cours…</div>';
  try {
    const r = await api("/api/import", { method: "POST", body: fd });
    const ok = r.results.filter((x) => x.ok && x.new).length;
    $("#import-results").innerHTML = r.results.map((x) =>
      `<div class="${x.ok ? "ok-c" : "err-c"}">${x.ok ? "✓" : "✗"} ${esc(x.file)} — ${esc(x.message)}</div>`).join("");
    toast(`${ok} nouveau${ok > 1 ? "x" : ""} plan${ok > 1 ? "s" : ""} importé${ok > 1 ? "s" : ""}`);
    fileInput.value = "";
    await refreshStatus();
    await loadAll();
  } catch (e) {
    $("#import-results").innerHTML = `<div class="err-c">${esc(e.message)}</div>`;
  }
}


/* ---------- planifier */
let planMap = null, planLayer = null, planCtx = null, planSeed = Date.now() % 100000, catalog = null;
let plan = null;          // dernière analyse affichée
let planTimer = null;     // actualisation météo
const pf = () => $("#plan-form");
const ftFmt = (v) => `${fmtNum(v)} ft`;
const norm = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

async function loadCatalog() {
  if (catalog) return catalog;
  catalog = await api("/api/aircraft");
  catalog.byId = Object.fromEntries(catalog.aircraft.map((a) => [a.id, a]));
  return catalog;
}

/* recherche d'avion par saisie */
let comboIdx = -1, comboItems = [];
function setAircraft(id) {
  const a = catalog.byId[id] || catalog.byId.a20n;
  $("#plan-ac").value = a.id;
  $("#ac-search").value = a.name;
  showAircraftInfo();
}
function renderCombo(q) {
  const words = norm(q).split(/\s+/).filter(Boolean);
  const hits = catalog.aircraft.filter((a) => {
    const hay = norm(`${a.name} ${a.icao} ${a.cat_label}`);
    return words.every((w) => hay.includes(w));
  });
  const order = Object.keys(catalog.categories);
  hits.sort((x, y) => order.indexOf(x.cat) - order.indexOf(y.cat) || x.name.localeCompare(y.name, "fr"));
  comboItems = hits.slice(0, 80);
  comboIdx = comboItems.length ? 0 : -1;
  const list = $("#ac-list");
  if (!comboItems.length) { list.innerHTML = '<div class="none">Aucun avion ne correspond. Essaie un code OACI (A20N, C172…) ou un constructeur.</div>'; }
  else {
    let html = "", cat = null;
    comboItems.forEach((a, i) => {
      if (a.cat !== cat) { cat = a.cat; html += `<div class="grp">${esc(catalog.categories[cat])}</div>`; }
      html += `<div class="opt${i === comboIdx ? " act" : ""}" role="option" data-i="${i}"><span>${esc(a.name)}</span><small>${a.icao !== "ZZZZ" ? esc(a.icao) : ""}</small></div>`;
    });
    list.innerHTML = html;
  }
  list.hidden = false;
  $("#ac-search").setAttribute("aria-expanded", "true");
}
function closeCombo() { $("#ac-list").hidden = true; $("#ac-search").setAttribute("aria-expanded", "false"); }
function moveCombo(d) {
  if (!comboItems.length) return;
  comboIdx = (comboIdx + d + comboItems.length) % comboItems.length;
  $$("#ac-list .opt").forEach((o) => o.classList.toggle("act", +o.dataset.i === comboIdx));
  const act = $("#ac-list .opt.act");
  if (act) act.scrollIntoView({ block: "nearest" });
}
$("#ac-search").addEventListener("focus", (e) => { e.target.select(); if (catalog) renderCombo(""); });
$("#ac-search").addEventListener("input", (e) => renderCombo(e.target.value));
$("#ac-search").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); if ($("#ac-list").hidden) renderCombo(e.target.value); else moveCombo(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveCombo(-1); }
  else if (e.key === "Enter") { if (!$("#ac-list").hidden && comboItems[comboIdx]) { e.preventDefault(); setAircraft(comboItems[comboIdx].id); closeCombo(); } }
  else if (e.key === "Escape") { closeCombo(); setAircraft($("#plan-ac").value); }
});
$("#ac-list").addEventListener("mousedown", (e) => {
  const o = e.target.closest(".opt");
  if (!o) return;
  e.preventDefault();
  setAircraft(comboItems[+o.dataset.i].id);
  closeCombo();
});
$("#ac-search").addEventListener("blur", () => setTimeout(() => { closeCombo(); if (catalog) setAircraft($("#plan-ac").value); }, 120));

function showAircraftInfo() {
  const a = catalog.byId[$("#plan-ac").value];
  if (!a) return;
  const tags = [a.ifr ? "IFR possible" : "VFR", a.hard ? "piste en dur" : null, a.water_only ? "hydravion uniquement" : a.water ? "amphibie / flotteurs" : null,
    a.vertical ? "décollage vertical" : null, a.local ? "vol local uniquement" : null].filter(Boolean);
  $("#ac-info").innerHTML = `Croisière <b>${a.cruise_kt} kt</b> vers <b>${fl(a.cruise_ft)}</b> · plafond <b>${fl(a.ceiling_ft)}</b> · autonomie <b>~${fmtNum(a.range_nm)} NM</b>`
    + (a.runway_ft ? ` · piste <b>${fmtNum(a.runway_ft)} ft</b>` : "") + `<br>${tags.join(" · ")}`;
  store.set("aircraft", a.id);
}

async function initPlanner() {
  if (!planMap) {
    planMap = L.map("plan-map", { worldCopyJump: true, minZoom: 2 }).setView([46, 5], 4);
    setupBasemap(planMap, { control: true });
    airspaceOverlay(planMap, { minZoom: 5, storeKey: "airspacePlan" });
    planLayer = L.layerGroup().addTo(planMap);
  } else {
    setTimeout(() => planMap.invalidateSize(), 50);
  }
  try { [planCtx] = await Promise.all([api("/api/planner/context"), loadCatalog()]); } catch { return; }
  const f = pf();
  if (!$("#plan-ac").value) {
    const saved = store.get("aircraft");
    setAircraft(saved && catalog.byId[saved] ? saved : planCtx.aircraft);
  }
  if (!f.airline.value && planCtx.airline) f.airline.value = planCtx.airline;
  if (!f.dep.value) f.dep.value = planCtx.sim_airport || planCtx.last_arrival || "";
  const chips = [];
  if (planCtx.last_arrival) chips.push(`<button type="button" data-ap="${esc(planCtx.last_arrival)}">Dernière arrivée · ${esc(planCtx.last_arrival)}</button>`);
  if (planCtx.sim_airport) chips.push(`<button type="button" data-ap="${esc(planCtx.sim_airport)}">Position MSFS · ${esc(planCtx.sim_airport)}</button>`);
  $("#dep-chips").innerHTML = chips.join("");
  $$("#dep-chips button").forEach((b) => b.addEventListener("click", () => { f.dep.value = b.dataset.ap; }));
  if (!planCtx.airports_ready) {
    $("#plan-results").innerHTML = '<div class="card muted">La base d\'aéroports n\'est pas encore téléchargée. Vérifie la ligne « Données aéronautiques » dans Réglages.</div>';
  }
}

$$("#dur-chips button").forEach((b) => b.addEventListener("click", () => {
  $$("#dur-chips button").forEach((x) => x.classList.toggle("on", x === b));
  const [lo, hi] = b.dataset.d.split(",");
  pf().min_h.value = lo;
  pf().max_h.value = hi;
}));

function planParams() {
  const f = pf();
  const p = new URLSearchParams({
    dep: f.dep.value.trim().toUpperCase(), aircraft: f.aircraft.value || "a20n",
    airline: f.airline.value.trim().toUpperCase(), min_h: f.min_h.value, max_h: f.max_h.value, size: f.size.value,
    continent: f.continent.value, seed: planSeed, count: 8,
  });
  for (const k of ["new_airport", "new_country", "same_country"]) if (f[k].checked) p.set(k, "true");
  return p;
}

const plnUrl = (dep, arr, route = "", alt = "", rules = pf().rules.value, extra = {}) => `/api/planner/pln?${new URLSearchParams({ dep, arr, aircraft: pf().aircraft.value, rules, route, ...(alt ? { alt } : {}), ...extra })}`;
const longestRwy = (s) => s.longest_hard_ft || s.longest_ft;

function suggCard(s, dep, i) {
  const tags = [];
  if (s.new_country) tags.push('<span class="tag offline">Nouveau pays</span>');
  else if (!s.visited) tags.push('<span class="tag track">Jamais visité</span>');
  return `<div class="sugg" data-i="${i}">
    <div class="sugg-top"><div><b>${esc(s.code)}</b> ${flag(s.country)} ${tags.join("")}</div>
      <div class="t"><b style="font-size:15px">${fmtDur(s.block_min * 60)}</b><br><small class="muted">${fmtNum(s.distance_nm)} NM · ~${fl(s.cruise_alt)}</small></div></div>
    <div class="sugg-name">${esc(s.name || "")}${s.city ? ` · ${esc(s.city)}` : ""}${s.country ? ` · ${esc(country(s.country))}` : ""}
      ${longestRwy(s) ? `<br>Piste la plus longue ${fmtNum(longestRwy(s))} ft · altitude ${s.elev != null ? ftFmt(s.elev) : "?"}` : ""}</div>
    <div class="sugg-actions">
      <button class="btn primary" data-analyze="${esc(s.code)}">Préparer ce vol</button>
      ${s.simbrief_url ? `<a class="btn" href="${esc(s.simbrief_url)}" target="_blank" rel="noopener">SimBrief ↗</a>` : ""}
      <button class="btn" type="button" data-apt="${esc(s.code)}">Pistes</button>
      <button class="btn" type="button" data-taxi="${esc(s.code)}">Roulage</button>
    </div></div>`;
}

function hlBind(line, mk, i) {
  const hl = (on) => {
    line.setStyle({ weight: on ? 4 : 2, opacity: on ? 1 : 0.7, dashArray: on ? null : "6 6" });
    const card = $(`.sugg[data-i="${i}"]`);
    if (card) card.classList.toggle("hl", on);
  };
  for (const l of [line, mk]) { l.on("mouseover", () => hl(true)); l.on("mouseout", () => hl(false)); }
  const card = $(`.sugg[data-i="${i}"]`);
  if (card) { card.addEventListener("mouseenter", () => hl(true)); card.addEventListener("mouseleave", () => hl(false)); }
}

function drawPlan(dep, list) {
  planLayer.clearLayers(); clearPrepLegend(); prepToken++;
  const pts = [[dep.lat, dep.lon]];
  L.circleMarker([dep.lat, dep.lon], { radius: 7, color: "#fff", weight: 2, fillColor: COLORS.cyan, fillOpacity: 1 })
    .bindTooltip(`<b>${esc(dep.code)}</b> départ`, { permanent: true, direction: "left" }).addTo(planLayer);
  list.forEach((s, i) => {
    const lon = s.lon + 360 * Math.round((dep.lon - s.lon) / 360);
    const line = L.polyline(gcPath(dep.lat, dep.lon, s.lat, lon), { color: COLORS.amber, weight: 2, opacity: 0.7, dashArray: "6 6" }).addTo(planLayer);
    const mk = L.circleMarker([s.lat, lon], { radius: 6, color: "#fff", weight: 1.5, fillColor: COLORS.amber, fillOpacity: 1 })
      .bindTooltip(`<b>${esc(s.code)}</b> · ${fmtDur(s.block_min * 60)}`, { direction: "top" }).addTo(planLayer);
    mk.on("click", () => analyzeRoute(dep.code, s.code));
    hlBind(line, mk, i);
    pts.push([s.lat, lon]);
  });
  planMap.fitBounds(L.latLngBounds(pts).pad(0.2), { maxZoom: 7 });
}

function gcPath(la1, lo1, la2, lo2, n = 40) {
  const r = Math.PI / 180, p1 = la1 * r, l1 = lo1 * r, p2 = la2 * r, l2 = lo2 * r;
  const d = 2 * Math.asin(Math.sqrt(Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((l2 - l1) / 2) ** 2));
  if (d < 1e-9) return [[la1, lo1], [la2, lo2]];
  const out = [];
  let prev = null;
  for (let i = 0; i <= n; i++) {
    const f = i / n, a = Math.sin((1 - f) * d) / Math.sin(d), b = Math.sin(f * d) / Math.sin(d);
    const x = a * Math.cos(p1) * Math.cos(l1) + b * Math.cos(p2) * Math.cos(l2);
    const y = a * Math.cos(p1) * Math.sin(l1) + b * Math.cos(p2) * Math.sin(l2);
    const z = a * Math.sin(p1) + b * Math.sin(p2);
    let lon = Math.atan2(y, x) / r;
    if (prev !== null) { while (lon - prev > 180) lon -= 360; while (lon - prev < -180) lon += 360; }
    prev = lon;
    out.push([Math.atan2(z, Math.hypot(x, y)) / r, lon]);
  }
  return out;
}

function unwrapPts(pts) {
  let prev = null;
  return pts.map(([la, lo]) => {
    if (prev !== null) { while (lo - prev > 180) lo -= 360; while (lo - prev < -180) lo += 360; }
    prev = lo;
    return [la, lo];
  });
}

async function runPlanner() {
  stopPlanTimer();
  const p = planParams();
  if (!p.get("dep")) { toast("Indique un aéroport de départ"); return; }
  $("#plan-results").innerHTML = '<div class="muted" style="padding:8px">Recherche de destinations…</div>';
  try {
    const r = await api(`/api/planner/suggest?${p}`);
    const dep = r.departure;
    if (!r.suggestions.length) {
      $("#plan-results").innerHTML = `<div class="card muted">Aucune destination entre ${fmtNum(r.range_nm[0])} et ${fmtNum(r.range_nm[1])} NM avec une piste adaptée et ces filtres. Élargis la durée ou retire un filtre.</div>`;
      planLayer.clearLayers(); clearPrepLegend(); prepToken++;
      return;
    }
    $("#plan-results").innerHTML = `<div class="plan-head">Au départ de <b class="mono">${esc(dep.code)}</b> ${flag(dep.country)} ${esc(dep.city || dep.name || "")}, en ${esc(r.aircraft.name)} : ${r.suggestions.length} idées parmi ${fmtNum(r.candidates)} aéroports compatibles (pistes vérifiées)${r.range_capped ? ", limitées par l'autonomie" : ""}.</div>`
      + r.suggestions.map((s, i) => suggCard(s, dep.code, i)).join("");
    $$("#plan-results [data-analyze]").forEach((b) => b.addEventListener("click", () => analyzeRoute(dep.code, b.dataset.analyze)));
    drawPlan(dep, r.suggestions);
  } catch (e) {
    $("#plan-results").innerHTML = `<div class="card err-c">${esc(e.message)}</div>`;
  }
}

/* ---------- météo : blocs d'affichage */
function windTxt(c) {
  if (!c) return "–";
  if (c.variable || c.wdir == null) return c.wspd ? `variable ${c.wspd} kt` : "calme";
  return `${String(c.wdir).padStart(3, "0")}° / ${c.wspd} kt${c.wgst ? ` rafales ${c.wgst}` : ""}`;
}
function visTxt(c) {
  if (!c || c.visib_sm == null) return "–";
  return c.visib_sm >= 6 ? "10 km et plus" : `${fmtNum(c.visib_sm * 1.609)} km`;
}
function wxBlock(blk, side, chosen) {
  if (!blk) return "";
  const m = blk.metar, c = blk.conditions;
  const label = side === "departure" ? "Départ" : "Arrivée";
  const opts = (blk.runways || []).map((r) => `<option value="${esc(r.ident)}" ${r.ident === chosen ? "selected" : ""}>${esc(r.ident)} · ${fmtNum(r.length_ft)} ft · ${esc(r.note)}${r === blk.recommended ? " (conseillée)" : ""}</option>`).join("");
  return `<div class="wx">
    <div class="wx-top"><span><b>${esc(blk.code)}</b> · ${label}</span>${c ? `<span class="cat ${c.category}">${c.category}</span>` : '<span class="muted" style="font-size:12px">pas de METAR à moins de 50 NM</span>'}</div>
    ${m ? `<div class="raw">${esc(m.raw)}</div>` : ""}
    ${c ? `<div class="wx-facts"><span>Vent <b>${windTxt(c)}</b></span><span>Visibilité <b>${visTxt(c)}</b></span><span>Plafond <b>${c.ceiling_ft != null ? ftFmt(c.ceiling_ft) : "dégagé"}</b></span>${m && m.qnh ? `<span>QNH <b>${Math.round(m.qnh)} hPa</b></span>` : ""}${m && m.temp != null ? `<span>Temp. <b>${m.temp} °C</b></span>` : ""}${blk.source && blk.source !== "METAR" ? `<span>Source <b>${esc(blk.source)}</b></span>` : ""}</div>` : ""}
    ${(blk.temporary || []).length ? `<div class="wx-facts">Possible temporairement : ${blk.temporary.map((t) => `<b>${t.category}</b>${t.wspd != null ? ` ${windTxt(t)}` : ""}${t.wx ? ` ${esc(t.wx)}` : ""}${t.ceiling_ft != null ? ` plafond ${fmtNum(t.ceiling_ft)} ft` : ""}`).join(" · ")}</div>` : ""}
    ${opts ? `<div class="rwsel"><span class="muted">Piste</span><select data-rw="${side}">${opts}</select></div>` : ""}
    <div class="advice ${blk.advice.level}">${esc(blk.advice.text)}</div>
    <div><button type="button" class="btn mini" data-apt="${esc(blk.code)}" data-aptrw="${esc(chosen || (blk.recommended ? blk.recommended.ident : ""))}">✈ Voir les pistes et le tour de piste</button>
      <button type="button" class="btn mini" data-taxi="${esc(blk.code)}" data-taxirw="${esc(side === "departure" ? (chosen || (blk.recommended ? blk.recommended.ident : "")) : "")}">🛞 Plan de roulage</button></div>
    ${blk.taf ? `<details><summary>Prévision TAF</summary><div class="raw" style="margin-top:4px">${esc(blk.taf.raw)}</div></details>` : ""}
  </div>`;
}

function chosenRunway(side) {
  const sel = $(`select[data-rw="${side}"]`);
  return sel ? sel.value : (plan && plan.rw ? plan.rw[side] || "" : "");
}

function simbriefWithRunways(url) {
  if (!url) return null;
  const u = new URL(url);
  const opt = plan && plan.data.options[plan.choice];
  if (opt && opt.route) u.searchParams.set("route", opt.route); else u.searchParams.delete("route");
  const d = chosenRunway("departure"), a = chosenRunway("arrival");
  if (d) u.searchParams.set("origrwy", d); else u.searchParams.delete("origrwy");
  if (a) u.searchParams.set("destrwy", a); else u.searchParams.delete("destrwy");
  return u.toString();
}

/* ---------- procédures (SID, STAR, approche) */
function procBlock(r, opt) {
  const p = r.procedures;
  if (!p) return "";
  const pend = p.pending.length;
  if (p.demo) return `<div class="sec">Procédures</div><div class="advice unknown">Dans la démo, les SID, STAR et airways ne sont disponibles que pour LFPG → LFMN en A320neo. Chez toi, le pont les fournit pour tous les aéroports.</div>`;
  if (!p.departure.available && !p.arrival.available) {
    return `<div class="sec">Procédures</div><div class="advice unknown">${pend ? `Procédures de ${esc(p.pending.join(" et "))} demandées au pont. ` : ""}${p.bridge_seen
      ? "Elles arriveront à la prochaine synchronisation du pont (Little Navmap installé, ou MSFS lancé). Actualise ensuite."
      : "Lance le pont sur le PC du simulateur (Réglages → Flight Simulator) : il enverra les SID, STAR et approches depuis les données de MSFS 2024."}</div>`;
  }
  const sel = (id, list, chosen, rec, auto) => `<select id="${id}"><option value="">${esc(auto)}${rec ? ` (conseillée : ${esc(rec)})` : ""}</option>${list.map((n) => `<option ${n === chosen ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>`;
  const d = p.departure, a = p.arrival;
  const appOpts = (a.approaches || []).map((x) => `<option value="${esc(x.name)}" ${plan.approach === x.name ? "selected" : ""}>${esc(x.name)}${x === a.approaches[0] ? " (conseillée)" : ""}</option>`).join("");
  return `<div class="sec">Procédures (${esc(d.source || a.source || "MSFS")})</div>
    <div class="wx">
      <div class="rwsel"><span class="muted" style="min-width:62px">Départ</span>${d.available ? (d.sids.length ? sel("sel-sid", d.sids, d.chosen, opt.sid || d.recommended, "Automatique") : `<span class="muted">aucune SID pour la piste ${esc(d.runway || "")}</span>`) : '<span class="muted">en attente du pont</span>'}</div>
      ${opt.sid ? `<div class="wx-facts">SID <b>${esc(opt.sid)}</b>${opt.sid_transition ? ` transition <b>${esc(opt.sid_transition)}</b>` : ""} · piste <b>${esc(d.runway || "")}</b></div>` : ""}
      <div class="rwsel"><span class="muted" style="min-width:62px">Arrivée</span>${a.available ? (a.stars.length ? sel("sel-star", a.stars, a.chosen, opt.star || a.recommended, "Automatique") : `<span class="muted">aucune STAR pour la piste ${esc(a.runway || "")}</span>`) : '<span class="muted">en attente du pont</span>'}</div>
      ${opt.star ? `<div class="wx-facts">STAR <b>${esc(opt.star)}</b>${opt.star_transition ? ` depuis <b>${esc(opt.star_transition)}</b>` : ""} · piste <b>${esc(a.runway || "")}</b></div>` : ""}
      ${appOpts ? `<div class="rwsel"><span class="muted" style="min-width:62px">Approche</span><select id="sel-app">${appOpts}</select></div>
        <div class="muted" style="font-size:12px">${esc((a.approaches.find((x) => x.name === plan.approach) || a.approach || {}).name || "")} : ${esc(plan.approach && plan.approach !== (a.approach || {}).name ? "ton choix" : a.approach_why || "")}</div>` : ""}
      ${pend ? `<div class="muted" style="font-size:12px">Encore attendu du pont : ${esc(p.pending.join(", "))}</div>` : ""}
    </div>`;
}

/* ---------- préparation d'un vol */
function renderPlanPanel(changes = []) {
  const r = plan.data, opt = r.options[plan.choice];
  const aloft = r.winds_aloft;
  const optCards = r.options.map((o, i) => `<label class="opt-card ${i === plan.choice ? "on" : ""}">
      <input type="radio" name="routeopt" value="${i}" ${i === plan.choice ? "checked" : ""}>
      <div><b>${esc(o.label)}</b> ${o.recommended ? '<span class="tag rec">Conseillée</span>' : ""}
        <small>${o.waypoints.length > 2 ? o.waypoints.slice(1, -1).map((w) => esc(w.ident)).join(" · ") : "aucun point intermédiaire"}</small></div>
      <div class="r">${fmtNum(o.distance_nm)} NM<br>${fmtDur(o.ete_min * 60)} · ${fl(o.cruise_alt)}${o.warnings.length ? `<br><span class="err-c">${o.warnings.length} alerte${o.warnings.length > 1 ? "s" : ""}</span>` : ""}</div>
    </label>`).join("");
  const warns = [...r.weather_warnings, ...opt.warnings];
  const rows = opt.waypoints.map((w, i) => `<tr><td>${esc(w.ident)}</td><td>${esc(i && i < opt.waypoints.length - 1 ? (w.type || "") : "APT")}</td>
    <td>${w.freq_khz ? (w.type && w.type.startsWith("NDB") ? `${fmtNum(w.freq_khz)} kHz` : `${(w.freq_khz / 1000).toFixed(2).replace(".", DEC)} MHz`) : ""}</td>
    <td class="num">${i ? `${fmtNum(w.leg_nm)} NM` : ""}</td><td class="num">${i ? `${String(w.course).padStart(3, "0")}°` : ""}</td></tr>`).join("");
  $("#plan-results").innerHTML = `<div class="ana">
    <h3>${esc(r.departure.code)} → ${esc(r.arrival.code)} · ${esc(r.aircraft.name)} · <span class="tag ${r.rules === "IFR" ? "simbrief" : "track"}">${r.rules}</span></h3>
    ${changes.map((c) => `<div class="changed">↻ ${esc(c)}</div>`).join("")}
    <div class="sec">Météo réelle ${r.weather.ok ? `· mise à jour ${new Date(r.weather.updated * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })}` : ""}</div>
    ${r.weather.ok ? wxBlock(r.weather.departure, "departure", plan.rw.departure) + wxBlock(r.weather.arrival, "arrival", plan.rw.arrival)
      : `<div class="advice unknown">${esc(r.weather.message || "Pas de METAR disponible pour ces aéroports.")}</div>`}
    ${aloft ? `<div class="wx-facts">Vent prévu vers ${fl(opt.cruise_alt)} : <b>${String(aloft.wdir).padStart(3, "0")}° / ${aloft.wspd} kt</b>, soit <b>${Math.abs(aloft.headwind)} kt ${aloft.headwind >= 0 ? "de face" : "arrière"}</b> · ${aloft.temp_c} °C</div>` : ""}
    ${procBlock(r, opt)}
    <div class="sec">${r.rules === "VFR" ? "Navigation" : "Routes possibles"}</div>
    <div class="opts">${optCards}</div>
    <div class="muted" style="font-size:12px">Conseil : <b style="color:var(--text)">${esc(r.options[r.recommended_index].label)}</b>, ${esc(r.recommended_why)}. Tu peux en choisir une autre.</div>
    ${opt.route ? `<div class="wx"><div class="wx-top"><span class="muted" style="font-size:12px">Route ATC</span><button class="btn" type="button" id="copy-route" style="padding:3px 9px;font-size:12px">Copier</button></div><div class="raw" id="route-str">${esc(opt.route)}</div></div>` : ""}
    <div class="kv">
      <div><span>Distance</span><b>${fmtNum(opt.distance_nm)} NM</b></div>
      <div><span>Croisière conseillée</span><b>${fl(opt.cruise_alt)}</b></div>
      <div><span>Durée estimée</span><b>${fmtDur(opt.ete_min * 60)}</b></div>
      <div><span>Relief maxi</span><b>${ftFmt(opt.max_terrain.ft)}</b></div>
      <div><span>Alt. de sécurité</span><b>${ftFmt(opt.msa_ft)}</b></div>
      <div><span>Cap initial</span><b>${String(opt.course).padStart(3, "0")}°</b></div>
    </div>
    ${verticalBlock(opt.vertical, r.arrival.code)}
    ${airspaceBlock(opt.airspaces)}
    <div class="muted" style="font-size:12px">${esc(opt.rule)} · marge de ${fmtNum(opt.margin_ft)} ft au-dessus du point le plus haut à ±5 NM de la route.</div>
    ${warns.length ? warns.map((w) => `<div class="warn">⚠ ${esc(w)}</div>`).join("") : '<div class="okmsg">✓ Relief, pistes et météo compatibles avec ce vol.</div>'}
    <div class="chart-box" style="height:170px"><canvas id="ch-route"></canvas></div>
    ${opt.waypoints.length > 2 ? `<div style="max-height:220px;overflow:auto"><table class="wps"><thead><tr><th>Point</th><th>Type</th><th>Fréq.</th><th class="num">Branche</th><th class="num">Route</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
    <div class="sugg-actions">
      ${r.simbrief_url ? `<a class="btn primary" id="sb-link" href="${esc(simbriefWithRunways(r.simbrief_url) || r.simbrief_url)}" target="_blank" rel="noopener">${r.rules === "IFR" ? "Route officielle (airways, SID, STAR) dans SimBrief ↗" : "Ouvrir dans SimBrief ↗"}</a>` : ""}
      <a class="btn" id="pln-link" href="${plnUrl(r.departure.code, r.arrival.code, opt.key, opt.cruise_alt, r.rules, { dep_rwy: r.dep_rwy || "", arr_rwy: r.arr_rwy || "", sid: plan.over.sid || "", star: plan.over.star || "" })}" download>.pln MSFS</a>
      <button class="btn primary" type="button" data-radio>📻 Fiche radio</button>
      <button class="btn" type="button" data-fpl>📄 Plan de vol VATSIM</button>
      <button class="btn" id="wx-refresh" type="button">↻ Actualiser la météo</button>
    </div>
  </div>`;
  $$('input[name="routeopt"]').forEach((el) => el.addEventListener("change", () => { plan.choice = +el.value; plan.userRoute = true; renderPlanPanel(); }));
  $$("select[data-rw]").forEach((sel) => sel.addEventListener("change", () => {
    plan.rw[sel.dataset.rw] = sel.value;
    plan.userRw[sel.dataset.rw] = true;
    if (r.procedures) {          // les SID / STAR dépendent de la piste : on recalcule
      plan.over[sel.dataset.rw === "departure" ? "dep_rwy" : "arr_rwy"] = sel.value;
      plan.over[sel.dataset.rw === "departure" ? "sid" : "star"] = "";
      reanalyze();
      return;
    }
    const a = $("#sb-link");
    if (a) a.href = simbriefWithRunways(r.simbrief_url);
  }));
  const sSid = $("#sel-sid"), sStar = $("#sel-star"), sApp = $("#sel-app");
  if (sSid) sSid.addEventListener("change", () => { plan.over.sid = sSid.value; reanalyze(); });
  if (sStar) sStar.addEventListener("change", () => { plan.over.star = sStar.value; reanalyze(); });
  if (sApp) sApp.addEventListener("change", () => { plan.approach = sApp.value; renderPlanPanel(); });
  const cp = $("#copy-route");
  if (cp) cp.addEventListener("click", async () => {
    toast(await copyText(opt.route) ? "Route copiée" : "Copie bloquée par le navigateur : sélectionne la route puis Ctrl+C.");
  });
  $("#wx-refresh").addEventListener("click", () => refreshPlan(true));
  drawPlanChart(opt);
  drawPlanMap(opt);
}

/* ---------- montée et descente : TOC / TOD et taux à tenir */
const minTxt = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(Math.round(m % 60)).padStart(2, "0")}` : `${Math.round(m)} min`);
function verticalBlock(v, arrCode) {
  if (!v) return "";
  const c = v.climb, d = v.descent;
  return `<div class="vert">
    <div class="vrow climb"><span class="vic">↗</span><div>
      <b>Montée : ${fmtNum(c.vs_fpm)} ft/min</b> jusqu'à ${fl(v.alt_ft)}${v.level_off ? "" : " (trajet trop court pour un palier plus haut)"}
      <small>Pente ${fmtNum(c.gradient_ft_nm)} ft par NM (${String(c.angle_deg).replace(".", DEC)}°) à environ ${c.gs_kt} kt sol.
        Début de croisière (T/C) à <b>${fmtNum(Math.round(v.toc.dist_nm))} NM</b> du départ, environ ${minTxt(v.toc.time_min)} après le décollage.</small></div></div>
    ${v.level_off ? `<div class="vrow cruise"><span class="vic">→</span><div>
      <b>Croisière : ${fmtNum(Math.max(0, Math.round(v.tod.dist_nm - v.toc.dist_nm)))} NM</b> en palier à ${fl(v.alt_ft)}, environ ${minTxt(Math.max(0, v.tod.time_min - v.toc.time_min))}</div></div>` : ""}
    <div class="vrow desc"><span class="vic">↘</span><div>
      <b>Descente : ${fmtNum(d.vs_fpm)} ft/min</b>, à commencer à ${fmtNum(Math.round(v.tod.to_arr_nm))} NM de ${esc(arrCode)}
      <small>Début de descente (T/D) environ ${minTxt(v.tod.time_min)} après le décollage. Pente ${fmtNum(d.gradient_ft_nm)} ft par NM (${String(d.angle_deg).replace(".", DEC)}°), soit 1 000 ft tous les ${String(d.nm_per_1000).replace(".", DEC)} NM.
        Repère : pour une pente de 3°, taux ≈ vitesse sol × 5 ; ici ${d.gs_kt} kt × ${String(Math.round(d.gradient_ft_nm / 6) / 10).replace(".", DEC)} ≈ ${fmtNum(d.vs_fpm)} ft/min. Avec du vent arrière, commence un peu plus tôt.</small></div></div>
    <div class="muted" style="font-size:11.5px">Repères calculés sans vent pour un profil standard. Sur VATSIM, la descente se fait quand le contrôleur l'autorise : demande-la un peu avant le T/D (« request descent »).</div>
  </div>`;
}

/* ---------- espaces aériens traversés : classe, limites, et réglage radio à prévoir */
function airspaceBlock(a) {
  if (!a) return "";
  if (!a.available || !a.segments || !a.segments.length) {
    return `<div class="sec">Espaces aériens</div><div class="muted" style="font-size:12px;margin-bottom:8px">${a && a.available === false && !a.error
      ? "Pas encore de données : elles arrivent avec le pont quand Little Navmap est installé (classes A à G, zones réglementées)."
      : "Aucun espace aérien connu sur cette route."}</div>`;
  }
  const rows = a.segments.map((sg) => {
    const sp = sg.space, alt = sg.alt_min === sg.alt_max ? ftFmt(sg.alt_min) : `${ftFmt(sg.alt_min)} à ${ftFmt(sg.alt_max)}`;
    const radio = sp && sp.freq ? ` · <b><span data-notr>${esc(sp.freq_name || "")}</span> ${sp.freq.toFixed(3)}</b>` : sg.cls === "G" ? " · <b>UNICOM 122.800</b>" : "";
    const spec = (sg.special || []).map((x) => `<div class="as-sp">⚠ <span data-notr>${esc(x.name)}</span> (<span>${esc(x.limits)}</span>)</div>`).join("");
    return `<div class="as-row"><span class="as-badge ${sg.cls}">${sg.cls}</span><div>
      <b>${sp ? `<span data-notr>${esc(sp.name)}</span>` : "<span>Hors espace contrôlé</span>"}</b> <span class="muted">· ${fmtNum(Math.round(sg.from_nm))} → ${fmtNum(Math.round(sg.to_nm))} NM · <span>${alt}</span>${sp ? ` · <span>limites</span> <span>${esc(sp.limits)}</span>` : ""}</span>${radio}
      <small>${esc(sg.advice.text)}</small>${spec}</div></div>`;
  }).join("");
  return `<div class="sec">Espaces aériens traversés</div><div class="as-list">${rows}</div>
    <div class="muted" style="font-size:11.5px;margin-bottom:8px">${esc(a.note || "")}</div>`;
}

function verticalMarkers(v, layer, ref) {
  if (!v) return;
  const mk = (pt, txt, cls, tip) => {
    const lon = pt.lon + 360 * Math.round(((ref || pt.lon) - pt.lon) / 360);
    L.marker([pt.lat, lon], { icon: L.divIcon({ className: "", html: `<div class="vmark ${cls}">${txt}</div>`, iconSize: null }) })
      .bindTooltip(tip, { direction: "top" }).addTo(layer);
  };
  const same = Math.abs(v.toc.dist_nm - v.tod.dist_nm) < 1;
  mk(v.toc, same ? "T/C · T/D" : "T/C ↗", "toc", `<b>Fin de montée (T/C)</b><br>${fl(v.alt_ft)} à ${fmtNum(Math.round(v.toc.dist_nm))} NM du départ<br>Montée à ${fmtNum(v.climb.vs_fpm)} ft/min`);
  if (!same) mk(v.tod, "T/D ↘", "tod", `<b>Début de descente (T/D)</b><br>À ${fmtNum(Math.round(v.tod.to_arr_nm))} NM de l'arrivée<br>Descente à ${fmtNum(v.descent.vs_fpm)} ft/min (≈ vitesse sol × 5)`);
}

function drawPlanChart(opt) {
  if (state.charts.route) state.charts.route.destroy();
  const P = opt.profile;
  state.charts.route = new Chart($("#ch-route"), {
    type: "line",
    data: {
      labels: P.dist.map((d) => Math.round(d)),
      datasets: [
        { label: "Profil prévu", data: P.planned, borderColor: COLORS.cyan, tension: 0.2, borderWidth: 2,
          pointRadius: P.dist.map((d, i) => (opt.vertical && [opt.vertical.toc.dist_nm, opt.vertical.tod.dist_nm].some((x) => Math.abs(d - x) <= Math.abs((P.dist[1] || 1) - P.dist[0]) / 2 + 0.01) ? 5 : 0)),
          pointBackgroundColor: COLORS.amber, pointStyle: "triangle" },
        { label: "Altitude de sécurité", data: P.dist.map(() => opt.msa_ft), borderColor: COLORS.amber, borderDash: [5, 5], pointRadius: 0, borderWidth: 1.5 },
        { label: "Relief (±5 NM)", data: P.terrain, borderColor: "#8b6b3f", backgroundColor: "rgba(139,107,63,.45)", fill: true, pointRadius: 0, borderWidth: 1 },
      ],
    },
    options: { ...chartOpts({ xTicks: 8 }), plugins: { legend: { display: true, labels: { boxWidth: 10, font: { size: 11 } } } } },
  });
}

/* ---------- préparation : pistes et procédures choisies sur la carte */
const PROC_STYLE = { SID: { color: "#4ade80", label: "SID (départ)" }, STAR: { color: "#a78bfa", label: "STAR (arrivée)" },
  APP: { color: "#f472b6", label: "Approche" }, MISSED: { color: "#f87171", label: "Remise des gaz" } };

function altConstraint(p) {
  const a1 = p.alt1, a2 = p.alt2, d = String(p.alt_desc ?? "").trim().toUpperCase();
  if (!a1) return "";
  const f = (v) => (v >= 18000 ? `FL${Math.round(v / 100)}` : fmtNum(Math.round(v)));
  if (d === "+" || d === "2") return `${f(a1)}+`;
  if (d === "-" || d === "3") return `${f(a1)}−`;
  if ((d === "B" || d === "4") && a2) return `${f(Math.min(a1, a2))}…${f(Math.max(a1, a2))}`;
  return f(a1);
}

function prepRunways(apt, chosen, layer) {
  (apt.runways || []).forEach((rw) => {
    const poly = runwayPolygon(rw);
    if (!poly) return;
    const isChosen = chosen && rw.ends.some((e) => e.ident === chosen);
    L.polygon(poly, { color: isChosen ? COLORS.amber : "#cbd5e1", weight: isChosen ? 2.5 : 1, fillColor: rw.hard ? "#2b2f36" : "#4d6b3a", fillOpacity: 0.95 })
      .bindTooltip(`${esc(apt.code)} · piste ${esc(rw.id)} · ${fmtNum(rw.length_ft)} ft${isChosen ? ` · <b>piste ${esc(chosen)} retenue</b>` : ""}`).addTo(layer);
    rw.ends.forEach((e) => {
      if (e.lat == null) return;
      const p = movePt(e.lat, e.lon, e.heading + 180, 0.12);
      L.marker(p, { icon: L.divIcon({ className: "", html: `<span class="rw-label ${e.ident === chosen ? "on" : ""}">${esc(e.ident)}</span>`, iconSize: [0, 0] }), interactive: false }).addTo(layer);
      if (e.ident === chosen) {          // flèche du sens d'utilisation
        const tip = movePt(e.lat, e.lon, e.heading + 180, 1.2);
        L.polyline([tip, [e.lat, e.lon]], { color: COLORS.amber, weight: 2, dashArray: "2 5", interactive: false }).addTo(layer);
      }
    });
  });
}

function drawProc(geo, kind, layer, ref, bounds, seen = new Set()) {
  if (!geo || !geo.points || geo.points.length < 1) return;
  const st = PROC_STYLE[kind];
  const pts = geo.points.map((p) => [p.lat, p.lon + 360 * Math.round((ref - p.lon) / 360)]);
  const title = kind === "APP" ? `Approche ${geo.name}` : `${kind} ${geo.name}${geo.transition ? ` · transition ${geo.transition}` : ""}`;
  if (pts.length > 1) L.polyline(pts, { color: st.color, weight: 3.5, opacity: 0.95 }).bindTooltip(esc(title), { sticky: true }).addTo(layer);
  geo.points.forEach((p, i) => {
    const c = altConstraint(p);
    L.circleMarker(pts[i], { radius: 3.5, color: st.color, weight: 2, fillColor: COLORS.sea, fillOpacity: 1 })
      .bindTooltip(`<b>${esc(p.ident || "")}</b> · ${esc(title)}${c ? `<br>Altitude : <b>${esc(c)}</b> ft` : ""}`).addTo(layer);
    if (!seen.has(p.ident)) {
      seen.add(p.ident);
      L.marker(pts[i], { icon: L.divIcon({ className: "", html: `<span class="fix-label" style="border-color:${st.color}">${esc(p.ident || "")}${c ? `<i>${esc(c)}</i>` : ""}</span>`, iconSize: [0, 0] }), interactive: false }).addTo(layer);
    }
    bounds.push(pts[i]);
  });
  if (kind === "APP" && geo.missed && geo.missed.length) {
    const ms = geo.missed.map((p) => [p.lat, p.lon + 360 * Math.round((ref - p.lon) / 360)]);
    L.polyline([pts[pts.length - 1], ...ms], { color: PROC_STYLE.MISSED.color, weight: 2.5, dashArray: "6 6" })
      .bindTooltip("Remise des gaz (missed approach)", { sticky: true }).addTo(layer);
    geo.missed.forEach((p, i) => L.marker(ms[i], { icon: L.divIcon({ className: "", html: `<span class="fix-label" style="border-color:${PROC_STYLE.MISSED.color}">${esc(p.ident || "")}${altConstraint(p) ? `<i>${esc(altConstraint(p))}</i>` : ""}</span>`, iconSize: [0, 0] }), interactive: false }).addTo(layer));
  }
}

let prepLegend = null, prepToken = 0;
function clearPrepLegend() { if (prepLegend) { prepLegend.remove(); prepLegend = null; } }

/** Pistes + procédures (SID, STAR, approche, remise des gaz) d'un trajet. c : départ, arrivée, pistes, procédures, routes. */
async function drawPrep(c) {
  const token = ++prepToken;
  clearPrepLegend();
  const layer = L.layerGroup().addTo(planLayer);
  const ref = c.dep.lon;
  prepRunways(c.dep, c.depRw, layer);
  prepRunways(c.arr, c.arrRw, layer);
  const zoom = { dep: [[c.dep.lat, c.dep.lon]], arr: [[c.arr.lat, c.arr.lon]] };
  const used = [];
  let note = "";
  if (c.rules !== "VFR" && (c.sid || c.star || c.approach)) {
    let g = null;
    try {
      g = await api(`/api/nav/geometry?${new URLSearchParams({ dep: c.dep.code, dep_rwy: c.depRw || "", sid: c.sid || "", sid_trans: c.sidTrans || "",
        arr: c.arr.code, arr_rwy: c.arrRw || "", star: c.star || "", star_trans: c.starTrans || "", approach: c.approach || "" })}`);
    } catch { g = null; }
    if (token !== prepToken) return;
    if (g && g.demo) c.demo = true;
    if (g) {
      // la SID part de la piste : du bout de piste opposé au seuil (fin de la course au décollage)
      const rwDep = (c.dep.runways || []).find((rw) => rw.ends.some((e) => e.ident === c.depRw));
      if (g.sid && rwDep && g.sid.points.length) {
        const far = rwDep.ends.find((e) => e.ident !== c.depRw);
        if (far && far.lat != null) g.sid.points.unshift({ ident: `RWY ${c.depRw}`, lat: far.lat, lon: far.lon });
      }
      const seen = new Set();
      drawProc(g.sid, "SID", layer, ref, zoom.dep, seen);
      drawProc(g.star, "STAR", layer, ref, zoom.arr, seen);
      drawProc(g.approach, "APP", layer, ref, zoom.arr, seen);
      if (g.sid) used.push("SID");
      if (g.star) used.push("STAR");
      if (g.approach) used.push("APP");
      if (g.approach && g.approach.missed && g.approach.missed.length) used.push("MISSED");
      if (g.approach && !g.approach.points.length) note = "Le tracé de l'approche n'est pas encore connu.";
      if (g.refreshing && g.refreshing.length) note = `Tracés d'approche demandés au pont pour ${g.refreshing.join(", ")} : relance l'analyse après sa prochaine synchronisation.`;
    }
  }
  if (token !== prepToken) return;
  const Legend = L.Control.extend({ onAdd() {
    const d = L.DomUtil.create("div", "prep-legend");
    d.innerHTML = `${used.map((k) => `<div><i style="background:${PROC_STYLE[k].color}"></i>${PROC_STYLE[k].label}</div>`).join("")}
      <div><i class="rw"></i>Piste retenue${c.depRw || c.arrRw ? ` : ${esc([c.depRw && `${c.dep.code} ${c.depRw}`, c.arrRw && `${c.arr.code} ${c.arrRw}`].filter(Boolean).join(" → "))}` : ""}</div>
      <div class="zbtn"><button type="button" data-z="dep">🛫 ${esc(c.dep.code)}</button><button type="button" data-z="all">Trajet</button><button type="button" data-z="arr">🛬 ${esc(c.arr.code)}</button></div>
      ${note ? `<div class="note">${esc(note)}</div>` : ""}
      ${c.rules !== "VFR" && !used.length ? `<div class="note">Pas de tracé de procédure : ${c.demo ? "non disponible dans la démo (chez toi, le pont fournit les tracés)" : c.procAvailable ? "choisis une route par airways (avec SID et STAR)" : "le pont n'a pas encore envoyé les procédures de ces aéroports"}.</div>` : ""}
      ${c.rules === "VFR" ? '<div class="note">En VFR : bouton « Voir les pistes et le tour de piste » pour le circuit détaillé.</div>' : ""}`;
    L.DomEvent.disableClickPropagation(d);
    d.querySelectorAll("[data-z]").forEach((b) => b.onclick = () => {
      const z = b.dataset.z;
      if (z === "all") { planMap.fitBounds(L.latLngBounds(c.all).pad(0.2), { maxZoom: 9 }); return; }
      const pts = zoom[z];
      planMap.fitBounds(L.latLngBounds(pts.length > 1 ? pts : [movePt(pts[0][0], pts[0][1], 0, 2.5), movePt(pts[0][0], pts[0][1], 180, 2.5)]).pad(0.15), { maxZoom: 14 });
    });
    return d;
  } });
  prepLegend = new Legend({ position: "bottomleft" }).addTo(planMap);
}

function drawPlanMap(opt) {
  planLayer.clearLayers(); clearPrepLegend(); prepToken++;
  const r = plan.data;
  r.options.forEach((o) => {
    if (o === opt) return;
    L.polyline(unwrapPts(o.waypoints.map((w) => [w.lat, w.lon])), { color: COLORS.grey, weight: 2, dashArray: "4 6", opacity: 0.8 })
      .bindTooltip(esc(o.label), { sticky: true }).on("click", () => { plan.choice = r.options.indexOf(o); plan.userRoute = true; renderPlanPanel(); })
      .addTo(planLayer);
  });
  const wps = opt.waypoints;
  const line = unwrapPts(wps.map((w) => [w.lat, w.lon]));
  L.polyline(line, { color: COLORS.amber, weight: 3 }).addTo(planLayer);
  line.forEach((p, i) => {
    const w = wps[i], end = i === 0 || i === wps.length - 1;
    L.circleMarker(p, end ? { radius: 7, color: "#fff", weight: 2, fillColor: i ? COLORS.amber : COLORS.cyan, fillOpacity: 1 }
      : { radius: 3.5, color: COLORS.amber, weight: 1, fillColor: COLORS.sea, fillOpacity: 1 })
      .bindTooltip(`<b>${esc(w.ident)}</b>${w.name ? ` ${esc(w.name)}` : ""}`, end ? { permanent: true, direction: i ? "right" : "left" } : {})
      .addTo(planLayer);
  });
  if (opt.max_terrain.lat != null) {
    const lon = opt.max_terrain.lon + 360 * Math.round((line[0][1] - opt.max_terrain.lon) / 360);
    L.marker([opt.max_terrain.lat, lon], { icon: L.divIcon({ className: "", html: '<div style="font-size:18px;line-height:1;transform:translate(-50%,-80%)">⛰</div>' }) })
      .bindTooltip(`Point le plus haut : ${ftFmt(opt.max_terrain.ft)}`).addTo(planLayer);
  }
  verticalMarkers(opt.vertical, planLayer, line[0][1]);
  const all = r.options.flatMap((o) => unwrapPts(o.waypoints.map((w) => [w.lat, w.lon])));
  planMap.fitBounds(L.latLngBounds(all).pad(0.2), { maxZoom: 9 });
  drawPrep({ dep: r.departure, arr: r.arrival, rules: r.rules, all,
    depRw: (plan.over && plan.over.dep_rwy) || r.dep_rwy || (r.weather?.departure?.recommended || {}).ident || "",
    arrRw: (plan.over && plan.over.arr_rwy) || r.arr_rwy || (r.weather?.arrival?.recommended || {}).ident || "",
    sid: opt.sid, sidTrans: opt.sid_transition, star: opt.star, starTrans: opt.star_transition,
    approach: plan.approach || (r.procedures?.arrival?.approach || {}).name || "",
    procAvailable: !!(r.procedures && r.procedures.departure && (r.procedures.departure.available || r.procedures.arrival.available)),
    demo: !!(r.procedures && r.procedures.demo) });
}

function stopPlanTimer() { if (planTimer) { clearInterval(planTimer); planTimer = null; } }

async function fetchPlan(dep, arr, over = {}) {
  const f = pf();
  const q = new URLSearchParams({ dep, arr, aircraft: f.aircraft.value, rules: f.rules.value, airline: f.airline.value.trim().toUpperCase(), depart_in: f.depart_in.value });
  for (const [k, v] of Object.entries(over)) if (v) q.set(k, v);
  return api(`/api/planner/analyze?${q}`);
}

async function analyzeRoute(dep, arr) {
  stopPlanTimer();
  $("#plan-results").innerHTML = '<div class="muted" style="padding:8px">Routes, relief et météo en cours d\'analyse…</div>';
  try {
    const r = await fetchPlan(dep, arr);
    store.set("lastPlanRules", JSON.stringify({ dep, arr, rules: r.rules, ts: Date.now() }));
    store.set("flyRulesManual", "");      // nouveau vol préparé : la règle choisie dans Planifier reprend la main
    plan = { data: r, dep, arr, choice: r.recommended_index, userRoute: false, userRw: {}, over: {}, approach: null,
      rw: { departure: r.weather.departure && r.weather.departure.recommended ? r.weather.departure.recommended.ident : "",
            arrival: r.weather.arrival && r.weather.arrival.recommended ? r.weather.arrival.recommended.ident : "" } };
    renderPlanPanel();
    planTimer = setInterval(() => { if (state.view === "plan") refreshPlan(false); }, 10 * 60 * 1000);
  } catch (e) {
    $("#plan-results").innerHTML = `<div class="card err-c">${esc(e.message)}</div>`;
  }
}

async function reanalyze() {
  $("#plan-results").querySelector(".ana").style.opacity = ".55";
  try {
    const r = await fetchPlan(plan.dep, plan.arr, plan.over);
    plan.data = r;
    plan.choice = r.recommended_index;
    plan.userRoute = false;
    plan.rw = { departure: r.dep_rwy || plan.rw.departure, arrival: r.arr_rwy || plan.rw.arrival };
    renderPlanPanel();
  } catch (e) { toast(e.message); renderPlanPanel(); }
}

async function refreshPlan(manual) {
  if (!plan) return;
  const btn = $("#wx-refresh");
  if (btn) { btn.disabled = true; btn.textContent = "Actualisation…"; }
  try {
    const r = await fetchPlan(plan.dep, plan.arr, plan.over);
    const changes = [];
    for (const side of ["departure", "arrival"]) {
      const old = plan.data.weather[side], neu = r.weather[side];
      const oRec = old && old.recommended ? old.recommended.ident : "", nRec = neu && neu.recommended ? neu.recommended.ident : "";
      if (nRec && oRec !== nRec) {
        changes.push(`${neu.code} : le vent a changé, la piste conseillée passe de ${oRec || "?"} à ${nRec}.`);
        if (!plan.userRw[side]) plan.rw[side] = nRec;
      }
      const oc = old && old.conditions ? old.conditions.category : null, nc = neu && neu.conditions ? neu.conditions.category : null;
      if (oc && nc && oc !== nc) changes.push(`${neu.code} : conditions ${oc} → ${nc}. ${neu.advice.text}`);
    }
    if (r.recommended_index !== plan.data.recommended_index) changes.push(`La route conseillée est maintenant « ${r.options[r.recommended_index].label} ».`);
    const keepKey = plan.data.options[plan.choice].key;
    plan.data = r;
    const same = r.options.findIndex((o) => o.key === keepKey);
    plan.choice = plan.userRoute && same >= 0 ? same : r.recommended_index;
    renderPlanPanel(changes.length ? changes : manual ? ["Météo à jour : rien n'a changé."] : []);
  } catch (e) {
    toast(e.message);
    if (btn) { btn.disabled = false; btn.textContent = "↻ Actualiser la météo"; }
  }
}

/* ---------- dernier plan SimBrief */
function renderOfp(r) {
  const wps = r.waypoints, dls = r.downloads || [], msfs = dls.filter((d) => d.msfs);
  const warnHtml = r.warnings.length ? r.warnings.map((w) => `<div class="warn">⚠ ${esc(w)}</div>`).join("")
    : `<div class="okmsg">✓ Le profil passe au-dessus du relief avec la marge de sécurité.</div>`;
  const rows = wps.map((w, i) => `<tr><td>${esc(w.ident)}</td><td>${esc(w.via || (i && i < wps.length - 1 ? "" : "APT"))}</td><td>${w.alt ? fl(w.alt) : ""}</td>
    <td class="num">${i ? `${fmtNum(w.leg_nm)} NM` : ""}</td><td class="num">${i ? `${String(w.course).padStart(3, "0")}°` : ""}</td></tr>`).join("");
  const wx = r.weather;
  plan = null;
  $("#plan-results").innerHTML = `<div class="ana">
    <h3>Plan SimBrief ${esc(r.origin)} → ${esc(r.dest)}${r.callsign ? ` · ${esc(r.callsign)}` : ""}</h3>
    <div class="rwy">${r.dep_rwy ? `Piste <b>${esc(r.dep_rwy)}</b> · ` : ""}${r.sid ? `SID <b>${esc(r.sid)}</b> · ` : ""}${r.airways.length ? `airways <b>${esc(r.airways.slice(0, 8).join(" "))}</b> · ` : ""}${r.star ? `STAR <b>${esc(r.star)}</b>` : ""}${r.arr_rwy ? ` · piste <b>${esc(r.arr_rwy)}</b>` : ""}</div>
    ${(r.runway_tips || []).map((t) => `<div class="changed">↻ ${esc(t)}</div>`).join("")}
    ${wx && wx.ok ? wxBlock(wx.departure, "departure", r.dep_rwy) + wxBlock(wx.arrival, "arrival", r.arr_rwy) : ""}
    <div class="kv">
      <div><span>Distance</span><b>${fmtNum(r.distance_nm)} NM</b></div>
      <div><span>Croisière (plan)</span><b>${fl(r.cruise_alt)}</b></div>
      <div><span>Durée prévue</span><b>${r.ete_min ? fmtDur(r.ete_min * 60) : "–"}</b></div>
      <div><span>Relief maxi</span><b>${ftFmt(r.max_terrain.ft)}</b></div>
      <div><span>Alt. de sécurité</span><b>${ftFmt(r.msa_ft)}</b></div>
      <div><span>Cap initial</span><b>${String(r.course).padStart(3, "0")}°</b></div>
    </div>
    ${verticalBlock(r.vertical, r.dest)}
    ${airspaceBlock(r.airspaces)}
    ${warnHtml}
    <div class="chart-box" style="height:170px"><canvas id="ch-route"></canvas></div>
    <div style="max-height:220px;overflow:auto"><table class="wps"><thead><tr><th>Point</th><th>Via</th><th>Alt.</th><th class="num">Branche</th><th class="num">Route</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="sugg-actions">${msfs.map((d) => `<a class="btn primary" href="${esc(d.url)}" target="_blank" rel="noopener">Plan MSFS SimBrief (${esc(d.name)})</a>`).join("")}
      ${r.ofp_id ? `<button class="btn" type="button" data-fpl data-fpl-ofp="${esc(r.ofp_id)}">📄 Plan de vol VATSIM</button>` : ""}</div>
    ${!msfs.length ? '<div class="muted" style="font-size:12px">Ce plan ne contient pas de lien de fichier MSFS : active l\'export MSFS dans les options de téléchargement de SimBrief.</div>' : ""}
  </div>`;
  drawPlanChart({ profile: r.profile, msa_ft: r.msa_ft, vertical: r.vertical });
  planLayer.clearLayers(); clearPrepLegend(); prepToken++;
  const line = unwrapPts(wps.map((w) => [w.lat, w.lon]));
  L.polyline(line, { color: COLORS.amber, weight: 3 }).addTo(planLayer);
  line.forEach((p, i) => {
    const end = i === 0 || i === wps.length - 1;
    L.circleMarker(p, end ? { radius: 7, color: "#fff", weight: 2, fillColor: i ? COLORS.amber : COLORS.cyan, fillOpacity: 1 }
      : { radius: 3.5, color: COLORS.amber, weight: 1, fillColor: COLORS.sea, fillOpacity: 1 })
      .bindTooltip(`<b>${esc(wps[i].ident)}</b>`, end ? { permanent: true, direction: i ? "right" : "left" } : {}).addTo(planLayer);
  });
  verticalMarkers(r.vertical, planLayer, line[0][1]);
  planMap.fitBounds(L.latLngBounds(line).pad(0.2), { maxZoom: 9 });
  prepOfp(r, line);
}

async function prepOfp(r, line) {
  let d, a;
  try { [d, a] = await Promise.all([api(`/api/airport/${encodeURIComponent(r.origin)}`), api(`/api/airport/${encodeURIComponent(r.dest)}`)]); } catch { return; }
  drawPrep({ dep: d, arr: a, rules: "IFR", all: line, depRw: r.dep_rwy || "", arrRw: r.arr_rwy || "", sid: r.sid, star: r.star,
    approach: r.approach || (r.arr_rwy ? "auto" : ""), procAvailable: true });
}

pf().addEventListener("submit", (e) => { e.preventDefault(); runPlanner(); });
$("#plan-reroll").addEventListener("click", () => { planSeed += 1; runPlanner(); });
$("#route-form").addEventListener("submit", (e) => {
  e.preventDefault();
  analyzeRoute(e.target.dep.value.trim().toUpperCase(), e.target.arr.value.trim().toUpperCase());
});
$("#ofp-latest").addEventListener("click", async () => {
  stopPlanTimer();
  $("#plan-results").innerHTML = '<div class="muted" style="padding:8px">Vérification du dernier plan SimBrief…</div>';
  try { renderOfp(await api("/api/ofps/latest")); }
  catch (e) { $("#plan-results").innerHTML = `<div class="card err-c">${esc(e.message)}</div>`; }
});

/* ---------- vol en cours (carte) */
let liveDest = store.get("liveDest") || "", liveRw = null, liveTimer = null;
async function updateLiveCard(force = false) {
  const card = $("#live-card");
  const simSt = state.mapData && state.mapData.sim;
  if (!simSt || !simSt.connected) { card.hidden = true; return; }
  const wanted = liveDest || (plan ? plan.arr : "");
  card.hidden = false;
  if (wanted !== updateLiveCard._dest) force = true;
  if (!force && updateLiveCard._last && Date.now() - updateLiveCard._last < 60000 && card.innerHTML) return;
  updateLiveCard._dest = wanted;
  updateLiveCard._last = Date.now();
  let r;
  try { r = await api(`/api/flight/live?${new URLSearchParams({ dest: wanted })}`); } catch { return; }
  const s = r.sim, w = s.wx || {};
  const dest = r.destination;
  let changed = "";
  if (dest && dest.recommended) {
    if (liveRw && liveRw !== dest.recommended.ident) changed = `<div class="changed">↻ Le vent a changé à ${esc(dest.code)} : piste conseillée ${esc(dest.recommended.ident)} (avant ${esc(liveRw)}).</div>`;
    liveRw = dest.recommended.ident;
  }
  card.innerHTML = `<h3><span>Vol en cours · MSFS</span><span class="muted" style="text-transform:none;letter-spacing:0">${esc(s.position.atc_id || "")}</span></h3>
    <div class="wx-facts"><span>Dans le simulateur : vent <b>${w.wind_dir != null ? `${String(w.wind_dir).padStart(3, "0")}° / ${w.wind_kt} kt` : "–"}</b></span>
      <span>Temp. <b>${w.temp_c != null ? `${w.temp_c} °C` : "–"}</b></span><span>QNH <b>${w.qnh_hpa ? `${w.qnh_hpa} hPa` : "–"}</b></span>
      <span>Visibilité <b>${w.vis_m != null ? (w.vis_m >= 10000 ? "10 km +" : `${fmtNum(w.vis_m / 1000)} km`) : "–"}</b></span></div>
    <form class="row" id="live-dest-form"><input type="text" class="mono up" maxlength="8" placeholder="Destination" value="${esc(wanted)}"><button class="btn" type="submit">OK</button></form>
    ${dest ? `${r.distance_nm != null ? `<div class="wx-facts"><span>Reste <b>${fmtNum(r.distance_nm)} NM</b></span><span>Arrivée vers <b>${new Date(r.eta * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })}</b></span></div>` : ""}
      ${changed}${wxBlock(dest, "live", dest.recommended ? dest.recommended.ident : "")}` : '<div class="muted" style="font-size:12px">Indique ta destination pour suivre sa météo et la piste conseillée.</div>'}`;
  $("#live-dest-form").addEventListener("submit", (e) => {
    e.preventDefault();
    liveDest = e.target.querySelector("input").value.trim().toUpperCase();
    store.set("liveDest", liveDest);
    liveRw = null;
    updateLiveCard(true);
  });
}


/* ---------- vue aéroport : pistes et tour de piste */
const NM_DEG = 1 / 60;
function movePt(lat, lon, brg, nm) {
  const R = Math.PI / 180, d = nm / 3440.065, p1 = lat * R, l1 = lon * R, b = brg * R;
  const p2 = Math.asin(Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(b));
  const l2 = l1 + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(p1), Math.cos(d) - Math.sin(p1) * Math.sin(p2));
  return [p2 / R, l2 / R];
}
function brgPt(a, b) {
  const R = Math.PI / 180, p1 = a[0] * R, p2 = b[0] * R, dl = (b[1] - a[1]) * R;
  return (Math.atan2(Math.sin(dl) * Math.cos(p2), Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl)) / R + 360) % 360;
}
const hdg3 = (h) => String(Math.round(((h % 360) + 360) % 360) || 360).padStart(3, "0");

// paramètres du circuit selon la famille d'avion
function circuitParams(spec) {
  const cat = spec.cat;
  if (["ligne", "affaires", "militaire"].includes(cat)) return { alt: 1500, offset: 2.0, ext: 1.0, final: 3.0, initTurn: 700,
    sp: { climb: "160 à 180 kt", down: "180 à 210 kt", base: "160 kt, volets de manœuvre", final: "vitesse d'approche (Vapp) ≈ 130 à 145 kt, train sorti, volets complets" },
    note: "Les avions de ligne et jets font rarement un tour de piste : ils suivent une STAR puis une approche aux instruments. Le circuit à vue reste utile pour s'entraîner ou si l'approche se termine « à vue »." };
  if (["regional", "heli"].includes(cat)) return { alt: 1500, offset: 1.2, ext: 0.6, final: 1.5, initTurn: 500,
    sp: { climb: "120 à 140 kt", down: "140 à 160 kt", base: "120 kt, premier cran de volets", final: "100 à 115 kt, volets d'atterrissage" },
    note: cat === "heli" ? "Un hélicoptère suit souvent un circuit plus serré et plus bas ; vérifie les consignes locales." : "" };
  return { alt: 1000, offset: 0.8, ext: 0.4, final: 0.9, initTurn: 500,
    sp: { climb: "70 à 80 kt (meilleur taux de montée)", down: "90 à 100 kt", base: "75 kt, 2e cran de volets", final: "65 à 70 kt, volets complets" }, note: "" };
}

function chaikin(pts, it = 2) {
  let p = pts;
  for (let k = 0; k < it; k++) {
    const out = [p[0]];
    for (let i = 0; i < p.length - 1; i++) {
      const a = p[i], b = p[i + 1];
      out.push([a[0] * 0.75 + b[0] * 0.25, a[1] * 0.75 + b[1] * 0.25, a[2] * 0.75 + b[2] * 0.25]);
      out.push([a[0] * 0.25 + b[0] * 0.75, a[1] * 0.25 + b[1] * 0.75, a[2] * 0.25 + b[2] * 0.75]);
    }
    out.push(p[p.length - 1]);
    p = out;
  }
  return p;
}

let apt = null;   // état de la vue aéroport
function buildCircuit(rw, end, other, side, spec, elev) {
  const P = circuitParams(spec);
  const h = end.heading, s = side === "left" ? -1 : 1, sb = h + 90 * s;
  const T = [end.lat, end.lon], O = [other.lat, other.lon];
  const lenNm = rw.length_ft / 6076;
  const lift = movePt(T[0], T[1], h, lenNm * 0.35);
  const U = movePt(O[0], O[1], h, P.ext);
  const C2 = movePt(U[0], U[1], sb, P.offset);
  const A = movePt(T[0], T[1], sb, P.offset);
  const B1 = movePt(...movePt(T[0], T[1], h + 180, P.final), sb, P.offset);
  const B2 = movePt(T[0], T[1], h + 180, P.final);
  const mid = movePt(T[0], T[1], h, lenNm / 2);
  const M = movePt(mid[0], mid[1], sb, P.offset);
  const J = movePt(...movePt(M[0], M[1], sb, 1.1), h, 1.1);
  const alt = P.alt, base = elev || 0;
  const turnH = (deg) => hdg3(h + deg * s);
  const legs = [
    { key: "up", c: "#45d0c8", name: "1 · Décollage et montée dans l'axe", pts: [[...T, 0], [...lift, 0], [...U, P.initTurn]],
      text: `Aligne-toi sur la piste ${end.ident} (cap ${hdg3(h)}°) et décolle face au vent. Monte tout droit dans l'axe de la piste.`,
      meta: { Cap: `${hdg3(h)}°`, Vitesse: P.sp.climb, Hauteur: `monter jusqu'à ${P.initTurn} ft` } },
    { key: "cross", c: "#a78bfa", name: `2 · Virage ${side === "left" ? "à gauche" : "à droite"} : vent traversier`, pts: [[...U, P.initTurn], [...C2, alt]],
      text: `Vers ${P.initTurn} ft au-dessus du terrain, vire ${side === "left" ? "à gauche" : "à droite"} de 90°. Continue à monter jusqu'à la hauteur du circuit.`,
      meta: { Cap: `${turnH(-90 * -1 * -1)}°`, Hauteur: `${alt} ft sol (${fmtNum(alt + base)} ft QNH)` } },
    { key: "down", c: "#f5b041", name: "3 · Vent arrière", pts: [[...C2, alt], [...A, alt], [...B1, alt - 250]],
      text: `Vire encore de 90° : tu voles maintenant parallèlement à la piste, dans l'autre sens, en palier. La piste reste à environ ${P.offset.toString().replace(".", DEC)} NM sur ta ${side === "left" ? "gauche" : "droite"}. Fais tes vérifications avant atterrissage et annonce « en vent arrière » à la radio. Quand tu arrives à la hauteur du seuil de piste : réduis la puissance, sors un cran de volets et commence à descendre (environ 500 ft/min).`,
      meta: { Cap: `${turnH(180)}°`, Vitesse: P.sp.down, Hauteur: `${alt} ft sol en palier` } },
    { key: "base", c: "#f472b6", name: "4 · Étape de base", pts: [[...B1, alt - 250], [...B2, Math.round(P.final * 320)]],
      text: `Quand le seuil de piste se trouve à environ 45° derrière toi, vire de 90° pour couper l'axe. Continue à descendre.`,
      meta: { Cap: `${turnH(270)}°`, Vitesse: P.sp.base } },
    { key: "final", c: "#4ade80", name: "5 · Finale et atterrissage", pts: [[...B2, Math.round(P.final * 320)], [...T, 30], [...movePt(T[0], T[1], h, Math.min(0.25, lenNm * 0.3)), 0]],
      text: `Dernier virage pour t'aligner dans l'axe (cap ${hdg3(h)}°). Descends sur un plan de 3°, soit environ 300 ft par mille nautique : à 1 NM de la piste tu dois être vers 300 ft. Vise le début de la piste, réduis tout vers 10 à 20 ft et arrondis.`,
      meta: { Cap: `${hdg3(h)}°`, Vitesse: P.sp.final } },
  ];
  // caps réels de chaque branche (simple et lisible)
  legs[1].meta.Cap = `${hdg3(h + 90 * s)}°`;
  legs[2].meta.Cap = `${hdg3(h + 180)}°`;
  legs[3].meta.Cap = `${hdg3(h + 270 * s)}°`;
  const entry = { key: "entry", c: "#60a5fa", name: "Arriver de l'extérieur : intégration", pts: [[...J, alt], [...M, alt]],
    text: `En venant d'ailleurs, rejoins le circuit à 45° vers le milieu de la branche vent arrière, déjà à ${alt} ft sol, puis suis le circuit à partir de l'étape 3. Regarde les autres avions et ne coupe jamais la finale de quelqu'un.`,
    meta: { Hauteur: `${alt} ft sol` } };
  return { legs, entry, P, labels: [
    { pt: U, t: `virage ${P.initTurn} ft` }, { pt: C2, t: `${alt} ft` }, { pt: A, t: "travers du seuil : réduire" },
    { pt: B1, t: "45° du seuil : base" }, { pt: B2, t: `finale ~${Math.round(P.final * 320)} ft` } ] };
}

function runwayPolygon(rw) {
  const [e1, e2] = rw.ends;
  if (!e2 || e1.lat == null || e2.lat == null) return null;
  const w = Math.max(rw.width_ft || 100, 60) / 6076 / 2;
  const b = brgPt([e1.lat, e1.lon], [e2.lat, e2.lon]);
  return [movePt(e1.lat, e1.lon, b - 90, w), movePt(e1.lat, e1.lon, b + 90, w), movePt(e2.lat, e2.lon, b + 90, w), movePt(e2.lat, e2.lon, b - 90, w)];
}

async function openAirport(code, rwIdent) {
  const ac = (catalog && $("#plan-ac").value) || store.get("aircraft") || "c172gp";
  let d;
  try { d = await api(`/api/airport/${encodeURIComponent(code)}?aircraft=${encodeURIComponent(ac)}`); } catch (e) { toast(e.message); return; }
  $("#apt-modal").hidden = false;
  if (!apt) {
    const m = L.map("apt-map", { zoomControl: true, attributionControl: true });
    setupBasemap(m, { control: true, storeKey: "basemap_apt", def: "satellite" });
    apt = { map: m, layer: L.layerGroup().addTo(m), anim: null };
  }
  setTimeout(() => apt.map.invalidateSize(), 60);
  const opts = d.runway_options.filter((o) => o.ident);
  const rwEnds = [];
  d.runways.forEach((rw) => rw.ends.forEach((e, i) => { if (e.lat != null && rw.ends[1 - i]) rwEnds.push({ rw, end: e, other: rw.ends[1 - i] }); }));
  const pick = rwEnds.find((x) => x.end.ident === rwIdent) || rwEnds.find((x) => opts[0] && x.end.ident === opts[0].ident) || rwEnds[0];
  Object.assign(apt, { data: d, ends: rwEnds, sel: pick, side: "left", step: null });
  drawAirport(true);
}

function drawAirport(fit = false) {
  const d = apt.data, m = apt.map;
  stopCircuitAnim();
  apt.layer.clearLayers();
  // pistes
  d.runways.forEach((rw) => {
    const poly = runwayPolygon(rw);
    if (!poly) return;
    const chosen = apt.sel && apt.sel.rw === rw;
    L.polygon(poly, { color: chosen ? "#fff" : "#cbd5e1", weight: chosen ? 2 : 1, fillColor: rw.hard ? "#2b2f36" : "#4d6b3a", fillOpacity: 0.95 })
      .bindTooltip(`Piste ${esc(rw.id)} · ${fmtNum(rw.length_ft)} ft × ${fmtNum(rw.width_ft)} ft · ${esc((rw.surface || "").toLowerCase())}`).addTo(apt.layer);
    const [e1, e2] = rw.ends;
    L.polyline([[e1.lat, e1.lon], [e2.lat, e2.lon]], { color: "#fff", weight: 1, dashArray: "6 6", opacity: 0.8, interactive: false }).addTo(apt.layer);
    rw.ends.forEach((e) => {
      const p = movePt(e.lat, e.lon, e.heading + 180, 0.07);
      L.marker(p, { icon: L.divIcon({ className: "", html: `<span class="rw-label">${esc(e.ident)}</span>`, iconSize: [0, 0] }), interactive: false }).addTo(apt.layer);
    });
  });
  // vent
  const met = d.metar;
  if (met && met.wdir != null && met.wspd) {
    const p = movePt(d.lat, d.lon, met.wdir, 1.4);
    L.marker(p, { icon: L.divIcon({ className: "", html: `<div class="wind-ico" style="transform:translate(-50%,-50%) rotate(${met.wdir + 90}deg)">➜</div>`, iconSize: [0, 0] }) })
      .bindTooltip(`Vent ${hdg3(met.wdir)}° / ${met.wspd} kt : il vient de cette direction`, { permanent: false }).addTo(apt.layer);
  }
  // circuit
  let bounds = [];
  if (apt.sel) {
    const { rw, end, other } = apt.sel;
    const c = buildCircuit(rw, end, other, apt.side, d.aircraft, end.elev ?? d.elev);
    apt.circuit = c;
    const ext = movePt(end.lat, end.lon, end.heading + 180, c.P.final + 1.5);
    L.polyline([[end.lat, end.lon], ext], { color: "#4ade80", weight: 1, dashArray: "2 6", opacity: 0.7, interactive: false }).addTo(apt.layer);
    [...c.legs, c.entry].forEach((leg) => {
      const pts = leg.pts.map((p) => [p[0], p[1]]);
      const on = !apt.step || apt.step === leg.key;
      L.polyline(pts, { color: leg.c, weight: on ? 4 : 2, opacity: on ? 1 : 0.35, dashArray: leg.key === "entry" ? "8 6" : null })
        .on("click", () => focusStep(leg.key)).addTo(apt.layer);
      // flèche de sens au milieu de la branche
      const a = pts[Math.floor((pts.length - 1) / 2)], b = pts[Math.floor((pts.length - 1) / 2) + 1] || pts[pts.length - 1];
      const mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], br = brgPt(a, b);
      L.marker(mid, { icon: L.divIcon({ className: "", html: `<div style="color:${leg.c};font-size:18px;transform:translate(-50%,-50%) rotate(${br - 90}deg);opacity:${on ? 1 : 0.4}">➤</div>`, iconSize: [0, 0] }), interactive: false }).addTo(apt.layer);
      bounds.push(...pts);
    });
    c.labels.forEach((l) => L.marker(l.pt, { icon: L.divIcon({ className: "", html: `<span class="pt-label">${esc(l.t)}</span>`, iconSize: [0, 0] }), interactive: false }).addTo(apt.layer));
    apt.plane = L.marker([end.lat, end.lon], { icon: planeIcon(end.heading), zIndexOffset: 1000 }).addTo(apt.layer);
  }
  if (fit) {
    if (!bounds.length) bounds = [[d.lat, d.lon]];
    m.fitBounds(L.latLngBounds(bounds).pad(0.12));
  }
  renderAptSide();
  $("#apt-legend").innerHTML = apt.circuit ? [...apt.circuit.legs, apt.circuit.entry].map((l) => `<div><i style="border-color:${l.c}"></i>${esc(l.name.replace(/^\d · /, ""))}</div>`).join("") : "";
}

function renderAptSide() {
  const d = apt.data, c = apt.circuit, met = d.metar;
  const rec = d.runway_options[0];
  const endOpts = apt.ends.map((x) => {
    const o = d.runway_options.find((r) => r.ident === x.end.ident);
    return `<option value="${esc(x.end.ident)}" ${apt.sel && apt.sel.end === x.end ? "selected" : ""}>Piste ${esc(x.end.ident)} · ${fmtNum(x.rw.length_ft)} ft${o ? ` · ${esc(o.note)}` : ""}${rec && rec.ident === x.end.ident ? " (conseillée)" : ""}</option>`;
  }).join("");
  $("#apt-side").innerHTML = `
    <h2><b>${esc(d.code)}</b> ${flag(d.country)}</h2>
    <div class="muted" style="margin-top:-8px">${esc(d.name || "")} · altitude ${d.elev != null ? `${fmtNum(d.elev)} ft` : "?"}</div>
    ${met ? `<div class="wx"><div class="wx-top"><span class="muted" style="font-size:12px">Météo réelle${met.nearby ? ` (station ${esc(met.nearby.code)} à ${met.nearby.distance_nm} NM)` : ""}</span><span class="cat ${met.category}">${met.category}</span></div><div class="raw">${esc(met.raw)}</div>
      <div class="wx-facts"><span>Vent <b>${windTxt(met)}</b></span><span>QNH <b>${met.qnh ? Math.round(met.qnh) : "?"} hPa</b></span></div></div>` : '<div class="muted" style="font-size:12px">Pas de METAR pour cet aéroport.</div>'}
    ${apt.ends.length ? `<div class="field" style="margin:0"><label>Piste utilisée</label><select id="apt-rw">${endOpts}</select></div>
      <div class="field" style="margin:0"><label>Sens du tour de piste</label><div class="seg-row">
        <button type="button" data-side="left" class="${apt.side === "left" ? "on" : ""}">Main gauche (standard)</button>
        <button type="button" data-side="right" class="${apt.side === "right" ? "on" : ""}">Main droite</button></div></div>
      <div class="seg-row"><button type="button" id="apt-play">▶ Voir l'avion faire le tour</button><button type="button" id="apt-all">Tout afficher</button></div>` : '<div class="warn">Pas de position de piste connue pour cet aéroport.</div>'}
    <div class="explain"><b>C'est quoi un tour de piste ?</b> C'est un circuit en forme de rectangle autour de la piste, toujours le même, pour décoller puis revenir se poser en sécurité, en sachant où sont les autres avions.
      <b>Main ${apt.side === "left" ? "gauche" : "droite"}</b> veut dire que tous les virages se font ${apt.side === "left" ? "à gauche" : "à droite"} : la piste reste toujours sur ta ${apt.side === "left" ? "gauche" : "droite"}. La main gauche est le sens standard ; certains terrains imposent la main droite (relief, ville, autre piste) : la carte VAC du terrain le précise.
      On décolle et on atterrit <b>face au vent</b> : c'est pour ça que la piste conseillée change avec la météo.
      ${c ? `Pour ${esc(d.aircraft.name)}, le circuit se fait à <b>${c.P.alt} ft au-dessus du terrain</b>, soit ${fmtNum(c.P.alt + (d.elev || 0))} ft sur ton altimètre réglé au QNH.` : ""}</div>
    ${c && c.P.note ? `<div class="advice unknown">${esc(c.P.note)}</div>` : ""}
    ${c ? `<div class="steps-list">${[...c.legs, c.entry].map((l) => `<div class="step ${apt.step === l.key ? "on" : ""}" data-step="${l.key}" style="--c:${l.c}"><b>${esc(l.name)}</b><p>${esc(l.text)}</p>
      <div class="meta">${Object.entries(l.meta).map(([k, v]) => `<span>${esc(k)} <b>${esc(v)}</b></span>`).join("")}</div></div>`).join("")}</div>
      <div class="muted" style="font-size:12px">Les caps sont des caps vrais arrondis ; en France l'écart avec le cap magnétique est de quelques degrés. Les distances et vitesses sont des repères pour débuter : la carte VAC et le manuel de l'avion font foi.</div>` : ""}`;
  const sel = $("#apt-rw");
  if (sel) sel.addEventListener("change", () => { apt.sel = apt.ends.find((x) => x.end.ident === sel.value); apt.step = null; drawAirport(true); });
  $$("#apt-side [data-side]").forEach((b) => b.addEventListener("click", () => { apt.side = b.dataset.side; drawAirport(); }));
  $$("#apt-side [data-step]").forEach((el) => el.addEventListener("click", () => focusStep(el.dataset.step)));
  const play = $("#apt-play"); if (play) play.addEventListener("click", playCircuit);
  const all = $("#apt-all"); if (all) all.addEventListener("click", () => { apt.step = null; drawAirport(true); });
}

function focusStep(key) {
  apt.step = key;
  drawAirport();
  const leg = [...apt.circuit.legs, apt.circuit.entry].find((l) => l.key === key);
  if (leg) apt.map.fitBounds(L.latLngBounds(leg.pts.map((p) => [p[0], p[1]])).pad(0.6), { maxZoom: 15 });
  const el = $(`#apt-side [data-step="${key}"]`);
  if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function stopCircuitAnim() { if (apt && apt.anim) { cancelAnimationFrame(apt.anim); apt.anim = null; } }

function playCircuit() {
  const c = apt.circuit;
  if (!c) return;
  apt.step = null;
  drawAirport(true);
  const legs = c.legs;
  const raw = [];
  legs.forEach((l, i) => l.pts.forEach((p, j) => { if (!(i && j === 0)) raw.push({ p, key: l.key }); }));
  const smooth = chaikin(raw.map((r) => r.p), 3);
  // longueur cumulée
  const cum = [0];
  for (let i = 1; i < smooth.length; i++) cum.push(cum[i - 1] + gcNm(smooth[i - 1][0], smooth[i - 1][1], smooth[i][0], smooth[i][1]));
  const total = cum[cum.length - 1], dur = 38000, t0 = performance.now();
  const keyAt = (frac) => {   // branche courante, par proportion de distance des branches
    let acc = 0;
    const lens = legs.map((l) => l.pts.slice(1).reduce((s, p, i) => s + gcNm(l.pts[i][0], l.pts[i][1], p[0], p[1]), 0));
    const tot = lens.reduce((a, b) => a + b, 0);
    for (let i = 0; i < legs.length; i++) { acc += lens[i] / tot; if (frac <= acc) return legs[i].key; }
    return legs[legs.length - 1].key;
  };
  let lastKey = null;
  const stepFn = (now) => {
    const f = Math.min(1, (now - t0) / dur), dist = f * total;
    let i = cum.findIndex((x) => x >= dist); if (i < 1) i = 1;
    const a = smooth[i - 1], b = smooth[i], k = (dist - cum[i - 1]) / ((cum[i] - cum[i - 1]) || 1);
    const pos = [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k], alt = Math.round(a[2] + (b[2] - a[2]) * k);
    apt.plane.setLatLng(pos);
    apt.plane.setIcon(planeIcon(brgPt(a, b)));
    apt.plane.bindTooltip(`${alt} ft sol`, { permanent: true, direction: "right", offset: [12, 0] }).openTooltip();
    const key = keyAt(f);
    if (key !== lastKey) {
      lastKey = key;
      $$("#apt-side .step").forEach((el) => el.classList.toggle("on", el.dataset.step === key));
      const el = $(`#apt-side [data-step="${key}"]`); if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    if (f < 1) apt.anim = requestAnimationFrame(stepFn); else apt.anim = null;
  };
  apt.anim = requestAnimationFrame(stepFn);
}

function closeAirport() { stopCircuitAnim(); $("#apt-modal").hidden = true; }
$("#apt-close").addEventListener("click", closeAirport);
$("#apt-modal").addEventListener("click", (e) => { if (e.target.id === "apt-modal") closeAirport(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#apt-modal").hidden) closeAirport(); });
document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest("[data-apt]");
  if (!b) return;
  e.preventDefault();
  openAirport(b.dataset.apt, b.dataset.aptrw || "");
});

/* ---------- démarrage */
async function pollLive() {
  try {
    const st = await api("/api/status");
    if (state.mapData) { state.mapData.live = st.live; state.mapData.sim = st.sim; drawLive(st.live, st.sim); }
    updateLiveCard();
  } catch {}
}

(async () => {
  const initial = location.hash.slice(1);
  try { await loadAll(); } catch (e) { toast(`Impossible de charger les données : ${e.message}`); }
  if (["log", "stats", "plan", "settings", "fly", "learn"].includes(initial)) show(initial);
  setInterval(pollLive, 10000);
  setInterval(() => { if (state.view === "map" && !$("#drawer").classList.contains("open")) loadAll().catch(() => {}); }, 300000);
})();

/* ------------------------------------------------------------------ programme du PC de jeu (bouton en haut) */
function pontZipName() { return window.LANG === "en" ? "flight-logbook-bridge.zip" : "pont-carnet-de-vol.zip"; }
function downloadPont() {
  const a = document.createElement("a");
  a.href = `/api/bridge/pont.zip?lang=${window.LANG || "fr"}`;
  a.download = pontZipName();
  document.body.appendChild(a);
  a.click();
  a.remove();
  showPontInfo();
}
function showPontInfo() {
  let m = $("#pont-modal");
  if (!m) {
    m = document.createElement("div");
    m.id = "pont-modal";
    m.className = "pont-modal";
    m.innerHTML = `<div class="pont-box" role="dialog" aria-modal="true" aria-labelledby="pont-title">
      <button class="pont-close" type="button" aria-label="Fermer">×</button>
      <h3 id="pont-title">Programme pour le PC de jeu</h3>
      <p class="pont-dl">⬇ Téléchargement de <b>${pontZipName()}</b> lancé.</p>
      <p>Un petit programme à lancer sur le PC où tourne Flight Simulator. Il relie le simulateur et VATSIM à ton carnet.</p>
      <ul class="pont-files">
        <li><b>${window.LANG === "en" ? "start_bridge.bat" : "lancer_pont.bat"}</b><span>Envoie au carnet la position de l'avion, les données de vol, la note d'atterrissage, et les procédures (SID, STAR) des aéroports que tu planifies.</span></li>
        <li><b>${window.LANG === "en" ? "listen_atc.bat" : "ecouter_atc.bat"}</b><span>Transcrit en texte ce que disent les contrôleurs dans vPilot (bouton « ATC » en haut), et sert à la dictée de l'entraînement radio.</span></li>
        <li><b>…_demo.bat</b><span>Un essai sans le simulateur.</span></li>
      </ul>
      <h4>Pour l'utiliser</h4>
      <ol>
        <li>Décompresse le zip sur le PC de jeu.</li>
        <li>Double-clique sur le fichier .bat voulu, avant ou pendant ton vol.</li>
        <li>La première fois, il installe Python et les bibliothèques nécessaires, pour ton compte Windows : quelques minutes.</li>
      </ol>
      <div class="pont-trust">
        <b>Rien à craindre</b>
        <ul>
          <li>Tous les fichiers sont du texte lisible : ouvre-les avec le Bloc-notes.</li>
          <li>Aucun droit administrateur n'est demandé.</li>
          <li>Rien n'est envoyé ailleurs que vers ton carnet.</li>
        </ul>
        <small>Si Windows affiche « Windows a protégé votre ordinateur », clique sur « Informations complémentaires » puis « Exécuter quand même ».</small>
      </div>
      <div class="pont-actions"><button class="btn" type="button" data-go="settings">Plus de détails dans Réglages</button><button class="btn primary" type="button" data-close>OK</button></div>
    </div>`;
    document.body.appendChild(m);
    const close = () => { m.hidden = true; };
    m.addEventListener("click", (e) => { if (e.target === m || e.target.closest(".pont-close,[data-close]")) close(); });
    m.querySelector("[data-go]").addEventListener("click", () => { close(); show("settings"); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !m.hidden) close(); });
  }
  m.hidden = false;
}
document.addEventListener("click", (e) => { if (e.target.closest("#dl-pont")) downloadPont(); });
