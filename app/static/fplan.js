"use strict";
/* Carnet de vol – plan de vol OACI (FPL) prêt pour le formulaire VATSIM (my.vatsim.net › File Flight Plan). */

const FPL_ORDER = [
  ["callsign", "Callsign", "Indicatif"], ["rules", "Flight Rules", "Règles de vol"], ["type", "Aircraft Type (ICAO)", "Type d'avion"],
  ["wake", "Wake Category", "Turbulence de sillage"], ["equipment", "Equipment (ICAO/FAA)", "Équipements"],
  ["transponder", "Transponder", "Transpondeur"], ["departure", "Departure", "Départ"], ["offblock", "Off Block UTC (HHMM)", "Heure de départ du parking, en UTC"],
  ["altitude", "Altitude (ft)", "Altitude de croisière"], ["airspeed", "Airspeed (knots)", "Vitesse propre en croisière"],
  ["arrival", "Arrival", "Arrivée"], ["alternate", "Alternate", "Dégagement"], ["enroute", "Enroute Time (HHMM)", "Durée du vol"],
  ["endurance", "Fuel Endurance (HHMM)", "Autonomie en carburant"], ["route", "Route", "Route"],
];
const WAKE_TXT = { L: "Light (léger)", M: "Medium (moyen)", H: "Heavy (gros porteur)", J: "Super (A380)" };
const fp = { f: null, ctx: null };

/** Heure ou durée au format HHMM, toujours 4 chiffres : « 925 » → 0925, « 9:5 » → 0905, « 9 » → 0900. */
function hhmm4(v, isClock = true) {
  const s = String(v || "").trim();
  if (!s) return "";
  let h, m;
  const sep = s.match(/^(\d{1,2})\s*[:hH.]\s*(\d{1,2})?$/);
  if (sep) { h = +sep[1]; m = +(sep[2] || 0); }
  else {
    const d = s.replace(/\D/g, "");
    if (!d) return "";
    if (d.length <= 2) { h = +d; m = 0; if (!isClock && h > 12) { m = h; h = 0; } } else { const x = d.slice(-4).padStart(4, "0"); h = +x.slice(0, 2); m = +x.slice(2); }
  }
  if (m > 59) { h += Math.floor(m / 60); m %= 60; }
  if (isClock) h %= 24;
  return `${String(Math.min(h, 99)).padStart(2, "0")}${String(m).padStart(2, "0")}`;
}

function fplText(f) {
  // terrain sans code OACI à 4 lettres : ZZZZ + DEP/ DEST/ ALTN/ (sinon VATSIM mange un chiffre de la durée)
  for (const [k, key] of [["departure", "DEP/"], ["arrival", "DEST/"], ["alternate", "ALTN/"]]) {
    const c = String(f[k] || "").toUpperCase();
    if (c && c !== "ZZZZ" && !/^[A-Z]{4}$/.test(c)) { f[k] = "ZZZZ"; f.other[key] = c; }
  }
  const o = Object.entries(f.other).filter(([, v]) => v).map(([k, v]) => `${k}${v}`).join(" ");
  const level = f.rules === "VFR" && !f.altitude ? "VFR" : f.altitude >= 6000 || (f.rules === "IFR" && f.altitude >= 5000)
    ? `F${String(Math.round(f.altitude / 100)).padStart(3, "0")}` : `A${String(Math.round(f.altitude / 100)).padStart(3, "0")}`;
  return `(FPL-${f.callsign}-${f.rules[0]}${f.flight_type || "G"}\n-${f.type}/${f.wake}-${f.equipment}/${f.transponder}\n-${f.departure}${f.offblock}\n`
    + `-N${String(Math.round(f.airspeed)).padStart(4, "0")}${level} ${f.route || "DCT"}\n-${f.arrival}${f.enroute}${f.alternate ? ` ${f.alternate}` : ""}\n-${o || "0"}${f.endurance ? `\n-E/${f.endurance}` : ""})`;
}

