// Smart Doll parent app. Plain JavaScript, no libraries, no internet needed.
// Everything shown comes from the server's /api/v1. Text from the server is always put in with textContent, never as HTML.
"use strict";

const view = document.getElementById("view");
const tabs = document.getElementById("tabs");
const pill = document.getElementById("doll-pill");
const brand = document.getElementById("brand-name");
const net = document.getElementById("net");
let timer = null;
let child = "your child"; // the first name from the profile, once the server has said it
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
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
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
class Offline extends Error {}
class Stale extends Error {} // the answer came back after the parent had already gone to another screen
let nav = 0; // goes up at every screen change: a screen still loading for an older one must not draw itself

function netBanner(down) {
  net.hidden = !down;
}
// Go to a screen: setting the hash runs route() once; same hash = show it again.
function go(hash) {
  if (location.hash === hash) route(); else location.hash = hash;
}
async function call(path, options = {}) {
  const token = store.get();
  const started = nav;
  let response;
  try {
    response = await fetch("/api/v1" + path, {
      method: options.method || "GET",
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
  } catch { netBanner(true); throw new Offline(); }
  netBanner(false);
  if (response.status === 401 && path !== "/pair") { store.clear(); throw new Unauthorized(); }
  if (started !== nav && (options.method || "GET") === "GET") throw new Stale(); // data for a screen that is gone
  return response;
}
async function api(path, options = {}) {
  const response = await call(path, options);
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const e = new Error(data.detail?.problems ? "Please fix this:" : (typeof data.detail === "string" ? data.detail : "Something went wrong on the server."));
    e.problems = data.detail?.problems; e.status = response.status; throw e;
  }
  return data;
}
// Audio (the alert recording, the doll's voice): fetched with the phone's token, played from memory, never saved.
async function audioFrom(path, options = {}) {
  const response = await call(path, options);
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(response.status === 404 ? "The recording is no longer there."
      : response.status === 503 ? "The doll's voice is not loaded on the server." : data.detail?.problems?.[0] || "Could not play it.");
  }
  return response.blob();
}
let playing = null;
async function play(blob) {
  if (playing) { playing.pause(); URL.revokeObjectURL(playing.src); }
  playing = new Audio(URL.createObjectURL(blob));
  await playing.play();
}
const speak = (text) => audioFrom("/speak", { method: "POST", body: { text } });
function hearButton(label, getAudio, cls = "quiet", aria = null) {
  const b = h("button", { class: cls, type: "button", "aria-label": aria || label }, icon("play"), label);
  b.addEventListener("click", async () => {
    b.disabled = true;
    try { await play(await getAudio()); } catch (e) { toast(e instanceof Offline ? "Can't reach the doll's computer." : e.message); }
    b.disabled = false;
  });
  return b;
}
function toast(text) {
  document.querySelector(".toast")?.remove();
  const t = h("div", { class: "toast", role: "status" }, text);
  document.body.append(t);
  setTimeout(() => t.remove(), 4000);
}

