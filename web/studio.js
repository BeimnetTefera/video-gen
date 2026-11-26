// The 20 Birr Studio front end. Plain ES module, no build step.
// Every action calls the JSON API in pipeline/web/server.py, which calls the same
// pipeline functions as `python -m pipeline ...`.

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const mmss = (t) => `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, "0")}`;
const pct = (t, total) => `${(100 * t / total).toFixed(3)}%`;

const S = { data: null, route: "timeline", sel: "S03", keys: null, log: null, proposal: null, busy: new Set() };

const ROUTES = [
  { id: "timeline", num: "01", name: "Timeline" },
  { id: "story", num: "02", name: "Story" },
  { id: "cast", num: "03", name: "Cast" },
  { id: "sound", num: "04", name: "Sound" },
  { id: "music", num: "05", name: "Music" },
  { id: "scenes", num: "06", name: "Scenes" },
  { id: "film", num: "07", name: "Film" },
  { sep: true },
  { id: "setup", num: "··", name: "Setup" },
  { id: "log", num: "··", name: "Run log" },
];

// ---------- API ----------
async function api(method, path, body) {
  const res = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}
async function refresh() { S.data = await api("GET", "/api/state"); render(); }

function toast(text, kind = "ok", ms = 6000) {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = text;
  $("toasts").appendChild(el);
  setTimeout(() => el.remove(), ms);
}

// Run an action with a busy button and a toast; refresh state afterwards.
async function run(key, fn, { done } = {}) {
  if (S.busy.has(key)) return;
  S.busy.add(key); render();
  try {
    const r = await fn();
    if (done) toast(typeof done === "function" ? done(r) : done, "ok");
    await refresh();
    return r;
  } catch (e) {
    toast(e.message, "err", 12000);
  } finally {
    S.busy.delete(key); render();
  }
}
const busy = (key) => (S.busy.has(key) ? " busy" : "");
const dis = (key) => (S.busy.has(key) ? " disabled" : "");

// ---------- derived data ----------
const shot = (id) => S.data.shots.find((s) => s.id === id) || S.data.shots[0];
// narration lines are independent of shots: v.id (= v.shot_id) names the line, v.shot the shot it plays over
const voiceFor = (id) => S.data.voice.find((v) => v.id === id || v.shot_id === id) || S.data.voice.find((v) => v.shot === id);
const linesFor = (shotId) => S.data.voice.filter((v) => v.shot === shotId);
const lineSrc = (id) => (S.data.lines.find((l) => l.id === id) || {}).text || "";
const charById = (id) => S.data.characters.find((c) => c.id === id);
function progress() {
  const d = S.data;
  const voiceReady = d.voice.filter((v) => v.file).length;
  const approvedChars = d.characters.filter((c) => c.status === "approved").length;
  const keyframes = d.shots.reduce((n, s) => n + s.keyframes.length, 0);
  const needKf = d.shots.filter((s) => s.keyframe_prompt).length * 2;
  return { voiceReady, voiceTotal: d.voice.length, approvedChars, keyframes, needKf,
           clips: d.shots.filter((s) => s.clips.length).length };
}

// ---------- shell ----------
function render() {
  if (!S.data) return;
  const p = progress();
  $("brand-sub").textContent = `${S.data.title} · ${S.data.duration} s`;
  const states = {
    timeline: ["", ""], story: [`${S.data.shots.length} shots`, "ok"],
    cast: [`${p.approvedChars}/4 approved`, p.approvedChars === 4 ? "ok" : "warn"],
    sound: [`${p.voiceReady}/${p.voiceTotal} lines`, p.voiceReady === p.voiceTotal ? "ok" : "warn"],
    music: S.data.music.chosen ? ["chosen", "ok"] : [`${S.data.music.tracks.length} tracks`, "warn"], scenes: [`${p.keyframes}/${p.needKf}`, ""], film: ["end card", ""], setup: ["", ""], log: ["", ""],
  };
  $("nav").innerHTML = ROUTES.map((r) => r.sep ? `<div class="nav-sep"></div>` :
    `<a href="#${r.id}" class="${S.route === r.id ? "active" : ""}" ${S.route === r.id ? 'aria-current="page"' : ""}>
       <span class="num">${r.num}</span><span class="name">${r.name}</span>
       <span class="state ${states[r.id][1]}">${esc(states[r.id][0])}</span></a>`).join("");
  const real = S.data.modes.filter((m) => m.mode === "real").map((m) => m.stage);
  const fallback = S.data.modes.filter((m) => m.reason).map((m) => m.stage);
  $("side-foot").innerHTML = `<span>Real: ${esc(real.join(", ") || "none")}</span>` +
    (fallback.length ? `<span>No key, so mock: ${esc(fallback.join(", "))}</span>` : "") +
    `<span class="faint">Local only · 127.0.0.1</span>`;
  renderTopbar();
  const views = { timeline: viewTimeline, story: viewStory, cast: viewCast, sound: viewSound, music: viewMusic,
                  scenes: viewScenes, film: viewFilm, setup: viewSetup, log: viewLog };
  $("view").innerHTML = (views[S.route] || viewTimeline)();
  const showInspector = ["timeline", "story", "scenes"].includes(S.route);
  $("inspector").style.display = showInspector ? "" : "none";
  const playing = [...document.querySelectorAll(".sp-video")].some((v) => !v.paused);
  if (showInspector && !playing) { spStop(); $("inspector").innerHTML = inspector(); }   // don't cut a scene mid-play
  renderCropModal();
  $("dock").style.display = S.route === "timeline" || S.route === "setup" || S.route === "log" ? "none" : "";
  if ($("dock").style.display !== "none") $("dock").innerHTML = dockTimeline();
}

function renderTopbar() {
  const title = (ROUTES.find((r) => r.id === S.route) || ROUTES[0]).name;
  const p = progress();
  const meta = {
    timeline: `${S.data.duration} s · ${S.data.shots.length} shots · ${p.voiceReady} of ${p.voiceTotal} voice lines`,
    sound: `voice ${S.data.addis_language ? `${S.data.narration_settings.addis_voice} (Addis AI), pace ${S.data.narration_settings.tempo.toFixed(2)}` : S.data.narration_settings.voice} · ${S.data.language.toUpperCase()} narration, ${S.data.subtitle_language.toUpperCase()} subtitles`,
    scenes: `${p.keyframes} of ${p.needKf} keyframes · ${p.clips} of ${S.data.shots.length} clips`,
  }[S.route] || "";
  const chips = S.data.modes.filter((m) => ["director", "narration", "keyframes", "motion"].includes(m.stage)).map((m) =>
    `<span class="chip ${m.reason ? "fallback" : m.mode}" title="${esc(m.reason || m.model)}">${m.stage} <b>${m.reason ? "mock*" : m.mode}</b></span>`).join("");
  $("topbar").innerHTML = `<h1>${title}</h1><span class="meta">${esc(meta)}</span><span class="spacer"></span>${chips}
    <button class="btn${busy("radio")}" data-act="radio"${dis("radio")}>Build radio cut</button>
    ${Object.values(S.data.films_current).every(Boolean)
      ? `<span class="pill approved" title="Both exports match every change you've made">Film up to date</span>`
      : `<span class="pill needs_redo" title="You changed something since the film was built">Film out of date</span>`}
    <button class="btn primary${busy("update")}" data-act="update-film"${dis("update")} title="Apply every change to both films: only what changed is remade (voice lines, keyframes, clips, the edit)">Update film</button>`;
}

// ---------- timeline (direction C) ----------
function voiceSegments(total) {
  const segs = []; let t = 0;
  for (const v of S.data.voice) {
    const dur = v.duration_s ?? Math.max(0.6, v.text.split(/\s+/).length / 2.3);
    if (v.start_s > t) segs.push({ dur: v.start_s - t, cls: "" });
    const start = Math.max(v.start_s, t);
    const d = Math.max(0.2, v.start_s + dur - start);
    segs.push({ dur: d, cls: v.file ? (v.overruns_s ? "ready overrun" : "ready") : "missing", id: v.shot_id });
    t = start + d;
  }
  if (total > t) segs.push({ dur: total - t, cls: "" });
  return segs;
}
const LEVEL = { silent: 0, note: 6, underscore: 14, near_silent: 3, returns: 12, resolve: 18 };
function musicSegments(total) {
  const segs = []; let t = 0;
  for (const c of S.data.music_cues) {
    if (c.start_s > t) segs.push({ dur: c.start_s - t, h: 0, label: "no cue" });
    segs.push({ dur: c.end_s - c.start_s, h: LEVEL[c.level] ?? 0, label: `${c.level}: ${c.description}` });
    t = c.end_s;
  }
  if (total > t) segs.push({ dur: total - t, h: 0, label: "" });
  return segs;
}
function pictureLane() {
  return S.data.shots.map((s) => `<button class="shot-block ${s.timeline}${s.id === S.sel ? " sel" : ""}" style="flex:${s.duration_s} 1 0"
     data-pick="${s.id}" aria-label="Shot ${s.id}, ${mmss(s.start_s)}">${s.id}</button>`).join("");
}
function voiceLane(total) {
  return voiceSegments(total).map((g) => `<span class="seg voice-seg ${g.cls}" style="flex:${g.dur} 1 0" ${g.id ? `title="${g.id}"` : ""}></span>`).join("");
}
function viewTimeline() {
  const total = S.data.duration;
  const sel = shot(S.sel);
  const ticks = [0, 10, 20, 30, 40, 50, 60, 70, total].map((t) => `<span>${mmss(t)}</span>`).join("");
  const script = S.data.voice.map((v) => {
    const s = shot(v.shot || v.shot_id);
    const state = v.file ? `<audio controls preload="none" src="${v.url}"></audio>`
                         : `<span class="pill">waiting</span>`;
    return `<div class="script-line ${s.timeline}">
      <span class="mono faint">${mmss(v.start_s)}</span><span class="mono">${v.shot_id}</span>
      <span class="text">${esc(v.text)}${v.overruns_s ? ` <span class="pill needs_redo">runs ${v.overruns_s}s into the next line</span>` : ""}</span>
      ${state}</div>`;
  }).join("");
  return `
  <div class="panel">
    <div class="panel-head"><h2>The film</h2><span class="muted">Click a shot to inspect it.</span></div>
    <div class="timeline"><div class="tracks">
      <span></span><div class="ruler">${ticks}</div>
      <span class="track-name">Picture</span><div class="lane picture">${pictureLane()}
        <span class="playhead" style="left:${pct(sel.start_s, total)}"></span></div>
      <span class="track-name">Voice</span><div class="lane voice">${voiceLane(total)}</div>
      <span class="track-name">Music</span><div class="lane music" style="position:relative">${musicSegments(total).map((g) =>
        `<span class="seg music-seg" style="flex:${g.dur} 1 0;height:${g.h}px" title="${esc(g.label)}"></span>`).join("")}${
        S.data.music.mute_windows.map(([a, b]) => `<span class="mute" style="left:${pct(a, total)};width:${pct(b - a, total)}"
          title="Music silent under narration ${mmss(a)}–${mmss(b)}"></span>`).join("")}</div>
      <span class="track-name">Subtitles</span><div class="lane subs">${voiceSegments(total).map((g) =>
        `<span class="seg ${g.cls.startsWith("ready") ? "sub-seg" : ""}" style="flex:${g.dur} 1 0"></span>`).join("")}</div>
    </div></div>
    <div class="legend">
      <span><i style="background:var(--present)"></i>Present day</span><span><i style="background:var(--memory)"></i>Memory</span>
      <span><i style="background:var(--present)"></i>Voice ready</span><span><i style="border:1px dashed var(--faint)"></i>Voice waiting</span>
      <span><i style="background:var(--bad)"></i>Line overruns the next</span><span><i class="mute-key"></i>Music silent under narration (always)</span><span><i style="background:#5E6C82"></i>Music level by cue${S.data.music.chosen ? ` (score: candidate ${S.data.music.chosen})` : " (no score chosen yet)"}</span>
    </div>
  </div>
  <div class="panel">
    <div class="panel-head"><h2>Script</h2>
      <button class="btn small${busy("gen")}" data-act="gen-missing"${dis("gen")}>Generate missing lines</button></div>
    <div>${script}</div>
  </div>`;
}
function dockTimeline() {
  const total = S.data.duration;
  return `<div class="ruler"><span>0:00</span><span>0:20</span><span>0:40</span><span>1:00</span><span>${mmss(total)}</span></div>
    <div class="lane picture" style="position:relative">${pictureLane()}<span class="playhead" style="left:${pct(shot(S.sel).start_s, total)}"></span></div>
    <div class="lane voice">${voiceLane(total)}</div>`;
}

