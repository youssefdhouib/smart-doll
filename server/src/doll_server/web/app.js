// Smart Doll parent app. Plain JavaScript, no libraries, no internet needed.
// Everything shown comes from the server's /api/v1. Text from the server is always put in with textContent, never as HTML.
"use strict";

const SUBJECTS = {
  math: { label: "Math", glyph: "+" },
  reading: { label: "Reading", glyph: "Aa" },
  science: { label: "Science", glyph: "✦" },
};
const view = document.getElementById("view");
const tabs = document.getElementById("tabs");
const pill = document.getElementById("doll-pill");
let timer = null;
// Put the screen's pieces in the page; lists of pieces are flattened.
const flat = (parts) => parts.flat(Infinity).filter((p) => p != null && p !== false);
const show = (...parts) => view.replaceChildren(...flat(parts));

// ---- small helpers ---------------------------------------------------------------------------

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}
function svg(markup) {
  const t = document.createElement("template");
  t.innerHTML = markup.trim();
  return t.content.firstChild;
}
const store = {
  get() { try { return localStorage.getItem("doll-token"); } catch { return null; } },
  set(v) { try { localStorage.setItem("doll-token", v); } catch { /* private mode: the phone just has to pair again next time */ } },
  clear() { try { localStorage.removeItem("doll-token"); } catch { /* nothing to clear */ } },
};
class Unauthorized extends Error {}

async function api(path, options = {}) {
  const token = store.get();
  const response = await fetch("/api/v1" + path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  if (response.status === 401 && path !== "/pair") { store.clear(); throw new Unauthorized(); }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) { const e = new Error(data.detail?.problems ? "Please fix this" : data.detail || "Something went wrong"); e.problems = data.detail?.problems; e.status = response.status; throw e; }
  return data;
}

function ago(iso) {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  return new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
}
const stars = (average) => {
  const full = Math.round((average ?? 0) * 5);
  return h("span", { class: "stars", "aria-label": `${full} of 5 stars` }, "★".repeat(full), h("span", { class: "off" }, "★".repeat(5 - full)));
};
const errorBox = (e) => h("div", { class: "error", role: "alert" }, e.message, e.problems ? h("ul", {}, e.problems.map((p) => h("li", {}, p))) : null);

// ---- the doll's face: its state is the status -----------------------------------------------------

function dollFace(online) {
  const eyes = online
    ? `<circle cx="38" cy="50" r="6.5" fill="#24244a"/><circle cx="62" cy="50" r="6.5" fill="#24244a"/><circle cx="36" cy="48" r="1.8" fill="#fff"/><circle cx="60" cy="48" r="1.8" fill="#fff"/>
       <path d="M42 66q8 7 16 0" fill="none" stroke="#24244a" stroke-width="3" stroke-linecap="round"/>`
    : `<path d="M31 51q7 6 14 0M55 51q7 6 14 0" fill="none" stroke="#24244a" stroke-width="3" stroke-linecap="round"/>
       <path d="M44 68h12" stroke="#24244a" stroke-width="3" stroke-linecap="round"/><text x="74" y="30" font-size="14" font-weight="800" fill="#62648a">z</text><text x="82" y="20" font-size="10" font-weight="800" fill="#62648a">z</text>`;
  return svg(`<svg class="doll" viewBox="0 0 100 100" role="img" aria-label="${online ? "The doll is awake" : "The doll is asleep"}">
    <circle cx="50" cy="52" r="38" fill="#ffdcc9"/>
    <path d="M14 46C14 18 34 10 50 10s36 8 36 36c-8-14-22-20-36-20s-28 6-36 20z" fill="#ee5f89"/>
    <circle cx="28" cy="22" r="9" fill="#f7b928"/><circle cx="28" cy="22" r="3" fill="#ee5f89"/>
    ${eyes}
    <ellipse cx="29" cy="62" rx="6" ry="4" fill="#ee5f89" opacity=".35"/><ellipse cx="71" cy="62" rx="6" ry="4" fill="#ee5f89" opacity=".35"/>
    <path d="M14 46C14 18 34 10 50 10s36 8 36 36" fill="none" stroke="#fff" stroke-width="2" stroke-dasharray="4 4" opacity=".7"/></svg>`);
}
const ICONS = {
  home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/></svg>',
  progress: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/></svg>',
  alerts: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 17V11a6 6 0 0112 0v6l2 2H4z"/><path d="M10 21h4"/></svg>',
  settings: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg>',
  more: '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>',
};
tabs.querySelectorAll("a").forEach((a) => a.prepend(svg(ICONS[a.getAttribute("href").slice(1)])));

// ---- reusable pieces ---------------------------------------------------------------------------------

