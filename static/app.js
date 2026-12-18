/* NAJDA - tableau de bord */
const $ = id => document.getElementById(id);
const SAFE = CFG.safe_cm, CLEAR = CFG.clear_cm;
const CX = 220, CY = 230, R = 190, MAX_CM = 200;

let S = null;                 // dernier état reçu
let heldCmd = null, holdTimer = null;
let camOn = null, lastPhotos = "", lastVictims = "", lastLog = "", lastArch = "";
let logFilter = "all";
let editing = { speed: false, aiThr: false };

/* ============ utilitaires ============ */
async function post(url, body) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                                 body: JSON.stringify(body || {}) });
    return await r.json();
  } catch (e) { return null; }
}
const fmt = cm => cm === null || cm === undefined ? "—" : cm >= 199 ? "> 200 cm" : cm.toFixed(0) + " cm";
const level = cm => cm === null || cm === undefined ? "" : cm < SAFE ? "alert" : cm < CLEAR ? "warn" : "ok";
const color = cm => cm === null || cm === undefined ? "#94a3b8" : cm < SAFE ? "#dc2626" : cm < CLEAR ? "#d97706" : "#16a34a";
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function dur(s) {
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = s % 60;
  return h ? `${h} h ${String(m).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
}
function toast(msg, bad) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : ""); t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), 3200);
}

/* ============ radar ============ */
function polar(angle, cm) {
  const sign = CFG.servo_left > 0 ? 1 : -1;
  const a = angle * sign * Math.PI / 180;
  const r = Math.min(cm, MAX_CM) / MAX_CM * R;
  return [CX - Math.sin(a) * r, CY - Math.cos(a) * r];
}
(function drawGrid() {
  let h = "";
  for (const cm of [50, 100, 150, 200]) {
    const r = cm / MAX_CM * R;
    h += `<path d="M ${CX - r} ${CY} A ${r} ${r} 0 0 1 ${CX + r} ${CY}" fill="none" stroke="#e3e8f1"/>`;
    h += `<text x="${CX + r - 4}" y="${CY - 5}" font-size="10" fill="#8792a8" text-anchor="end">${cm}</text>`;
  }
  const rs = SAFE / MAX_CM * R;
  h += `<path d="M ${CX - rs} ${CY} A ${rs} ${rs} 0 0 1 ${CX + rs} ${CY}" fill="rgba(220,38,38,.07)" stroke="rgba(220,38,38,.45)" stroke-dasharray="4 3"/>`;
  h += `<line x1="${CX - R}" y1="${CY}" x2="${CX + R}" y2="${CY}" stroke="#d3dbe8"/>`;
  h += `<text x="${CX - R}" y="${CY + 15}" font-size="11" fill="#66748f">gauche</text>`;
  h += `<text x="${CX + R}" y="${CY + 15}" font-size="11" fill="#66748f" text-anchor="end">droite</text>`;
  $("grid").innerHTML = h;
})();
function drawRadar(d) {
  let h = "";
  for (const [k, ang] of [["left", CFG.servo_left], ["center", 0], ["right", CFG.servo_right]]) {
    const cm = d.scan[k];
    if (cm === null || cm === undefined) continue;
    const [x, y] = polar(ang, cm);
    h += `<line x1="${CX}" y1="${CY}" x2="${x}" y2="${y}" stroke="${color(cm)}" stroke-width="12" stroke-opacity=".22" stroke-linecap="round"/>`;
    h += `<circle cx="${x}" cy="${y}" r="5" fill="${color(cm)}"/>`;
  }
  $("rays").innerHTML = h;
  const cm = d.sensor_alive ? d.distance_cm : null;
  const [x, y] = polar(d.servo_angle, cm === null ? MAX_CM : cm);
  $("beam").setAttribute("x2", x); $("beam").setAttribute("y2", y);
  $("beamDot").setAttribute("cx", x); $("beamDot").setAttribute("cy", y);
  $("beam").style.stroke = $("beamDot").style.fill = color(cm);
  for (const k of ["left", "center", "right"]) {
    $("ro-" + k).className = "ro " + level(d.scan[k]);
    $("ro-" + k).querySelector("b").textContent = fmt(d.scan[k]);
  }
  $("scanTime").textContent = d.scanning ? "balayage…" : d.scan.time ? "balayage " + d.scan.time : "aucun balayage";
  const rearKnown = d.enabled.rear && d.sensors.rear !== null;
  $("rearZone").setAttribute("class", !rearKnown ? "rear off" : d.rear_blocked ? "rear hit" : "rear ok");
  $("rearTxt").setAttribute("class", "rear-txt");
  $("rearTxt").textContent = !rearKnown ? "arrière ?" : d.rear_blocked ? "OBSTACLE" : "arrière libre";
}

/* ============ caméra + IA ============ */
function startStream() {
  const img = $("camImg");
  img.onload = () => { $("stageMsg").classList.add("hidden"); };
  img.onerror = () => {
    camOn = null; img.classList.add("hidden"); $("liveBadge").classList.add("hidden");
    $("stageMsg").textContent = "Flux interrompu — cliquer sur ↻"; $("stageMsg").classList.remove("hidden");
  };
  img.src = "/video_feed?t=" + Date.now();
  img.classList.remove("hidden"); $("liveBadge").classList.remove("hidden");
}
function renderCamera(d) {
  const c = d.camera;
  $("stage").style.aspectRatio = `${c.width} / ${c.height}`;
  if (c.available && camOn !== true) { camOn = true; startStream(); }
  if (!c.available && camOn !== false) {
    camOn = false; $("camImg").classList.add("hidden"); $("liveBadge").classList.add("hidden");
    $("stageMsg").innerHTML = `Caméra non disponible<br><small>${esc(c.error || "")}</small>`;
    $("stageMsg").classList.remove("hidden");
  }
  document.querySelectorAll("#rotSeg button").forEach(b => b.classList.toggle("active", +b.dataset.rot === c.rotation));
  $("mirror").checked = c.mirror;
  $("camInfo").textContent = c.available ? `${c.width}×${c.height}` : "";
  $("photoBtn").disabled = !c.available;
  const mb = $("modeBadge");
  mb.textContent = d.mode === "auto" ? "🤖 AUTO" : "✋ MANUEL";
  mb.classList.toggle("hidden", !c.available);
  drawOverlay(d.ai);
}
function drawOverlay(ai) {
  const cv = $("overlay"), st = $("stage");
  const w = st.clientWidth, h = st.clientHeight, dpr = window.devicePixelRatio || 1;
  if (cv.width !== w * dpr || cv.height !== h * dpr) { cv.width = w * dpr; cv.height = h * dpr; }
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const persons = (ai && ai.persons) || [];
  for (const p of persons) {
    const x = p.x1 * w, y = p.y1 * h, bw = (p.x2 - p.x1) * w, bh = (p.y2 - p.y1) * h;
    ctx.strokeStyle = "#ef4444"; ctx.lineWidth = 3; ctx.strokeRect(x, y, bw, bh);
    const label = `Personne ${(p.conf * 100).toFixed(0)} %`;
    ctx.font = "bold 13px system-ui"; const tw = ctx.measureText(label).width + 12;
    ctx.fillStyle = "#ef4444"; ctx.fillRect(x, Math.max(0, y - 22), tw, 22);
    ctx.fillStyle = "#fff"; ctx.fillText(label, x + 6, Math.max(15, y - 6));
  }
  const det = $("detBadge");
  if (persons.length) {
    det.textContent = `${persons.length} personne${persons.length > 1 ? "s" : ""} détectée${persons.length > 1 ? "s" : ""}`;
    det.classList.remove("hidden");
  } else det.classList.add("hidden");
  const badge = $("aiBadge");
  if (ai && ai.available && ai.enabled) {
    badge.textContent = `IA ${ai.fps ?? "—"} img/s · ${ai.latency_ms ?? "—"} ms`;
    badge.classList.remove("hidden");
  } else badge.classList.add("hidden");
}
function renderAI(ai, ds) {
  const m = $("aiModel");
  if (ai.available) { m.textContent = `${ai.backend} · embarqué sur le Raspberry Pi`; m.className = "ai-model ok"; }
  else { m.textContent = ai.error || "IA indisponible"; m.className = "ai-model err"; }
  $("aiEnabled").checked = !!ai.enabled;
  $("aiFps").textContent = ai.fps ?? "—";
  $("aiLat").textContent = ai.latency_ms ?? "—";
  $("aiBest").textContent = ai.best ? (ai.best * 100).toFixed(0) + " %" : "—";
  $("aiCount").textContent = ai.inferences ?? 0;
  if (!editing.aiThr && ai.threshold !== undefined) $("aiThr").value = ai.threshold;
  $("aiThrVal").textContent = ai.threshold !== undefined ? Math.round(ai.threshold * 100) + " %" : "—";
  $("dsPerson").textContent = ds.person; $("dsNo").textContent = ds.no_person;
  const chip = $("chipAI");
  if (!ai.available) { chip.textContent = "IA indisponible"; chip.className = "chip warn"; }
  else if (!ai.enabled) { chip.textContent = "IA en pause"; chip.className = "chip"; }
  else { chip.textContent = `IA active · ${ai.fps ?? "—"} img/s`; chip.className = "chip ok"; }
}

/* ============ email ============ */
function renderEmail(e) {
  $("mailEnabled").checked = e.enabled;
  $("mailVictim").checked = e.on_victim; $("mailDanger").checked = e.on_danger;
  $("mailVictim").disabled = $("mailDanger").disabled = !e.enabled;
  $("mailTo").innerHTML = e.configured ? `Destinataire : <b>${esc(e.to)}</b>` : `<span class="err">Email non configuré (config.py)</span>`;
  $("mailSent").textContent = e.sent; $("mailFailed").textContent = e.failed;
  const l = e.last;
  const box = $("mailLast");
  if (e.pending) { box.className = "mail-last"; box.textContent = "Envoi en cours…"; }
  else if (!l) { box.className = "mail-last"; box.textContent = "Aucun email envoyé pour l'instant"; }
  else if (l.ok) { box.className = "mail-last ok"; box.textContent = `✓ ${l.time} · ${l.subject}`; }
  else { box.className = "mail-last bad"; box.textContent = `✗ ${l.time} · ${l.error}`; }
  const chip = $("chipMail");
  if (!e.configured || !e.enabled) { chip.textContent = "Email désactivé"; chip.className = "chip"; }
  else if (l && !l.ok) { chip.textContent = "Email : échec"; chip.className = "chip warn"; }
  else { chip.textContent = `Email actif · ${e.sent} envoyé${e.sent > 1 ? "s" : ""}`; chip.className = "chip ok"; }
}

/* ============ journal ============ */
const KIND_ICON = { "victime": "🧍", "danger": "🔥", "décision": "🧭", "obstacle": "🚧", "email": "✉️",
  "mode": "🎮", "photo": "📸", "caméra": "📷", "ia": "🧠", "sécurité": "⛔", "mission": "🏁",
  "balayage": "📡", "réglage": "⚙️", "système": "💻" };
function renderLog(d) {
  const list = d.events.filter(e =>
    logFilter === "all" ? true :
    logFilter === "alert" ? e.level !== "info" : e.kind === logFilter);
  const key = logFilter + "|" + list.map(e => e.time + e.message).join();
  if (key === lastLog) return;
  lastLog = key;
  $("log").innerHTML = list.length ? list.map(e => `
    <tr class="${e.level}">
      <td class="t">${e.time}</td>
      <td><span class="kind">${KIND_ICON[e.kind] || "•"} ${esc(e.kind)}</span></td>
      <td class="msg">${esc(e.message)}</td>
      <td>${e.photo ? `<img class="thumb" src="/captures/${esc(e.photo)}" data-photo="${esc(e.photo)}" alt="photo" loading="lazy">` : ""}</td>
    </tr>`).join("") : `<tr><td colspan="4" class="empty">Aucun événement</td></tr>`;
}
function renderArchives(arch) {
  const k = arch.join();
  if (k === lastArch) return;
  lastArch = k;
  $("archives").innerHTML = `<option value="">Missions précédentes (${arch.length})…</option>` +
    arch.map(a => `<option value="${esc(a)}">${esc(a.replace("mission_", "").replace(".csv", "")
      .replace(/(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})/, "$3/$2/$1 $4:$5"))}</option>`).join("");
}

/* ============ rendu général ============ */
function render(d) {
  S = d;
  const danger = d.estop || /DANGER|VICTIME|MUET|PIÉGÉ/.test(d.state);
  const warn = /OBSTACLE|BLOQUÉ|DEMI|RECUL|BALAY|REGARDE|RALENTIT|DERRIÈRE/.test(d.state);
  const auto = d.mode === "auto";
  $("state").textContent = d.state;
  $("state").className = "state" + (danger ? " danger" : warn ? " warn" : "");
  $("decision").textContent = auto && d.decision !== "—" ? "Dernière décision : " + d.decision : "";
  $("chipMode").textContent = auto ? "🤖 Automatique" : "✋ Manuel";
  $("chipMode").className = "chip" + (auto ? " ok" : "");
  $("chipState").textContent = d.state;
  $("chipState").className = "chip" + (danger ? " danger" : warn ? " warn" : "");

  document.querySelectorAll("#modeSeg button").forEach(b => b.classList.toggle("active", b.dataset.mode === d.mode));
  $("manualBox").classList.toggle("hidden", auto);
  $("autoBox").classList.toggle("hidden", !auto);
  const manualOk = !auto && !d.estop;
  document.querySelectorAll("#pad button, #lookSeg button").forEach(b => b.disabled = !manualOk || d.scanning);
  if (!editing.speed) $("speed").value = d.speed;
  $("speedVal").textContent = Math.round(d.speed * 100) + " %";
  $("estop").classList.toggle("on", d.estop);
  $("estop").textContent = d.estop ? "▶ RÉACTIVER LE ROBOT" : "■ ARRÊT D'URGENCE";
  const MOT = { forward: "avance ▲", backward: "recule ▼", left: "tourne ◀", right: "tourne ▶", stop: "arrêté" };
  $("autoMotion").textContent = MOT[d.motion] || d.motion;
  $("driveBar").style.width = Math.round((d.drive_speed || 0) * 100) + "%";
  $("rSlow").textContent = CFG.slow_cm + " cm"; $("rSafe").textContent = CFG.safe_cm + " cm";

  /* mission */
  $("kTime").textContent = dur(d.mission_time);
  $("kVictims").textContent = d.stats.victims;
  $("kDangers").textContent = d.stats.dangers;
  $("kObstacles").textContent = d.stats.obstacles;
  $("kUturns").textContent = d.stats.u_turns;
  $("kMails").textContent = d.email.sent;
  $("st-scans").textContent = d.stats.scans;
  $("st-stuck").textContent = d.stats.stuck;
  $("st-rear").textContent = d.stats.rear_stops;

  /* distance */
  const dist = $("distance");
  const dir = d.servo_angle === 0 ? "devant" : (Math.sign(d.servo_angle) === Math.sign(CFG.servo_left) ? "à gauche" : "à droite");
  $("distLabel").textContent = `Distance ultrason (${dir})`;
  if (!d.sensor_alive) { dist.className = "distance alert"; $("distVal").textContent = "sans réponse"; $("distBar").style.width = "0"; }
  else {
    dist.className = "distance " + (level(d.distance_cm) || "off");
    $("distVal").textContent = fmt(d.distance_cm);
    $("distBar").style.width = d.distance_cm === null ? "0" : Math.min(100, d.distance_cm / 2) + "%";
  }

  /* capteurs numériques */
  $("sensorList").innerHTML = Object.entries(CFG.sensors).map(([k, s]) => {
    const v = d.sensors[k];
    const icon = s.role === "danger" ? "🔥" : "↩️";
    const inv = `<button class="mini" data-invert="${k}" title="Inverser la logique">Inverser${d.invert[k] ? " ✓" : ""}</button>`;
    if (!d.enabled[k]) return `<div class="sensor off"><span>${icon} ${esc(s.label)}</span><b>Désactivé</b></div>`;
    if (v === null) return `<div class="sensor off"><span>${icon} ${esc(s.label)}</span><b>…</b>${inv}</div>`;
    const cls = v ? (s.role === "danger" ? "alert" : "warn") : "";
    return `<div class="sensor ${cls}"><span>${icon} ${esc(s.label)} <small>GPIO${s.pin}</small></span><b>${esc(v ? s.on : s.off)}</b>${inv}</div>`;
  }).join("");

  drawRadar(d);
  renderCamera(d);
  renderAI(d.ai, d.dataset);
  renderEmail(d.email);
  renderLog(d);
  renderArchives(d.log.archives);
  $("logCount").textContent = `${d.log.count} lignes enregistrées`;

  /* bandeau victime */
  const v = d.victim;
  $("victimBanner").classList.toggle("hidden", !v.pending);
  if (v.pending) {
    $("victimSub").textContent = `Confiance ${(v.conf * 100).toFixed(0)} % · ${v.time}` +
      (auto ? " · robot arrêté" : "") + (d.email.enabled && d.email.on_victim ? " · email envoyé" : "");
    if (v.photo && !$("victimImg").src.endsWith(v.photo)) {
      $("victimImg").src = "/captures/" + v.photo; $("victimLink").href = "/captures/" + v.photo;
    }
  }

  /* listes */
  const vk = d.victims.map(x => x.photo).join();
  $("victimCount").textContent = d.victims.length ? d.victims.length + " au total" : "";
  if (vk !== lastVictims) {
    lastVictims = vk;
    $("victims").innerHTML = d.victims.length ? d.victims.map(x => `
      <li><img src="/captures/${esc(x.photo)}" data-photo="${esc(x.photo)}" alt="personne" loading="lazy">
      <div><div class="v-conf">Personne · ${(x.conf * 100).toFixed(0)} %</div>
      <div class="v-meta">${esc(x.time)} · mode ${x.mode === "auto" ? "auto" : "manuel"}${x.distance ? " · " + fmt(x.distance) : ""}</div></div></li>`).join("")
      : `<li class="empty">Aucune personne détectée</li>`;
  }
  const pk = d.photos.join();
  if (pk !== lastPhotos) {
    lastPhotos = pk;
    $("gallery").innerHTML = d.photos.length ? d.photos.map(p => {
      const tag = p.startsWith("victime") ? "personne" : p.startsWith("danger") ? "feu" : "";
      return `<div class="ph" title="${esc(p)}"><img src="/captures/${esc(p)}" data-photo="${esc(p)}" alt="${esc(p)}" loading="lazy">${tag ? `<span class="ph-tag ${tag === "feu" ? "fire" : ""}">${tag}</span>` : ""}</div>`;
    }).join("") : `<p class="empty" style="grid-column:1/-1">Aucune photo</p>`;
  }
}

async function poll() {
  try {
    const r = await fetch("/api/status", { cache: "no-store" });
    render(await r.json());
    $("connDot").className = "dot on"; $("connText").textContent = "Connecté";
  } catch (e) {
    $("connDot").className = "dot off"; $("connText").textContent = "Déconnecté";
  }
  setTimeout(poll, 350);
}

/* ============ commandes ============ */
function startHold(cmd) {
  if (!S || S.mode !== "manual" || S.estop) return;
  stopHold(); heldCmd = cmd;
  document.querySelectorAll("#pad button").forEach(b => b.classList.toggle("held", b.dataset.cmd === cmd));
  post("/api/move", { cmd });
  if (cmd !== "stop") holdTimer = setInterval(() => post("/api/move", { cmd }), 150);
}
function stopHold() {
  if (holdTimer) clearInterval(holdTimer);
  holdTimer = null;
  if (heldCmd && heldCmd !== "stop") post("/api/move", { cmd: "stop" });
  heldCmd = null;
  document.querySelectorAll("#pad button").forEach(b => b.classList.remove("held"));
}
document.querySelectorAll("#pad button").forEach(b => {
  b.addEventListener("pointerdown", e => { e.preventDefault(); startHold(b.dataset.cmd); });
  ["pointerup", "pointerleave", "pointercancel"].forEach(ev => b.addEventListener(ev, stopHold));
});
const KEYS = { ArrowUp: "forward", ArrowDown: "backward", ArrowLeft: "left", ArrowRight: "right",
               z: "forward", w: "forward", s: "backward", q: "left", a: "left", d: "right" };
document.addEventListener("keydown", e => {
  if (e.repeat || ["INPUT", "SELECT"].includes(e.target.tagName)) return;
  if (e.key === "Escape") { closeLightbox(); return; }
  if (e.key === " ") { e.preventDefault(); startHold("stop"); return; }
  const cmd = KEYS[e.key];
  if (cmd) { e.preventDefault(); startHold(cmd); }
});
document.addEventListener("keyup", e => { if (KEYS[e.key]) stopHold(); });
window.addEventListener("blur", stopHold);

document.querySelectorAll("#modeSeg button").forEach(b =>
  b.addEventListener("click", () => { stopHold(); post("/api/mode", { mode: b.dataset.mode }); }));
document.querySelectorAll("#lookSeg button").forEach(b =>
  b.addEventListener("click", () => post("/api/look", { dir: b.dataset.dir })));

$("speed").addEventListener("input", e => { editing.speed = true; $("speedVal").textContent = Math.round(e.target.value * 100) + " %"; });
$("speed").addEventListener("change", e => { editing.speed = false; post("/api/speed", { speed: +e.target.value }); });
$("estop").addEventListener("click", () => { stopHold(); post("/api/estop", { on: !(S && S.estop) }); });
$("victimAck").addEventListener("click", () => post("/api/victim/ack"));
$("newMission").addEventListener("click", async () => {
  if (!confirm("Commencer une nouvelle mission ?\nLe journal actuel est archivé et les compteurs remis à zéro.")) return;
  const r = await post("/api/mission/new");
  if (r && r.ok) toast(r.archived ? "Journal archivé : " + r.archived : "Nouvelle mission");
});
$("archives").addEventListener("change", e => {
  if (e.target.value) window.location = "/api/logs/archive/" + encodeURIComponent(e.target.value);
  e.target.value = "";
});
document.querySelectorAll("#logFilter button").forEach(b => b.addEventListener("click", () => {
  logFilter = b.dataset.f; lastLog = "";
  document.querySelectorAll("#logFilter button").forEach(x => x.classList.toggle("active", x === b));
  if (S) renderLog(S);
}));
$("sensorList").addEventListener("click", e => {
  const k = e.target.dataset && e.target.dataset.invert;
  if (k) post("/api/sensor/invert", { key: k });
});

$("photoBtn").addEventListener("click", async () => {
  const r = await post("/api/photo");
  toast(r && r.ok ? "Photo enregistrée" : (r && r.error) || "Erreur", !(r && r.ok));
});
$("camReload").addEventListener("click", () => { camOn = null; });
document.querySelectorAll("#rotSeg button").forEach(b => b.addEventListener("click", async () => {
  const r = await post("/api/camera/orientation", { rotation: +b.dataset.rot, mirror: $("mirror").checked });
  if (r && r.error) toast(r.error, true);
  camOn = null;
}));
$("mirror").addEventListener("change", async e => {
  const r = await post("/api/camera/orientation", { rotation: S ? S.camera.rotation : 0, mirror: e.target.checked });
  if (r && r.error) toast(r.error, true);
  camOn = null;
});

$("aiEnabled").addEventListener("change", e => post("/api/ai", { enabled: e.target.checked }));
$("aiThr").addEventListener("input", e => { editing.aiThr = true; $("aiThrVal").textContent = Math.round(e.target.value * 100) + " %"; });
$("aiThr").addEventListener("change", e => { editing.aiThr = false; post("/api/ai", { threshold: +e.target.value }); });
document.querySelectorAll(".dataset button").forEach(b => b.addEventListener("click", async () => {
  const r = await post("/api/dataset", { label: b.dataset.label });
  toast(r && r.ok ? "Image ajoutée au jeu de test" : (r && r.error) || "Erreur", !(r && r.ok));
}));

$("mailEnabled").addEventListener("change", e => post("/api/email", { enabled: e.target.checked }));
$("mailVictim").addEventListener("change", e => post("/api/email", { on_victim: e.target.checked }));
$("mailDanger").addEventListener("change", e => post("/api/email", { on_danger: e.target.checked }));
$("mailTest").addEventListener("click", async () => {
  const r = await post("/api/email/test");
  toast(r && r.ok ? "Email de test en cours d'envoi…" : (r && r.error) || "Erreur", !(r && r.ok));
});

/* ============ visionneuse photo ============ */
function openLightbox(name) {
  $("lbImg").src = "/captures/" + name; $("lbName").textContent = name;
  $("lbOpen").href = "/captures/" + name; $("lightbox").classList.remove("hidden");
}
function closeLightbox() { $("lightbox").classList.add("hidden"); }
document.addEventListener("click", e => {
  const p = e.target.dataset && e.target.dataset.photo;
  if (p) openLightbox(p);
});
$("lbClose").addEventListener("click", closeLightbox);
$("lightbox").addEventListener("click", e => { if (e.target.id === "lightbox") closeLightbox(); });
window.addEventListener("resize", () => S && drawOverlay(S.ai));

poll();
