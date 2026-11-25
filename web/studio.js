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
const voiceFor = (id) => S.data.voice.find((v) => v.shot_id === id);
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
    music: ["step 7", ""], scenes: [`${p.keyframes}/${p.needKf}`, ""], film: ["step 10", ""], setup: ["", ""], log: ["", ""],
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
  if (showInspector) $("inspector").innerHTML = inspector();
  $("dock").style.display = S.route === "timeline" || S.route === "setup" || S.route === "log" ? "none" : "";
  if ($("dock").style.display !== "none") $("dock").innerHTML = dockTimeline();
}

function renderTopbar() {
  const title = (ROUTES.find((r) => r.id === S.route) || ROUTES[0]).name;
  const p = progress();
  const meta = {
    timeline: `${S.data.duration} s · ${S.data.shots.length} shots · ${p.voiceReady} of ${p.voiceTotal} voice lines`,
    sound: `voice ${S.data.narration_settings.voice} · ${S.data.language.toUpperCase()} narration, ${S.data.subtitle_language.toUpperCase()} subtitles`,
    scenes: `${p.keyframes} of ${p.needKf} keyframes · ${p.clips} of ${S.data.shots.length} clips`,
  }[S.route] || "";
  const chips = S.data.modes.filter((m) => ["director", "narration", "keyframes", "motion"].includes(m.stage)).map((m) =>
    `<span class="chip ${m.reason ? "fallback" : m.mode}" title="${esc(m.reason || m.model)}">${m.stage} <b>${m.reason ? "mock*" : m.mode}</b></span>`).join("");
  $("topbar").innerHTML = `<h1>${title}</h1><span class="meta">${esc(meta)}</span><span class="spacer"></span>${chips}
    <button class="btn${busy("radio")}" data-act="radio"${dis("radio")}>Build radio cut</button>
    <button class="btn primary" disabled title="Arrives in step 10">Assemble film</button>`;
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
    const s = shot(v.shot_id);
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
      <span class="track-name">Music</span><div class="lane music">${musicSegments(total).map((g) =>
        `<span class="seg music-seg" style="flex:${g.dur} 1 0;height:${g.h}px" title="${esc(g.label)}"></span>`).join("")}</div>
      <span class="track-name">Subtitles</span><div class="lane subs">${voiceSegments(total).map((g) =>
        `<span class="seg ${g.cls.startsWith("ready") ? "sub-seg" : ""}" style="flex:${g.dur} 1 0"></span>`).join("")}</div>
    </div></div>
    <div class="legend">
      <span><i style="background:var(--present)"></i>Present day</span><span><i style="background:var(--memory)"></i>Memory</span>
      <span><i style="background:var(--present)"></i>Voice ready</span><span><i style="border:1px dashed var(--faint)"></i>Voice waiting</span>
      <span><i style="background:var(--bad)"></i>Line overruns the next</span><span><i style="background:#5E6C82"></i>Music level (placeholder until step 7)</span>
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
function inspector() {
  const s = shot(S.sel);
  const v = voiceFor(s.id);
  const kf = s.keyframes.length ? `<span class="pill approved">keyframe ${s.keyframes.join(" + ")}</span>` : "";
  const refs = s.references.length ? s.references.map((r) => {
    const c = charById(r);
    return `<span class="avatar" title="${esc(c ? c.label : r)}">${c && c.url ? `<img src="${c.url}" alt="${esc(r)}">` : esc(r)}</span>`;
  }).join("") : `<span class="muted">No characters</span>`;
  return `
    <div class="insp-title"><h2>${s.id}</h2><span class="muted">${mmss(s.start_s)}–${mmss(s.start_s + s.duration_s)} · ${s.method}</span></div>
    <div class="row"><span class="pill ${s.timeline}">${s.timeline.replace("_", " ")}</span><span class="pill ${s.status}">${s.status}</span>${kf}</div>
    <div class="insp-frame frame ${s.timeline}">${s.keyframes.length ? "" : "No keyframe yet (step 8)"}</div>
    <div class="field"><span class="label">Why this shot</span><span class="value">${esc(s.reason)}</span></div>
    <div class="field"><span class="label">Narration</span>${v ? `<span class="narr">${esc(v.text)}</span>
      ${v.file ? `<audio controls preload="none" src="${v.url}" style="width:100%"></audio>` : `<span class="muted">Not voiced yet</span>`}`
      : `<span class="muted">None on this shot</span>`}</div>
    <div class="field"><span class="label">Characters</span><div class="avatars">${refs}</div></div>
    ${s.keyframe_prompt ? `<div class="field"><span class="label">Picture prompt</span><span class="prompt">${esc(s.keyframe_prompt)}</span></div>` : ""}
    <div class="field"><span class="label">Camera</span><span class="prompt">${esc(s.camera)}</span></div>
    <div class="row" style="margin-top:auto">
      <button class="btn primary" disabled title="Arrives in step 8">Make keyframe</button>
      <button class="btn${busy("st-" + s.id)}" data-act="approve" data-id="${s.id}"${dis("st-" + s.id)}>Approve</button>
      <button class="btn${busy("st-" + s.id)}" data-act="redo" data-id="${s.id}"${dis("st-" + s.id)}>Redo</button>
    </div>`;
}

// ---------- story ----------
function viewStory() {
  const rows = S.data.shots.map((s) => `<tr class="clickable${s.id === S.sel ? " sel" : ""}" data-pick="${s.id}">
    <td class="mono">${s.id}</td><td class="mono muted">${mmss(s.start_s)}–${mmss(s.start_s + s.duration_s)}</td>
    <td><span class="pill ${s.timeline}">${s.timeline.replace("_", " ")}</span></td><td>${s.method}</td>
    <td>${esc(s.reason)}</td><td class="muted">${esc(s.narration ? s.narration.text : "")}</td>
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
function viewSound() {
  const ns = S.data.narration_settings;
  const lines = S.data.voice.map((v) => `<tr>
    <td class="mono">${v.shot_id}</td><td class="mono muted">${mmss(v.start_s)}</td>
    <td>${v.duration_s ? `${v.duration_s.toFixed(1)} s` : "–"}${v.overruns_s ? ` <span class="pill needs_redo">+${v.overruns_s}s overrun</span>` : ""}</td>
    <td style="font-family:var(--serif);font-size:15px">${esc(v.text)}</td>
    <td>${v.file ? `<audio controls preload="none" src="${v.url}" style="height:30px;width:200px"></audio>` : `<span class="pill">waiting</span>`}</td>
    <td><button class="btn small${busy("line-" + v.shot_id)}" data-act="regen-line" data-id="${v.shot_id}"${dis("line-" + v.shot_id)}>${v.file ? "Regenerate" : "Generate"}</button></td></tr>`).join("");
  const radio = Object.entries(S.data.radio_cut).map(([r, url]) => `<div class="field" style="flex:${r === "16:9" ? 2 : 1} 1 240px">
     <span class="label">${r}</span>${url ? `<video controls preload="metadata" src="${url}" style="width:100%;max-height:420px;background:#000;border-radius:8px"></video>`
       : `<div class="empty">Not built yet</div>`}</div>`).join("");
  return `
  <div class="panel">
    <div class="panel-head"><h2>Voice</h2></div>
    <div class="row" style="align-items:flex-end">
      <label class="f">Voice<select id="voice">${S.data.voices.map((v) => `<option${v === ns.voice ? " selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="f" style="flex:1;min-width:260px">Delivery style<input type="text" id="style" value="${esc(ns.style)}"></label>
      <button class="btn${busy("voice")}" data-act="save-voice"${dis("voice")}>Save voice</button>
    </div>
    <p class="note">Changing the voice or style re-voices all ${S.data.voice.length} lines. Gemini's free tier allows about 10 voice requests a day and 3 a minute; the studio waits when asked.</p>
  </div>
  <div class="panel">
    <div class="panel-head"><h2>Narration</h2>
      <button class="btn primary${busy("gen")}" data-act="gen-missing"${dis("gen")}>Generate missing lines</button></div>
    <div class="table-wrap"><table><thead><tr><th>Shot</th><th>At</th><th>Length</th><th>Line</th><th>Listen</th><th></th></tr></thead><tbody>${lines}</tbody></table></div>
  </div>
  <div class="panel">
    <div class="panel-head"><h2>Radio cut</h2>
      <button class="btn${busy("subs")}" data-act="subs"${dis("subs")}>Build subtitles</button>
      <button class="btn primary${busy("radio")}" data-act="radio"${dis("radio")}>Build radio cut</button></div>
    <p class="note">The whole film's sound over black, with soft subtitles. Judge the story by ear before any picture exists.</p>
    <div class="row" style="align-items:flex-start">${radio}</div>
    ${S.data.subtitles ? `<details><summary class="muted">Subtitles (SRT)</summary><pre class="code">${esc(S.data.subtitles)}</pre></details>` : ""}
  </div>`;
}

// ---------- scenes (direction A grid) ----------
function viewScenes() {
  const cards = S.data.shots.map((s) => `<button class="shot-card${s.id === S.sel ? " sel" : ""}" data-pick="${s.id}" aria-pressed="${s.id === S.sel}">
    <div class="frame ${s.timeline}"><span>${s.id}</span><span class="faint" style="font-size:10px">${s.method}</span></div>
    <div class="body"><span class="why">${esc(s.reason)}</span>
      <div class="row"><span class="mono faint" style="font-size:11px">${mmss(s.start_s)}–${mmss(s.start_s + s.duration_s)}</span>
      <span class="spacer"></span><span class="pill ${s.status}">${s.status}</span></div></div></button>`).join("");
  return `<div class="panel-head"><p class="note" style="margin:0">Keyframes (both 9:16 and 16:9) and moving shots arrive in steps 8 and 9. You can already approve or redo shots.</p>
    <span class="spacer"></span><button class="btn" disabled title="Arrives in step 8">Generate all keyframes</button></div>
    <div class="grid">${cards}</div>`;
}

// ---------- coming soon ----------
const viewMusic = () => `<div class="empty"><h2>Music arrives in step 7</h2>
  <p>An ACE-Step notebook on Kaggle makes three instrumental candidates from the music cues: sparse piano, soft strings, a quiet krar texture, about 64 BPM.
  You'll listen to them here and choose one. The timeline already shows where the music rises and falls.</p></div>`;
const viewFilm = () => `<div class="empty"><h2>The film arrives in step 10</h2>
  <p>Assemble both versions (9:16 and 16:9) with grades, transitions, ducking, burned-in subtitles and loudness at −14 LUFS, then play them here.
  Until then, the radio cut on the Sound page is the whole film by ear.</p></div>`;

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
};
async function loadKeys() { S.keys = await api("GET", "/api/keys"); render(); }
async function loadLog() { S.log = await api("GET", "/api/log?n=80"); render(); }

document.addEventListener("click", (e) => {
  const pick = e.target.closest("[data-pick]");
  if (pick) { S.sel = pick.dataset.pick; render(); return; }
  const act = e.target.closest("[data-act]");
  if (act && actions[act.dataset.act] && !act.disabled) actions[act.dataset.act](act);
});

function route() {
  const r = location.hash.replace("#", "") || "timeline";
  S.route = ROUTES.some((x) => x.id === r) ? r : "timeline";
  if (S.route === "setup" && !S.keys) loadKeys();
  if (S.route === "log") loadLog();
  render();
}
window.addEventListener("hashchange", route);
refresh().then(route).catch((e) => { $("view").innerHTML = `<div class="empty"><h2>Couldn't load the studio</h2><p>${esc(e.message)}</p></div>`; });