function subjectPatch(s) {
  const meta = SUBJECTS[s.subject] || { label: s.subject, glyph: "?" };
  return h("section", { class: `patch subject ${s.subject}` },
    h("div", { class: "head" },
      h("div", { class: "badge", "aria-hidden": "true" }, meta.glyph),
      h("div", { style: "flex:1" }, h("h3", {}, meta.label), h("p", { class: "muted" }, s.answered ? `${s.answered} questions answered` : "Not played yet")),
      s.average_score != null ? stars(s.average_score) : null),
    h("div", { class: "stitches", role: "img", "aria-label": `Level ${s.level} of 5` }, [1, 2, 3, 4, 5].map((n) => h("i", { class: n <= s.level ? "on" : "" }))),
    h("p", { class: "muted" }, `Level ${s.level} of 5`));
}
function chart(values, max, label, cls = "") {
  const top = Math.max(max, ...values.map((v) => v.value), 1);
  return h("div", {},
    h("div", { class: `chart ${cls}`, role: "img", "aria-label": label }, values.map((v) => h("div", { class: v.value ? "" : "zero", style: `height:${Math.max(4, (v.value / top) * 100)}%`, title: v.title }))),
    h("div", { class: "axis" }, h("span", {}, values[0]?.day || ""), h("span", {}, values[values.length - 1]?.day || "")));
}
const shortDay = (iso) => new Date(iso + "T12:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });

// ---- screens -------------------------------------------------------------------------------------------

async function pair() {
  tabs.hidden = true; pill.hidden = true;
  const code = h("input", { class: "code-input", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "6", placeholder: "000000", "aria-label": "Pairing code" });
  const name = h("input", { type: "text", value: "My phone", maxlength: "40", "aria-label": "Name of this phone" });
  const message = h("div");
  const go = h("button", { class: "full" }, "Pair this phone");
  const token = h("input", { type: "password", placeholder: "Server token", autocomplete: "off" });
  go.addEventListener("click", async () => {
    go.disabled = true; message.replaceChildren();
    try { const r = await api("/pair", { method: "POST", body: { code: code.value.trim(), name: name.value } }); store.set(r.token); location.hash = "#home"; route(); }
    catch (e) { message.replaceChildren(h("div", { class: "error", role: "alert" }, e.status === 401 ? "That code is wrong or has expired. Check the server window for a new one." : e.message)); go.disabled = false; }
  });
  show(
    h("section", { class: "patch" }, h("div", { class: "hero" }, dollFace(true), h("div", {}, h("h1", {}, "Pair this phone"), h("p", { class: "muted" }, "See how your child is learning, and set the limits."))),
      h("label", {}, "Pairing code ", h("small", {}, "6 digits, shown in the server window when it starts")), code,
      h("label", {}, "Name for this phone"), name, h("div", { style: "height:14px" }), go, message),
    h("details", { class: "patch" }, h("summary", {}, "Use the server token instead"),
      h("p", { class: "muted" }, "The PARENT_TOKEN from the server's .env file."), token,
      h("div", { style: "height:10px" }), h("button", { class: "quiet full", onclick: async () => { store.set(token.value.trim()); try { await api("/overview"); location.hash = "#home"; route(); } catch { message.replaceChildren(h("div", { class: "error" }, "That token was not accepted.")); } } }, "Use token")));
}

async function home() {
  const o = await api("/overview");
  const online = o.doll.online;
  pill.hidden = false; pill.className = "pill " + (online ? "on" : "off");
  pill.replaceChildren(h("span", { class: "led" }), online ? "Awake" : "Asleep");
  const limit = o.today.limit_minutes, mins = o.today.minutes;
  const pct = limit ? Math.min(100, (mins / limit) * 100) : 0;
  const recent = o.alerts.latest && Date.now() - new Date(o.alerts.latest.at).getTime() < 3 * 86400000;
  document.getElementById("alert-dot").hidden = !recent;
  show(
    h("section", { class: "patch" }, h("div", { class: "hero" }, dollFace(online),
      h("div", {}, h("h1", {}, online ? `${o.child} is playing` : "The doll is asleep"),
        h("p", { class: "muted" }, online ? "Connected" + (o.doll.battery_percent != null ? ` · battery ${o.doll.battery_percent}%` : "") : `Last seen ${ago(o.doll.last_seen)}` + (o.doll.battery_percent != null ? ` · battery ${o.doll.battery_percent}%` : ""))))),
    recent ? h("a", { href: "#alerts", style: "text-decoration:none;color:inherit" }, h("section", { class: "patch alert" }, h("h3", {}, "Something to look at"), h("p", {}, o.alerts.latest.message), h("p", { class: "muted" }, ago(o.alerts.latest.at) + " · tap to see all"))) : null,
    h("section", { class: "patch" },
      h("div", { class: "row" }, h("div", {}, h("p", { class: "muted" }, "Time played today"), h("div", { class: "big" }, Math.round(mins), h("small", {}, limit ? ` / ${limit} min` : " min"))),
        h("div", { style: "text-align:right" }, h("p", { class: "muted" }, "Questions"), h("div", { class: "big" }, o.today.questions))),
      limit ? h("div", { class: "thread" + (pct >= 100 ? " full" : pct >= 80 ? " near" : ""), role: "img", "aria-label": `${Math.round(pct)} percent of the daily limit` }, h("span", { style: `width:${pct}%` })) : h("p", { class: "muted", style: "margin-top:8px" }, "No daily limit. You can set one in Settings.")),
    h("a", { href: "#debug", style: "text-decoration:none;color:inherit" },
      h("section", { class: "patch" },
        h("div", { class: "row" },
          h("div", {}, h("h3", {}, "Live Audio & Pipeline Debug"), h("p", { class: "muted" }, "Inspect mic recording, Whisper STT, LLM reply, Piper TTS, and ESP32 speaker output")),
          h("strong", { style: "font-size:1.3rem;color:var(--math)" }, "›")))),
    h("h2", {}, "Subjects"), o.subjects.map(subjectPatch));
}

async function progress() {
  const p = await api("/progress?days=14");
  const time = p.time_per_day.map((d) => ({ value: d.minutes, day: shortDay(d.day), title: `${shortDay(d.day)}: ${d.minutes} min` }));
  const byDay = Object.fromEntries(p.daily_results.map((d) => [d.day, d]));
  const score = p.time_per_day.map((d) => ({ value: byDay[d.day]?.average ?? 0, day: shortDay(d.day), title: byDay[d.day] ? `${shortDay(d.day)}: ${Math.round(byDay[d.day].average * 100)}%` : `${shortDay(d.day)}: no questions` }));
  const played = p.time_per_day.filter((d) => d.questions > 0).length;
  show(
    h("h1", { style: "margin-top:8px" }, "Progress"), h("p", { class: "muted" }, `Last 14 days · played on ${played} of them`),
    h("section", { class: "patch" }, h("h3", {}, "Minutes per day"), chart(time, 10, "Minutes played per day, last 14 days")),
    h("section", { class: "patch" }, h("h3", {}, "How well it went"), h("p", { class: "muted" }, "Taller is better. A question counts fully when right first time, half with a hint."),
      chart(score, 1, "Average score per day, last 14 days", "score")),
    h("h2", {}, "Where they are now"), p.subjects.map(subjectPatch));
}

// The child's voice for one alert. The phone's token must be sent, so the recording is fetched, then played from memory
// (nothing is saved on the phone).
function voice(id) {
  const box = h("div", { style: "margin:6px 0" });
  const button = h("button", { class: "quiet", onclick: async () => {
    button.disabled = true; button.textContent = "Loading…";
    try {
      const token = store.get();
      const response = await fetch(`/api/v1/alerts/${id}/audio`, { headers: token ? { Authorization: "Bearer " + token } : {} });
      if (!response.ok) throw new Error(response.status === 404 ? "The recording is no longer there." : "Could not load the recording.");
      const player = h("audio", { controls: true, autoplay: true, style: "width:100%" });
      player.src = URL.createObjectURL(await response.blob());
      box.replaceChildren(player);
    } catch (e) { box.replaceChildren(h("p", { class: "muted" }, e.message)); }
  } }, "▶ Hear what your child said");
  box.append(button);
  return box;
}

async function alerts() {
  const list = await api("/alerts?limit=200");
  document.getElementById("alert-dot").hidden = true;
  const when = (iso) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const remove = async (path, question) => { if (!confirm(question)) return; await api(path, { method: "DELETE" }); await alerts(); };
  const item = (a) => h("li", {},
    h("p", {}, h("strong", {}, a.message)),
    h("p", { class: "muted" }, when(a.at)),
    a.said ? [h("p", { class: "muted", style: "margin-top:8px" }, "Your child said"), h("div", { class: "dbg-quote" }, `“${a.said}”`)] : null,
    a.has_audio ? voice(a.id) : null,
    a.reply ? [h("p", { class: "muted" }, "The doll answered"), h("div", { class: "dbg-quote", style: "font-weight:400" }, `“${a.reply}”`)] : null,
    h("div", { style: "margin-top:8px;text-align:right" }, h("button", { class: "danger", onclick: () => remove("/alerts/" + a.id, "Delete this alert, the sentence and the recording?") }, "Delete")));
  show(h("h1", { style: "margin-top:8px" }, "Alerts"),
    h("p", { class: "muted" }, "When your child said something worth a conversation. Only these moments are kept (the sentence and the recording), never ordinary talk, and each is deleted after 30 days. The words come from speech recognition and can be wrong: listen, and talk with your child before drawing conclusions."),
    list.length ? [h("section", { class: "patch" }, h("ul", { class: "plain" }, list.map(item))),
      h("button", { class: "danger full", onclick: () => remove("/alerts", "Delete all alerts, their sentences and recordings?") }, "Delete all alerts")]
      : h("section", { class: "patch empty" }, dollFace(true), h("h3", {}, "Nothing to look at"), h("p", {}, "No worrying moments in the last 30 days.")));
}

async function settings() {
  const s = await api("/settings");
  const state = { subjects: new Set(s.subjects), weights: { ...s.weights }, limit: s.daily_limit_minutes };
  const message = h("div");
  const body = h("div");
  const draw = () => {
    const chosen = [...state.subjects];
    const total = chosen.reduce((a, k) => a + (state.weights[k] || 0), 0);
    body.replaceChildren(...flat([
      h("h2", {}, "What the doll asks"),
      h("div", { class: "chips" }, Object.entries(SUBJECTS).map(([k, m]) => h("label", { class: `chip ${k}` + (state.subjects.has(k) ? " on" : ""), style: "margin:0" },
        h("input", { type: "checkbox", checked: state.subjects.has(k), onchange: (e) => { e.target.checked ? state.subjects.add(k) : state.subjects.delete(k); draw(); } }), m.label))),
      h("h2", {}, "How often"), h("p", { class: "muted" }, "Slide to ask a subject more or less often."),
      Object.entries(SUBJECTS).filter(([k]) => state.subjects.has(k)).map(([k, m]) => h("div", { class: `patch subject ${k}`, style: "padding:12px 16px" },
        h("div", { class: "row" }, h("h3", {}, m.label), h("strong", {}, total ? Math.round(((state.weights[k] || 0) / total) * 100) + "%" : "0%")),
        h("input", { type: "range", min: "0", max: "100", value: String(state.weights[k] ?? 50), "aria-label": `How often ${m.label}`, oninput: (e) => { state.weights[k] = +e.target.value; draw(); } }))),
      h("h2", {}, "Time limit"),
      h("section", { class: "patch" },
        h("label", { class: "chip", style: "margin:0 0 12px" }, h("input", { type: "checkbox", checked: state.limit == null, onchange: (e) => { state.limit = e.target.checked ? null : 30; draw(); } }), "No daily limit"),
        state.limit != null ? h("div", {}, h("label", { for: "limit" }, "Minutes per day ", h("small", {}, "5 to 480")), h("input", { id: "limit", type: "number", min: "5", max: "480", value: String(state.limit), oninput: (e) => { state.limit = e.target.value === "" ? 5 : +e.target.value; } }),
          h("p", { class: "muted", style: "margin-top:8px" }, "The doll finishes the question it is asking, says goodbye, and rests until tomorrow.")) : null)]));
  };
  draw();
  const save = h("button", { class: "full" }, "Save changes");
  save.addEventListener("click", async () => {
    save.disabled = true; message.replaceChildren();
    try { await api("/settings", { method: "PUT", body: { subjects: Object.keys(SUBJECTS).filter((k) => state.subjects.has(k)), weights: state.weights, daily_limit_minutes: state.limit } }); message.replaceChildren(h("div", { class: "ok", role: "status" }, "Saved. The doll uses this from its next question.")); }
    catch (e) { message.replaceChildren(errorBox(e)); }
    save.disabled = false;
  });
  show(h("h1", { style: "margin-top:8px" }, "Settings"), body, h("div", { style: "height:16px" }), save, message);
}

async function more() {
  const link = (href, title, sub) => h("a", { href, style: "text-decoration:none;color:inherit" }, h("section", { class: "patch" }, h("h3", {}, title), h("p", { class: "muted" }, sub)));
  show(h("h1", { style: "margin-top:8px" }, "More"),
    link("#debug", "Live Pipeline Debug", "Play mic & TTS audio, view Whisper transcript, LLM reply, and ESP32 speaker playback"),
    link("#questions", "Questions", "See the question bank and add your own"),
    link("#phones", "Phones", "Phones that can open this app"),
    h("section", { class: "patch" }, h("h3", {}, "This phone"), h("p", { class: "muted" }, "Sign out here. You can pair again with a new code."),
      h("div", { style: "height:10px" }), h("button", { class: "quiet", onclick: () => { store.clear(); location.hash = "#pair"; route(); } }, "Sign out")));
}

async function questions() {
  let subject = "";
  const list = h("div"), message = h("div");
  const load = async () => {
    const items = await api("/questions" + (subject ? "?subject=" + subject : ""));
    list.replaceChildren(h("p", { class: "muted" }, `${items.length} questions`), h("section", { class: "patch" }, h("ul", { class: "plain" }, items.map((q) => h("li", {}, h("p", {}, q.text), h("p", { class: "muted" }, `${SUBJECTS[q.subject]?.label || q.subject} · level ${q.level} · answer: ${q.answers.join(" / ")}`))))));
  };
  const f = { subject: h("select", {}, Object.entries(SUBJECTS).map(([k, m]) => h("option", { value: k }, m.label))), level: h("select", {}, [1, 2, 3, 4, 5].map((n) => h("option", { value: n }, "Level " + n))),
    kind: h("select", {}, h("option", { value: "word" }, "A word or phrase"), h("option", { value: "number" }, "A number")), text: h("textarea", { maxlength: "200", placeholder: "What do cows drink?" }),
    answers: h("input", { type: "text", placeholder: "water" }), hint: h("input", { type: "text", placeholder: "It is clear and wet." }), explanation: h("input", { type: "text", placeholder: "Cows drink water." }) };
  const add = h("button", { class: "full" }, "Add question");
  add.addEventListener("click", async () => {
    add.disabled = true; message.replaceChildren();
    try {
      await api("/questions", { method: "POST", body: { subject: f.subject.value, level: +f.level.value, kind: f.kind.value, text: f.text.value, answers: f.answers.value.split(",").map((x) => x.trim()).filter(Boolean), hint: f.hint.value, explanation: f.explanation.value } });
      message.replaceChildren(h("div", { class: "ok", role: "status" }, "Added. The doll can ask it from now on.")); f.text.value = f.answers.value = f.hint.value = f.explanation.value = ""; await load();
    } catch (e) { message.replaceChildren(errorBox(e)); }
    add.disabled = false;
  });
  const filter = h("div", { class: "chips" }, [["", "All"], ...Object.entries(SUBJECTS).map(([k, m]) => [k, m.label])].map(([k, label]) => h("button", { class: "quiet", onclick: async () => { subject = k; await load(); } }, label)));
  show(h("p", {}, h("a", { href: "#more" }, "‹ More")), h("h1", {}, "Questions"), h("div", { style: "height:10px" }), filter, list,
    h("h2", {}, "Add a question"), h("section", { class: "patch" },
      h("label", {}, "Subject"), f.subject, h("label", {}, "Level ", h("small", {}, "1 easiest, 5 hardest")), f.level, h("label", {}, "Answer type"), f.kind,
      h("label", {}, "Question"), f.text, h("label", {}, "Accepted answers ", h("small", {}, "separate several with commas")), f.answers,
      h("label", {}, "Hint ", h("small", {}, "must not give the answer away")), f.hint, h("label", {}, "Explanation ", h("small", {}, "must contain the answer")), f.explanation,
      h("div", { style: "height:14px" }), add, message));
  await load();
}

async function phones() {
  const box = h("div"), message = h("div");
  const load = async () => {
    const items = await api("/devices");
    box.replaceChildren(items.length ? h("section", { class: "patch" }, h("ul", { class: "plain" }, items.map((d) => h("li", { class: "row" },
      h("div", {}, h("h3", {}, d.name), h("p", { class: "muted" }, `Paired ${ago(d.created_at)} · last used ${ago(d.last_seen_at)}`)),
      h("button", { class: "danger", onclick: async () => { await api("/devices/" + d.id, { method: "DELETE" }); await load(); } }, "Remove"))))) : h("section", { class: "patch empty" }, h("p", {}, "No paired phones yet. This phone signed in with the server token.")));
  };
  const make = h("button", { class: "full" }, "Show a pairing code");
  make.addEventListener("click", async () => {
    try { const r = await api("/pair/code", { method: "POST" }); message.replaceChildren(h("section", { class: "patch" }, h("p", { class: "muted" }, "Type this on the other phone within 10 minutes. It works once."), h("div", { class: "code-show" }, r.code))); }
    catch (e) { message.replaceChildren(errorBox(e)); }
  });
  show(h("p", {}, h("a", { href: "#more" }, "‹ More")), h("h1", {}, "Phones"), h("p", { class: "muted" }, "Removing a phone signs it out straight away."), box,
    h("h2", {}, "Pair another phone"), make, message);
  await load();
}

async function debug() {
  let paused = false;
  let off = false; // the server runs without DEBUG_TRACE
  let lastSig = "";
  let currentUrl = null;
  const statusBox = h("div");
  const msgBox = h("div");
  const playerBox = h("section", { class: "patch dbg-player", hidden: true });
  const turnsBox = h("div");
  const eventsBox = h("div");

  const playClip = async (turnId, kind, title) => {
    msgBox.replaceChildren();
    try {
      const token = store.get();
      const res = await fetch(`/api/v1/debug/audio/${turnId}/${kind}`, {
        headers: token ? { Authorization: "Bearer " + token } : {},
      });
      if (!res.ok) throw new Error("Audio clip expired or unavailable");
      const blob = await res.blob();
      if (currentUrl) URL.revokeObjectURL(currentUrl);
      currentUrl = URL.createObjectURL(blob);
      const audioEl = h("audio", { controls: true, autoplay: true, src: currentUrl });
      playerBox.hidden = false;
      playerBox.replaceChildren(
        h("div", { class: "row" },
          h("strong", {}, title),
          h("button", { class: "quiet mini", onclick: () => { audioEl.pause(); playerBox.hidden = true; } }, "Close")),
        audioEl);
    } catch (e) {
      msgBox.replaceChildren(errorBox(e));
    }
  };

  const renderTurn = (t) => {
    const inp = t.input || {};
    const wh = t.whisper || {};
    const lm = t.llm || {};
    const tt = t.tts || {};
    const spk = t.esp32;

    const micCls = inp.bytes === 0 ? "" : inp.level === "good" ? "ok" : inp.level === "silence" || inp.level === "empty" ? "bad" : "warn";
    const sttCls = t.mode === "ws" ? (wh.heard ? "ok" : "warn") : "";
    const llmCls = lm.reply_text ? "ok" : "warn";
    const ttsCls = tt.bytes > 0 && tt.peak > 100 ? "ok" : "bad";

    let spkCls = "warn";
    let spkSummary = "Waiting for ESP32 playback report (sent right after Red LED finishes)...";
    if (spk) {
      if (spk.rx_bytes === 0) {
        spkCls = "bad";
        spkSummary = "ESP32 received 0 bytes from server!";
      } else if (spk.i2s_errors > 0 || spk.played_bytes === 0) {
        spkCls = "bad";
        spkSummary = `ESP32 I2S playback error! played=${spk.played_bytes} B, i2s_errors=${spk.i2s_errors} (err=${spk.last_i2s_err})`;
      } else if (spk.rx_peak < 100) {
        spkCls = "warn";
        spkSummary = `ESP32 played ${spk.played_bytes} B, but signal peak was near-zero (${spk.rx_peak}).`;
      } else {
        spkCls = "ok";
        spkSummary = `ESP32 played ${spk.played_bytes}/${spk.rx_bytes} B to GPIO ${spk.gpio_dout} PDM TX (peak=${spk.rx_peak}, drops=${spk.ring_drops}, i2s_err=0). If still silent, check RC filter / PAM8403 / speaker wiring.`;
      }
    }

    const modeLabel = t.mode === "ws" ? "Voice Turn" : t.mode === "ws_open" ? "Lesson Opening" : "Speaker Test Beep";
    return h("section", { class: "patch" },
      h("div", { class: "row" },
        h("h3", {}, `Turn #${t.id} · ${modeLabel}`),
        h("span", { class: `dbg-tag ${t.status === "done" ? "ok" : t.status === "error" ? "bad" : "warn"}` }, t.status)),
      h("p", { class: "muted" }, new Date(t.at).toLocaleTimeString()),
      t.error ? h("div", { class: "error" }, "Error: " + t.error) : null,
      h("div", { class: "dbg-steps" },
        t.mode === "ws" ? h("div", { class: `dbg-step ${micCls}` },
          h("div", { class: "dbg-step-head" },
            h("strong", {}, "1. Mic Uplink (ESP32 → Server)"),
            h("span", { class: `dbg-tag ${micCls}` }, `${inp.level || "none"} · ${inp.duration_s ?? 0}s`)),
          h("p", { class: "dbg-meta" }, `bytes=${inp.bytes ?? 0} | rms=${inp.rms ?? 0} | peak=${inp.peak ?? 0}/32767`),
          t.has_input_audio ? h("div", { class: "dbg-actions" },
            h("button", { class: "quiet mini", onclick: () => playClip(t.id, "input", `Turn #${t.id} — Mic Recording Sent to Whisper`) }, "▶ Play My Voice")) : null) : null,

        t.mode === "ws" ? h("div", { class: `dbg-step ${sttCls}` },
          h("div", { class: "dbg-step-head" },
            h("strong", {}, "2. Whisper STT"),
            h("span", { class: `dbg-tag ${sttCls}` }, `${wh.stt_ms ?? 0} ms`)),
          h("div", { class: "dbg-quote" }, wh.transcript ? `“${wh.transcript}”` : "(nothing heard / silence)")) : null,

        h("div", { class: `dbg-step ${llmCls}` },
          h("div", { class: "dbg-step-head" },
            h("strong", {}, "3. Tutor / Qwen LLM Reply"),
            h("span", { class: `dbg-tag ${llmCls}` }, `${lm.llm_ms ?? 0} ms`)),
          h("div", { class: "dbg-quote" }, lm.reply_text ? `“${lm.reply_text}”` : "(no text)")),

        h("div", { class: `dbg-step ${ttsCls}` },
          h("div", { class: "dbg-step-head" },
            h("strong", {}, "4. Piper TTS → Wi-Fi Downlink"),
            h("span", { class: `dbg-tag ${ttsCls}` }, `${tt.duration_s ?? 0}s · ${tt.tts_ms ?? 0} ms`)),
          h("p", { class: "dbg-meta" }, `bytes=${tt.bytes ?? 0} | frames=${tt.ws_frames ?? 0} | rms=${tt.rms ?? 0} | peak=${tt.peak ?? 0} | ttfa=${tt.ttfa_ms ?? 0}ms`),
          t.has_reply_audio ? h("div", { class: "dbg-actions" },
            h("button", { class: "quiet mini", onclick: () => playClip(t.id, "reply", `Turn #${t.id} — Doll Audio Sent to ESP32`) }, "▶ Play Doll Reply")) : null),

        h("div", { class: `dbg-step ${spkCls}` },
          h("div", { class: "dbg-step-head" },
            h("strong", {}, "5. ESP32 Speaker Output"),
            h("span", { class: `dbg-tag ${spkCls}` }, spk ? `${spk.played_bytes} B · ${spk.play_ms} ms` : "pending")),
          h("p", { style: "margin:4px 0" }, spkSummary),
          spk ? h("p", { class: "dbg-meta" }, `rx=${spk.rx_bytes}B (${spk.rx_frames}f, peak=${spk.rx_peak}) | played=${spk.played_bytes}B | drops=${spk.ring_drops} | i2s_err=${spk.i2s_errors} | sr=${spk.sample_rate}Hz | gain=${spk.gain}`) : null)));
  };

  // ---- latency: where the time goes between your last word and the first sound -------------------------------
  const latencyBox = h("div");
  const median = (xs) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.floor((s.length - 1) / 2)] : 0; };
  const p95 = (xs) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.min(s.length - 1, Math.ceil(0.95 * s.length) - 1)] : 0; };
  const SEGMENTS = [
    ["wait", "Waiting for you to stop", "var(--star)", "Lower VAD_END_SILENCE_MS in .env (700 now). Too low and it cuts you off mid-sentence."],
    ["stt", "Whisper listens", "var(--math)", "Use hotwords (already on), or the smaller model (MODEL_PROFILE=small)."],
    ["llm", "AI thinks", "var(--reading)", "Set TUTOR_LLM_FEEDBACK=false for ready-made praise, or use the smaller Qwen."],
    ["tts", "Piper makes the voice", "var(--science)", "Use the low Piper voice (small profile). Shorter first sentences also help."],
  ];
  const segmentsOf = (t, endMs) => {
    const stt = t.whisper?.stt_ms || 0, llm = t.llm?.first_token_ms || 0, ttfa = t.tts?.ttfa_ms || 0;
    const tts = Math.max(0, ttfa - stt - llm);
    return { wait: endMs, stt, llm, tts, total: endMs + ttfa };
  };
  const renderLatency = (turns, endMs) => {
    const voice = turns.filter((t) => t.mode === "ws" && t.status === "done" && (t.tts?.ttfa_ms || 0) > 0);
    if (!voice.length) {
      latencyBox.replaceChildren(h("section", { class: "patch empty" }, h("h3", {}, "Latency"), h("p", {}, "Talk to the doll. The delay between your last word and the first sound shows here.")));
      return;
    }
    const rows = voice.map((t) => ({ t, s: segmentsOf(t, endMs) }));
    const totals = rows.map((r) => r.s.total);
    const last = rows[0].s;
    const verdict = (ms) => (ms <= 1500 ? "ok" : ms <= 2500 ? "warn" : "bad");
    const biggest = SEGMENTS.reduce((a, b) => (last[b[0]] > last[a[0]] ? b : a));
    const bar = (s) => h("div", { class: "lat-bar", role: "img", "aria-label": SEGMENTS.map((g) => `${g[1]} ${Math.round(s[g[0]])} ms`).join(", ") },
      SEGMENTS.map((g) => h("span", { style: `width:${(s[g[0]] / s.total) * 100}%;background:${g[2]}`, title: `${g[1]}: ${Math.round(s[g[0]])} ms` })));
    latencyBox.replaceChildren(h("section", { class: "patch" },
      h("div", { class: "row" }, h("h3", {}, "Latency: last word to first sound"), h("span", { class: `dbg-tag ${verdict(last.total)}` }, `${Math.round(last.total)} ms`)),
      h("p", { class: "muted" }, `Last turn. Median ${Math.round(median(totals))} ms, slowest 5% ${Math.round(p95(totals))} ms, over ${rows.length} turns. Under 1.5 s feels natural, over 2.5 s feels slow.`),
      bar(last),
      h("ul", { class: "lat-legend" }, SEGMENTS.map((g) => h("li", {}, h("i", { style: `background:${g[2]}` }), `${g[1]}: `, h("strong", {}, `${Math.round(last[g[0]])} ms`)))),
      h("p", { style: "margin-top:8px" }, h("strong", {}, "Biggest part: "), biggest[1], ". ", biggest[3]),
      h("p", { class: "muted", style: "margin-top:8px" }, "Not counted here: the Wi-Fi trip and the doll's speaker starting (measure those with the doll's own clock)."),
      h("div", { class: "lat-history", role: "img", "aria-label": "Total delay of the recent turns" },
        rows.slice(0, 12).reverse().map((r) => h("div", { class: verdict(r.s.total), style: `height:${Math.min(100, (r.s.total / 3500) * 100)}%`, title: `Turn #${r.t.id}: ${Math.round(r.s.total)} ms` })))));
  };

  const load = async (force = false) => {
    if (paused && !force) return;
    let data;
    try { data = await api("/debug/trace"); }
    catch (e) {
      if (e.status === 404) {
        show(h("p", {}, h("a", { href: "#more" }, "‹ More")), h("h1", {}, "Debug is off"),
          h("section", { class: "patch" }, h("p", {}, "This screen replays your voice and shows what the doll heard and said, so it is off by default: it keeps the last turns in memory."),
            h("p", { style: "margin-top:8px" }, "To switch it on (with your own voice, never a child's), restart the server with:"),
            h("pre", { class: "dbg-quote" }, "powershell -ExecutionPolicy Bypass -File server\\start-server.ps1 -DebugTrace")));
        off = true;
        return;
      }
      throw e;
    }
    renderLatency(data.turns, data.end_of_speech_ms ?? 700);
    const online = data.doll?.online;
    pill.hidden = false; pill.className = "pill " + (online ? "on" : "off");
    pill.replaceChildren(h("span", { class: "led" }), online ? "Awake" : "Asleep");

    const sig = JSON.stringify({ d: data.doll, e: data.esp32, t: data.turns, ev: data.events });
    if (!force && sig === lastSig) return;
    lastSig = sig;

    const spk = data.esp32;
    statusBox.replaceChildren(
      h("p", { class: "muted" },
        (online ? "Doll WebSocket: CONNECTED" : "Doll WebSocket: OFFLINE") +
        (data.doll?.battery_percent != null ? ` · battery ${data.doll.battery_percent}%` : "") +
        (spk ? ` · last ESP32 playback: ${spk.played_bytes}/${spk.rx_bytes} B (GPIO ${spk.gpio_dout}, i2s_err=${spk.i2s_errors})` : "")));

    turnsBox.replaceChildren(...(data.turns.length
      ? data.turns.map(renderTurn)
      : [h("section", { class: "patch empty" }, h("h3", {}, "No turns captured yet"), h("p", {}, "Say “Hey Jarvis” or tap “Send Test Beep” above to trace every step live."))]));

    eventsBox.replaceChildren(
      h("details", { class: "patch" },
        h("summary", {}, `Live WebSocket Events (${data.events.length})`),
        data.events.length
          ? h("ul", { class: "plain" }, data.events.map((ev) => h("li", {},
              h("span", { class: "dbg-tag" }, ev.kind), " ",
              h("span", {}, ev.message), " ",
              h("span", { class: "muted" }, new Date(ev.at).toLocaleTimeString()))))
          : h("p", { class: "muted" }, "No events yet.")));
  };

  const beepBtn = h("button", { class: "mini" }, "Send Test Beep to Speaker");
  beepBtn.addEventListener("click", async () => {
    beepBtn.disabled = true; msgBox.replaceChildren();
    try {
      const r = await api("/debug/beep", { method: "POST" });
      msgBox.replaceChildren(h("div", { class: "ok", role: "status" }, `Sent ${r.bytes} B (${r.frames} frames) 440→660→880 Hz chime to doll!`));
      await load(true);
    } catch (e) {
      msgBox.replaceChildren(errorBox(e));
    }
    beepBtn.disabled = false;
  });

  const pauseBtn = h("button", { class: "quiet mini" }, "Pause Refresh");
  pauseBtn.addEventListener("click", () => {
    paused = !paused;
    pauseBtn.textContent = paused ? "Resume Refresh" : "Pause Refresh";
  });

  const clearBtn = h("button", { class: "quiet mini" }, "Clear");
  clearBtn.addEventListener("click", async () => {
    await api("/debug/clear", { method: "POST" });
    lastSig = "";
    await load(true);
  });

  const gainVal = h("strong", {}, "35%");
  const gainSlider = h("input", {
    type: "range", min: "5", max: "100", step: "5", value: "35",
    "aria-label": "Speaker digital volume",
    oninput: (e) => { gainVal.textContent = e.target.value + "%"; },
    onchange: async (e) => {
      msgBox.replaceChildren();
      try {
        const r = await api("/debug/gain?percent=" + encodeURIComponent(e.target.value), { method: "POST" });
        msgBox.replaceChildren(h("div", { class: "ok", role: "status" }, `Speaker volume set to ${r.percent}% — lower it if voice clips/drowns, raise it if too quiet.`));
      } catch (err) {
        msgBox.replaceChildren(errorBox(err));
      }
    },
  });

  show(
    h("p", {}, h("a", { href: "#home" }, "‹ Home")),
    h("h1", {}, "Live Pipeline Debug"),
    h("p", { class: "muted" }, "RAM-only live diagnostics (never saved to database). Verify mic audio, Whisper STT, LLM reply, Piper TTS, and ESP32 speaker playback."),
    h("section", { class: "patch" },
      statusBox,
      h("div", { class: "row", style: "margin-top:8px" }, h("span", { class: "muted" }, "Speaker Volume (clean PAM8403 sweet spot: 20%–45%)"), gainVal),
      gainSlider,
      h("div", { class: "dbg-actions" }, beepBtn, pauseBtn, h("button", { class: "quiet mini", onclick: () => load(true) }, "Refresh"), clearBtn),
      msgBox),
    playerBox,
    latencyBox,
    turnsBox,
    eventsBox);

  await load(true);
  if (!off) timer = setInterval(() => { load(false).catch(() => {}); }, 2500);
}

