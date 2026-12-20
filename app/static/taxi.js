/* Plans de roulage : carte réaliste de l'aéroport (OpenStreetMap), avion sur le tarmac, chemin de roulage.
   Utilisé dans une fenêtre (Planifier, fiche radio, carte) et dans l'onglet En vol. */

const TX_COL = { bg: "#1b2029", apron: "#3a414b", bldg: "#58606c", bldgLine: "#6d7682", rwy: "#121418", rwyArea: "#16191d",
  twy: "#4a525d", center: "#f2c230", label: "#f2c230", route: "#ff4fd8", stand: "#e8ecf2", hold: "#ff4545" };

function txMpp(m) { return 156543.03 * Math.cos(m.getCenter().lat * Math.PI / 180) / 2 ** m.getZoom(); }
function txBrg(a, b) {
  const k = Math.cos(a[0] * Math.PI / 180);
  return (Math.atan2((b[1] - a[1]) * k, b[0] - a[0]) * 180 / Math.PI + 360) % 360;
}
function txMove(p, brg, m) {
  const r = brg * Math.PI / 180;
  return [p[0] + Math.cos(r) * m / 111195, p[1] + Math.sin(r) * m / (111195 * Math.cos(p[0] * Math.PI / 180))];
}
function txDist(a, b) {
  const k = Math.cos((a[0] + b[0]) / 2 * Math.PI / 180);
  return Math.hypot((a[0] - b[0]) * 111195, (a[1] - b[1]) * 111195 * k);
}
const TX_PLANE = `<svg viewBox="0 0 64 64" width="38" height="38"><path d="M32 3c2.2 0 3.6 2.6 3.6 6.4V24l22 12.6v5.2l-22-6.6v13.4l7.4 5.6v4.2L32 55l-11 3.4v-4.2l7.4-5.6V35.2l-22 6.6v-5.2l22-12.6V9.4C28.4 5.6 29.8 3 32 3z" fill="#ffd23f" stroke="#111" stroke-width="2" stroke-linejoin="round"/></svg>`;

/* runway "07R/25L" -> [{ident, thr, opp}] : seuil de chaque sens d'après le cap de la ligne */
function txRunwayEnds(rw) {
  const a = rw.pts[0], b = rw.pts[rw.pts.length - 1], ab = txBrg(a, b);
  const ids = String(rw.ref || "").split(/[/-]/).map((s) => s.trim()).filter(Boolean);
  return ids.map((id, i) => {
    const n = parseInt(id, 10);
    let fromA = i === 0;
    if (!isNaN(n)) fromA = Math.abs(((ab - n * 10) + 540) % 360 - 180) < 90;
    return { ident: id, thr: fromA ? a : b, opp: fromA ? b : a };
  });
}

class TaxiChart {
  constructor(el, { onPick } = {}) {
    this.el = el;
    this.onPick = onPick;
    this.map = L.map(el, { zoomControl: true, attributionControl: true, zoomSnap: 0.25, maxZoom: 20.5, minZoom: 12, preferCanvas: false });
    this.attrib = "";
    for (const [p, z] of [["txsurf", 300], ["txpave", 320], ["txrwy", 340], ["txmark", 360], ["txroute", 380], ["txlbl", 640]]) {
      this.map.createPane(p); this.map.getPane(p).style.zIndex = z;
    }
    this.map.getPane("txlbl").style.pointerEvents = "none";
    this.sat = L.tileLayer(BASEMAPS.satellite.url, { ...BASEMAPS.satellite.opts, maxZoom: 20.5, maxNativeZoom: 18 });
    this.layer = L.layerGroup().addTo(this.map);
    this.routeLayer = L.layerGroup().addTo(this.map);
    this.scaled = [];
    this.plane = null;
    this.follow = true;
    this.map.on("zoomend", () => this.rescale());
    this.map.on("dragstart", () => { this.follow = false; this.el.dispatchEvent(new CustomEvent("txfollow", { detail: false })); });
    this.setSat(store.get("taxiSat") === "1");
  }

  setSat(on) {
    this.satOn = on;
    store.set("taxiSat", on ? "1" : "0");
    if (on) this.sat.addTo(this.map); else this.map.removeLayer(this.sat);
    this.el.classList.toggle("tx-sat", on);
    if (this.data) this.draw();
  }