function ensureFplModal() {
  if ($("#fpl-modal")) return;
  const m = document.createElement("div");
  m.className = "apt-modal";
  m.id = "fpl-modal";
  m.hidden = true;
  m.innerHTML = `<div class="radio-box fpl-box" role="dialog" aria-label="Plan de vol VATSIM"><button class="apt-close" id="fpl-close" aria-label="Fermer">×</button><div id="fpl-body"></div></div>`;
  document.body.appendChild(m);
  $("#fpl-close").onclick = () => { m.hidden = true; };
  m.addEventListener("click", (e) => { if (e.target === m) m.hidden = true; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") m.hidden = true; });
}

async function openFpl(src) {
  ensureFplModal();
  $("#fpl-modal").hidden = false;
  $("#fpl-body").innerHTML = '<div class="muted" style="padding:30px">Préparation du plan de vol…</div>';
  fp.ctx = src;
  try {
    fp.f = src.ofp ? await api(`/api/fpl/ofp/${encodeURIComponent(src.ofp)}`) : await api(`/api/fpl/route?${new URLSearchParams(src.params)}`);
  } catch (e) { $("#fpl-body").innerHTML = `<div class="tip" style="margin:30px">${esc(e.message)}</div>`; return; }
  const cs = store.get("callsign");
  if (!src.ofp && cs && (fp.f.callsign === "CALLSIGN" || !fp.f.callsign)) fp.f.callsign = cs;
  renderFpl();
}

function copyBtn(v) { return `<button type="button" class="btn mini" data-copy="${esc(String(v ?? ""))}" ${v === "" || v == null ? "disabled" : ""}>Copier</button>`; }

function renderFpl() {
  const f = fp.f;
  f.offblock = hhmm4(f.offblock) || f.offblock;
  f.enroute = hhmm4(f.enroute, false) || f.enroute;
  f.endurance = hhmm4(f.endurance, false);
  f.text = fplText(f);
  const val = (k) => k === "rules" ? f.rules : k === "wake" ? `${f.wake} · ${WAKE_TXT[f.wake] || ""}` : f[k];
  const dur = (k) => (k === "enroute" || k === "endurance") && /^\d{4}$/.test(f[k] || "") ? ` <span class="muted">· ${+f[k].slice(0, 2)} h ${f[k].slice(2)}</span>`
    : k === "offblock" && /^\d{4}$/.test(f[k] || "") ? ` <span class="muted">· ${f[k].slice(0, 2)}:${f[k].slice(2)} UTC</span>` : "";
  const rows = FPL_ORDER.map(([k, en, fr]) => `<tr><th>${en}<small>${fr}</small></th><td class="mono">${esc(String(val(k) ?? "")) || '<span class="muted">vide</span>'}${dur(k)}</td><td>${copyBtn(k === "wake" ? f.wake : f[k])}</td></tr>`).join("");
  const vatUrl = `https://my.vatsim.net/pilots/flightplan?${new URLSearchParams({ raw: f.text.replace(/\s*\n\s*/g, " "), ...(f.endurance ? { fuel_time: f.endurance } : {}) })}`;
  const other = Object.entries(f.other).filter(([, v]) => v).map(([k, v]) => `<tr><th>${k}</th><td class="mono">${esc(v)}</td><td>${copyBtn(v)}</td></tr>`).join("");
  $("#fpl-body").innerHTML = `
    <h2>Plan de vol OACI · ${esc(f.other["DEP/"] || f.departure)} → ${esc(f.other["DEST/"] || f.arrival)}</h2>
    <p class="muted" style="margin:0 0 12px">À déposer sur <a href="https://my.vatsim.net/pilots/flightplan" target="_blank" rel="noopener">my.vatsim.net › File Flight Plan</a> avant de te connecter${f.source ? ` · source : ${esc(f.source)}` : ""}.
      Le plus simple : le bouton ci-dessous ouvre le formulaire VATSIM déjà rempli (heures comprises). Sinon, colle le texte complet dans « Import ICAO FPL » ou recopie les champs, dans le même ordre que la page.</p>
    <p style="margin:0 0 12px"><a class="btn primary" id="fpl-vatsim" href="${esc(vatUrl)}" target="_blank" rel="noopener">Ouvrir le formulaire VATSIM pré-rempli</a></p>
    <div class="fpl-edit">
      <label>Indicatif<input id="fe-cs" class="mono up" value="${esc(f.callsign)}" maxlength="10"></label>
      <label>Départ (UTC)<input id="fe-off" class="mono" value="${esc(f.offblock)}" maxlength="4" inputmode="numeric"></label>
      <label>Dégagement<input id="fe-alt" class="mono up" value="${esc(f.alternate)}" maxlength="4"></label>
      <label>Immatriculation<input id="fe-reg" class="mono up" value="${esc(f.other["REG/"] || "")}" maxlength="10"></label>
      <label>Autonomie (HHMM)<input id="fe-end" class="mono ${f.endurance ? "" : "missing"}" value="${esc(f.endurance || "")}" maxlength="4" inputmode="numeric" placeholder="ex. 0330"></label>
      <label class="wide">Remarques (RMK/)<input id="fe-rmk" class="mono up" value="${esc(f.other["RMK/"] || "")}"></label>
    </div>
    <div class="fpl-text"><div class="lbl">Texte OACI complet <span>${copyBtn(f.text)} <button type="button" class="btn mini" id="fpl-dl">Télécharger .txt</button></span></div><pre>${esc(f.text)}</pre></div>
    <table class="fpl-table"><tbody>${rows}</tbody></table>
    ${other ? `<h3>Other Details (champ 18)</h3><table class="fpl-table"><tbody>${other}</tbody></table>` : ""}
    <h3>Voice Rules</h3><p style="margin:0 0 8px"><b>Voice</b> : tu parles et tu écoutes à la radio (le plus courant). <b>Receive</b> : tu écoutes mais réponds par écrit. <b>Text</b> : tout par écrit.</p>
    <div class="tip">Astuce débutant : ajoute <b>NEW PILOT</b> dans les remarques. Les contrôleurs sauront que tu débutes et parleront un peu plus lentement. Les heures s'écrivent toujours sur 4 chiffres (HHMM) : 0055 pour 55 minutes, 0130 pour 1 h 30. Si un champ de VATSIM affiche 55 ou 130 après un collage, retape les 4 chiffres avant de déposer. Vérifie aussi l'heure de départ : elle est en UTC (heure française moins ${new Date().getTimezoneOffset() === -120 ? "2" : "1"} h).</div>`;
  $$("#fpl-body [data-copy]").forEach((b) => b.onclick = async (e) => {
    e.stopPropagation();
    if (await copyText(b.dataset.copy)) {
      b.textContent = "✓ Copié";
      setTimeout(() => { b.textContent = "Copier"; }, 1500);
    } else {
      const cell = b.closest(".fpl-text") ? $("#fpl-body pre") : b.closest("tr") && b.closest("tr").querySelector("td.mono");
      selectElement(cell);
      toast("Le navigateur bloque la copie automatique : le texte est sélectionné, appuie sur Ctrl+C.");
    }
  });
  $("#fpl-body pre").onclick = (e) => selectElement(e.currentTarget);
  $("#fpl-dl").onclick = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([f.text.replace(/\n/g, "\r\n")], { type: "text/plain" }));
    a.download = `FPL ${f.callsign} ${f.other["DEP/"] || f.departure}-${f.other["DEST/"] || f.arrival}.txt`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  };
  const upd = () => {
    f.callsign = $("#fe-cs").value.toUpperCase().replace(/[^A-Z0-9]/g, "") || "CALLSIGN";
    f.offblock = hhmm4($("#fe-off").value) || f.offblock;
    f.alternate = $("#fe-alt").value.toUpperCase().replace(/[^A-Z0-9]/g, "");
    f.other["REG/"] = $("#fe-reg").value.toUpperCase().replace(/[^A-Z0-9]/g, "");
    f.endurance = hhmm4($("#fe-end").value, false);
    f.other["RMK/"] = $("#fe-rmk").value.toUpperCase().trim();
    f.flight_type = /^[A-Z]{3}\d/.test(f.callsign) ? (f.flight_type === "G" ? "S" : f.flight_type) : "G";
    if (/^[A-Z]{3}\d/.test(f.callsign)) store.set("callsign", f.callsign);
    renderFpl();
  };
  ["#fe-cs", "#fe-off", "#fe-alt", "#fe-reg", "#fe-end", "#fe-rmk"].forEach((s) => { $(s).onchange = upd; });
}

document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest("[data-fpl]");
  if (!b) return;
  if (b.dataset.fplOfp) { openFpl({ ofp: b.dataset.fplOfp }); return; }
  if (typeof plan === "undefined" || !plan) return;
  const r = plan.data, opt = r.options[plan.choice];
  const idents = (opt.waypoints || []).slice(1, -1).map((w) => w.ident).filter(Boolean);
  const route = opt.route || (idents.length ? idents.join(" DCT ") : "DCT");
  openFpl({ params: {
    dep: r.departure.code, arr: r.arrival.code, aircraft: pf().aircraft.value, rules: r.rules, route,
    alt: opt.cruise_alt || 0, ete: opt.ete_min || 0, depart_in: r.depart_in || 0,
    callsign: store.get("callsign") || "",
  } });
});