// ---------- inspector ----------
function kfPair(s) {
  if (!s.keyframe_prompt) return `<div class="insp-frame frame ${s.timeline}">No picture: made by the editor</div>`;
  const u = s.keyframe_urls || {};
  if (!u["16:9"] && !u["9:16"]) return `<div class="insp-frame frame ${s.timeline}">No keyframe yet</div>`;
  const img = (r) => u[r] ? `<a href="${u[r]}" target="_blank" rel="noopener" title="${r}: open full size"><img src="${u[r]}" alt="${s.id} ${r} keyframe"></a>`
    : `<span class="kf-missing">${r} missing</span>`;
  return `<div class="kf-pair"><div class="kf-wide">${img("16:9")}</div><div class="kf-tall">${img("9:16")}</div></div>`;
}

const SOURCE_LABEL = { fit_blur: "whole wide picture over a blurred fill", manual: "your own clip (Veo)", wan: "Wan 2.2 clip", ken_burns: "Ken Burns move", placeholder: "placeholder (no keyframe)" };

// ---------- scene player: the shot's clip with its own voice and subtitles ----------
function clipPreview(s) {
  const r = S.spRatio || "16:9";
  const c = (s.clip_info || {})[r] || (s.clip_info || {})["16:9"];
  if (!c) return "";
  if (!c.url) return `<div class="field"><span class="label">Scene</span><span class="muted">Not rendered yet · will be a ${SOURCE_LABEL[c.source]}</span></div>`;
  const sc = s.scene || { audio: [], subs: [] };
  const tabs = ["16:9", "9:16"].map((x) => `<button class="btn small${x === r ? " primary" : ""}" data-act="sp-ratio" data-r="${x}">${x}</button>`).join("");
  return `<div class="field"><span class="label">Scene · ${SOURCE_LABEL[c.source]} · ${sc.audio.length ? `${sc.audio.length} voice line${sc.audio.length > 1 ? "s" : ""}` : "no narration here"}${sc.subs.length ? " · subtitles" : ""}</span>
    <div class="sp-stage ${r === "9:16" ? "tall" : "wide"}">
      <video class="sp-video" data-shot="${s.id}" src="${c.url}" preload="metadata" playsinline controls></video>
      <div class="sp-sub" id="sp-sub-${s.id}"></div>
    </div>
    <div class="row">${tabs}<span class="faint" style="font-size:12px">Plays the picture with this moment's voice and subtitles, as in the film.</span></div></div>`;
}

const SP = { players: [], timers: [] };
function spStop() {
  SP.timers.forEach(clearTimeout); SP.timers = [];
  SP.players.forEach((a) => a.pause()); SP.players = [];
}
function spStart(v) {
  spStop();
  const s = shot(v.dataset.shot);
  const t = v.currentTime;
  for (const seg of (s.scene || {}).audio || []) {
    const a = new Audio(seg.url);
    SP.players.push(a);
    const rel = t - seg.offset;                    // where in this line the picture is now
    if (rel >= 0 && rel < seg.duration) { a.currentTime = rel; a.play().catch(() => {}); }
    else if (rel < 0) SP.timers.push(setTimeout(() => { if (!v.paused) a.play().catch(() => {}); }, -rel * 1000));
  }
}
function spSubs(v) {
  const s = shot(v.dataset.shot);
  const el = $("sp-sub-" + s.id);
  if (!el) return;
  const t = v.currentTime;
  const cue = ((s.scene || {}).subs || []).find((c) => c.start <= t && t < c.end);
  el.textContent = cue ? cue.text : "";
  el.style.display = cue ? "block" : "none";
}
// ---------- crop editor (modal) ----------
const RATIO_AB = { "16:9": [16, 9], "9:16": [9, 16] };
const MIN_SCALE = 0.3;
// Same maths as keyframes.crop_box_wh: the largest box of the ratio that fits, times scale,
// centred at (x, y), kept inside the picture. Returned as fractions of the picture.
function cropFrac(W, H, ratio, f) {
  const [a, b] = RATIO_AB[ratio];
  let w, h;
  if (W * b >= H * a) { h = H; w = H * a / b; } else { w = W; h = W * b / a; }
  const s = Math.min(Math.max(f.scale, MIN_SCALE), 1);
  w *= s; h *= s;
  const left = Math.min(Math.max(f.x * W - w / 2, 0), W - w);
  const top = Math.min(Math.max(f.y * H - h / 2, 0), H - h);
  return { left: left / W, top: top / H, w: w / W, h: h / H };
}

function renderCropModal() {
  let m = $("crop-modal");
  if (!S.crop) { if (m) m.remove(); return; }
  if (!m) { m = document.createElement("div"); m.id = "crop-modal"; m.className = "crop-modal"; document.body.appendChild(m); }
  const C = S.crop, I = C.info, r = C.ratio, f = C.frames[r];
  const [W, H] = I.size;
  const fr = cropFrac(W, H, r, f);
  const crops = ["16:9", "9:16"].map((x) => `<figure style="margin:0;text-align:center">
      ${I.ratios[x].file ? `<img src="${I.ratios[x].file}" alt="${x} crop" style="max-height:${x === "9:16" ? 160 : 90}px;border-radius:4px">` : `<div class="muted">not cut yet</div>`}
      <figcaption class="faint" style="font-size:11px">${x} now</figcaption></figure>`).join("");
  m.innerHTML = `<div class="crop-card" role="dialog" aria-label="Crop ${C.shot}">
    <div class="panel-head"><h2>${C.shot} · original picture ${I.uploaded ? "(your image)" : "(generated)"}</h2>
      <span class="muted">${W}×${H}</span><span class="spacer"></span>
      <button class="btn small" data-act="crop-close">Close</button></div>
    <div class="row">${["16:9", "9:16"].map((x) => `<button class="btn small${x === r ? " primary" : ""}" data-act="crop-ratio" data-r="${x}">${x} box</button>`).join("")}
      <span class="faint" style="font-size:12px">Drag the box to choose what the ${r} version shows. Make it smaller to zoom in.</span></div>
    <div class="crop-body">
      <div class="crop-stage" id="crop-stage" style="aspect-ratio:${W} / ${H};max-width:calc(72vh * ${(W / H).toFixed(4)})">
        ${I.master ? `<img src="${I.master}" alt="${C.shot} original" draggable="false">` : `<div class="empty">No original yet: make the keyframe first, or upload your image.</div>`}
        <div class="crop-shade"></div>
        <div class="crop-box ${r === "9:16" ? "tall" : "wide"}" id="crop-box" style="left:${fr.left * 100}%;top:${fr.top * 100}%;width:${fr.w * 100}%;height:${fr.h * 100}%"><span>${r}</span></div>
      </div>
      <div class="crop-side">
        <label class="f">Box size <b id="crop-scale-val">${Math.round(f.scale * 100)}%</b>
          <input type="range" id="crop-scale" min="${MIN_SCALE}" max="1" step="0.01" value="${f.scale}"></label>
        <div class="row"><button class="btn small" data-act="crop-center">Centre it</button></div>
        <div class="row" style="gap:12px;align-items:flex-end">${crops}</div>
        <button class="btn primary${busy("crop-apply")}" data-act="crop-apply"${dis("crop-apply")}>Apply ${r} crop</button>
        <hr style="border:0;border-top:1px solid var(--line);width:100%">
        <label class="f">Use my own image for ${C.shot}<input type="file" id="crop-file" accept="image/*"></label>
        ${busy("crop-upload") ? `<span class="muted">Uploading…</span>` : ""}
        ${I.uploaded ? `<button class="btn small${busy("crop-gen")}" data-act="crop-use-generated"${dis("crop-gen")}>Go back to the generated image</button>` : ""}
        <p class="note" style="margin:0">Applying re-cuts this shot's keyframe and re-renders its clip only. Then press <b>Update film</b>.</p>
      </div>
    </div></div>`;
}