  async fetch(extra = "") {
    const q = new URLSearchParams({ source: this.source || "auto" });
    return api(`/api/taxi/${encodeURIComponent(this.code)}?${q}${extra}`);
  }

  async load(code, { keepView = false } = {}) {
    if (code.toUpperCase() !== this.code) this.source = "auto";
    this.code = code.toUpperCase();
    this.data = await this.fetch();
    clearTimeout(this.pendingTimer);
    if (this.data.sim_pending) {           // le pont va envoyer le plan de la scène MSFS : on le reprend dans 25 s
      const c = this.code;
      this.pendingTimer = setTimeout(async () => {
        if (this.code !== c) return;
        try { const d = await this.fetch(); if (d.source_key === "sim" || !d.sim_pending) { this.data = d; this.draw(); this.el.dispatchEvent(new CustomEvent("txreload")); } } catch { /* ignore */ }
      }, 25000);
    }
    if (keepView) { this.draw(); return this.data; }
    this.map.setView([this.data.lat, this.data.lon], this.data.radius_m > 3500 ? 14 : 15, { animate: false });
    const all = [...this.data.runways.flatMap((r) => r.pts), ...this.data.taxiways.flatMap((t) => t.pts)];
    if (all.length) this.map.fitBounds(L.latLngBounds(all).pad(0.05), { animate: false });
    this.draw();
    return this.data;
  }

  scaledLine(pts, metres, opts, min = 1.2) {
    const l = L.polyline(pts, { ...opts, weight: Math.max(min, metres / txMpp(this.map)) });
    l._m = metres; l._min = min;
    this.scaled.push(l);
    return l;
  }

  rescale() {
    const mpp = txMpp(this.map);
    for (const l of this.scaled) l.setStyle({ weight: Math.max(l._min, l._m / mpp) });
    const z = this.map.getZoom();
    this.el.classList.toggle("tx-z15", z >= 15);
    this.el.classList.toggle("tx-z16", z >= 16.25);
    this.el.classList.toggle("tx-z17", z >= 17.25);
  }