function ago(iso) {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  return new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
}
const when = (iso) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const shortDay = (iso) => new Date(iso + "T12:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
const clip = (text, n) => (text.length > n ? text.slice(0, n - 1).trimEnd() + "…" : text);
const pct = (x) => Math.round((x ?? 0) * 100) + "%";
const poss = (name) => (name === "your child" ? "Your child's" : name + (/s$/i.test(name) ? "'" : "'s"));
const errorBox = (e) => h("div", { class: "error", role: "alert" }, e.message, e.problems ? h("ul", {}, e.problems.map((p) => h("li", {}, p))) : null);
const startLevel = (age) => (age == null ? 2 : age <= 6 ? 1 : age <= 8 ? 2 : 3); // same rule as the server (tutor/profile.py)

function setChild(name) {
  child = name || "your child";
  brand.textContent = name ? `${poss(name)} doll` : "Smart Doll";
  document.title = brand.textContent;
}
function setPill(online) {
  pill.hidden = false; pill.className = "pill " + (online ? "on" : "off");
  pill.replaceChildren(h("span", { class: "led" }), online ? "Awake" : "Asleep");
}

// ---- pictures: the doll's face is the status; line icons for the rest ---------------------------------

function dollFace(online, label) {
  const eyes = online
    ? `<circle cx="38" cy="50" r="6.5" fill="#1e1b3a"/><circle cx="62" cy="50" r="6.5" fill="#1e1b3a"/><circle cx="36" cy="48" r="1.8" fill="#fff"/><circle cx="60" cy="48" r="1.8" fill="#fff"/>
       <path d="M42 66q8 7 16 0" fill="none" stroke="#1e1b3a" stroke-width="3" stroke-linecap="round"/>`
    : `<path d="M31 51q7 6 14 0M55 51q7 6 14 0" fill="none" stroke="#1e1b3a" stroke-width="3" stroke-linecap="round"/>
       <path d="M44 68h12" stroke="#1e1b3a" stroke-width="3" stroke-linecap="round"/><text x="74" y="30" font-size="14" font-weight="800" fill="#8a86b0">z</text><text x="82" y="20" font-size="10" font-weight="800" fill="#8a86b0">z</text>`;
  const name = label || (online ? "The doll is awake" : "The doll is asleep");
  return svg(`<svg class="doll" viewBox="0 0 100 100" role="img" aria-label="${name}">
    <circle cx="50" cy="52" r="38" fill="#ffdcc9"/>
    <path d="M14 46C14 18 34 10 50 10s36 8 36 36c-8-14-22-20-36-20s-28 6-36 20z" fill="#d63f73"/>
    <circle cx="28" cy="22" r="9" fill="#f2a900"/><circle cx="28" cy="22" r="3" fill="#d63f73"/>
    ${eyes}
    <ellipse cx="29" cy="62" rx="6" ry="4" fill="#d63f73" opacity=".3"/><ellipse cx="71" cy="62" rx="6" ry="4" fill="#d63f73" opacity=".3"/></svg>`);
}
const PATHS = {
  home: '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/>',
  progress: '<path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/>',
  alerts: '<path d="M6 17V11a6 6 0 0112 0v6l2 2H4z"/><path d="M10 21h4"/>',
  doll: '<circle cx="12" cy="12" r="9"/><path d="M9 10h.01M15 10h.01M9 14.5c1.6 1.4 4.4 1.4 6 0"/>',
  settings: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16v4z"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  send: '<path d="M4 12l16-8-6 16-2.5-6.5z"/>',
  restart: '<path d="M4 4v6h6"/><path d="M5 15a8 8 0 102-9.5L4 10"/>',
  math: '<path d="M7 4v6M4 7h6M14 7h6M4.5 15.5l5 5M9.5 15.5l-5 5M14 16h6M14 20h6"/>',
  reading: '<path d="M12 6.5C10 5 7 4.5 3.5 4.5v14c3.5 0 6.5.5 8.5 2 2-1.5 5-2 8.5-2v-14c-3.5 0-6.5.5-8.5 2z"/><path d="M12 6.5V20"/>',
  science: '<path d="M9 3h6M10 3v6l-5.5 9.5A1.7 1.7 0 006 21h12a1.7 1.7 0 001.5-2.5L14 9V3"/><path d="M7 15h10"/>',
  serious: '<path d="M12 20.5s-7.5-4.6-7.5-10.3A4.2 4.2 0 0112 7.6a4.2 4.2 0 017.5 2.6c0 5.7-7.5 10.3-7.5 10.3z"/>',
  stranger: '<circle cx="10" cy="8" r="3.5"/><path d="M3.5 20c0-3.8 2.9-6.3 6.5-6.3 1.4 0 2.6.4 3.6 1"/><path d="M17 14.5a2 2 0 113 1.7c-.7.4-1 .8-1 1.5M19 20.5h.01"/>',
  bullying: '<circle cx="8" cy="8" r="3"/><circle cx="17" cy="9" r="2.5"/><path d="M2.5 20c0-3.3 2.4-5.5 5.5-5.5s5.5 2.2 5.5 5.5M14.5 14.8c.8-.5 1.6-.8 2.5-.8 2.6 0 4.5 1.9 4.5 4.8"/>',
  feeling: '<path d="M7 16a4.5 4.5 0 01-.5-9 6 6 0 0111.3 1.5A3.8 3.8 0 0117.5 16z"/><path d="M9 19v1.5M13 19v1.5M17 19v1.5"/>',
  isolation: '<circle cx="12" cy="8" r="3.5"/><path d="M5.5 20c0-3.8 2.9-6.3 6.5-6.3s6.5 2.5 6.5 6.3"/>',
  secret: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/>',
};
function icon(name) {
  if (name === "play") return svg('<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13a1 1 0 001.5.9l10.4-6.5a1 1 0 000-1.8L9.5 4.6A1 1 0 008 5.5z"/></svg>');
  return svg(`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PATHS[name] || ""}</svg>`);
}
tabs.querySelectorAll("a").forEach((a) => a.prepend(icon(a.getAttribute("href").slice(1))));

const SUBJECTS = { math: { label: "Math" }, reading: { label: "Reading" }, science: { label: "Science" } };
const subjectLabel = (k) => SUBJECTS[k]?.label || k;
const KINDS = {
  serious: "Hurt or unsafe", stranger: "A stranger", bullying: "Unkind children",
  feeling: "Sad or scared", isolation: "Only friend", secret: "A secret",
};

// ---- reusable pieces ---------------------------------------------------------------------------------

const pageHead = (title, sub) => h("div", { class: "page-head" }, h("h1", {}, title), sub ? h("p", { class: "muted" }, sub) : null);
const back = (href, label) => h("a", { class: "back", href }, "‹ " + label);
function stars(average) {
  const full = Math.round((average ?? 0) * 5);
  return h("span", { class: "stars", role: "img", "aria-label": `${full} of 5 stars` }, "★".repeat(full), h("span", { class: "off" }, "★".repeat(5 - full)));
}
const beads = (level) => h("div", { class: "beads", role: "img", "aria-label": `Level ${level} of 5` }, [1, 2, 3, 4, 5].map((n) => h("i", { class: n <= level ? "on" : "" })));
function tally(r) {
  return h("div", { class: "tally" },
    r.right_first ? h("span", { class: "tag first" }, icon("check"), `${r.right_first} right first time`) : null,
    r.with_hint ? h("span", { class: "tag hint" }, `${r.with_hint} with a hint`) : null,
    r.not_yet ? h("span", { class: "tag notyet" }, `${r.not_yet} not yet`) : null);
}
function trend(w) {
  if (!w || w.average == null) return h("p", { class: "muted small" }, "Not played this week");
  if (w.previous_average == null) return h("p", { class: "muted small" }, `${w.answered} questions this week`);
  const d = w.average - w.previous_average;
  if (d >= 0.1) return h("p", { class: "small up" }, `▲ Better than last week (${pct(w.average)} vs ${pct(w.previous_average)})`);
  if (d <= -0.1) return h("p", { class: "small down" }, `▼ Harder than last week (${pct(w.average)} vs ${pct(w.previous_average)})`);
  return h("p", { class: "muted small" }, `About the same as last week (${pct(w.average)})`);
}
function subjectCard(s, link = true) {
  const label = subjectLabel(s.subject);
  const body = [
    h("div", { class: "head" },
      h("div", { class: "tile", "aria-hidden": "true" }, icon(s.subject)),
      h("div", { class: "grow" }, h("h3", {}, label), h("p", { class: "muted small" }, s.answered ? `Right first time ${s.right_first} of ${s.answered}` : "Not played yet")),
      s.average_score != null ? stars(s.average_score) : null),
    beads(s.level),
    h("p", { class: "muted small" }, `Level ${s.level} of 5`),
    s.answered ? tally(s) : null,
    s.answered ? trend(s.week) : null,
  ];
  return link
    ? h("a", { class: `card subject ${s.subject}`, href: `#subject/${s.subject}`, "aria-label": `${label}: level ${s.level} of 5. Open the questions.` }, body)
    : h("section", { class: `card subject ${s.subject}` }, body);
}
function chart(values, max, label, cls = "") {
  const top = Math.max(max, ...values.map((v) => v.value), 1);
  return h("div", {},
    h("div", { class: `chart ${cls}`, role: "img", "aria-label": label }, values.map((v) => h("div", { class: v.value ? "" : "zero", style: `height:${Math.max(4, (v.value / top) * 100)}%`, title: v.title }))),
    h("div", { class: "axis" }, h("span", {}, values[0]?.day || ""), h("span", {}, values[values.length - 1]?.day || "")));
}
const scoreClass = (s) => (s >= 1 ? "s1" : s >= 0.5 ? "s05" : "s0");
const lastWord = (s) => (s >= 1 ? "right first time" : s >= 0.5 ? "right with a hint" : "not yet");
function resultItem(q, withSubject = true) {
  return h("li", { class: `result ${scoreClass(q.last_score)} ${q.subject}` },
    h("p", { style: "font-weight:700" }, q.text),
    h("p", { class: "muted small" }, `Answer: ${q.answer} · last time ${lastWord(q.last_score)}, ${ago(q.last_asked)}`),
    h("div", { class: "tally" }, withSubject ? h("span", { class: "tag subj" }, subjectLabel(q.subject)) : null, h("span", { class: "tag" }, `Asked ${q.asked}×`),
      q.right_first ? h("span", { class: "tag first" }, `${q.right_first} first time`) : null,
      q.with_hint ? h("span", { class: "tag hint" }, `${q.with_hint} hint`) : null,
      q.not_yet ? h("span", { class: "tag notyet" }, `${q.not_yet} not yet`) : null,
      q.enabled ? null : h("span", { class: "tag off" }, "Turned off")));
}
function splitBar(r) {
  const n = r.right_first + r.with_hint + r.not_yet;
  if (!n) return null;
  return h("div", { class: "split", role: "img", "aria-label": `${r.right_first} right first time, ${r.with_hint} with a hint, ${r.not_yet} not yet` },
    h("span", { style: `width:${(r.right_first / n) * 100}%` }), h("span", { style: `width:${(r.with_hint / n) * 100}%` }), h("span", { style: `width:${(r.not_yet / n) * 100}%` }));
}

// One alert. compact: the home card ("Something to look at").
function alertCard(a, compact, onChange) {
  const kind = KINDS[a.kind] || "Something worrying";
  const listen = a.has_audio ? hearButton("Listen", () => audioFrom(`/alerts/${a.id}/audio`), compact ? "big-btn" : "", `Listen to what ${child} said`) : null;
  const head = h("div", { class: "head" },
    h("div", { class: "tile", "aria-hidden": "true" }, icon(PATHS[a.kind] ? a.kind : "alerts")),
    h("div", { class: "grow" }, h("h3", {}, compact ? "Something to look at" : kind), h("p", { class: "muted small" }, (compact ? kind + " · " : "") + when(a.at))));
  if (compact) {
    return h("section", { class: `card alertcard k-${a.kind}` }, head,
      h("p", { style: "margin-top:10px" }, a.message),
      a.said ? h("div", { class: "quote" }, `“${clip(a.said, 90)}”`) : null,
      h("div", { class: "actions" }, listen, h("button", { class: "quiet big-btn", onclick: () => { location.hash = "#alerts"; } }, "Open")));
  }
  const talked = !!a.talked_about_at;
  const mark = h("button", { class: talked ? "soft" : "quiet", "aria-pressed": String(talked), onclick: async () => {
    mark.disabled = true;
    try { await api(`/alerts/${a.id}/talked-about`, { method: "PUT", body: { done: !talked } }); await onChange(); } catch (e) { toast(e.message); mark.disabled = false; }
  } }, talked ? [icon("check"), "Talked about"] : "We talked about it");
  return h("section", { class: `card alertcard k-${a.kind}` }, head,
    h("p", { style: "margin-top:10px;font-weight:600" }, a.message),
    a.said ? [h("p", { class: "muted small", style: "margin-top:10px" }, `${child === "your child" ? "Your child" : child} said`), h("div", { class: "quote" }, `“${a.said}”`)] : null,
    a.reply ? [h("p", { class: "muted small" }, "The doll answered"), h("div", { class: "quote reply" }, `“${a.reply}”`)] : null,
    a.advice ? h("div", { class: "advice" }, h("strong", {}, "What you can do"), a.advice) : null,
    talked ? h("p", { class: "done-note", style: "margin-top:10px" }, `You talked about it ${ago(a.talked_about_at)}.`) : null,
    h("div", { class: "actions" }, listen, mark,
      h("button", { class: "danger", "aria-label": `Delete this alert from ${when(a.at)}`, onclick: async () => {
        if (!confirm("Delete this alert, the sentence and the recording?")) return;
        await api("/alerts/" + a.id, { method: "DELETE" }); await onChange();
      } }, icon("trash"), "Delete")));
}

// ---- screens -------------------------------------------------------------------------------------------

async function pair() {
  tabs.hidden = true; pill.hidden = true;
  const code = h("input", { class: "code-input", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "6", placeholder: "000000", id: "code" });
  const name = h("input", { type: "text", value: "My phone", maxlength: "40", id: "phone-name" });
  const message = h("div");
  const pairBtn = h("button", { class: "full big-btn" }, "Pair this phone");
  const token = h("input", { type: "password", placeholder: "Server token", autocomplete: "off", "aria-label": "Server token" });
  pairBtn.addEventListener("click", async () => {
    pairBtn.disabled = true; message.replaceChildren();
    try { const r = await api("/pair", { method: "POST", body: { code: code.value.trim(), name: name.value } }); store.set(r.token); go("#home"); }
    catch (e) { message.replaceChildren(h("div", { class: "error", role: "alert" }, e instanceof Offline ? "Can't reach the doll's computer. Is this phone on the same Wi-Fi?" : e.status === 401 ? "That code is wrong or has expired. Check the server window for a new one." : e.message)); pairBtn.disabled = false; }
  });
  show(
    h("section", { class: "card" }, h("div", { class: "hero" }, dollFace(true), h("div", {}, h("h1", {}, "Pair this phone"), h("p", { class: "muted" }, "See how your child is learning, and set the limits."))),
      h("label", { for: "code" }, "Pairing code ", h("small", {}, "6 digits, shown in the server window when it starts")), code,
      h("label", { for: "phone-name" }, "Name for this phone"), name, h("div", { class: "gap" }), pairBtn, message),
    h("details", { class: "card" }, h("summary", {}, "Use the server token instead"),
      h("p", { class: "muted" }, "The PARENT_TOKEN from the server's .env file."), token,
      h("div", { class: "gap" }), h("button", { class: "quiet full", onclick: async () => { store.set(token.value.trim()); try { await api("/overview"); go("#home"); } catch { message.replaceChildren(h("div", { class: "error" }, "That token was not accepted.")); } } }, "Use token")));
}

async function home() {
  const o = await api("/overview");
  setChild(o.profile?.name);
  const online = o.doll.online;
  setPill(online);
  const limit = o.today.limit_minutes, mins = o.today.minutes;
  const used = limit ? Math.min(100, (mins / limit) * 100) : 0;
  const latest = o.alerts.latest;
  const fresh = latest && !latest.talked_about_at && Date.now() - new Date(latest.at).getTime() < 7 * 86400000;
  document.getElementById("alert-dot").hidden = !fresh;
  const battery = o.doll.battery_percent != null ? ` · battery ${o.doll.battery_percent}%` : "";
  const name = child === "your child" ? "Your child" : child;
  show(
    h("section", { class: "card" }, h("div", { class: "hero" }, dollFace(online),
      h("div", {}, h("h1", {}, online ? `${name} is playing` : `${poss(child)} doll is asleep`),
        h("p", { class: "muted" }, (online ? "Connected" : o.doll.last_seen ? `Last seen ${ago(o.doll.last_seen)}` : "Not connected since the computer started") + battery)))),
    fresh ? alertCard(latest, true) : null,
    h("section", { class: "card" },
      h("div", { class: "row" },
        h("div", {}, h("p", { class: "muted small" }, "Played today"), h("div", { class: "big" }, Math.round(mins), h("small", {}, limit ? ` of ${limit} min` : " min"))),
        h("div", { class: "right" }, h("p", { class: "muted small" }, "Questions"), h("div", { class: "big" }, o.today.questions))),
      limit ? h("div", { class: "thread" + (used >= 100 ? " full" : used >= 80 ? " near" : ""), role: "img", "aria-label": `${Math.round(used)} percent of the daily limit` }, h("span", { style: `width:${used}%` }))
        : h("p", { class: "muted small", style: "margin-top:10px" }, h("a", { href: "#settings" }, "Set a daily limit"), " if you want one.")),
    h("h2", {}, "Subjects"), o.subjects.map((s) => subjectCard(s)));
}

function weeklyCard(w) {
  const vs = (now, before, unit) => (before ? h("span", { class: now >= before ? "up" : "down" }, `${now >= before ? "▲" : "▼"} ${unit === "min" ? Math.round(before) + " min" : before} last week`) : "first week");
  return h("section", { class: "card" },
    h("div", { class: "row" }, h("h3", {}, "This week"), h("span", { class: "muted small" }, "last 7 days")),
    h("div", { class: "stats", style: "margin-top:14px" },
      h("div", { class: "stat" }, h("div", { class: "label" }, "Time"), h("div", { class: "value" }, `${Math.round(w.minutes)} min`), h("div", { class: "note" }, vs(w.minutes, w.previous_minutes, "min"))),
      h("div", { class: "stat" }, h("div", { class: "label" }, "Days played"), h("div", { class: "value" }, `${w.days_played} of 7`)),
      h("div", { class: "stat" }, h("div", { class: "label" }, "Questions"), h("div", { class: "value" }, w.answered), h("div", { class: "note" }, vs(w.answered, w.previous_answered))),
      h("div", { class: "stat" }, h("div", { class: "label" }, "Right first time"), h("div", { class: "value" }, w.answered ? pct(w.right_first / w.answered) : "–"), h("div", { class: "note" }, w.with_hint ? `${w.with_hint} more with a hint` : ""))),
    splitBar(w),
    w.best_subject || w.practice_subject ? h("p", { style: "margin-top:12px" },
      w.best_subject ? ["Best at ", h("strong", {}, subjectLabel(w.best_subject))] : null,
      w.best_subject && w.practice_subject ? " · " : null,
      w.practice_subject ? ["more practice in ", h("strong", {}, subjectLabel(w.practice_subject))] : null, ".") : null,
    w.alerts ? h("p", { style: "margin-top:8px" }, h("a", { href: "#alerts" }, `${w.alerts} alert${w.alerts > 1 ? "s" : ""} this week`),
      w.alerts_not_talked_about ? `, ${w.alerts_not_talked_about} not talked about yet` : ", all talked about") : null);
}
function timelineCard(list) {
  if (!list.length) return h("section", { class: "card empty" }, h("p", { class: "muted" }, `No sessions yet. They show up here when ${child} wakes the doll.`));
  return h("section", { class: "card" }, h("ul", { class: "plain" }, list.map((s) => h("li", {},
    h("div", { class: "row" }, h("strong", {}, when(s.started_at)), h("span", { class: "muted" }, `${Math.max(1, Math.round(s.minutes))} min`)),
    h("p", { class: "muted small" }, s.questions ? `${s.questions} question${s.questions > 1 ? "s" : ""} · ${s.right_first} right first time` : "Talked, no questions"),
    splitBar(s)))));
}

async function progress() {
  const [w, p, r, t] = await Promise.all([api("/weekly"), api("/progress?days=14"), api("/results"), api("/timeline?limit=10")]);
  const time = p.time_per_day.map((d) => ({ value: d.minutes, day: shortDay(d.day), title: `${shortDay(d.day)}: ${d.minutes} min` }));
  const byDay = Object.fromEntries(p.daily_results.map((d) => [d.day, d]));
  const score = p.time_per_day.map((d) => ({ value: byDay[d.day]?.average ?? 0, day: shortDay(d.day), title: byDay[d.day] ? `${shortDay(d.day)}: ${pct(byDay[d.day].average)}` : `${shortDay(d.day)}: no questions` }));
  show(pageHead("Progress", `How ${child} is learning`),
    weeklyCard(w),
    h("h2", {}, "Subjects"), p.subjects.map((s) => subjectCard(s)),
    h("h2", {}, "Needs practice"),
    r.needs_practice.length ? h("section", { class: "card" }, h("ul", { class: "plain" }, r.needs_practice.map((q) => resultItem(q))))
      : h("section", { class: "card empty" }, h("p", { class: "muted" }, r.questions.length ? "Nothing right now: the last answer to every question was right first time." : "Nothing yet. Questions that need practice show up here.")),
    h("h2", {}, "Last 14 days"),
    h("section", { class: "card" }, h("h3", {}, "Minutes per day"), chart(time, 10, "Minutes played per day, last 14 days")),
    h("section", { class: "card" }, h("h3", {}, "How well it went"), h("p", { class: "muted small" }, "Taller is better: right first time counts fully, with a hint counts half."),
      chart(score, 1, "Average score per day, last 14 days", "score")),
    h("h2", {}, "Recent sessions"), timelineCard(t));
}

async function subject(name) {
  if (!SUBJECTS[name]) { location.hash = "#progress"; return; }
  const [o, r] = await Promise.all([api("/overview"), api("/results?subject=" + name)]);
  setChild(o.profile?.name);
  const s = o.subjects.find((x) => x.subject === name);
  const start = startLevel(o.profile?.age);
  const reset = h("button", { class: "quiet full", onclick: async () => {
    if (!confirm(`Start ${subjectLabel(name)} again at level ${start}? The answers ${child} already gave stay in the history.`)) return;
    try { await api(`/subjects/${name}/reset-level`, { method: "POST" }); toast(`${subjectLabel(name)} starts again at level ${start}.`); await subject(name); } catch (e) { toast(e.message); }
  } }, icon("restart"), `Start again at level ${start}`);
  const practice = r.needs_practice;
  show(back("#progress", "Progress"), pageHead(subjectLabel(name), `${child}'s level and every question asked`),
    subjectCard(s, false),
    h("section", { class: "card tight" }, h("p", { class: "muted small" }, "The level follows the answers: right answers move it up, misses move it down. Start again if it went too high or too low."), h("div", { class: "gap" }), reset),
    practice.length ? [h("h2", {}, "Needs practice"), h("section", { class: `card ${name}` }, h("ul", { class: "plain" }, practice.map((q) => resultItem(q, false))))] : null,
    h("h2", {}, `Every question (${r.questions.length})`),
    r.questions.length ? h("section", { class: `card ${name}` }, h("ul", { class: "plain" }, r.questions.map((q) => resultItem(q, false))))
      : h("section", { class: "card empty" }, h("p", { class: "muted" }, `No ${subjectLabel(name).toLowerCase()} questions answered yet.`)));
}

async function alerts() {
  const list = await api("/alerts?limit=200");
  document.getElementById("alert-dot").hidden = true;
  const reload = () => alerts();
  const name = child === "your child" ? "your child" : child;
  show(pageHead("Alerts", `When ${name} said something worth a conversation.`),
    list.length ? list.map((a) => alertCard(a, false, reload))
      : h("section", { class: "card empty" }, dollFace(true, "Nothing to look at"), h("h3", {}, "Nothing to look at"), h("p", { class: "muted" }, "No worrying moments in the last 30 days.")),
    h("section", { class: "card tight" }, h("p", { class: "muted small" }, "Only these moments are kept (the sentence and the recording), never ordinary talk, and each is deleted after 30 days. The words come from speech recognition and can be wrong: listen, and talk with your child before drawing conclusions.")),
    list.length ? h("button", { class: "danger full", onclick: async () => { if (!confirm("Delete all alerts, their sentences and recordings?")) return; await api("/alerts", { method: "DELETE" }); await reload(); } }, icon("trash"), "Delete all alerts") : null);
}

async function doll() {
  const groups = await api("/phrases");
  const chat = h("div", { class: "chat", "aria-live": "polite" });
  const input = h("input", { type: "text", maxlength: "200", placeholder: `What ${child} could say…`, "aria-label": `A sentence ${child} could say`, enterkeyhint: "send" });
  const sendBtn = h("button", { "aria-label": "Send" }, icon("send"));
  let started = false;
  const typing = () => h("div", { class: "bubble doll typing", "aria-label": "The doll is thinking" }, h("i"), h("i"), h("i"));
  const dollSays = (text) => chat.append(h("div", { class: "bubble doll" }, h("div", {}, text), h("div", { class: "hear" }, hearButton("Hear", () => speak(text), "quiet mini", "Hear the doll say it"))));
  const outcome = (r) => {
    r.replies.forEach(dollSays);
    if (r.alert) chat.append(h("div", { class: "notice" }, `This would send you an alert: ${KINDS[r.alert] || r.alert}. (Not sent: this is a try.)`));
    if (r.asleep) { chat.append(h("div", { class: "notice", style: "background:var(--sunk);color:var(--muted)" }, "The doll said goodbye and went to sleep. Wake it again to go on.")); started = false; }
  };
  const failed = (e) => h("div", { class: "notice" }, e.status === 503 ? "Try the doll needs the full server, with the language model running." : e instanceof Offline ? "Can't reach the doll's computer." : e.message);
  const wake = async () => {
    chat.replaceChildren(typing());
    try { const r = await api("/try/start", { method: "POST" }); chat.replaceChildren(); outcome(r); started = true; }
    catch (e) { chat.replaceChildren(failed(e)); }
  };
  const send = async (text) => {
    text = text.trim(); if (!text) return;
    input.value = ""; sendBtn.disabled = true;
    if (!started) await wake();
    chat.append(h("div", { class: "bubble me" }, text));
    const dots = typing(); chat.append(dots);
    try { const r = await api("/try/say", { method: "POST", body: { text } }); dots.remove(); outcome(r); }
    catch (e) { dots.remove(); chat.append(failed(e)); }
    sendBtn.disabled = false; input.focus();
  };
  sendBtn.addEventListener("click", () => send(input.value));
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") send(input.value); });
  const ideas = ["Hi!", "Let's play the question game", "Can I have a hint?", "Why is the sky blue?", "I feel sad today", "Bye bye"];
  show(pageHead("The doll", `Try it, and see what it says to ${child}`),
    h("section", { class: "card" },
      h("div", { class: "row" }, h("h3", {}, "Try the doll"), h("button", { class: "quiet mini", onclick: wake }, icon("restart"), "Wake it again")),
      h("p", { class: "muted small", style: "margin-bottom:14px" }, `Type what ${child} might say, then read or hear the doll's answer. It is the real doll's brain, but nothing is saved and no alert is sent.`),
      chat,
      h("div", { class: "ideas" }, ideas.map((t) => h("button", { class: "quiet mini", onclick: () => send(t) }, t))),
      h("div", { class: "composer" }, input, sendBtn)),
    h("h2", {}, "What the doll says"),
    groups.map((g) => h("details", { class: "card tight" },
      h("summary", {}, g.group, h("span", { class: "muted small", style: "margin-left:8px;font-weight:600" }, `${g.phrases.length}`)),
      g.about ? h("p", { class: "muted small" }, g.about) : null,
      h("div", {}, g.phrases.map((p) => h("div", { class: "phrase" }, h("span", {}, p), hearButton("", () => speak(p), "quiet icon", `Hear: ${p}`)))))),
    h("p", { class: "muted small" }, "In free talk the doll also makes up short answers with its language model. Each one passes the same safety filter before it is spoken."));
  await wake();
}

async function settings() {
  const [p, s] = await Promise.all([api("/profile"), api("/settings")]);
  setChild(p.name);
  // ---- the child
  const name = h("input", { id: "p-name", type: "text", maxlength: "30", value: p.name || "", autocomplete: "off" });
  const say = h("input", { id: "p-say", type: "text", maxlength: "40", value: p.say || "", placeholder: "e.g. Doodee", autocomplete: "off" });
  const age = h("select", { id: "p-age" }, h("option", { value: "" }, "Not set"), [4, 5, 6, 7, 8, 9, 10, 11, 12].map((n) => h("option", { value: String(n), selected: p.age === n }, `${n} years`)));
  const levelNote = h("p", { class: "muted small", style: "margin-top:6px" });
  const noteLevel = () => { levelNote.textContent = `Subjects not played yet start at level ${startLevel(age.value ? +age.value : null)} of 5.`; };
  age.addEventListener("change", noteLevel); noteLevel();
  const hear = hearButton("Hear it", () => { const n = (say.value || name.value).trim() || "friend"; return speak(`Hi ${n}! Well done, ${n}!`); }, "quiet", "Hear how the doll says the name");
  const profileMsg = h("div");
  const saveProfile = h("button", { class: "full" }, "Save profile");
  saveProfile.addEventListener("click", async () => {
    saveProfile.disabled = true; profileMsg.replaceChildren();
    try { const r = await api("/profile", { method: "PUT", body: { name: name.value, say: say.value, age: age.value ? +age.value : null } }); setChild(r.name); profileMsg.replaceChildren(h("div", { class: "ok", role: "status" }, `Saved. The doll says ${r.name} from its next sentence.`)); }
    catch (e) { profileMsg.replaceChildren(errorBox(e)); }
    saveProfile.disabled = false;
  });
  // ---- what the doll asks
  const state = { subjects: new Set(s.subjects), weights: { ...s.weights }, limit: s.daily_limit_minutes };
  const message = h("div");
  const body = h("div");
  const draw = () => {
    const chosen = [...state.subjects];
    const total = chosen.reduce((a, k) => a + (state.weights[k] || 0), 0);
    body.replaceChildren(...flat([
      h("p", { class: "muted small" }, "Subjects"),
      h("div", { class: "chips", style: "margin-top:6px" }, Object.entries(SUBJECTS).map(([k, m]) => h("label", { class: `chip ${k}` + (state.subjects.has(k) ? " on" : "") },
        h("input", { type: "checkbox", checked: state.subjects.has(k), onchange: (e) => { if (e.target.checked) state.subjects.add(k); else state.subjects.delete(k); draw(); } }), m.label))),
      chosen.length > 1 ? [h("p", { class: "muted small", style: "margin-top:16px" }, "How often each one comes up"),
        Object.entries(SUBJECTS).filter(([k]) => state.subjects.has(k)).map(([k, m]) => h("div", { class: k, style: "margin-top:6px" },
          h("div", { class: "row" }, h("strong", {}, m.label), h("strong", { style: "color:var(--c)" }, total ? Math.round(((state.weights[k] || 0) / total) * 100) + "%" : "0%")),
          h("input", { type: "range", min: "0", max: "100", value: String(state.weights[k] ?? 50), "aria-label": `How often ${m.label}`, oninput: (e) => { state.weights[k] = +e.target.value; draw(); } })))] : null,
      h("p", { class: "muted small", style: "margin-top:16px" }, "Time limit"),
      h("label", { class: "chip" + (state.limit == null ? " on" : ""), style: "margin-top:6px" }, h("input", { type: "checkbox", checked: state.limit == null, onchange: (e) => { state.limit = e.target.checked ? null : 30; draw(); } }), "No daily limit"),
      state.limit != null ? h("div", {}, h("label", { for: "limit" }, "Minutes per day ", h("small", {}, "5 to 480")), h("input", { id: "limit", type: "number", inputmode: "numeric", min: "5", max: "480", value: String(state.limit), oninput: (e) => { state.limit = e.target.value === "" ? 5 : +e.target.value; } }),
        h("p", { class: "muted small", style: "margin-top:8px" }, "The doll finishes the question it is asking, says goodbye, and rests until tomorrow.")) : null]));
  };
  draw();
  const save = h("button", { class: "full" }, "Save changes");
  save.addEventListener("click", async () => {
    save.disabled = true; message.replaceChildren();
    try { await api("/settings", { method: "PUT", body: { subjects: Object.keys(SUBJECTS).filter((k) => state.subjects.has(k)), weights: state.weights, daily_limit_minutes: state.limit } }); message.replaceChildren(h("div", { class: "ok", role: "status" }, "Saved. The doll uses this from its next question.")); }
    catch (e) { message.replaceChildren(errorBox(e)); }
    save.disabled = false;
  });
  // ---- appearance
  const themeBox = h("div", { class: "seg", role: "group", "aria-label": "Theme" });
  const drawTheme = () => themeBox.replaceChildren(...[["auto", "Automatic"], ["light", "Light"], ["dark", "Dark"]].map(([k, label]) =>
    h("button", { "aria-pressed": String(theme.get() === k), onclick: () => { theme.set(k); drawTheme(); } }, label)));
  drawTheme();
  const link = (href, title, sub) => h("a", { class: "card tight", href }, h("div", { class: "row" }, h("div", {}, h("h3", {}, title), h("p", { class: "muted small" }, sub)), h("span", { class: "muted", style: "font-size:1.4rem" }, "›")));
  show(pageHead("Settings"),
    h("h2", {}, "Your child"),
    h("section", { class: "card" },
      h("label", { for: "p-name", style: "margin-top:0" }, "First name"), name,
      h("label", { for: "p-say" }, "How the doll says it ", h("small", {}, "spell it the way it sounds; empty if the doll says it right")),
      h("div", { class: "with-btn" }, say, hear),
      h("label", { for: "p-age" }, "Age"), age, levelNote,
      h("div", { class: "gap" }), saveProfile, profileMsg),
    h("h2", {}, "What the doll asks"),
    h("section", { class: "card" }, body, h("div", { class: "gap" }), save, message),
    h("h2", {}, "Appearance"), h("section", { class: "card tight" }, themeBox),
    h("h2", {}, "More"),
    link("#questions", "Questions", "Change, turn off or add the questions the doll asks"),
    link("#phones", "Phones", "Phones that can open this app"),
    link("#debug", "Diagnostics", "Microphone, speech recognition, voice and speaker, step by step (your own voice only)"),
    h("section", { class: "card tight" }, h("div", { class: "row" }, h("div", {}, h("h3", {}, "This phone"), h("p", { class: "muted small" }, "Sign out here. You can pair again with a new code.")),
      h("button", { class: "quiet", onclick: () => { store.clear(); go("#pair"); } }, "Sign out"))));
}

// The form for a new question, or to change one.
function questionForm(q, onSave, onCancel) {
  const v = q || { subject: "science", level: 2, kind: "word", text: "", answers: [], hint: "", explanation: "" };
  const id = "q" + (q ? q.id : "new");
  const f = {
    subject: h("select", { id: id + "-s" }, Object.entries(SUBJECTS).map(([k, m]) => h("option", { value: k, selected: v.subject === k }, m.label))),
    level: h("select", { id: id + "-l" }, [1, 2, 3, 4, 5].map((n) => h("option", { value: String(n), selected: v.level === n }, "Level " + n))),
    kind: h("select", { id: id + "-k" }, h("option", { value: "word", selected: v.kind === "word" }, "A word or phrase"), h("option", { value: "number", selected: v.kind === "number" }, "A number")),
    text: h("textarea", { id: id + "-t", maxlength: "200", placeholder: "What do cows drink?" }, v.text),
    answers: h("input", { id: id + "-a", type: "text", value: v.answers.join(", "), placeholder: "water" }),
    hint: h("input", { id: id + "-h", type: "text", value: v.hint, placeholder: "It is clear and wet." }),
    explanation: h("input", { id: id + "-e", type: "text", value: v.explanation, placeholder: "Cows drink water." }),
  };
  const message = h("div");
  const save = h("button", { class: "grow" }, q ? "Save question" : "Add question");
  save.addEventListener("click", async () => {
    save.disabled = true; message.replaceChildren();
    try { await onSave({ subject: f.subject.value, level: +f.level.value, kind: f.kind.value, text: f.text.value, answers: f.answers.value.split(",").map((x) => x.trim()).filter(Boolean), hint: f.hint.value, explanation: f.explanation.value }); }
    catch (e) { message.replaceChildren(errorBox(e)); save.disabled = false; }
  });
  return h("div", {},
    h("label", { for: id + "-t", style: "margin-top:0" }, "Question"), f.text,
    h("label", { for: id + "-a" }, "Accepted answers ", h("small", {}, "separate several with commas")), f.answers,
    h("label", { for: id + "-h" }, "Hint ", h("small", {}, "must not give the answer away")), f.hint,
    h("label", { for: id + "-e" }, "Explanation ", h("small", {}, "must contain the answer")), f.explanation,
    h("div", { class: "stats", style: "gap:0 12px" },
      h("div", {}, h("label", { for: id + "-s" }, "Subject"), f.subject), h("div", {}, h("label", { for: id + "-l" }, "Level"), f.level), h("div", {}, h("label", { for: id + "-k" }, "Answer type"), f.kind)),
    h("div", { class: "actions" }, save, onCancel ? h("button", { class: "quiet", onclick: onCancel }, "Cancel") : null), message);
}

async function questions() {
  let subject = "";
  const list = h("div");
  const filter = h("div", { class: "seg", role: "group", "aria-label": "Show the questions of" });
  const drawFilter = () => filter.replaceChildren(...[["", "All"], ...Object.entries(SUBJECTS).map(([k, m]) => [k, m.label])].map(([k, label]) =>
    h("button", { "aria-pressed": String(subject === k), onclick: async () => { subject = k; drawFilter(); await load(); } }, label)));
  const item = (q) => {
    const li = h("li");
    const draw = () => {
      li.className = q.enabled ? "" : "off-q";
      li.replaceChildren(
        h("div", { class: "row", style: "align-items:flex-start" },
          h("div", { class: "grow" }, h("p", { style: "font-weight:700" }, q.text), h("p", { class: "muted small" }, `Answer: ${q.answers.join(" / ")}`),
            h("div", { class: "tally" }, h("span", { class: `tag subj ${q.subject}` }, subjectLabel(q.subject)), h("span", { class: "tag" }, "Level " + q.level),
              q.mine ? h("span", { class: "tag" }, "Yours") : q.edited ? h("span", { class: "tag" }, "Changed by you") : null, q.enabled ? null : h("span", { class: "tag off" }, "Off"))),
          h("button", { class: "switch", role: "switch", "aria-checked": String(q.enabled), "aria-label": `Ask “${q.text}”`, onclick: async () => {
            try { q = await api(`/questions/${q.id}/enabled`, { method: "PUT", body: { enabled: !q.enabled } }); draw(); } catch (e) { toast(e.message); }
          } })),
        h("div", { class: "dbg-actions" },
          h("button", { class: "quiet mini", onclick: () => li.replaceChildren(questionForm(q, async (b) => { q = await api(`/questions/${q.id}`, { method: "PUT", body: b }); draw(); toast("Saved."); }, draw)) }, icon("edit"), "Change"),
          h("button", { class: "danger mini", onclick: async () => {
            if (!confirm(q.mine ? "Delete this question?" : "Starter questions are turned off, not deleted. Turn it off?")) return;
            const r = await api(`/questions/${q.id}`, { method: "DELETE" });
            if (r.result === "deleted") { li.remove(); toast("Deleted."); } else { q.enabled = false; draw(); toast(q.mine ? "It already has answers, so it was turned off instead." : "Turned off. The doll won't ask it."); }
          } }, icon("trash"), q.mine ? "Delete" : "Remove")));
    };
    draw();
    return li;
  };
  const load = async () => {
    const items = await api("/questions" + (subject ? "?subject=" + subject : ""));
    const on = items.filter((q) => q.enabled).length;
    list.replaceChildren(h("p", { class: "muted small", style: "margin-top:12px" }, `${items.length} questions · ${on} on`), h("section", { class: "card" }, h("ul", { class: "plain" }, items.map(item))));
  };
  const addBox = h("section", { class: "card" });
  const fresh = () => addBox.replaceChildren(questionForm(null, async (b) => { await api("/questions", { method: "POST", body: b }); toast("Added. The doll can ask it from now on."); fresh(); await load(); }));
  fresh();
  show(back("#settings", "Settings"), pageHead("Questions", "Turn a question off and the doll stops asking it. Its results stay."), filter, list,
    h("h2", {}, "Add a question"), addBox);
  drawFilter();
  await load();
}

async function phones() {
  const box = h("div"), message = h("div");
  const load = async () => {
    const items = await api("/devices");
    box.replaceChildren(items.length ? h("section", { class: "card" }, h("ul", { class: "plain" }, items.map((d) => h("li", { class: "row" },
      h("div", {}, h("h3", {}, d.name), h("p", { class: "muted small" }, `Paired ${ago(d.created_at)} · last used ${ago(d.last_seen_at)}`)),
      h("button", { class: "danger mini", "aria-label": `Remove ${d.name}`, onclick: async () => { await api("/devices/" + d.id, { method: "DELETE" }); await load(); } }, "Remove"))))) : h("section", { class: "card empty" }, h("p", { class: "muted" }, "No paired phones yet. This phone signed in with the server token.")));
  };
  const make = h("button", { class: "full" }, "Show a pairing code");
  make.addEventListener("click", async () => {
    try { const r = await api("/pair/code", { method: "POST" }); message.replaceChildren(h("section", { class: "card" }, h("p", { class: "muted" }, "Type this on the other phone within 10 minutes. It works once."), h("div", { class: "code-show" }, r.code))); }
    catch (e) { message.replaceChildren(errorBox(e)); }
  });
  show(back("#settings", "Settings"), pageHead("Phones", "Removing a phone signs it out straight away."), box,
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
  const playerBox = h("section", { class: "card dbg-player", hidden: true });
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
    return h("section", { class: "card" },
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
      latencyBox.replaceChildren(h("section", { class: "card empty" }, h("h3", {}, "Latency"), h("p", {}, "Talk to the doll. The delay between your last word and the first sound shows here.")));
      return;
    }
    const rows = voice.map((t) => ({ t, s: segmentsOf(t, endMs) }));
    const totals = rows.map((r) => r.s.total);
    const last = rows[0].s;
    const verdict = (ms) => (ms <= 1500 ? "ok" : ms <= 2500 ? "warn" : "bad");
    const biggest = SEGMENTS.reduce((a, b) => (last[b[0]] > last[a[0]] ? b : a));
    const bar = (s) => h("div", { class: "lat-bar", role: "img", "aria-label": SEGMENTS.map((g) => `${g[1]} ${Math.round(s[g[0]])} ms`).join(", ") },
      SEGMENTS.map((g) => h("span", { style: `width:${(s[g[0]] / s.total) * 100}%;background:${g[2]}`, title: `${g[1]}: ${Math.round(s[g[0]])} ms` })));
    latencyBox.replaceChildren(h("section", { class: "card" },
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
        show(h("p", {}, h("a", { href: "#settings" }, "‹ Settings")), h("h1", {}, "Debug is off"),
          h("section", { class: "card" }, h("p", {}, "This screen replays your voice and shows what the doll heard and said, so it is off by default: it keeps the last turns in memory."),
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
      : [h("section", { class: "card empty" }, h("h3", {}, "No turns captured yet"), h("p", {}, "Say “Hey Jarvis” or tap “Send Test Beep” above to trace every step live."))]));

    eventsBox.replaceChildren(
      h("details", { class: "card" },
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
    h("p", {}, h("a", { href: "#settings" }, "‹ Settings")),
    h("h1", {}, "Live Pipeline Debug"),
    h("p", { class: "muted" }, "RAM-only live diagnostics (never saved to database). Verify mic audio, Whisper STT, LLM reply, Piper TTS, and ESP32 speaker playback."),
    h("section", { class: "card" },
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

// ---- theme: Automatic follows the phone, or Light / Dark ---------------------------------------------------

const theme = {
  get() { try { return localStorage.getItem("doll-theme") || "auto"; } catch { return "auto"; } },
  set(v) { try { localStorage.setItem("doll-theme", v); } catch { /* kept for this visit only */ } theme.apply(); },
  apply() {
    const v = theme.get();
    if (v === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = v;
    const dark = v === "dark" || (v === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
    document.querySelector('meta[name="theme-color"]').setAttribute("content", dark ? "#121124" : "#f3f2fa");
  },
};
theme.apply();
matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", theme.apply);

// ---- routing ---------------------------------------------------------------------------------------------

const ROUTES = { home, progress, alerts, doll, settings, questions, phones, debug, pair, subject };
const TAB_OF = { questions: "settings", phones: "settings", debug: "settings", subject: "progress" };
const skeleton = () => show(h("div", { class: "skeleton short", "aria-hidden": "true" }), h("div", { class: "skeleton", "aria-hidden": "true" }), h("div", { class: "skeleton", "aria-hidden": "true" }), h("p", { class: "sr" }, "Loading"));

function serverOff() {
  setPill(false);
  show(h("section", { class: "card empty" }, dollFace(false, "The doll's computer can't be reached"),
    h("h3", {}, "Can't reach the doll's computer"),
    h("ol", { class: "steps", style: "text-align:left" },
      h("li", {}, "Check that the computer is on and the server window is open."),
      h("li", {}, "Make sure this phone is on the same Wi-Fi as the computer."),
      h("li", {}, "Then try again. This page also tries again on its own every 10 seconds.")),
    h("button", { class: "full", onclick: route }, "Try again")));
  timer = setInterval(() => { call("/overview").then(() => route()).catch(() => {}); }, 10000);
}

async function route() {
  clearInterval(timer);
  const mine = ++nav;
  const [name, arg] = (location.hash || "#home").slice(1).split("/");
  if (!store.get() && name !== "pair") { location.hash = "#pair"; return; }
  const screen = ROUTES[name] || home;
  tabs.hidden = name === "pair";
  const tab = TAB_OF[name] || name;
  tabs.querySelectorAll("a").forEach((a) => {
    const on = a.getAttribute("href") === "#" + tab;
    a.classList.toggle("active", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  view.classList.remove("screen-in");
  if (name !== "pair") skeleton();
  try {
    if (name !== "pair" && child === "your child") setChild((await api("/profile")).name); // the name, on every screen
    await screen(arg);
    if (mine !== nav) return; // the parent went somewhere else meanwhile
    window.scrollTo(0, 0);
    void view.offsetWidth; view.classList.add("screen-in"); // the cards rise in once, not at every refresh
    if (name === "home") {
      clearInterval(timer);
      timer = setInterval(() => { if (mine !== nav) return; view.classList.remove("screen-in"); home().catch(() => {}); }, 15000);
    }
  } catch (e) {
    if (e instanceof Stale || mine !== nav) return; // an older screen's answer: the current screen stays
    if (e instanceof Unauthorized) { location.hash = "#pair"; return; }
    if (e instanceof Offline) { serverOff(); return; }
    show(h("section", { class: "card empty" }, h("h3", {}, "Something went wrong on the server"), h("p", { class: "muted" }, e.message),
      h("div", { class: "gap" }), h("button", { onclick: route }, "Try again")));
  }
}
addEventListener("hashchange", route);
addEventListener("offline", () => netBanner(true));
addEventListener("online", () => { netBanner(false); route(); });
route();
// Lets the browser offer "Install app". It only works on https or localhost; on a plain-http home address it is skipped quietly.
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("sw.js").catch(() => {});