function cropBoxStyle() {
  const C = S.crop, [W, H] = C.info.size, fr = cropFrac(W, H, C.ratio, C.frames[C.ratio]);
  const box = $("crop-box");
  if (box) Object.assign(box.style, { left: fr.left * 100 + "%", top: fr.top * 100 + "%", width: fr.w * 100 + "%", height: fr.h * 100 + "%" });
}

// dragging the box: move its centre by the pointer's movement, as a fraction of the picture
let cropDrag = null;
document.addEventListener("pointerdown", (e) => {
  const box = e.target.closest && e.target.closest("#crop-box");
  if (!box || !S.crop) return;
  const stage = $("crop-stage").getBoundingClientRect();
  const f = S.crop.frames[S.crop.ratio];
  const [W, H] = S.crop.info.size, fr = cropFrac(W, H, S.crop.ratio, f);
  cropDrag = { x0: e.clientX, y0: e.clientY, cx: fr.left + fr.w / 2, cy: fr.top + fr.h / 2, sw: stage.width, sh: stage.height };
  box.setPointerCapture(e.pointerId);
  e.preventDefault();
});
document.addEventListener("pointermove", (e) => {
  if (!cropDrag || !S.crop) return;
  const f = S.crop.frames[S.crop.ratio];
  f.x = Math.min(Math.max(cropDrag.cx + (e.clientX - cropDrag.x0) / cropDrag.sw, 0), 1);
  f.y = Math.min(Math.max(cropDrag.cy + (e.clientY - cropDrag.y0) / cropDrag.sh, 0), 1);
  cropBoxStyle();
});
document.addEventListener("pointerup", () => { cropDrag = null; });