  draw() {
    const d = this.data, L_ = this.layer, sat = this.satOn;
    L_.clearLayers();
    this.scaled = [];
    const att = d.source_key === "sim" ? "Plan : scène Microsoft Flight Simulator (Little Navmap)"
      : 'Plan &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
    if (att !== this.attrib) {
      if (this.attrib) this.map.attributionControl.removeAttribution(this.attrib);
      this.map.attributionControl.addAttribution(att);
      this.attrib = att;
    }
    this.el.style.background = TX_COL.bg;
    const fillOp = sat ? 0.0 : 1;
    d.aprons.forEach((r) => L.polygon(r, { pane: "txsurf", stroke: false, fillColor: TX_COL.apron, fillOpacity: fillOp, interactive: false }).addTo(L_));
    d.buildings.forEach((r) => L.polygon(r, { pane: "txsurf", color: TX_COL.bldgLine, weight: 1, opacity: sat ? 0.5 : 1, fillColor: TX_COL.bldg, fillOpacity: sat ? 0.15 : 1, interactive: false }).addTo(L_));
    d.runway_areas.forEach((r) => L.polygon(r, { pane: "txrwy", stroke: false, fillColor: TX_COL.rwyArea, fillOpacity: sat ? 0 : 1, interactive: false }).addTo(L_));
    // revêtement des taxiways, à leur largeur réelle
    if (!sat) d.taxiways.forEach((t) => this.scaledLine(t.pts, t.width + 4, { pane: "txpave", color: TX_COL.twy, lineCap: "round", lineJoin: "round", interactive: false }).addTo(L_));
    // pistes : bande sombre à la largeur réelle, axe blanc pointillé, numéros aux seuils
    d.runways.forEach((rw) => {
      if (!sat) this.scaledLine(rw.pts, rw.width, { pane: "txrwy", color: TX_COL.rwy, lineCap: "butt", interactive: false }).addTo(L_);
      this.scaledLine(rw.pts, rw.width, { pane: "txrwy", color: "#fff", opacity: 0.0001, lineCap: "butt" }).addTo(L_)
        .bindTooltip(`Piste ${esc(rw.ref)}`, { sticky: true });
      L.polyline(rw.pts, { pane: "txmark", color: "#fff", weight: 1.6, dashArray: "14 12", opacity: 0.9, interactive: false }).addTo(L_);
      txRunwayEnds(rw).forEach((e) => {
        const h = txBrg(e.thr, e.opp);
        // marques de seuil (« touches de piano ») et numéro, lus depuis l'avion en finale
        const w = rw.width;
        for (let i = -3; i <= 3; i++) {
          if (!i) continue;
          const c = txMove(e.thr, h + 90, (i / 3.6) * (w / 2));
          L.polyline([txMove(c, h, 6), txMove(c, h, 36)], { pane: "txmark", color: "#fff", weight: Math.max(1, 2.2 / txMpp(this.map)), opacity: 0.85, interactive: false }).addTo(L_);
        }
        const p = txMove(e.thr, h, 70);
        L.marker(p, { pane: "txlbl", interactive: false, icon: L.divIcon({ className: "tx-rwid", html: `<span style="transform:translate(-50%,-50%) rotate(${h + 180}deg)">${esc(e.ident)}</span>`, iconSize: [0, 0] }) }).addTo(L_);
        L.marker(e.thr, { pane: "txmark", icon: L.divIcon({ className: "tx-rwpick", html: `<button type="button" title="Rouler vers la piste ${esc(e.ident)}">${esc(e.ident)}</button>`, iconSize: [0, 0] }) })
          .on("click", () => this.onPick && this.onPick({ runway: e.ident })).addTo(L_);
      });
    });
    // axes jaunes des taxiways + noms
    const seen = [];
    d.taxiways.forEach((t) => {
      L.polyline(t.pts, { pane: "txmark", color: TX_COL.center, weight: t.kind === "taxilane" ? 1 : 1.4, opacity: 0.95, dashArray: t.kind === "taxilane" ? "6 5" : null, interactive: false }).addTo(L_);
      if (!t.ref) return;
      let best = null, bl = 0;
      for (let i = 0; i < t.pts.length - 1; i++) { const l = txDist(t.pts[i], t.pts[i + 1]); if (l > bl) { bl = l; best = i; } }
      if (best == null || bl < 25) return;
      const mid = [(t.pts[best][0] + t.pts[best + 1][0]) / 2, (t.pts[best][1] + t.pts[best + 1][1]) / 2];
      if (seen.some((s) => s.ref === t.ref && txDist(s.p, mid) < 220)) return;
      seen.push({ ref: t.ref, p: mid });
      L.marker(mid, { pane: "txlbl", interactive: false, icon: L.divIcon({ className: `tx-twlbl${t.kind === "taxilane" ? " lane" : ""}`, html: `<span>${esc(t.ref)}</span>`, iconSize: [0, 0] }) }).addTo(L_);
    });
    // points d'arrêt
    d.holds.forEach((h) => {
      const line = h.line && h.line.length > 1 ? h.line : null;
      if (line) L.polyline(line, { pane: "txmark", color: TX_COL.hold, weight: 3, interactive: false }).addTo(L_);
      L.circleMarker(h.pos, { pane: "txmark", radius: 3.5, color: TX_COL.hold, weight: 2, fillColor: "#fff", fillOpacity: 1 })
        .bindTooltip(`Point d'arrêt${h.ref ? ` ${esc(h.ref)}` : ""}`).addTo(L_);
    });
    // postes de stationnement
    d.stands.forEach((s) => {
      if (s.line) L.polyline(s.line, { pane: "txmark", color: "#fff", weight: 1, opacity: 0.55, dashArray: "3 3", interactive: false }).addTo(L_);
      L.circleMarker(s.pos, { pane: "txmark", radius: 3, color: "#fff", weight: 1.5, fillColor: s.kind === "gate" ? "#60a5fa" : "#2a3038", fillOpacity: 1 })
        .bindTooltip(s.ref ? `Poste ${esc(s.ref)}` : "Poste", { direction: "top" })
        .on("click", () => s.ref && this.onPick && this.onPick({ stand: s.ref })).addTo(L_);
      if (s.ref) L.marker(s.pos, { pane: "txlbl", interactive: false, icon: L.divIcon({ className: "tx-stand", html: `<span>${esc(s.ref)}</span>`, iconSize: [0, 0] }) }).addTo(L_);
    });
    this.rescale();
    if (this.plane) this.plane.addTo(this.map);
  }