// ---- routing ---------------------------------------------------------------------------------------------

const ROUTES = { home, progress, alerts, settings, more, questions, phones, debug, pair };
async function route() {
  clearInterval(timer);
  view.classList.remove("refreshing");
  const name = (location.hash || "#home").slice(1);
  if (!store.get() && name !== "pair") { location.hash = "#pair"; return; }
  const screen = ROUTES[name] || home;
  tabs.hidden = name === "pair";
  tabs.querySelectorAll("a").forEach((a) => a.classList.toggle("active", a.getAttribute("href") === "#" + (["questions", "phones", "debug"].includes(name) ? "more" : name)));
  try { await screen(); window.scrollTo(0, 0); if (name === "home") timer = setInterval(() => { view.classList.add("refreshing"); home().catch(() => {}); }, 15000); }
  catch (e) {
    if (e instanceof Unauthorized) { location.hash = "#pair"; return; }
    show(h("section", { class: "patch empty" }, h("h3", {}, "Can't reach the server"), h("p", {}, "Check that the phone is on the same Wi-Fi as the computer, then try again."), h("div", { style: "height:10px" }), h("button", { onclick: route }, "Try again")));
  }
}
addEventListener("hashchange", route);
route();
// Lets the browser offer "Install app". It only works on https or localhost; on a plain-http home address it is skipped quietly.
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("sw.js").catch(() => {});