async function cropUpload(file) {
  const fd = new FormData();
  fd.append("file", file);
  await run("crop-upload", async () => {
    const res = await fetch(`/api/keyframes/${S.crop.shot}/upload`, { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    cropLoad(data.editor);
    return data;
  }, { done: (r) => r.message });
}

function cropLoad(info) {
  S.crop.info = info;
  S.crop.frames = Object.fromEntries(Object.entries(info.ratios).map(([k, v]) => [k, { ...v.frame }]));
}

// media events don't bubble: listen in the capture phase
document.addEventListener("play", (e) => { if (e.target.classList && e.target.classList.contains("sp-video")) spStart(e.target); }, true);
document.addEventListener("pause", (e) => { if (e.target.classList && e.target.classList.contains("sp-video")) spStop(); }, true);
document.addEventListener("seeked", (e) => { const v = e.target; if (v.classList && v.classList.contains("sp-video")) { spSubs(v); if (!v.paused) spStart(v); } }, true);
document.addEventListener("ended", (e) => { if (e.target.classList && e.target.classList.contains("sp-video")) spStop(); }, true);
document.addEventListener("timeupdate", (e) => { if (e.target.classList && e.target.classList.contains("sp-video")) spSubs(e.target); }, true);

function inspector() {
  const s = shot(S.sel);
  const v = linesFor(s.id)[0];
  const kf = s.keyframes.length ? `<span class="pill approved">keyframe ${s.keyframes.join(" + ")}</span>` : "";
  const refs = s.references.length ? s.references.map((r) => {
    const c = charById(r);
    return `<span class="avatar" title="${esc(c ? c.label : r)}">${c && c.url ? `<img src="${c.url}" alt="${esc(r)}">` : esc(r)}</span>`;
  }).join("") : `<span class="muted">No characters</span>`;
  return `
    <div class="insp-title"><h2>${s.id}</h2><span class="muted">${mmss(s.start_s)}–${mmss(s.start_s + s.duration_s)} · ${s.method}</span></div>
    <div class="row"><span class="pill ${s.timeline}">${s.timeline.replace("_", " ")}</span><span class="pill ${s.status}">${s.status}</span>${kf}</div>
    ${kfPair(s)}
    ${clipPreview(s)}
    <div class="field"><span class="label">Why this shot</span><span class="value">${esc(s.reason)}</span></div>
    <div class="field"><span class="label">Narration</span>${v ? `<span class="narr">${esc(v.text)}</span>
      ${v.file ? `<audio controls preload="none" src="${v.url}" style="width:100%"></audio>` : `<span class="muted">Not voiced yet</span>`}`
      : `<span class="muted">None on this shot</span>`}</div>
    <div class="field"><span class="label">Characters</span><div class="avatars">${refs}</div></div>
    ${s.keyframe_prompt ? `<div class="field"><span class="label">Picture prompt</span><span class="prompt">${esc(s.keyframe_prompt)}</span></div>` : ""}
    <div class="field"><span class="label">Camera</span><span class="prompt">${esc(s.camera)}</span></div>
    <div class="row" style="margin-top:auto">
      ${s.keyframe_prompt ? `<button class="btn${busy("crop-open")}" data-act="crop-open" data-id="${s.id}"${dis("crop-open")} title="See the original picture, move the 9:16 and 16:9 boxes, or use your own image">Crop / my image</button>` : ""}
      ${s.timeline !== "end_card" ? `<button class="btn${busy("clip-" + s.id)}" data-act="render-clip" data-id="${s.id}"${dis("clip-" + s.id)}>Render clip</button>` : ""}
      ${s.keyframe_prompt ? `<button class="btn primary${busy("kf-" + s.id)}" data-act="gen-kf" data-id="${s.id}"${dis("kf-" + s.id)}>${s.keyframes.length ? "Remake keyframe" : "Make keyframe"}</button>` : ""}
      <button class="btn${busy("st-" + s.id)}" data-act="approve" data-id="${s.id}"${dis("st-" + s.id)}>Approve</button>
      <button class="btn${busy("st-" + s.id)}" data-act="redo" data-id="${s.id}"${dis("st-" + s.id)}>Redo</button>
    </div>`;
}

// ---------- story ----------
function viewStory() {
  const rows = S.data.shots.map((s) => `<tr class="clickable${s.id === S.sel ? " sel" : ""}" data-pick="${s.id}">
    <td class="mono">${s.id}</td><td class="mono muted">${mmss(s.start_s)}–${mmss(s.start_s + s.duration_s)}</td>
    <td><span class="pill ${s.timeline}">${s.timeline.replace("_", " ")}</span></td><td>${s.method}</td>
    <td>${esc(s.reason)}</td><td class="muted">${esc(linesFor(s.id).map((v) => lineSrc(v.id)).join(" / "))}</td>
    <td><span class="pill ${s.status}">${s.status}</span></td></tr>`).join("");
  const p = S.proposal;
  let result = "";
  if (p) {
    result = `<div class="panel" style="background:var(--card)">
      ${p.fallback ? `<p class="note">${esc(p.fallback)}</p>` : ""}
      ${p.usable ? `<p><b>Director (${esc(p.mode)}):</b> ${esc(p.summary || "(no summary)")}</p>` :
        `<p>The Director's reply couldn't be used, so nothing changed:</p><pre class="code">${esc(p.problems.join("\n"))}</pre>`}
      ${p.questions && p.questions.length ? `<div><b>The Director needs answers first:</b><ul>${p.questions.map((q) => `<li>${esc(q)}</li>`).join("")}</ul></div>` : ""}
      ${p.memory_touched ? `<p class="note" style="color:var(--warn)">This touches memory shots, which show real events. Check that no facts were added.</p>` : ""}
      ${p.diff ? `<pre class="code">${esc(p.diff)}</pre>` : ""}
      <div class="row">
        <button class="btn primary${busy("dsave")}" data-act="director-save" ${p.proposed ? "" : "disabled"}${dis("dsave")}>Save this version</button>
        <button class="btn" data-act="director-discard">Discard</button>
      </div></div>`;
  }
  return `
  <div class="panel">
    <div class="panel-head"><h2>Ask the Director</h2></div>
    <p class="note">Describe a change in plain words. The Director proposes a new storyboard; nothing changes until you save it, and the old version is kept.</p>
    <textarea id="instruction" placeholder="e.g. move the S06 narration line to start at 34 seconds"></textarea>
    <div class="row"><button class="btn primary${busy("ask")}" data-act="ask"${dis("ask")}>Ask the Director</button></div>
    ${result}
  </div>
  <div class="panel"><div class="panel-head"><h2>Shots</h2></div>
    <div class="table-wrap"><table><thead><tr><th>Shot</th><th>Time</th><th>Timeline</th><th>Method</th><th>Why</th><th>Narration</th><th>Status</th></tr></thead>
    <tbody>${rows}</tbody></table></div></div>`;
}

// ---------- cast ----------
function viewCast() {
  const cards = S.data.characters.map((c) => `<article class="cast-card">
    ${c.url ? `<img src="${c.url}" alt="${esc(c.label)} reference sheet">` : `<div class="frame" style="aspect-ratio:16/9">No image</div>`}
    <div class="body">
      <div class="row"><h2>${c.id} · ${esc(c.label)}</h2><span class="spacer"></span><span class="pill ${c.status}">${c.status}</span></div>
      <span class="mono faint" style="font-size:11px">${esc(c.reference)}</span>
      <p class="desc">${esc(c.description)}</p>
      <div class="row">
        <button class="btn small${busy("st-" + c.id)}" data-act="approve" data-id="${c.id}"${dis("st-" + c.id)}>Approve</button>
        <button class="btn small${busy("st-" + c.id)}" data-act="redo" data-id="${c.id}"${dis("st-" + c.id)}>Redo</button>
        <button class="btn small${busy("gc-" + c.id)}" data-act="gen-char" data-id="${c.id}"${dis("gc-" + c.id)}>Generate new image</button>
      </div></div></article>`).join("");
  return `<div class="panel-head"><p class="note" style="margin:0">Every keyframe of a shot showing a character is conditioned on that character's approved image.</p>
      <span class="spacer"></span><button class="btn${busy("import")}" data-act="import"${dis("import")}>Import from references/</button></div>
    <div class="cast">${cards}</div>`;
}

// ---------- sound ----------
function addisPanel() {
  const A = S.addis;
  if (!A) return `<div class="panel"><div class="panel-head"><h2>Amharic voice (Addis AI)</h2>
      <button class="btn${busy("addis-load")}" data-act="addis-load"${dis("addis-load")}>Load voices</button></div>
    <p class="note">Pick the narrator's voice and pace. Needs your Addis AI key (Setup).</p></div>`;
  const label = (v) => `${v.name} · ${v.gender} · ${v.style}${v.tags ? " · " + v.tags.slice(1, 5).join(", ") : ""}`;
  const narr = A.voices.filter((v) => v.style === "Narration");
  const other = A.voices.filter((v) => v.style !== "Narration");
  const opt = (v) => `<option value="${v.id}"${v.id === S.addisPick ? " selected" : ""}>${esc(label(v))}${v.id === A.current ? "  (in use)" : ""}</option>`;
  const lines = S.data.voice.map((v) => `<option value="${v.shot_id}">${v.shot_id}</option>`).join("");
  const cur = A.voices.find((v) => v.id === A.current);
  const tries = (S.addisTries || []).map((t) => `<div class="row" style="align-items:center">
      <span class="mono" style="min-width:230px">${t.shot} · ${esc(t.voice)} · pace ${t.tempo.toFixed(2)} · ${t.seconds}s</span>
      <audio controls preload="none" src="${t.url}" style="height:30px;flex:1;min-width:200px"></audio></div>`).join("");
  const [lo, hi] = A.tempo_range;
  return `<div class="panel">
    <div class="panel-head"><h2>Amharic voice (Addis AI)</h2>
      <span class="muted">in use: ${esc(cur ? label(cur) : A.current)}${cur && cur.gender === "female" ? ' <span class="pill needs_redo">female voice; the narrator is a man</span>' : ""}</span></div>
    <div class="row" style="align-items:flex-end">
      <label class="f" style="flex:2;min-width:320px">Voice<select id="addis-voice">
        <optgroup label="Narration voices">${narr.map(opt).join("")}</optgroup>
        <optgroup label="Other voices">${other.map(opt).join("")}</optgroup></select></label>
      <button class="btn${busy("addis-prev")}" data-act="addis-preview"${dis("addis-prev")}>Hear sample</button>
      ${S.addisPreview && S.addisPreview.id === S.addisPick ? `<audio controls autoplay src="${S.addisPreview.url}" style="height:30px"></audio>` : ""}
    </div>
    <div class="row" style="align-items:flex-end">
      <label class="f" style="min-width:260px">Pace <b id="addis-tempo-val">${S.addisTempo.toFixed(2)}</b> <span class="faint">(slower ← 1.00 → faster)</span>
        <input type="range" id="addis-tempo" min="${lo}" max="${hi}" step="0.05" value="${S.addisTempo}"></label>
      <label class="f">Try it on line<select id="addis-line">${lines}</select></label>
      <button class="btn${busy("addis-try")}" data-act="addis-try"${dis("addis-try")}>Try it</button>
      <span class="spacer"></span>
      <button class="btn primary${busy("addis-save")}" data-act="addis-save"${dis("addis-save")}>Use for all lines</button>
    </div>
    ${tries ? `<div class="field"><span class="label">Your try-outs (not in the film)</span>${tries}</div>` : ""}
    <p class="note">Tone comes from the voice you pick; pace is set by the studio after Addis AI speaks (pitch stays the same). The wording matters too: commas and full stops (፣ ።) make pauses. "Try it" voices one line only (about a cent); "Use for all lines" re-voices the narration, then press <b>Update film</b>.</p>
  </div>`;
}

function addLinePanel(lang) {
  const free = S.data.shots.filter((s) => s.timeline !== "end_card");
  if (!free.length) return "";
  const langName = S.data.languages[lang] || lang;
  const opts = free.map((s) => `<option value="${s.id}">${s.id} · ${mmss(s.start_s)}–${mmss(s.start_s + s.duration_s)} · ${s.timeline} · ${esc(s.reason)}</option>`).join("");
  return `<div class="panel">
    <div class="panel-head"><h2>Add a narration line</h2>
      <button class="btn primary${busy("add-line")}" data-act="add-line"${dis("add-line")}>Add line</button></div>
    <p class="note">Lines are independent of shot boundaries: pick the shot it mainly plays over and when it starts (default 0.3 s into the shot). A “…” in the text becomes a real pause. Lines may not overlap or fall in the silences (${S.data.narration_rules.silences.map((x) => x.join("–") + " s").join(", ") || "none"}). Then draft or type the ${esc(langName)}, voice it, and press <b>Update film</b>. The memory part is your real story: add only what happened.</p>
    <div class="row" style="align-items:flex-end">
      <label class="f" style="flex:2;min-width:280px">Shot<select id="add-shot">${opts}</select></label>
      <label class="f">Starts at (s)<input type="text" inputmode="decimal" size="6" id="add-start" placeholder="auto"></label>
    </div>
    <label class="f">English (the words, shown as the subtitle)<textarea rows="2" id="add-text" placeholder="e.g. I sat up and began to fold it away."></textarea></label>
    ${lang !== "en" ? `<label class="f">${esc(langName)} (spoken) · optional: leave empty and use “Draft” on the new line<textarea rows="2" id="add-tr" lang="${lang}"></textarea></label>` : ""}
  </div>`;
}

function viewSound() {
  const ns = S.data.narration_settings;
  const lang = S.data.language;
  const langOpts = (sel) => Object.entries(S.data.languages).map(([code, name]) =>
    `<option value="${code}"${code === sel ? " selected" : ""}>${esc(name)}</option>`).join("");
  const missing = S.data.missing_translations;
  const lines = S.data.voice.map((v) => {
    const tr = (S.data.translations[v.shot_id] || {})[lang] || "";
    const src = lineSrc(v.id);
    const sh = shot(v.shot) || {};
    return `<div class="line-edit${sh.timeline === "memory" ? " memory" : ""}">
      <div class="line-head">
        <span class="mono">${v.id}</span><span class="faint mono" title="the shot it plays over">${v.shot}</span>${v.segments > 1 ? `<span class="faint" title="split at … and joined with a ${S.data.narration_rules.pause_s}s pause">${v.segments} parts</span>` : ""}
        <label class="f inline">starts at <input type="text" inputmode="decimal" size="5" id="start-${v.shot_id}" value="${v.start_s}"> s</label>
        <span class="muted">${v.duration_s ? `${v.duration_s.toFixed(1)} s spoken` : "not voiced yet"}</span>
        ${v.overruns_s ? `<span class="pill needs_redo">runs ${v.overruns_s}s into the next line</span>` : ""}
        <span class="spacer"></span>
        ${v.file ? `<audio controls preload="none" src="${v.url}" style="height:30px;width:200px"></audio>` : `<span class="pill">waiting</span>`}
      </div>
      <label class="f">English (the words as written)<textarea rows="2" id="text-${v.shot_id}">${esc(src)}</textarea></label>
      ${lang !== "en" ? `<label class="f">${esc(S.data.languages[lang] || lang)} (spoken)${missing.includes(v.shot_id) ? ' <span class="pill needs_redo">needed</span>' : ""}${
        ((S.data.translation_sources[v.shot_id] || {})[lang] || "").includes("English changed") ? ' <span class="pill needs_redo" title="The English was edited after this was drafted">English changed: draft again</span>'
        : ((S.data.translation_sources[v.shot_id] || {})[lang] || "").startsWith("machine") ? ' <span class="pill generated" title="' + esc(S.data.translation_sources[v.shot_id][lang]) + '">AI draft: check it</span>'
        : (S.data.translation_sources[v.shot_id] || {})[lang] === "author" ? ' <span class="pill approved">your words</span>' : ""}
        <textarea rows="2" id="tr-${v.shot_id}" lang="${lang}" placeholder="Your own ${esc(S.data.languages[lang] || lang)} words for this line">${esc(tr)}</textarea></label>` : ""}
      <div class="row">
        <button class="btn small${busy("ln-" + v.shot_id)}" data-act="save-line" data-id="${v.shot_id}"${dis("ln-" + v.shot_id)}>Save line</button>
        <button class="btn small${busy("line-" + v.shot_id)}" data-act="regen-line" data-id="${v.shot_id}"${dis("line-" + v.shot_id)}>${v.file ? "Re-voice" : "Voice it"}</button>
        ${lang !== "en" ? `<button class="btn small${busy("tr-" + v.shot_id)}" data-act="tr-line" data-id="${v.shot_id}"${dis("tr-" + v.shot_id)} title="AI draft of this line only, from the English above (save the English first)">Draft ${esc((S.data.languages[lang] || lang).split(" ")[0])}</button>` : ""}
        <span class="spacer"></span>
        <button class="btn small${busy("rm-" + v.shot_id)}" data-act="rm-line" data-id="${v.shot_id}"${dis("rm-" + v.shot_id)}>Remove line</button>
        ${sh.timeline === "memory" ? `<span class="faint" style="font-size:12px">Memory line: your real words, only you change them.</span>` : ""}
      </div></div>`;
  }).join("");
  const radio = Object.entries(S.data.radio_cut).map(([r, url]) => `<div class="field" style="flex:${r === "16:9" ? 2 : 1} 1 240px">
     <span class="label">${r}</span>${url ? `<video controls preload="metadata" src="${url}" style="width:100%;max-height:420px;background:#000;border-radius:8px"></video>`
       : `<div class="empty">Not built yet</div>`}</div>`).join("");
  return `${S.data.addis_language ? addisPanel() : ""}
  <div class="panel">
    <div class="panel-head"><h2>Language and voice</h2></div>
    <div class="row" style="align-items:flex-end">
      <label class="f">Narration spoken in<select id="lang">${langOpts(lang)}</select></label>
      <label class="f">Subtitles in<select id="sublang">${langOpts(S.data.subtitle_language)}</select></label>
      <button class="btn${busy("lang")}" data-act="save-lang"${dis("lang")}>Save language</button>
      <span class="spacer"></span>
      <label class="f">Voice<select id="voice">${S.data.voices.map((v) => `<option${v === ns.voice ? " selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="f" style="flex:1;min-width:240px">Delivery style<input type="text" id="style" value="${esc(ns.style)}"></label>
      <button class="btn${busy("voice")}" data-act="save-voice"${dis("voice")}>Save voice</button>
    </div>
    ${missing.length ? `<p class="note" style="color:var(--warn)">Write the ${esc(S.data.languages[lang] || lang)} words for ${missing.join(", ")} before voicing. The studio never translates your story itself.</p>` : ""}
    <p class="note">Gemini's free tier allows about 10 voice requests a day and 3 a minute; the studio waits when asked. Changing voice, style or language re-voices every line.</p>
  </div>
  <div class="panel">
    <div class="panel-head"><h2>Narration lines</h2>
      ${lang !== "en" ? `<button class="btn${busy("translate")}" data-act="translate"${dis("translate")} title="AI draft of the lines that have no ${esc(S.data.languages[lang] || lang)} yet; review before voicing">Draft ${esc(S.data.languages[lang] || lang)} translation</button>` : ""}
      <button class="btn primary${busy("gen")}" data-act="gen-missing"${dis("gen")}>Voice missing lines</button></div>
    <p class="note">Edit the words and the moment each line starts. Saving keeps the previous version in storyboard_history/. The music is always silent while a line plays.</p>
    ${lines}
  </div>
  ${addLinePanel(lang)}
  <div class="panel">
    <div class="panel-head"><h2>Radio cut</h2>
      <button class="btn${busy("subs")}" data-act="subs"${dis("subs")}>Build subtitles</button>
      <button class="btn primary${busy("radio")}" data-act="radio"${dis("radio")}>Build radio cut</button></div>
    <p class="note">The whole film's sound over black, with soft subtitles: judge the story by ear before any picture exists.</p>
    <div class="row" style="align-items:flex-start">${radio}</div>
    ${S.data.subtitles ? `<details><summary class="muted">Subtitles (SRT)</summary><pre class="code">${esc(S.data.subtitles)}</pre></details>` : ""}
  </div>`;
}

// ---------- scenes (direction A grid) ----------
function viewScenes() {
  const cards = S.data.shots.map((s) => `<button class="shot-card${s.id === S.sel ? " sel" : ""}" data-pick="${s.id}" aria-pressed="${s.id === S.sel}">
    <div class="frame ${s.timeline}"${s.keyframe_urls && s.keyframe_urls["16:9"] ? ` style="background:center/cover url('${s.keyframe_urls["16:9"]}')"` : ""}><span>${s.id}</span><span class="faint" style="font-size:10px">${s.method}</span></div>
    <div class="body"><span class="why">${esc(s.reason)}</span>
      <div class="row"><span class="mono faint" style="font-size:11px">${mmss(s.start_s)}–${mmss(s.start_s + s.duration_s)}</span>
      <span class="spacer"></span><span class="pill ${s.status}">${s.status}</span></div></div></button>`).join("");
  return `<div class="panel-head"><p class="note" style="margin:0">Each shot gets a 9:16 and a 16:9 keyframe, conditioned on its characters' images. Approved shots are kept. Moving shots arrive in step 9.</p>
    <span class="spacer"></span><button class="btn primary${busy("kf-all")}" data-act="gen-kf-all"${dis("kf-all")}>Generate missing keyframes</button>
    <button class="btn${busy("clip-all")}" data-act="render-clips"${dis("clip-all")}>Render clips</button>
    <button class="btn${busy("kg-wan-send")}" data-act="kaggle" data-job="wan" data-action="send"${dis("kg-wan-send")} title="Wan 2.2 image-to-video for the 5 WAN shots, on your Kaggle account's free GPU">Make Wan clips on Kaggle</button>
    <button class="btn${busy("kg-wan-check")}" data-act="kaggle" data-job="wan" data-action="check"${dis("kg-wan-check")}>Check Kaggle</button></div>
    <div class="grid">${cards}</div>`;
}

// ---------- music ----------
function viewMusic() {
  const m = S.data.music;
  const src = S.musicSource || "hf";
  const sourceTabs = [["hf", "Generate (Hugging Face)"], ["kaggle", "Generate (Kaggle GPU)"], ["import", "Import a licensed track"]]
    .map(([id, label]) => `<button data-act="music-source" data-src="${id}" class="${src === id ? "on" : ""}" aria-pressed="${src === id}">${label}</button>`).join("");
  const panels = {
    hf: `<p class="note">ACE-Step 1.5 on the official Hugging Face demo: about 10 seconds a track. Free daily GPU time is small
        (about one track a day without a token${m.hf_token ? "; your Hugging Face token is set, so you get more" : ". Add a free Hugging Face token in Setup for more"}).</p>
      <label class="f">Describe the music<textarea id="hf-prompt" rows="3">${esc(m.caption)}</textarea></label>
      <div class="row" style="align-items:flex-end">
        <label class="f">Length (s)<input type="text" inputmode="decimal" id="hf-dur" size="5" value="${S.data.duration}"></label>
        <label class="f">Seed<input type="text" inputmode="numeric" id="hf-seed" size="7" value="${7101 + m.tracks.filter((t) => t.source === "hf").length}"></label>
        <button class="btn primary${busy("hf")}" data-act="hf-gen"${dis("hf")}>Generate</button>
      </div>`,
    kaggle: `<div class="row"><button class="btn primary${busy("kg-music-send")}" data-act="kaggle" data-job="music" data-action="send"${dis("kg-music-send")}>Run on my Kaggle (free GPU)</button>
        <button class="btn${busy("kg-music-check")}" data-act="kaggle" data-job="music" data-action="check"${dis("kg-music-check")}>Check Kaggle</button>
        <span class="muted" style="font-size:12px">Uses your Kaggle key from Setup. Or do it by hand:</span></div>
      <ol class="note" style="margin:0;padding-left:18px;line-height:1.8">
        <li>On kaggle.com, import <span class="mono">notebooks/ace_step_music.ipynb</span> (File › Import notebook).</li>
        <li>Settings: accelerator <b>GPU T4</b>, internet <b>on</b>. Add your <span class="mono">storyboard.json</span> as a dataset.</li>
        <li>Run all (about 10 minutes the first time). Download <span class="mono">twenty_birr_music.zip</span>.</li>
        <li>Paste its path below and import. Three candidates appear in the library.</li></ol>
      <div class="row" style="align-items:flex-end">
        <label class="f" style="flex:1;min-width:300px">Downloaded zip or folder
          <input type="text" id="merge-path" placeholder="C:\\Users\\you\\Downloads\\twenty_birr_music.zip"></label>
        <button class="btn primary${busy("merge")}" data-act="merge"${dis("merge")}>Import from Kaggle</button>
        <button class="btn${busy("mockmusic")}" data-act="mock-music"${dis("mockmusic")}>Make placeholder beds</button></div>`,
    import: `<p class="note">Use a track you're allowed to use in a film: for example from the <b>YouTube Audio Library</b> (YouTube Studio › Audio Library, free tracks
        made for creators), Pixabay Music or Free Music Archive. The studio doesn't download audio from YouTube videos: that breaks YouTube's terms, and most music
        there isn't licensed for reuse. The credit you enter appears in the film's end card.</p>
      <div class="row" style="align-items:flex-end">
        <label class="f" style="flex:1;min-width:240px">Audio file<input type="file" id="imp-file" accept="audio/*,.flac,.wav,.mp3,.m4a,.ogg,.opus"></label>
        <label class="f" style="flex:1;min-width:180px">Title<input type="text" id="imp-title"></label>
        <label class="f" style="flex:1;min-width:180px">Artist / creator<input type="text" id="imp-artist"></label></div>
      <div class="row" style="align-items:flex-end">
        <label class="f" style="flex:2;min-width:240px">Link to the source<input type="text" id="imp-url" placeholder="https://"></label>
        <label class="f" style="flex:1;min-width:220px">Licence<select id="imp-license"><option value="">choose…</option>${Object.entries(m.licenses)
          .map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
        <label class="f" style="flex:1;min-width:180px">Note (licence details)<input type="text" id="imp-note"></label>
        <button class="btn primary${busy("imp")}" data-act="import-track"${dis("imp")}>Import</button></div>`,
  };
  const tracks = m.tracks.length ? m.tracks.map((t) => `<div class="panel track${m.chosen === t.id ? " chosen" : ""}" style="background:var(--card)">
      <div class="panel-head"><h2>${esc(t.label)}</h2>
        <span class="pill">${{ kaggle: "ACE-Step · Kaggle", hf: "ACE-Step · Hugging Face", import: "imported", mock: "placeholder" }[t.source]}</span>
        ${t.duration_s ? `<span class="muted mono" style="font-size:12px">${t.duration_s} s</span>` : ""}
        ${m.chosen === t.id ? `<span class="pill approved">in the film${m.start_at_s ? ` from ${m.start_at_s} s` : ""}</span>` : ""}</div>
      ${t.prompt ? `<p class="note" style="margin:0">“${esc(t.prompt)}”${t.seed ? ` · seed ${t.seed}` : ""}</p>` : ""}
      ${t.credit ? `<p class="note" style="margin:0">${esc(t.credit.title)} by ${esc(t.credit.artist)} · ${esc(t.credit.license_name)}${t.credit.url ? ` · <a href="${esc(t.credit.url)}" target="_blank" rel="noopener">source</a>` : ""}</p>` : ""}
      <audio controls preload="none" src="${t.url}" style="width:100%"></audio>
      <div class="row" style="align-items:flex-end">
        <label class="f inline">Start the track at <input type="text" inputmode="decimal" size="5" id="start-at-${t.id}" value="${m.chosen === t.id ? m.start_at_s : 0}"> s</label>
        <button class="btn small${m.chosen === t.id ? "" : " primary"}${busy("choose")}" data-act="choose" data-id="${t.id}"${dis("choose")}>${m.chosen === t.id ? "Update" : "Use in the film"}</button>
      </div></div>`).join("")
    : `<div class="empty">No tracks yet. Generate one, import one, or make placeholder beds.</div>`;
  return `
  <div class="panel">
    <div class="panel-head"><h2>Music</h2><span class="muted mono" style="font-size:12px">brief hash ${m.hash}</span></div>
    <p class="note">Always silent while narration plays (see the striped gaps on the Timeline). It plays in the spaces between lines and follows the cue levels.
      ${m.chosen ? `In the film: <b>${esc(m.chosen)}</b>${m.reason ? ` · <i>${esc(m.reason)}</i>` : ""}.` : "No track chosen yet."}</p>
  </div>
  <div class="panel">
    <div class="panel-head"><h2>Add a track</h2><div class="seg-ctl" role="group" aria-label="Source">${sourceTabs}</div></div>
    ${panels[src]}
  </div>
  <div class="panel"><div class="panel-head"><h2>Library</h2><span class="muted">${m.tracks.length} track(s)</span></div>
    <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(320px,1fr))">${tracks}</div></div>`;
}

// ---------- film: end card and credits ----------
// ---------- cut: versions, timing, vertical frame ----------
const CUT_DEFAULTS = { tempo: 1.0, lead: 0.5, tail: 0.7, min_still: 3.0, min_clip: "", end_card: "" };
const TIGHT_90 = { tempo: 1.25, lead: 0.3, tail: 0.25, min_still: 2.5, min_clip: 4.0, end_card: 6.0 };
function cutOpts() {
  const o = {};
  for (const k of Object.keys(CUT_DEFAULTS)) { const el = $("cut-" + k); o[k] = el ? el.value : (S.cutOpts || CUT_DEFAULTS)[k]; }
  return o;
}
function cutPanels() {
  const c = S.cut;
  if (!c) return `<div class="panel"><p class="muted">Loading the cut…</p></div>`;
  const over = c.duration > c.challenge_max;
  const versions = c.versions.map((v) => v.error
    ? `<tr><td>${esc(v.name)}</td><td colspan="4" class="muted">can't read: ${esc(v.error)}</td></tr>`
    : `<tr><td><b>${esc(v.name)}</b>${v.current ? ` <span class="pill">the film now</span>` : ""}</td>
        <td>${v.duration.toFixed(1)} s${v.duration > c.challenge_max ? ` <span class="muted">(over ${c.challenge_max})</span>` : ""}</td>
        <td>voice ${v.tempo.toFixed(2)}×</td>
        <td>${Object.entries(v.drafts).map(([r, u]) => u ? `<a href="${u}" target="_blank">${r} draft</a>` : `<span class="muted">${r}: no draft</span>`).join(" · ")}</td>
        <td style="white-space:nowrap"><button class="btn${busy("vd-" + v.name)}" data-act="version-draft" data-name="${esc(v.name)}"${dis("vd-" + v.name)} title="Quick 480p cut in both shapes (about 2 minutes)">Draft</button>
          <button class="btn primary${busy("vu-" + v.name)}" data-act="version-use" data-name="${esc(v.name)}"${dis("vu-" + v.name)}${v.current ? " disabled" : ""}>Use this</button></td></tr>`).join("");
  const o = S.cutOpts || CUT_DEFAULTS;
  const field = (k, label, title) => `<label class="f" title="${title}">${label}<input type="text" inputmode="decimal" size="5" id="cut-${k}" value="${o[k]}"></label>`;
  const prev = S.cutPreview;
  const table = prev ? `<p class="note">Proposed length <b>${prev.total.toFixed(1)} s</b>${prev.total > c.challenge_max ? ` (over the challenge's ${c.challenge_max} s)` : ""}.
      ${prev.estimated.length ? `Estimated (not voiced yet): ${prev.estimated.join(", ")}.` : "All lines measured from the real voice files."}</p>
    <div style="max-height:320px;overflow:auto"><table class="tbl"><thead><tr><th>shot</th><th>now</th><th>proposed</th><th>length</th><th>lines</th></tr></thead><tbody>
    ${prev.rows.map((r) => `<tr><td>${r.shot}</td><td>${r.old[0].toFixed(1)}–${r.old[1].toFixed(1)}</td><td>${r.new[0].toFixed(1)}–${r.new[1].toFixed(1)}</td>
      <td>${(r.new[1] - r.new[0]).toFixed(1)} s</td><td>${r.lines.map((l) => `${l.id} @${l.start.toFixed(1)} (${l.length.toFixed(1)} s)`).join(", ")}</td></tr>`).join("")}
    </tbody></table></div>
    <div class="row"><button class="btn primary${busy("cut-apply")}" data-act="cut-apply"${dis("cut-apply")}>Apply to the film</button>
      <input type="text" id="cut-name" placeholder="version name, e.g. 90s" size="14">
      <button class="btn${busy("cut-save")}" data-act="cut-save"${dis("cut-save")}>Save as a version</button></div>` : "";
  return `
  <div class="panel"><div class="panel-head"><h2>Versions</h2><span class="muted">the film now: ${c.duration.toFixed(1)} s${over ? ` · over the challenge's ${c.challenge_max} s` : ""}</span></div>
    <p class="note">Each version is a complete storyboard with its own timing. Make a quick draft to compare, then choose one to be the film.</p>
    ${versions ? `<table class="tbl"><tbody>${versions}</tbody></table>` : `<p class="muted">No versions yet. Save one below.</p>`}
    <div class="row"><input type="text" id="version-name" placeholder="name" size="14"><button class="btn${busy("vs")}" data-act="version-save"${dis("vs")}>Save the film now as a version</button></div></div>
  <div class="panel"><div class="panel-head"><h2>Timing</h2>
      <button class="btn" data-act="cut-preset" data-p="natural">Natural pace</button>
      <button class="btn" data-act="cut-preset" data-p="tight">Fit 90 s</button>
      <button class="btn primary${busy("cut-prev")}" data-act="cut-preview"${dis("cut-prev")}>Preview</button></div>
    <p class="note">Rebuilds every shot and line time from the real voice lengths: no line overlaps another, the silences stay silent, the picture follows the narration. Pace is applied to the voice files you already have, so it uses no voice requests.</p>
    <div class="row">${field("tempo", "voice pace ×", "1.0 natural; 1.25 = 25% faster")}${field("lead", "before a line (s)", "picture before each line starts")}${field("tail", "after a line (s)", "picture after each line ends")}
      ${field("min_still", "shortest still (s)", "a still is never shorter than this")}${field("min_clip", "shortest clip (s)", "empty: shots keep their designed length; a number lets them shrink to it")}${field("end_card", "end card (s)", "empty: unchanged")}</div>
    ${table}</div>
  <div class="panel"><div class="panel-head"><h2>Vertical film (9:16)</h2></div>
    <p class="note">How the tall version is made from the wide pictures (EXPERIMENTS E-14).</p>
    <div class="row">${c.vertical_modes.map((m) => `<button class="btn${m === c.vertical ? " primary" : ""}${busy("vert")}" data-act="vertical" data-m="${m}"${dis("vert")}>
      ${m === "fit_blur" ? "Whole picture + blurred fill" : "Centre crop"}</button>`).join("")}</div></div>`;
}

function viewFilm() {
  const lines = S.data.end_card.lines.map((l, i) => `<div class="row" style="align-items:flex-end">
      <label class="f" style="flex:3;min-width:260px">Line ${i + 1}${l.role ? ` · ${l.role}` : ""}<input type="text" id="ec-text-${i}" value="${esc(l.text)}"${l.role === "disclosure" ? " readonly title='Written by the studio so it stays true'" : ""}></label>
      <label class="f">from (s)<input type="text" inputmode="decimal" size="5" id="ec-start-${i}" value="${l.start_s}"></label>
      <label class="f">to (s)<input type="text" inputmode="decimal" size="5" id="ec-end-${i}" value="${l.end_s}"></label>
      <input type="hidden" id="ec-role-${i}" value="${l.role || ""}"></div>`).join("");
  const preview = S.data.end_card_preview.map((l) => `<p style="margin:0;${l.role === "message" ? "font:20px/1.4 var(--serif)" : "font-size:12px;color:var(--muted)"}">${esc(l.text)}</p>`).join("");
  return cutPanels() + `
  <div class="panel"><div class="panel-head"><h2>End card</h2>
      <button class="btn primary${busy("ec")}" data-act="save-endcard"${dis("ec")}>Save end card</button></div>
    <p class="note">Your closing words and when each appears. The AI disclosure is written by the studio from what the film really uses, and any music you imported is credited automatically.</p>
    ${lines}</div>
  <div class="panel"><div class="panel-head"><h2>Preview</h2><span class="muted">${mmss(S.data.shots[S.data.shots.length - 1].start_s)}–${mmss(S.data.duration)}</span></div>
    <div style="background:#000;border-radius:8px;padding:28px;display:flex;flex-direction:column;gap:12px;align-items:center;text-align:center">${preview}</div></div>
  <div class="panel"><div class="panel-head"><h2>The film</h2>
      <button class="btn${busy("film-all")}" data-act="film-all"${dis("film-all")} title="Narration, subtitles, keyframes, clips, music, then the edit">Run every stage</button>
      <button class="btn primary${busy("film")}" data-act="film"${dis("film")}>Build film</button></div>
    <p class="note">Both versions, graded, with dissolves, the music silent under every line, burned-in subtitles and loudness at −14 LUFS. Only what changed is rebuilt.</p>
    <div class="row" style="align-items:flex-start">${S.data.aspect_ratios_order.map((r) => S.data.films[r]
      ? `<figure style="margin:0;flex:${r === "16:9" ? 3 : 1};min-width:180px"><video controls preload="metadata" src="${S.data.films[r]}" style="width:100%;border-radius:8px;background:#000"></video>
         <figcaption class="muted" style="font-size:12px">${r} · <a href="${S.data.films[r]}" download>download</a></figcaption></figure>`
      : `<div class="empty" style="flex:1"><p>${r}: not built yet</p></div>`).join("")}</div></div>`;
}

// ---------- setup ----------
function viewSetup() {
  const modes = S.data.modes.map((m) => `<tr><td>${m.stage}</td><td class="muted">${esc(m.model)}</td>
    <td><div class="seg-ctl" role="group" aria-label="${m.stage} mode">${["mock", "real"].map((x) =>
      `<button data-act="mode" data-stage="${m.stage}" data-mode="${x}" class="${m.requested === x ? "on" : ""}" aria-pressed="${m.requested === x}">${x}</button>`).join("")}</div></td>
    <td class="muted" style="font-size:12px">${m.reason ? esc(m.reason.split(". Running")[0]) + " → running mock" : (m.mode === "real" ? "ready" : "")}</td></tr>`).join("");
  const keys = S.keys ? S.keys.map((k) => `<div class="panel" style="background:var(--card)">
      <div class="panel-head"><h2>${esc(k.title)}</h2><span class="muted">${esc(k.provider)}</span>
        ${k.test ? `<span class="pill ${k.test.ok ? "approved" : "needs_redo"}">${k.test.ok ? "working" : esc(k.test.message)}</span>` :
          k.env.length ? `<span class="pill ${k.env.every((e) => e.set) ? "approved" : ""}">${k.env.every((e) => e.set) ? "key set" : k.optional ? "optional" : "no key"}</span>` : ""}</div>
      <p class="note">${esc(k.used_for)}. <i>${esc(k.free_tier)}</i></p>
      <ol class="note" style="margin:0;padding-left:18px">${k.how_to.map((h) => `<li>${esc(h)}</li>`).join("")}</ol>
      <div class="row">${Object.entries(k.links).filter(([, u]) => u).map(([n, u]) =>
        `<a href="${esc(u)}" target="_blank" rel="noopener">${n.replace("_url", "").replace("signup", "Sign up").replace("key", "Get key").replace("docs", "Docs")}</a>`).join(" · ")}</div>
      ${k.env.length ? `<div class="row" style="align-items:flex-end">${k.env.map((e) =>
        `<label class="f" style="flex:1;min-width:200px">${esc(e.label)} (${e.name})${e.set ? " · saved" : ""}
          <input type="${e.secret ? "password" : "text"}" autocomplete="off" data-key="${k.category}" data-env="${e.name}" placeholder="${e.set ? "replace saved value" : "paste here"}"></label>`).join("")}
        <button class="btn primary${busy("key-" + k.category)}" data-act="save-key" data-cat="${k.category}"${dis("key-" + k.category)}>Test &amp; save</button></div>` : ""}
    </div>`).join("") : `<p class="muted">Loading providers…</p>`;
  return `
  <div class="panel"><div class="panel-head"><h2>Mock or real, per stage</h2></div>
    <p class="note">Real needs the matching key. Without it the stage runs in mock mode so the film still assembles.</p>
    <div class="table-wrap"><table><tbody>${modes}</tbody></table></div></div>
  <div class="panel"><div class="panel-head"><h2>Your keys</h2>
      <button class="btn${busy("keytest")}" data-act="test-keys"${dis("keytest")}>Test all saved keys</button></div>
    <p class="note">Keys are saved to your local <span class="mono">.env</span> only after a free test call accepts them. They are never shown again, logged or committed.</p>
    ${keys}</div>`;
}

// ---------- log ----------
function viewLog() {
  if (!S.log) return `<p class="muted">Loading…</p>`;
  const rows = S.log.map((d) => `<tr><td class="mono muted">${esc(d.ts.slice(11, 19))}</td><td>${esc(d.module)}</td><td>${esc(d.stage)}</td>
    <td class="mono">${esc(d.shot_id || "")}</td><td class="muted">${esc(d.model || "")}</td>
    <td><span class="pill ${d.status === "ok" ? "approved" : d.status === "retry" ? "generated" : "needs_redo"}">${esc(d.status)}</span></td>
    <td>${d.cache_hit ? "hit" : ""}</td><td class="mono">${d.latency_s}</td><td class="muted" style="font-size:12px">${esc((d.error || "").slice(0, 140))}</td></tr>`).join("");
  return `<div class="panel"><div class="panel-head"><h2>Last ${S.log.length} calls</h2><button class="btn small" data-act="reload-log">Refresh</button></div>
    <div class="table-wrap"><table><thead><tr><th>Time</th><th>Module</th><th>Stage</th><th>Item</th><th>Model</th><th>Status</th><th>Cache</th><th>Seconds</th><th>Error</th></tr></thead>
    <tbody>${rows}</tbody></table></div></div>`;
}

// ---------- actions ----------
const actions = {
  "gen-missing": () => run("gen", () => api("POST", "/api/narration/generate", { shot: null, force: false }),
    { done: (r) => `Narration: ${r.lines.filter((l) => !l.cache_hit).length} generated, ${r.lines.filter((l) => l.cache_hit).length} already there.${r.note ? "\n" + r.note : ""}` }),
  "regen-line": (el) => {
    const v = voiceFor(el.dataset.id);
    if (v.file && !confirm(`Regenerate ${el.dataset.id}? It uses one of today's voice requests.`)) return;
    return run("line-" + el.dataset.id, () => api("POST", "/api/narration/generate", { shot: el.dataset.id, force: !!v.file }), { done: `${el.dataset.id} voiced.` });
  },
  "save-voice": () => {
    const voice = $("voice").value, style = $("style").value;
    if (!confirm(`Switch to ${voice}? All ${S.data.voice.length} lines will need re-voicing (uses daily quota).`)) return;
    return run("voice", () => api("POST", "/api/narration/settings", { voice, style }), { done: (r) => r.message });
  },
  subs: () => run("subs", () => api("POST", "/api/subtitles"), { done: (r) => r.unchanged ? "Subtitles unchanged." : "Subtitles written." }),
  radio: () => run("radio", () => api("POST", "/api/radio-cut"), { done: (r) => "Radio cut built: " + r.files.map((f) => `${f.name} (${f.duration}s)`).join(", ") }),
  approve: (el) => run("st-" + el.dataset.id, () => api("POST", `/api/status/${el.dataset.id}/approve`), { done: (r) => r.message }),
  redo: (el) => run("st-" + el.dataset.id, () => api("POST", `/api/status/${el.dataset.id}/redo`), { done: (r) => r.message }),
  "gen-kf": (el) => {
    const s = shot(el.dataset.id);
    if (s.keyframes.length && !confirm(`Remake both keyframes for ${s.id}? It uses image quota.`)) return;
    return run("kf-" + s.id, () => api("POST", "/api/keyframes/generate", { shot: s.id, force: s.keyframes.length > 0 }), { done: (r) => r.message });
  },
  kaggle: (el) => {
    const { job, action } = el.dataset;
    if (action === "send" && !confirm(`Start the ${job === "wan" ? "Wan video" : "music"} notebook on your Kaggle account? It uses your free weekly GPU hours.`)) return;
    return run(`kg-${job}-${action}`, () => api("POST", `/api/kaggle/${job}/${action}`), { done: (r) => r.message });
  },
  translate: () => run("translate", () => api("POST", "/api/translate", { force: false }), { done: (r) => r.message }),
  "sp-ratio": (el) => { S.spRatio = el.dataset.r; spStop(); $("inspector").innerHTML = inspector(); },
  "crop-open": async (el) => {
    const id = el.dataset.id;
    const r = await run("crop-open", () => api("GET", `/api/keyframes/${id}/editor`));
    if (r) { S.crop = { shot: id, ratio: "16:9" }; cropLoad(r); render(); }
  },
  "crop-close": () => { S.crop = null; render(); },
  "crop-ratio": (el) => { S.crop.ratio = el.dataset.r; render(); },
  "crop-center": () => { const f = S.crop.frames[S.crop.ratio]; f.x = 0.5; f.y = 0.5; cropBoxStyle(); },
  "crop-apply": async () => {
    const C = S.crop, f = C.frames[C.ratio];
    const r = await run("crop-apply", () => api("POST", `/api/keyframes/${C.shot}/frame`, { ratio: C.ratio, x: f.x, y: f.y, scale: f.scale }),
      { done: (x) => x.message });
    if (r && S.crop) { cropLoad(r.editor); render(); }
  },
  "crop-use-generated": async () => {
    if (!confirm(`Stop using your image for ${S.crop.shot} and go back to the generated one?`)) return;
    const r = await run("crop-gen", () => api("POST", `/api/keyframes/${S.crop.shot}/use-generated`), { done: (x) => x.message });
    if (r && S.crop) { cropLoad(r.editor); render(); }
  },
  "tr-line": (el) => run("tr-" + el.dataset.id, () => api("POST", "/api/translate", { force: true, shot: el.dataset.id }), { done: (r) => r.message }),
  "rm-line": (el) => {
    if (!confirm(`Remove ${el.dataset.id}'s narration line? The old storyboard is kept in storyboard_history/.`)) return;
    return run("rm-" + el.dataset.id, () => api("POST", "/api/narration/remove", { shot: el.dataset.id }), { done: (r) => r.message });
  },
  "add-line": () => {
    const shotId = $("add-shot").value, text = $("add-text").value.trim();
    const startRaw = $("add-start").value.trim();
    const tr = $("add-tr") ? $("add-tr").value.trim() : "";
    if (!text) { toast("Write the English line first.", "err"); return; }
    return run("add-line", () => api("POST", "/api/narration/add", {
      shot: shotId, text, start_s: startRaw === "" ? null : parseFloat(startRaw), translation: tr || null }), { done: (r) => r.message });
  },
  "update-film": () => run("update", () => api("POST", "/api/film/assemble", { everything: true }), { done: (r) => r.message }),
  "addis-load": async () => {
    const r = await run("addis-load", () => api("GET", "/api/addis/voices"));
    if (r) { S.addis = r; S.addisPick = S.addisPick || r.current; S.addisTempo = S.addisTempo || r.tempo; render(); }
  },
  "addis-preview": async () => {
    const r = await run("addis-prev", () => api("GET", `/api/addis/preview/${S.addisPick}`));
    if (r) { S.addisPreview = { id: S.addisPick, url: r.url }; render(); }
  },
  "addis-try": async () => {
    const shotId = $("addis-line").value;
    const r = await run("addis-try", () => api("POST", "/api/narration/audition", { shot: shotId, voice_id: S.addisPick, tempo: S.addisTempo }),
      { done: (x) => `Try-out ready: ${shotId}, ${S.addisPick}, pace ${S.addisTempo.toFixed(2)} (${x.seconds} s).` });
    if (r) { S.addisTries = [{ shot: shotId, voice: S.addisPick, tempo: S.addisTempo, url: r.url, seconds: r.seconds }, ...(S.addisTries || [])].slice(0, 6); render(); }
  },
  "addis-save": () => {
    if (!confirm(`Use ${S.addisPick} at pace ${S.addisTempo.toFixed(2)} for every line? All lines will be re-voiced (a few cents of Addis AI credit).`)) return;
    return run("addis-save", () => api("POST", "/api/narration/addis-settings", { voice_id: S.addisPick, tempo: S.addisTempo }), { done: (r) => r.message });
  },
  film: () => run("film", () => api("POST", "/api/film/assemble", { everything: false }), { done: (r) => r.message }),
  "film-all": () => {
    if (!confirm("Run every stage? Missing narration lines and keyframes use your free daily quotas.")) return;
    return run("film-all", () => api("POST", "/api/film/assemble", { everything: true }), { done: (r) => r.message });
  },
  "render-clip": (el) => run("clip-" + el.dataset.id, () => api("POST", "/api/shots/render", { shot: el.dataset.id }), { done: (r) => r.message }),
  "render-clips": () => run("clip-all", () => api("POST", "/api/shots/render", { shot: null }), { done: (r) => r.message }),
  "gen-kf-all": () => run("kf-all", () => api("POST", "/api/keyframes/generate", { shot: null, force: false }), { done: (r) => r.message }),
  "gen-char": (el) => {
    if (!confirm(`Generate a new image for ${el.dataset.id}? It replaces the current reference (kept on disk) and uses image quota.`)) return;
    return run("gc-" + el.dataset.id, () => api("POST", `/api/characters/${el.dataset.id}/generate`), { done: (r) => r.message });
  },
  import: () => run("import", () => api("POST", "/api/characters/import"), { done: (r) => r.rows.map((x) => `${x.id}: ${x.message}`).join("\n") }),
  ask: async () => {
    const instruction = $("instruction").value;
    const r = await run("ask", () => api("POST", "/api/director/propose", { instruction }));
    if (r) { S.proposal = r; render(); }
  },
  "director-save": () => run("dsave", () => api("POST", "/api/director/save", { storyboard: S.proposal.proposed }),
    { done: (r) => `Saved.${r.backup ? " Previous version kept as " + r.backup : ""}` }).then(() => { S.proposal = null; render(); }),
  "director-discard": () => { S.proposal = null; render(); toast("Discarded. Nothing changed."); },
  mode: (el) => run("mode", () => api("POST", "/api/modes", { [el.dataset.stage]: el.dataset.mode }), { done: `${el.dataset.stage}: ${el.dataset.mode}` }),
  "save-key": (el) => {
    const cat = el.dataset.cat;
    const inputs = [...document.querySelectorAll(`input[data-key="${cat}"]`)];
    const values = Object.fromEntries(inputs.map((i) => [i.dataset.env, i.value]));
    inputs.forEach((i) => { i.value = ""; });           // never keep keys in the page
    return run("key-" + cat, () => api("POST", `/api/keys/${cat}`, values), { done: (r) => r.message }).then(loadKeys);
  },
  "test-keys": () => run("keytest", async () => { S.keys = await api("GET", "/api/keys?test=true"); }, { done: "Keys tested." }),
  "reload-log": () => loadLog(),
  "mock-music": () => run("mockmusic", () => api("POST", "/api/music/mock"), { done: (r) => r.message }),
  choose: (el) => {
    const id = el.dataset.id;
    const start_at_s = Number(($("start-at-" + id) || {}).value || 0);
    const reason = prompt(`Why this track${start_at_s ? ` (from ${start_at_s} s)` : ""}? It goes into EXPERIMENTS.md.`);
    if (!reason) return;
    return run("choose", () => api("POST", "/api/music/choose", { id, reason, start_at_s }), { done: (r) => r.message });
  },
  "music-source": (el) => { S.musicSource = el.dataset.src; render(); },
  "hf-gen": () => run("hf", () => api("POST", "/api/music/hf", { prompt: $("hf-prompt").value,
    duration_s: Number($("hf-dur").value), seed: Number($("hf-seed").value) }), { done: (r) => r.message }),
  "import-track": () => {
    const f = $("imp-file").files[0];
    if (!f) return toast("Choose an audio file first.", "err");
    const fd = new FormData();
    fd.append("file", f);
    for (const k of ["title", "artist", "url", "note"]) fd.append(k, $("imp-" + k).value);
    fd.append("license", $("imp-license").value);
    return run("imp", async () => {
      const res = await fetch("/api/music/import", { method: "POST", body: fd });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      return data;
    }, { done: (r) => r.message });
  },
  "save-lang": () => run("lang", () => api("POST", "/api/language", { language: $("lang").value, subtitle_language: $("sublang").value }),
    { done: (r) => r.message }),
  "save-line": (el) => {
    const id = el.dataset.id;
    const body = { shot: id, text: $("text-" + id).value, start_s: Number($("start-" + id).value) };
    const tr = $("tr-" + id);
    if (tr) { body.language = S.data.language; body.translation = tr.value; }
    return run("ln-" + id, () => api("POST", "/api/narration/line", body), { done: (r) => r.message });
  },
  "save-endcard": () => {
    const lines = S.data.end_card.lines.map((_, i) => ({ text: $("ec-text-" + i).value, start_s: Number($("ec-start-" + i).value),
      end_s: Number($("ec-end-" + i).value), role: $("ec-role-" + i).value || undefined }));
    return run("ec", () => api("POST", "/api/endcard", { lines }), { done: (r) => r.message });
  },
  "cut-preset": (el) => { S.cutOpts = el.dataset.p === "tight" ? { ...TIGHT_90 } : { ...CUT_DEFAULTS }; S.cutPreview = null; render(); },
  "cut-preview": () => { S.cutOpts = cutOpts(); return run("cut-prev", async () => { S.cutPreview = await api("POST", "/api/retime/preview", { opts: S.cutOpts }); }); },
  "cut-apply": () => {
    if (!confirm(`Apply this timing to the film (${S.cutPreview.total.toFixed(1)} s)? The old storyboard is kept in storyboard_history.`)) return;
    return run("cut-apply", async () => { const r = await api("POST", "/api/retime/apply", { opts: S.cutOpts }); S.cutPreview = null; await loadCut(); return r; }, { done: (r) => r.message });
  },
  "cut-save": () => {
    const name = $("cut-name").value.trim();
    if (!name) return toast("Give the version a name first.", "err");
    return run("cut-save", async () => { const r = await api("POST", "/api/retime/apply", { opts: S.cutOpts, save_as: name }); await loadCut(); return r; }, { done: (r) => r.message });
  },
  "version-save": () => {
    const name = $("version-name").value.trim();
    if (!name) return toast("Give the version a name first.", "err");
    return run("vs", async () => { const r = await api("POST", "/api/versions/save", { name }); await loadCut(); return r; }, { done: (r) => r.message });
  },
  "version-use": (el) => {
    if (!confirm(`Make '${el.dataset.name}' the film? The current storyboard is kept in storyboard_history.`)) return;
    return run("vu-" + el.dataset.name, async () => { const r = await api("POST", "/api/versions/use", { name: el.dataset.name }); await loadCut(); return r; }, { done: (r) => r.message });
  },
  "version-draft": (el) => run("vd-" + el.dataset.name, async () => { const r = await api("POST", "/api/versions/draft", { name: el.dataset.name }); await loadCut(); return r; }, { done: (r) => r.message }),
  vertical: (el) => run("vert", async () => { const r = await api("POST", "/api/film/vertical", { mode: el.dataset.m }); await loadCut(); return r; }, { done: (r) => r.message }),
  merge: () => {
    const path = $("merge-path").value;
    if (!path.trim()) return toast("Paste the path of the downloaded zip or folder first.", "err");
    return run("merge", () => api("POST", "/api/merge", { path }),
      { done: (r) => `Imported ${r.copied.length} file(s), ${r.skipped.length} already here, ${r.log_lines} log line(s).` });
  },
};
async function loadCut() { S.cut = await api("GET", "/api/cut"); render(); }
async function loadKeys() { S.keys = await api("GET", "/api/keys"); render(); }
async function loadLog() { S.log = await api("GET", "/api/log?n=80"); render(); }

document.addEventListener("click", (e) => {
  const pick = e.target.closest("[data-pick]");
  if (pick) { S.sel = pick.dataset.pick; render(); return; }
  const act = e.target.closest("[data-act]");
  if (act && actions[act.dataset.act] && !act.disabled) actions[act.dataset.act](act);
});

// Addis AI voice picker and pace slider keep their values in S (render() redraws the page)
document.addEventListener("change", (e) => {
  if (e.target.id === "addis-voice") { S.addisPick = e.target.value; S.addisPreview = null; render(); }
  if (e.target.id === "crop-file" && e.target.files[0]) cropUpload(e.target.files[0]);
});
document.addEventListener("input", (e) => {
  if (e.target.id === "crop-scale" && S.crop) {
    S.crop.frames[S.crop.ratio].scale = parseFloat(e.target.value);
    $("crop-scale-val").textContent = Math.round(S.crop.frames[S.crop.ratio].scale * 100) + "%";
    cropBoxStyle();
  }
  if (e.target.id === "addis-tempo") {
    S.addisTempo = parseFloat(e.target.value);
    const out = $("addis-tempo-val");
    if (out) out.textContent = S.addisTempo.toFixed(2);
  }
});

function route() {
  const r = location.hash.replace("#", "") || "timeline";
  S.route = ROUTES.some((x) => x.id === r) ? r : "timeline";
  if (S.route === "sound" && S.data && S.data.addis_language && !S.addis) actions["addis-load"]();
  if (S.route === "setup" && !S.keys) loadKeys();
  if (S.route === "log") loadLog();
  if (S.route === "film") loadCut();
  render();
}
window.addEventListener("hashchange", route);
refresh().then(route).catch((e) => { $("view").innerHTML = `<div class="empty"><h2>Couldn't load the studio</h2><p>${esc(e.message)}</p></div>`; });