  setPlane(pos) {
    if (!pos || pos.lat == null) { if (this.plane) { this.map.removeLayer(this.plane); this.plane = null; } return; }
    const ll = [pos.lat, pos.lon], html = `<div class="tx-plane" style="transform:rotate(${pos.hdg || 0}deg)">${TX_PLANE}</div>`;
    if (!this.plane) this.plane = L.marker(ll, { icon: L.divIcon({ className: "tx-planebox", html, iconSize: [38, 38], iconAnchor: [19, 19] }), zIndexOffset: 2000, interactive: false }).addTo(this.map);
    else { this.plane.setLatLng(ll); const e = this.plane.getElement(); if (e) e.innerHTML = html; }
    if (this.follow && this.data && txDist(ll, [this.data.lat, this.data.lon]) < (this.data.radius_m || 3000) * 1.5) {
      if (this.map.getZoom() < 16) this.map.setView(ll, 16.5, { animate: false });
      else this.map.panTo(ll, { animate: true, duration: 0.5 });
    }
  }

  showRoute(r) {
    this.routeLayer.clearLayers();
    if (!r) return;
    L.polyline(r.coords, { pane: "txroute", color: "#000", weight: 8, opacity: 0.45, lineCap: "round", lineJoin: "round", interactive: false }).addTo(this.routeLayer);
    L.polyline(r.coords, { pane: "txroute", color: TX_COL.route, weight: 4.5, lineCap: "round", lineJoin: "round", className: "tx-route", interactive: false }).addTo(this.routeLayer);
    const end = r.coords[r.coords.length - 1];
    L.circleMarker(end, { pane: "txroute", radius: 6, color: "#fff", weight: 2, fillColor: TX_COL.route, fillOpacity: 1, interactive: false }).addTo(this.routeLayer);
  }

  runwayIdents() {
    return (this.data ? this.data.runways : []).flatMap((rw) => txRunwayEnds(rw).map((e) => e.ident));
  }
}

/* ------------------------------------------------------------------ panneau d'infos commun */
function taxiSide(tc, st) {
  const d = tc.data;
  const w = st.where;
  const here = !w ? "" : w.runway ? `Tu es <b>sur la piste ${esc(w.runway)}</b>.` : w.stand ? `Tu es <b>au poste ${esc(w.stand)}</b>.`
    : w.taxiway ? `Tu es <b>sur le taxiway ${esc(w.taxiway)}</b>.` : "Tu es sur l'aire de mouvement.";
  const rws = tc.runwayIdents();
  const stands = d.stands.filter((s) => s.ref);
  const r = st.route;
  return `
    <h3 style="margin:0 0 2px"><span class="mono">${esc(d.code)}</span> · ${esc(d.name || "")}</h3>
    <div class="muted" style="font-size:12px;margin-bottom:8px">${d.source_key === "sim" ? `Plan de la scène MSFS (via Little Navmap) · ${fmtNum(d.taxiways.length)} voies, ${fmtNum(stands.length)} postes`
      : d.source === "OpenStreetMap" ? `Plan réel OpenStreetMap · ${fmtNum(d.taxiways.length)} voies, ${fmtNum(stands.length)} postes${d.runways.length ? "" : " · pistes non cartographiées"}`
      : "Plan d'exemple simplifié (démo). Une fois installée, l'appli charge le vrai plan de l'aéroport depuis OpenStreetMap."}</div>
    ${(d.sources || []).length > 1 ? `<div class="tx-src">${[["sim", "Scène MSFS"], ["osm", "OpenStreetMap"]].map(([k, l]) => `<button type="button" class="btn mini ${d.source_key === k ? "on" : ""}" data-tx="src" data-src="${k}">${l}</button>`).join("")}</div>` : ""}
    ${d.sim_pending ? `<div class="muted" style="font-size:12px;margin-bottom:8px">Plan de la scène MSFS demandé au pont : il remplacera celui-ci dans une demi-minute.</div>` : ""}
    ${here ? `<div class="tx-here">${here}</div>` : ""}
    <div class="tx-form">
      ${st.hasPlane ? "" : `<label>Départ du poste <select data-tx="from"><option value="">—</option>${stands.map((s) => `<option ${s.ref === st.fromStand ? "selected" : ""}>${esc(s.ref)}</option>`).join("")}</select></label>`}
      <label>Aller vers <select data-tx="to">
        <option value="">—</option>
        <optgroup label="Pistes (point d'arrêt)">${rws.map((x) => `<option value="rw:${esc(x)}" ${st.to === `rw:${x}` ? "selected" : ""}>Piste ${esc(x)}${x === st.recommended ? " (conseillée)" : ""}</option>`).join("")}</optgroup>
        ${stands.length ? `<optgroup label="Postes">${stands.slice(0, 400).map((s) => `<option value="st:${esc(s.ref)}" ${st.to === `st:${s.ref}` ? "selected" : ""}>Poste ${esc(s.ref)}</option>`).join("")}</optgroup>` : ""}
      </select></label>
    </div>
    <div class="muted" style="font-size:12px;margin:4px 0 8px">Ou clique sur un numéro de piste ou un poste sur le plan.</div>
    ${r && r.error ? `<div class="warn">${esc(r.error)}</div>` : ""}
    ${r && !r.error ? `<div class="tx-route-box"><b>${esc(r.text)}</b>
      <small>${fmtNum(r.distance_m)} m · environ ${fmtNum(r.minutes)} min de roulage à 15 kt${r.via.length ? ` · taxiways : <span class="mono">${esc(r.via.join(" → "))}</span>` : ""}</small>
      <small>Au sol, c'est le contrôleur qui donne le chemin : suis toujours sa clairance si elle diffère.</small></div>` : ""}
    <div class="tx-links">Cartes officielles (PDF, pour vérifier le plan) :
      <a href="https://chartfox.org/${encodeURIComponent(d.code)}" target="_blank" rel="noopener">ChartFox</a>${d.country === "US" ? ` · <a href="https://www.airnav.com/airport/${encodeURIComponent(d.code)}" target="_blank" rel="noopener">AirNav (diagramme FAA)</a>` : ""}</div>
    <div class="tx-btns">
      <button type="button" class="btn mini" data-tx="sat">${tc.satOn ? "Vue plan" : "Vue satellite"}</button>
      ${st.hasPlane ? `<button type="button" class="btn mini ${tc.follow ? "on" : ""}" data-tx="follow">✈ Suivre l'avion</button>` : ""}
      <button type="button" class="btn mini" data-tx="refresh" title="Recharger depuis OpenStreetMap">↻</button>
    </div>`;
}

async function taxiCompute(tc, st, from) {
  if (!st.to || !from) { st.route = null; tc.showRoute(null); return; }
  const [kind, val] = [st.to.slice(0, 2), st.to.slice(3)];
  const q = new URLSearchParams({ lat: from[0], lon: from[1], source: tc.data.source_key || "auto", ...(kind === "rw" ? { runway: val } : { stand: val }) });
  try { st.route = await api(`/api/taxi/${encodeURIComponent(tc.code)}/route?${q}`); }
  catch (e) { st.route = { error: e.message }; }
  tc.showRoute(st.route && !st.route.error ? st.route : null);
}

function taxiBind(box, tc, st, rerender) {
  box.querySelectorAll("[data-tx]").forEach((el) => {
    const k = el.dataset.tx;
    if (k === "to" || k === "from") el.onchange = () => { st[k === "to" ? "to" : "fromStand"] = el.value; st.recalc = true; rerender(); };
    if (k === "sat") el.onclick = () => { tc.setSat(!tc.satOn); rerender(); };
    if (k === "follow") el.onclick = () => { tc.follow = !tc.follow; rerender(); };
    if (k === "refresh") el.onclick = async () => {
      try { tc.data = await tc.fetch("&refresh=true"); tc.draw(); toast("Plan rechargé."); st.recalc = true; rerender(); } catch (e) { toast(e.message); }
    };
    if (k === "src") el.onclick = async () => {
      tc.source = el.dataset.src;
      try { await tc.load(tc.code, { keepView: true }); st.recalc = true; rerender(); } catch (e) { toast(e.message); }
    };
  });
}

/* ------------------------------------------------------------------ fenêtre (Planifier, fiche radio, carte) */
const txModal = { tc: null, st: null, timer: null };

async function openTaxi(code, runway) {
  $("#taxi-modal").hidden = false;
  $("#taxi-side").innerHTML = `<div class="muted">Chargement du plan de ${esc(code)} depuis OpenStreetMap…</div>`;
  if (!txModal.tc) {
    txModal.tc = new TaxiChart($("#taxi-map"), { onPick: (t) => { txModal.st.to = t.runway ? `rw:${t.runway}` : `st:${t.stand}`; txModal.st.recalc = true; renderTaxiModal(); } });
    $("#taxi-map").addEventListener("txfollow", () => renderTaxiModal());
    $("#taxi-map").addEventListener("txreload", () => { txModal.st.recalc = true; renderTaxiModal(); });
  }
  setTimeout(() => txModal.tc.map.invalidateSize(), 60);
  txModal.st = { to: runway ? `rw:${runway}` : "", recommended: runway || "", fromStand: "", route: null, recalc: !!runway };
  try { await txModal.tc.load(code); } catch (e) { $("#taxi-side").innerHTML = `<div class="warn">${esc(e.message)}</div>`; return; }
  const stands = txModal.tc.data.stands.filter((s) => s.ref);
  if (!txModal.st.fromStand && stands.length) txModal.st.fromStand = stands[0].ref;
  txModal.tc.follow = true;
  await taxiModalTick();
}

async function taxiModalTick() {
  clearTimeout(txModal.timer);
  if ($("#taxi-modal").hidden || !txModal.tc || !txModal.tc.data) return;
  let pos = null;
  try {
    const s = (typeof cop !== "undefined" && cop.st && state.view === "fly") ? { sim: cop.st } : await api("/api/status");
    const p = s.sim && s.sim.connected && s.sim.position;
    if (p && txDist([p.lat, p.lon], [txModal.tc.data.lat, txModal.tc.data.lon]) < (txModal.tc.data.radius_m || 3000) * 1.5) pos = p;
  } catch { /* simulateur absent */ }
  txModal.pos = pos;
  txModal.tc.setPlane(pos);
  if (pos && (!txModal.lastWhere || Date.now() - txModal.lastWhere > 4000)) {
    txModal.lastWhere = Date.now();
    try { txModal.st.where = await api(`/api/taxi/${encodeURIComponent(txModal.tc.code)}/where?lat=${pos.lat}&lon=${pos.lon}&source=${txModal.tc.data.source_key || "auto"}`); } catch { /* ignore */ }
    if (txModal.st.to && pos.gs > 3) txModal.st.recalc = true;     // le chemin suit l'avion
  }
  await renderTaxiModal();
  txModal.timer = setTimeout(taxiModalTick, 2000);
}

async function renderTaxiModal() {
  const tc = txModal.tc, st = txModal.st;
  st.hasPlane = !!txModal.pos;
  if (st.recalc) {
    st.recalc = false;
    const from = txModal.pos ? [txModal.pos.lat, txModal.pos.lon]
      : (tc.data.stands.find((s) => s.ref === st.fromStand) || {}).pos;
    await taxiCompute(tc, st, from);
  }
  const box = $("#taxi-side");
  box.innerHTML = taxiSide(tc, st);
  taxiBind(box, tc, st, renderTaxiModal);
}

function closeTaxi() { $("#taxi-modal").hidden = true; clearTimeout(txModal.timer); }
document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest("[data-taxi]");
  if (b) { e.preventDefault(); openTaxi(b.dataset.taxi, b.dataset.taxirw || ""); return; }
  if (e.target.id === "taxi-modal" || e.target.id === "taxi-close") closeTaxi();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#taxi-modal").hidden) closeTaxi(); });

/* ------------------------------------------------------------------ carte de roulage de l'onglet En vol */
const txFly = { tc: null, st: null, code: null, loading: false, whereAt: 0, routeAt: 0, failed: {} };

/* aéroport où l'avion roule (ou va atterrir) : au sol, ou sous 2 000 ft sol à moins de 6 NM d'un terrain */
async function updateFlyTaxi(c) {
  const card = $("#fly-taxi");
  if (!card) return;
  const p = c.st && c.st.connected && c.st.position;
  // roues au sol : le plan de roulage remplace la carte de situation ; en l'air, la carte revient
  const show = (on) => {
    if (card.hidden === !on) return;
    card.hidden = !on;
    const fm = $("#fly-map"), seg = $("#fly-zoom");
    if (fm) fm.hidden = on;
    if (seg) seg.hidden = on;
    if (on && txFly.tc) setTimeout(() => txFly.tc.map.invalidateSize(), 30);
    if (!on && typeof cop !== "undefined" && cop.map) setTimeout(() => cop.map.invalidateSize(), 30);
  };
  if (!(p && p.on_ground)) { show(false); return; }
  let code = null;
  if (!txFly.nearAt || Date.now() - txFly.nearAt > 15000 || !txFly.near) {
    txFly.nearAt = Date.now();
    try { txFly.near = await api(`/api/taxi/near?lat=${p.lat}&lon=${p.lon}`); } catch { txFly.near = null; }
  }
  code = txFly.near && txFly.near.code;
  if (!code || txFly.failed[code]) { show(false); return; }
  show(true);
  if (!txFly.tc) {
    card.innerHTML = `<div class="fly-taxi-head"><span>Plan de roulage <b class="mono" id="fly-taxi-code"></b></span>
      <button type="button" class="btn mini" id="fly-taxi-big" title="Ouvrir en grand">Agrandir</button></div>
      <div class="fly-taxi-wrap"><div id="fly-taxi-map" class="taxi-map"></div><aside id="fly-taxi-side"></aside></div>`;
    txFly.tc = new TaxiChart($("#fly-taxi-map"), { onPick: (t) => { txFly.st.to = t.runway ? `rw:${t.runway}` : `st:${t.stand}`; txFly.st.recalc = true; renderFlyTaxi(); } });
    $("#fly-taxi-map").addEventListener("txfollow", () => renderFlyTaxi());
    $("#fly-taxi-map").addEventListener("txreload", () => { txFly.st.recalc = true; renderFlyTaxi(); });
    $("#fly-taxi-big").onclick = () => openTaxi(txFly.code, (txFly.st.to || "").startsWith("rw:") ? txFly.st.to.slice(3) : "");
  }
  if (txFly.code !== code && !txFly.loading) {
    txFly.loading = true;
    $("#fly-taxi-code").textContent = code;
    $("#fly-taxi-side").innerHTML = `<div class="muted">Chargement du plan de ${esc(code)}…</div>`;
    setTimeout(() => txFly.tc.map.invalidateSize(), 50);
    try {
      await txFly.tc.load(code);
      txFly.code = code;
      // départ : piste conseillée ; arrivée : on laisse choisir le poste
      // au départ (pas encore décollé) : piste du plan préparé, sinon celle qui fait face au vent
      const departing = !cop.airborne;
      const planned = typeof plan !== "undefined" && plan && plan.rw && plan.dep === code ? plan.rw.departure : "";
      const wx = c.st && c.st.wx;
      let rec = departing ? planned || "" : "";
      if (departing && !rec && wx && wx.wind_kt >= 3) {
        const ids = txFly.tc.runwayIdents().filter((x) => /^\d/.test(x));
        ids.sort((a, b) => Math.abs(((parseInt(a, 10) * 10 - wx.wind_dir) + 540) % 360 - 180) - Math.abs(((parseInt(b, 10) * 10 - wx.wind_dir) + 540) % 360 - 180));
        rec = ids[0] || "";
      }
      txFly.st = { to: rec ? `rw:${rec}` : "", recommended: rec, route: null, recalc: !!rec, where: null };
      txFly.tc.follow = true;
    } catch (e) {
      txFly.failed[code] = true;
      $("#fly-taxi-side").innerHTML = `<div class="warn">${esc(e.message)}</div>`;
    }
    txFly.loading = false;
  }
  if (!txFly.st || txFly.code !== code) return;
  txFly.tc.setPlane(p);
  txFly.st.hasPlane = true;
  if (Date.now() - txFly.whereAt > 4000) {
    txFly.whereAt = Date.now();
    try { txFly.st.where = await api(`/api/taxi/${encodeURIComponent(code)}/where?lat=${p.lat}&lon=${p.lon}&source=${txFly.tc.data.source_key || "auto"}`); } catch { /* ignore */ }
    if (txFly.st.to && p.gs > 3 && Date.now() - txFly.routeAt > 8000) txFly.st.recalc = true;
  }
  renderFlyTaxi();
}

async function renderFlyTaxi() {
  const tc = txFly.tc, st = txFly.st;
  if (!tc || !st || !tc.data) return;
  const p = cop.st && cop.st.position;
  if (st.recalc && p) { st.recalc = false; txFly.routeAt = Date.now(); await taxiCompute(tc, st, [p.lat, p.lon]); }
  const box = $("#fly-taxi-side");
  if (!box || box.contains(document.activeElement)) return;      // ne pas fermer un menu ouvert
  box.innerHTML = taxiSide(tc, st);
  taxiBind(box, tc, st, renderFlyTaxi);
}
