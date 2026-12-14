// coopedup setup page. Display only: every decision (what the box sees,
// which files change) comes from the server, which uses the same code as
// the command line. File names come from the project, so text is always
// inserted with textContent, never as HTML.
"use strict";

const TOKEN = new URLSearchParams(location.search).get("token") || "";
history.replaceState(null, "", "/"); // keep the token out of the address bar

const STEPS = ["Welcome", "Your box", "Review", "Next steps", "Live"];
const AGENTS = { "claude-code": "Claude Code", "codex": "Codex" };
const LOOK = {
  "hidden": { name: "Hidden", short: "hidden", words: "The agent sees the name, but an empty place behind it: a solid wall." },
  "read-only": { name: "Read only", short: "window", words: "The agent can look, not change: a window." },
  "read-write": { name: "Read & write", short: "door", words: "The agent can read and change it: an open door." },
  "scratch": { name: "Scratch", short: "dashed door", words: "The agent sees an empty folder it can write in. Everything written there is lost when the box stops." },
  "out": { name: "Leads nowhere", short: "nowhere", words: "A link to a place outside the project: in the box it leads nowhere." },
};
const UNLOCKABLE = ["CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"]; // patterns.UNLOCKABLE
const S = {
  mcpForm: { open: false, source: "npm", secrets: new Set(), ask: true }, // the Add server form
  step: 0, data: null, config: null, preview: null, error: null,
  selected: null, open: new Set(), counts: {}, saved: null, savedConfig: null, notice: null,
  keyOpen: null, // the picture's key: open until the first save, then as left
  report: null, // what the run left to look at, once it ends
  visible: new Set(), // new items the person made visible, until saved
  live: { id: null, events: [], ended: false, source: null, flash: {}, onlyWalls: false, tile: null },
};

// ---------- helpers ----------

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  setAttrs(el, attrs);
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(typeof kid === "string" || typeof kid === "number" ? document.createTextNode(String(kid)) : kid);
  }
  return el;
}

function s(tag, attrs, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  setAttrs(el, attrs);
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(typeof kid === "string" ? document.createTextNode(kid) : kid);
  }
  return el;
}

function setAttrs(el, attrs) {
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : String(value));
  }
}

async function api(path, body) {
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "X-Coopedup-Token": TOKEN, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  let data = null;
  try { data = JSON.parse(text); } catch { /* not JSON: a refusal message */ }
  if (!response.ok && !(data && data.error)) throw new Error(text);
  return data;
}

const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// Icons drawn in the picture's style, 14 by 14: emoji look different on every
// system. With a label they are read out, without one they are decoration.
const ICONS = {
  lock: "M3 6.5 h8 v6 h-8 z M4.8 6.5 v-2 a2.2 2.2 0 0 1 4.4 0 v2",
  warn: "M7 1.5 L13 12.5 H1 Z M7 5.5 v3.2 M7 10.6 v.2",
  link: "M4 10 L10.5 3.5 M5.5 3.5 h5 v5",
  allowed: "M1.5 7 a5.5 5.5 0 1 0 11 0 a5.5 5.5 0 1 0 -11 0 M4.5 7.2 l1.8 1.8 l3.2 -3.8",
  blocked: "M1.5 7 a5.5 5.5 0 1 0 11 0 a5.5 5.5 0 1 0 -11 0 M3.2 3.2 l7.6 7.6",
};
function icon(name, label) {
  return s("svg", {
    class: `icon icon-${name}`, viewBox: "0 0 14 14", width: 14, height: 14,
    role: label ? "img" : null, "aria-label": label, "aria-hidden": label ? null : "true",
  }, s("path", { d: ICONS[name], fill: "none", stroke: "currentColor", "stroke-width": 1.4, "stroke-linecap": "round", "stroke-linejoin": "round" }));
}

const plain = (text) => text.replaceAll("**", "");
const baseName = (path) => path.split("/").pop();
const size = (n) => {
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return i ? `${n.toFixed(1)} ${units[i]}` : `${n} B`;
};

// ---------- state changes ----------

let timer = null;
function changed() {
  clearTimeout(timer);
  timer = setTimeout(refresh, 200);
  render();
}

// On a big project an answer can take seconds, and answers can arrive out of
// order: only the answer to the latest request counts. The picture is faded
// until it arrives.
let asked = 0;
async function refresh() {
  const mine = ++asked;
  document.body.classList.add("busy");
  let result, error = null;
  try {
    result = await api("/api/preview", body());
  } catch (e) {
    error = String(e.message || e);
  }
  if (mine !== asked) return; // a newer request is on its way
  document.body.classList.remove("busy");
  if (error || result.error) S.error = error || result.error;
  else { S.error = null; S.preview = result; }
  render();
}

// What preview, save and start get: the config, and the new items made visible
const body = () => ({ config: S.config, visible: [...S.visible] });

// Added since the last run and not decided yet: hidden in the box until then
const isNew = (path) => !!S.data && S.data.new.includes(path) && !S.visible.has(path);

function toggleVisible(path) {
  S.visible.has(path) ? S.visible.delete(path) : S.visible.add(path);
  changed();
}

function ruleFor(pattern) {
  return S.config.paths.find((r) => r.pattern === pattern);
}

function setRule(pattern, access) {
  const rule = ruleFor(pattern);
  if (rule) rule.access = access;
  else S.config.paths.push({ pattern, access });
  changed();
}

function removeRule(pattern) {
  S.config.paths = S.config.paths.filter((r) => r.pattern !== pattern);
  changed();
}

let changesCache = { preview: undefined, map: new Map() };

// Top-level name -> the nested items handled differently from their parent
// folder (where a rule, a protection or a hidden link changes things).
function changesInside() {
  if (changesCache.preview === S.preview) return changesCache.map;
  const map = new Map();
  for (const entry of S.data.entries) {
    const cut = entry.path.lastIndexOf("/");
    if (cut < 0) continue;
    if (stateOf(entry.path).look === stateOf(entry.path.slice(0, cut)).look) continue;
    const top = entry.path.split("/")[0];
    if (!map.has(top)) map.set(top, []);
    map.get(top).push(entry);
  }
  changesCache = { preview: S.preview, map };
  return map;
}

function changesText(list) {
  const lines = list.slice(0, 15).map((entry) => {
    const { look, rule } = stateOf(entry.path);
    const why = S.preview && S.preview.protected[entry.path] ? "protected" : rule ? `rule “${rule}”` : "";
    return `${entry.path}: ${LOOK[look].name}${why ? ` (${why})` : ""}`;
  });
  if (list.length > 15) lines.push(`…and ${list.length - 15} more`);
  return `Handled differently inside:\n${lines.join("\n")}`;
}

function stateOf(path) {
  const found = S.preview && S.preview.access[path];
  if (!found) return { look: "out", rule: null };
  return { look: found[0] || "out", rule: found[1] };
}

// ---------- layout ----------

let drawn = 0; // the step on screen

function render() {
  const steps = document.getElementById("steps");
  steps.replaceChildren(...STEPS.map((name, i) => h("button", {
    class: `${i === S.step ? "current" : ""} ${i === 4 ? "apart" : ""}`, // Live is no step: set apart
    disabled: !S.data || (i === 3 && !S.saved) || (i === 4 && !S.data.sessions.length && !S.data.live),
    onclick: () => { S.step = i; setMenu(false); render(); },
  }, i === 4 ? name : `${i + 1}. ${name}`)));
  if (S.data) { // only the folder name: screenshots shouldn't show your home path
    const project = document.getElementById("project");
    project.textContent = baseName(S.data.project);
    project.title = S.data.project;
    document.title = `coopedup: ${baseName(S.data.project)}`; // small screens hide the name above
  }
  const close = document.getElementById("close");
  const armed = closeArmed(); // before the banner: it may clear its notice
  close.textContent = armed ? "Close without saving" : "Close";
  close.classList.toggle("armed", armed);
  const banner = document.getElementById("banner");
  banner.hidden = !(S.error || S.notice);
  banner.className = S.error ? "" : "notice"; // a notice is news, not a problem
  banner.setAttribute("role", S.error ? "alert" : "status");
  banner.textContent = S.error ? `Problem: ${S.error}` : S.notice || "";
  const app = document.getElementById("app");
  if (!S.data) return;
  // Every redraw builds the screen anew, so keep what the person was doing:
  // where the project list was scrolled, what had focus, what they typed.
  const keep = remember(app);
  draw(app);
  if (fitPicture()) draw(app);
  restore(app, keep);
  if (S.step !== drawn) scrollTo(0, 0); // a new screen starts at its top
  drawn = S.step;
}

function draw(app) {
  const screen = app.firstElementChild;
  if (S.step === 4 && screen && screen.dataset.head === liveHead()) {
    // Live updates redraw only the body, so the session menu stays open.
    screen.lastElementChild.replaceWith(liveBody());
  } else {
    app.replaceChildren([welcome, mainScreen, review, nextSteps, liveScreen][S.step]());
  }
}

const keyOf = (el) => el.dataset.key || `${el.tagName}|${el.getAttribute("aria-label") || ""}|${el.textContent.trim()}`;

function remember(app) {
  const active = document.activeElement;
  const inApp = active && app.contains(active);
  return {
    tree: app.querySelector(".tree")?.scrollTop ?? 0,
    focus: inApp ? keyOf(active) : null,
    caret: inApp && typeof active.selectionStart === "number" ? active.selectionStart : null,
    typed: new Map([...app.querySelectorAll("input[type=text]")].map((el) => [el.getAttribute("aria-label"), el.value])),
  };
}

function restore(app, keep) {
  for (const el of app.querySelectorAll("input[type=text]")) el.value = keep.typed.get(el.getAttribute("aria-label")) || "";
  const tree = app.querySelector(".tree");
  if (tree) tree.scrollTop = keep.tree;
  if (!keep.focus || app.contains(document.activeElement)) return; // focus survived
  const el = [...app.querySelectorAll("button, input, select, [tabindex]")].find((x) => keyOf(x) === keep.focus);
  if (!el) return;
  el.focus({ preventScroll: true });
  if (keep.caret !== null) el.setSelectionRange(keep.caret, keep.caret);
}

// On a phone the steps are a full-screen sheet under the top bar (style.css)
function setMenu(open) {
  const menu = document.getElementById("menu");
  document.body.classList.toggle("menu-open", open);
  menu.setAttribute("aria-expanded", String(open));
  menu.textContent = open ? "✕" : "☰";
  menu.setAttribute("aria-label", open ? "Close menu" : "Menu");
  for (const id of ["app", "banner"]) document.getElementById(id).inert = open;
  document.querySelector("footer").inert = open;
}

// Text with places to break (after each "/" in a path, before each "." in a
// website), so it doesn't break mid-word
const breakable = (text, at = /(?<=\/)/) => text.split(at).flatMap((part, i) => (i ? [h("wbr"), part] : [part]));

// Activate with Enter or Space, like a button
const onEnter = (fn) => (ev) => {
  if (ev.key !== "Enter" && ev.key !== " ") return;
  ev.preventDefault();
  fn();
};

function choose(path) {
  S.selected = path;
  loadCounts(path);
  render();
}

// ---------- 1. welcome ----------

function welcome() {
  const checks = S.data.doctor;
  const ready = checks.every((c) => c.ok || !c.required);
  return h("div", { class: "stack narrow" },
    h("div", { class: "hero" },
      h("div", {},
        h("h1", {}, "Set up a box for your coding agent"),
        h("p", { class: "lead" }, "You choose what the agent can see and which websites it can reach. Nothing is written until you save, and you see every change first.")),
      h("div", { class: "card mockup" },
        h("div", { class: "row" }, h("h2", {}, "Your computer"),
          h("span", { class: "pill" }, ready ? "ready" : "needs a fix")),
        h("ul", { class: "checks" }, checks.map((c) => h("li", {},
          h("span", { class: `dot ${c.ok ? "ok" : c.required ? "bad" : "warn"}`, "aria-hidden": "true" }, c.ok ? "✓" : c.required ? "✕" : "!"),
          h("span", {}, c.what, c.ok ? null : h("code", { class: "fix" }, c.fix))))))),
    h("h2", {}, "How should the box start?"),
    h("div", { class: "modes" },
      modeCard("open", "Open", "For everyday work. The agent can use the whole project and create files anywhere, except what you hide. Files you add later stay hidden until you decide."),
      modeCard("sealed", "Sealed", "The safe start for a project you haven't sorted yet. Everything at the top starts hidden; you open up what the agent needs.")),
    h("p", { class: "muted small" }, "In both modes the agent sees the names of hidden files and folders, never what's inside them."),
    h("div", { class: "row" },
      h("button", { class: "primary", onclick: () => { S.step = 1; render(); } }, "Continue")));
}

// A mode is chosen like a plan: the chosen card turns dark. The drawing is a
// small copy of the box picture on its own white surface.
function modeCard(mode, title, words) {
  const sealed = mode === "sealed";
  const chosen = S.config.mode === mode;
  const cells = [0, 1, 2, 3].map((i) => {
    const inBox = sealed ? i === 0 : i !== 3;
    const look = inBox ? "read-write" : "hidden";
    const [fill, bar] = STATE_COLORS[look];
    const x = inBox ? 22 : 182;
    const y = inBox ? 43 + (sealed ? 0 : i) * 17 : 28 + i * 16;
    return [s("rect", { x, y, width: 56, height: 13, rx: 3, fill, stroke: "#e5e7eb" }),
      s("path", { d: `M${x + 3} ${y + 3} v7`, stroke: bar, "stroke-width": 2.5, "stroke-linecap": "round" })];
  });
  const drawing = s("svg", { viewBox: "0 0 260 110", role: "img", "aria-label": `${title}: a small picture` },
    s("rect", { width: 260, height: 110, fill: "#f5f5f5" }),
    s("rect", { x: 12, y: 12, width: 150, height: 86, rx: 8, fill: "#fff", stroke: "#e5e7eb" }),
    s("circle", { cx: 28, cy: 28, r: 8, fill: AVATAR }),
    s("rect", { x: 42, y: 24, width: 50, height: 8, rx: 4, fill: "#e5e7eb" }),
    s("rect", { x: 172, y: 20, width: 76, height: 78, rx: 8, fill: "#e5e7eb" }),
    cells.flat());
  const pick = () => { S.config.mode = mode; changed(); };
  return h("div", {
    class: `card mode ${chosen ? "dark" : ""}`,
    role: "button", tabindex: 0, "aria-pressed": String(chosen), "data-key": `mode:${mode}`,
    onclick: pick, onkeydown: onEnter(pick),
  },
    h("div", { class: "row" }, h("h2", {}, title),
      chosen ? h("span", { class: "pill on-dark" }, "✓ Chosen") : null),
    drawing, h("p", {}, words));
}

// ---------- 2. the box ----------

function mainScreen() {
  return h("div", { class: "stack" },
    h("div", { class: "titlebar" },
      h("h1", {}, "Your box"),
      h("div", { class: "pill-group", role: "group", "aria-label": "Mode" }, ["sealed", "open"].map((mode) => h("button", {
        class: S.config.mode === mode ? "current" : null, "aria-pressed": String(S.config.mode === mode),
        "data-key": `switch:${mode}`, onclick: () => { S.config.mode = mode; changed(); },
      }, mode === "sealed" ? "Sealed" : "Open")))),
    unreviewedCard(),
    newItemsCard(),
    instructionsCard(),
    h("div", { class: "layout" },
      h("div", { class: "card tree" }, h("h2", {}, "Project"), h("div", { role: "tree", "aria-label": "Project" }, tree())),
      h("div", {},
        h("div", { class: "card picture" }, picture(), legend()),
        h("div", { class: "panels" }, cloudPanel(), keysPanel(), mcpPanel())),
      h("div", { class: "card" }, details())),
    h("div", { class: "row actions" },
      h("button", { class: "primary", "data-key": "review", disabled: !!S.error, onclick: () => { S.step = 2; render(); } }, "Review")));
}

// No list of seen files, though there is a config: nothing tells what was new
function unreviewedCard() {
  if (!S.data.unreviewed || !S.data.configExists) return null;
  return h("div", { class: "card new-items" },
    h("h2", {}, "No record of this project"),
    h("p", { class: "small" }, "It was moved or copied, or coopedup's record of it was deleted or damaged. Items that were hidden because they were new are not hidden anymore. Check below what the agent will see, hide what it shouldn't, then click Review."));
}

// Items added since the last run, outside the box: hidden until decided.
const undecided = () => S.data.new.filter((p) => !S.visible.has(p) && !ruleFor(p));

function newItemsCard() {
  const items = undecided();
  if (!items.length) return null;
  return h("div", { class: "card new-items" },
    h("div", { class: "row" },
      h("h2", {}, `New since the last run (${items.length})`),
      h("button", { "data-key": "new:all", onclick: () => { items.forEach((p) => S.visible.add(p)); changed(); } }, "Make all visible")),
    h("p", { class: "small" }, "You added these outside the box. They're hidden from the agent until you decide: make them visible, or click one to give it a state."),
    h("ul", { class: "plain new-list" }, items.slice(0, 12).map((path) => h("li", {},
      h("button", { class: "link", "data-key": `new:pick:${path}`, onclick: () => choose(path) }, h("code", {}, path)),
      h("button", { class: "small", "data-key": `new:show:${path}`, onclick: () => toggleVisible(path) }, "Make visible")))),
    items.length > 12 ? h("p", { class: "muted small" }, `…and ${items.length - 12} more (tagged “New” in the list).`) : null);
}

// Sealed hides your CLAUDE.md too: the agent wouldn't read your instructions.
function instructionsCard() {
  const files = S.data.entries.filter((e) => !e.path.includes("/") && UNLOCKABLE.includes(e.path)
    && stateOf(e.path).look === "hidden" && !ruleFor(e.path));
  if (!files.length) return null;
  const names = files.map((e) => e.path);
  return h("div", { class: "card soft hint" },
    h("p", {}, `Your ${names.join(" and ")} ${names.length > 1 ? "are" : "is"} hidden, so the agent won't read your project instructions. `,
      h("button", { "data-key": "open-instructions", onclick: () => { names.forEach((n) => S.config.paths.push({ pattern: n, access: "read-only" })); changed(); } },
        "Make read only")));
}

// The one button that finishes the review: start, when `coopedup run` opened
// this page and is waiting for it; else save
function finishButton() {
  if (S.starting) return null;
  const off = !!S.error || !S.preview;
  if (!S.data.canStart) return h("button", { class: "primary", "data-key": "save", disabled: off, onclick: doSave }, "Save");
  const saves = S.data.unreviewed || S.visible.size || (S.preview && S.preview.changed.length);
  return h("button", { class: "primary", "data-key": "start", disabled: off, onclick: doStart },
    `${saves ? "Save and start" : "Start"} the ${S.data.starts}`);
}

async function doStart() {
  S.starting = true; // no second click
  render();
  const result = await api("/api/start", body());
  if (result.error) { S.starting = false; S.error = result.error; render(); return; }
  S.savedConfig = JSON.stringify(S.config);
  S.visible.clear();
  S.data.new = result.new;
  S.data.unreviewed = false;
  S.data.canStart = false;
  S.notice = `Starting the ${S.data.starts}… look at your terminal. This page turns into the live view.`;
  render();
}

function childrenOf() {
  const kids = new Map();
  for (const entry of S.data.entries) {
    const parent = entry.path.includes("/") ? entry.path.slice(0, entry.path.lastIndexOf("/")) : "";
    if (!kids.has(parent)) kids.set(parent, []);
    kids.get(parent).push(entry);
  }
  return kids;
}

function tree() {
  const kids = childrenOf();
  const rows = [];
  const walk = (parent, depth) => {
    for (const entry of kids.get(parent) || []) {
      rows.push(treeRow(entry, depth, kids.has(entry.path)));
      if (S.open.has(entry.path)) walk(entry.path, depth + 1);
    }
  };
  walk("", 0);
  return rows.length ? rows : h("p", { class: "muted" }, "The project is empty.");
}

function treeRow(entry, depth, hasKids) {
  const { look } = stateOf(entry.path);
  const protectedWhy = S.preview && S.preview.protected[entry.path];
  const open = S.open.has(entry.path);
  const toggle = () => { open ? S.open.delete(entry.path) : S.open.add(entry.path); render(); };
  return h("div", {
    class: `node ${S.selected === entry.path ? "selected" : ""}`,
    role: "treeitem", tabindex: 0, "data-key": `node:${entry.path}`,
    "aria-level": depth + 1, "aria-selected": String(S.selected === entry.path),
    "aria-expanded": hasKids ? String(open) : null,
    onclick: () => choose(entry.path),
    onkeydown: (ev) => { // Enter/Space choose, ←/→ close/open, ↑/↓ move
      if (ev.key === "Enter" || ev.key === " ") choose(entry.path);
      else if (ev.key === "ArrowRight" && hasKids && !open) toggle();
      else if (ev.key === "ArrowLeft" && open) toggle();
      else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        const rows = [...document.querySelectorAll(".node")];
        rows[rows.indexOf(ev.currentTarget) + (ev.key === "ArrowDown" ? 1 : -1)]?.focus();
      } else return;
      ev.preventDefault();
    },
  },
    indent(depth),
    h("span", { class: "twist", onclick: (ev) => {
      if (!hasKids) return;
      ev.stopPropagation();
      toggle();
    } }, hasKids ? (open ? "▾" : "▸") : ""),
    h("span", { class: `chip st-${look}`, title: LOOK[look].name }),
    h("span", { class: "name" }, baseName(entry.path) + (entry.kind === "dir" ? "/" : "")),
    entry.kind === "symlink" ? h("span", { class: "badge link", title: `points to ${entry.link_target}` }, icon("link"), "link") : null,
    protectedWhy ? h("span", { class: "badge lock", title: protectedWhy }, icon("lock", "Protected")) : null,
    isNew(entry.path) ? h("span", { class: "badge new", title: "Added since the last run: hidden until you decide" }, "New") : null,
    entry.warnings.length ? h("span", { class: "badge warn", title: entry.warnings.join("\n") }, icon("warn", "Warning")) : null,
    changesBadge(entry, depth));
}

function changesBadge(entry, depth) {
  const list = depth === 0 ? changesInside().get(entry.path) : null;
  return list ? h("span", { class: "badge changes", title: changesText(list) }, `◆${list.length}`) : null;
}

function indent(depth) {
  const el = h("span", {});
  el.style.width = `${depth}rem`;
  el.style.flex = "none";
  return el;
}

// Read & write is the riskiest state, so it has the caution colour; green is
// only for allowed, used and OK. State -> [cell fill, bar colour]; the same values as the .st-* chips in
// style.css. Hidden is drawn with "out" below the box: both are out of the
// agent's reach; the grey wall tells them apart.
const STATE_COLORS = {
  "read-only": ["#eff6ff", "#3b82f6"], "read-write": ["#fff7ed", "#ea580c"],
  "scratch": ["#ecfeff", "#0891b2"], "hidden": ["#d1d5db", "#6b7280"], "out": ["#ffffff", "#d1d5db"],
};
let pictureWidth = 640;
const AVATAR = "#8b5cf6";

// Is the picture's card now another width than the picture was drawn for? In
// steps of 20, so a scrollbar coming or going can't make it redraw forever.
function fitPicture() {
  const svg = document.querySelector(".picture > svg");
  if (!svg) return false;
  const room = Math.floor(svg.getBoundingClientRect().width / 20) * 20;
  const width = Math.min(640, Math.max(320, room));
  if (!room || Math.abs(width - pictureWidth) < 20) return false;
  pictureWidth = width;
  return true;
}

// The box drawn as an app window: the agent in its title bar, what it can use
// as cells inside, what it can't (hidden or not in the box) in a grey panel
// below, the internet as a pill above. The height grows with the cells.
function picture() {
  const top = S.data.entries.filter((e) => !e.path.includes("/"));
  const shown = top.slice(0, 16);
  const away = (e) => ["out", "hidden"].includes(stateOf(e.path).look);
  const inside = shown.filter((e) => !away(e));
  const outside = shown.filter(away);
  const domains = S.preview ? S.preview.domains : S.data.requiredDomains;
  const sealed = S.config.mode === "sealed";
  // Drawn as wide as its card (fitPicture), so the text keeps its size instead
  // of shrinking with the picture; two columns when three don't fit.
  const width = pictureWidth;
  const narrow = width < 540;
  const cols = narrow ? 2 : 3;
  const edge = narrow ? 4 : 16;
  const pad = narrow ? 12 : 16;
  const cell = { w: 0, h: 30, gap: 9 };
  cell.w = Math.floor((width - 2 * edge - 2 * pad - (cols - 1) * cell.gap) / cols);
  const caption = narrow
    ? ["Out of reach: grey is hidden (the agent", "sees the name, never the contents); white", "is a link that leads nowhere"]
    : ["Out of reach: grey is hidden (the agent sees the name, never the contents);", "white is a link that leads nowhere"];
  const under = (caption.length - 1) * 15; // extra room for the caption's lines
  const step = cell.h + cell.gap;
  const servers = mcpServers().map((x) => x.name);
  const box = { x: edge, y: 104, w: width - 2 * edge, h: 64 + Math.max(Math.ceil(inside.length / cols), 2) * step + 40 + (servers.length ? 34 : 0) };
  const side = { x: edge, y: box.y + box.h + 20, w: box.w, h: 48 + under + Math.max(Math.ceil(outside.length / cols), 1) * step };
  const items = [];

  // The internet, and the one way to it: HTTPS to the allowed websites
  const netW = narrow ? 120 : 200;
  const net = { x: box.x + box.w / 2 - netW / 2, y: 16, w: netW, h: 40 };
  items.push(
    s("line", { x1: box.x + box.w / 2, y1: net.y + net.h, x2: box.x + box.w / 2, y2: box.y, stroke: "#10b981", "stroke-width": 2 }),
    s("rect", { x: box.x + box.w / 2 - 30, y: 66, width: 60, height: 20, rx: 10, fill: "#ecfdf5", stroke: "#a7f3d0" }),
    s("text", { x: box.x + box.w / 2, y: 80, "text-anchor": "middle", fill: "#065f46", class: "label-caption" }, "HTTPS"),
    s("rect", { x: net.x, y: net.y, width: net.w, height: net.h, rx: 20, fill: "#fff", stroke: "#e5e7eb" }),
    globe(net.x + 22, net.y + 20),
    s("text", { x: net.x + 40, y: net.y + 25, class: "label-strong" }, "Internet"),
    s("text", { x: narrow ? box.x + box.w / 2 + 38 : net.x + net.w + 12, y: narrow ? 80 : net.y + 25, class: "label-muted" },
      `${count(domains.length, "website")} allowed`));
  if (S.config.network.serverSideTools) {
    items.push(s("path", {
      d: `M${box.x + (narrow ? 20 : 40)} ${box.y} V${net.y + net.h / 2} H${net.x}`,
      fill: "none", stroke: "#f59e0b", "stroke-width": 2, "stroke-dasharray": "6 4",
    }), ...(narrow ? ["web search:", "around the box"] : ["web search: around the box"]).map((line, i, all) =>
      s("text", { x: box.x + (narrow ? 26 : 48), y: 92 - (all.length - 1 - i) * 15, fill: "#92400e" }, line)));
  }

  // The window: shadow, frame, title bar with the agent
  items.push(
    s("rect", { x: box.x, y: box.y + 3, width: box.w, height: box.h, rx: 16, fill: "#000", opacity: .06 }),
    s("rect", { x: box.x, y: box.y, width: box.w, height: box.h, rx: 16, fill: "#fff", stroke: "#e5e7eb" }),
    s("line", { x1: box.x, y1: box.y + 56, x2: box.x + box.w, y2: box.y + 56, stroke: "#f3f4f6" }),
    agentSymbol(box.x + 34, box.y + 28),
    s("text", { x: box.x + 62, y: box.y + 25, class: "label-strong" }, AGENTS[S.config.agent]),
    s("text", { x: box.x + 62, y: box.y + 41, class: "label-muted" }, "the agent, inside the box"),
    s("rect", { x: box.x + box.w - 82, y: box.y + 18, width: 66, height: 22, rx: 11, fill: "#f5f5f5" }),
    s("text", { x: box.x + box.w - 49, y: box.y + 33, "text-anchor": "middle", class: "label-caption" }, sealed ? "Sealed" : "Open"));

  // Inside: three columns of cells
  const grid = (list, x, y) => list.forEach((entry, i) => items.push(tile(entry,
    x + (i % cols) * (cell.w + cell.gap), y + Math.floor(i / cols) * step, cell)));
  grid(inside, box.x + pad, box.y + 72);
  if (!inside.length) {
    items.push(s("text", { x: box.x + box.w / 2, y: box.y + 110, "text-anchor": "middle", class: "label-muted" },
      "Nothing is open yet: click a file or folder."));
  }

  // MCP servers, inside the box with the agent
  if (servers.length) {
    const line = `MCP servers: ${servers.join(", ")}`;
    items.push(
      s("line", { x1: box.x, y1: box.y + box.h - 68, x2: box.x + box.w, y2: box.y + box.h - 68, stroke: "#f3f4f6" }),
      s("text", { x: box.x + pad, y: box.y + box.h - 47, class: "label-muted" },
        line.length * 7.4 < box.w - 2 * pad ? line : `${count(servers.length, "MCP server")}`));
  }

  // The window's bottom line: secrets passed in
  const keys = S.config.secrets.env;
  const names = `Secrets passed in: ${keys.join(", ")}`;
  const fits = names.length * 7.4 < box.w - 2 * pad; // else only how many
  items.push(
    s("line", { x1: box.x, y1: box.y + box.h - 34, x2: box.x + box.w, y2: box.y + box.h - 34, stroke: "#f3f4f6" }),
    s("text", { x: box.x + pad, y: box.y + box.h - 13, class: "label-muted" },
      !keys.length ? "No secrets passed in" : fits ? names : `${count(keys.length, "secret")} passed in`));

  // Out of reach: hidden, and not in the box
  items.push(
    s("rect", { x: side.x, y: side.y, width: side.w, height: side.h, rx: 12, fill: "#e5e7eb", opacity: .55 }),
    ...caption.map((line, i) => s("text", { x: side.x + pad, y: side.y + 26 + i * 15, class: "label-caption", fill: "#374151" }, line)));
  grid(outside, side.x + pad, side.y + 40 + under);
  if (!outside.length) {
    items.push(s("text", { x: side.x + pad, y: side.y + 60 + under, fill: "#374151" },
      narrow ? "Nothing: the agent can use all of the above." : "Nothing: the agent can use everything shown above."));
  }

  const height = side.y + side.h + (top.length > shown.length ? 32 : 12);
  if (top.length > shown.length) {
    items.push(s("text", { x: width / 2, y: height - 10, "text-anchor": "middle", class: "label-muted" },
      `+${top.length - shown.length} more in the list`));
  }
  return s("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "The box, its files and the internet" }, items);
}

// One top-level file or folder: a cell with its state's bar, like an event
// in a calendar. Hover, focus and live flashes restyle its rect (style.css).
function tile(entry, x, y, cell) {
  const { look } = stateOf(entry.path);
  const [fill, bar] = STATE_COLORS[look];
  const name = baseName(entry.path);
  const label = `${entry.path}: ${LOOK[look].name}${isNew(entry.path) ? " (new since the last run)" : ""}`;
  const room = Math.floor((cell.w - 44 - (changesInside().has(entry.path) ? 32 : 0)) / 7.2);
  const pick = () => {
    if (S.step === 4) { S.live.tile = S.live.tile === entry.path ? null : entry.path; render(); return; }
    choose(entry.path);
  };
  return s("g", {
    class: `tile ${flashClass(entry.path)}`, tabindex: 0, role: "button",
    "aria-label": label, "data-key": `tile:${entry.path}`,
    onclick: pick, onkeydown: onEnter(pick),
  },
    s("title", {}, label),
    s("rect", {
      x, y, width: cell.w, height: cell.h, rx: 6, fill,
      stroke: look === "scratch" ? bar : "#e5e7eb", "stroke-width": 1.5,
      "stroke-dasharray": look === "scratch" ? "5 3" : null,
    }),
    s("path", { d: `M${x + 6} ${y + 7} v${cell.h - 14}`, stroke: bar, "stroke-width": 3, "stroke-linecap": "round" }),
    tileIcon(entry, x + 14, y + 9, look === "out" ? "#6b7280" : "#111"),
    s("text", { x: x + 34, y: y + 19, fill: look === "out" ? "#6b7280" : "#111" },
      name.length > room ? `${name.slice(0, room - 1)}…` : name),
    tileChanges(entry, x + cell.w - 34, y + 7),
    isNew(entry.path) ? s("circle", { cx: x + cell.w - 8, cy: y + 8, r: 3.5, fill: "#f59e0b", "aria-hidden": "true" }) : null);
}

// A generic robot (no product logo) in a round avatar at cx, cy
function agentSymbol(cx, cy) {
  return s("g", { "aria-hidden": "true" },
    s("circle", { cx, cy, r: 18, fill: AVATAR }),
    s("line", { x1: cx, y1: cy - 12, x2: cx, y2: cy - 8, stroke: "#fff", "stroke-width": 2 }),
    s("circle", { cx, cy: cy - 13, r: 2, fill: "#fff" }),
    s("rect", { x: cx - 11, y: cy - 8, width: 22, height: 17, rx: 6, fill: "#fff" }),
    s("circle", { cx: cx - 4.5, cy: cy - 1, r: 2.2, fill: "#111" }),
    s("circle", { cx: cx + 4.5, cy: cy - 1, r: 2.2, fill: "#111" }));
}

// A simple globe, 16 across, centred on cx, cy
function globe(cx, cy) {
  const line = { fill: "none", stroke: "#111", "stroke-width": 1.4 };
  return s("g", { "aria-hidden": "true" },
    s("circle", { cx, cy, r: 8, ...line }),
    s("ellipse", { cx, cy, rx: 3.5, ry: 8, ...line }),
    s("path", { d: `M${cx - 8} ${cy} h16`, ...line }));
}

// A small folder, file or link drawing, 13 by 12
function tileIcon(entry, x, y, color) {
  const d = entry.kind === "symlink" ? `M${x + 2} ${y + 10} l8.5 -8.5 M${x + 4} ${y + 1.5} h6.5 v6.5` : entry.kind === "dir"
    ? `M${x} ${y + 1} h5 l2 2 h6 v9 h-13 z`
    : `M${x + 1} ${y} h7 l4 4 v8 h-11 z M${x + 8} ${y} v4 h4`;
  return s("path", { d, fill: "none", stroke: color, "stroke-width": 1.4, "stroke-linejoin": "round" });
}

function tileChanges(entry, x, y) {
  const list = changesInside().get(entry.path);
  if (!list) return null;
  return s("g", {},
    s("title", {}, changesText(list)),
    s("rect", { x, y, width: 28, height: 16, rx: 8, fill: "#fef3c7", stroke: "#fde68a" }),
    s("text", { x: x + 14, y: y + 12, "text-anchor": "middle", fill: "#92400e" }, `◆${list.length}`));
}

const KEY = [
  ["hidden", "The agent sees the name, but an empty folder or an empty file behind it.", ".env hidden: the agent opens an empty file"],
  ["read-only", "The agent can open it, but not change it.", "docs/ read only: it reads the docs, edits fail"],
  ["read-write", "The agent can read and change it. Changes land in your real project.", "src/ read & write: it edits your code"],
  ["scratch", "An empty folder the agent can write in. Everything in it is lost when the box stops; your real folder is never touched.", "results/ scratch: its outputs vanish at stop"],
];
const BADGES = [
  ["lock", "Protected", "Never writable, so nothing can be planted there that runs on your computer later.", ".git/hooks, .vscode/, .env"],
  ["◆", "Changed inside", "Something inside this folder is handled differently. Hover the badge for the list.", "trials ◆2"],
  ["link", "Link", "Points somewhere else. A link that leads outside the project leads nowhere in the box.", "data, a link"],
  ["New", "New", "Added since the last run, outside the box: hidden until you decide.", "exports/ New"],
  ["warn", "Warning", "Looks sensitive: a secret, ignored by git, or very large. Consider hiding it.", ".env, a secret"],
];

function legend() {
  const open = () => S.keyOpen ?? !(S.data.configExists || S.saved);
  return h("details", { class: "key", open: open(), ontoggle: (ev) => { // also fires when drawn open
    if (ev.target.isConnected && ev.target.open !== open()) S.keyOpen = ev.target.open;
  } },
    h("summary", {}, "Key: what each look means"),
    h("table", {},
      h("tbody", {},
        KEY.map(([state, meaning, example]) => h("tr", {},
          h("td", {}, h("span", { class: `chip st-${state}` })),
          h("th", { scope: "row" }, LOOK[state].name),
          h("td", {}, meaning),
          h("td", { class: "example" }, example))),
        BADGES.map(([mark, name, meaning, example]) => h("tr", {},
          h("td", { class: "mark" }, ICONS[mark] ? icon(mark) : mark),
          h("th", { scope: "row" }, name),
          h("td", {}, meaning),
          h("td", { class: "example" }, example))))));
}

// Allowed sites with a line of their own: every one that no fully allowed
// group switch stands for, so an allowed site is never missing from the list.
function singleSites(allow, groups) {
  const covered = new Set(Object.values(groups).filter((g) => g.every((d) => allow.includes(d))).flat());
  return allow.filter((d) => !covered.has(d));
}

function cloudPanel() {
  const net = S.config.network;
  const input = h("input", { type: "text", placeholder: "example.org", "aria-label": "Add a website" });
  const add = () => {
    const domain = input.value.trim().toLowerCase();
    input.value = "";
    if (domain && !net.allow.includes(domain)) net.allow.push(domain);
    changed();
  };
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter") add(); });
  return h("div", { class: "card" },
    h("h2", {}, "Websites"),
    S.data.requiredDomains.map((d) => h("div", { class: "domain" }, h("code", {}, breakable(d, /(?=\.)/)), h("span", { class: "pill" }, icon("lock"), "needed"))),
    Object.entries(S.data.groups).map(([name, domains]) => {
      const on = domains.every((d) => net.allow.includes(d));
      return h("label", { class: "toggle" },
        h("input", { type: "checkbox", checked: on, onchange: () => {
          net.allow = on ? net.allow.filter((d) => !domains.includes(d)) : [...net.allow, ...domains.filter((d) => !net.allow.includes(d))];
          changed();
        } }),
        h("span", {}, name, h("br"), h("span", { class: "muted small" }, breakable(domains.join(", "), /(?=\.)/))));
    }),
    singleSites(net.allow, S.data.groups).map((d) =>
      h("div", { class: "domain" }, h("code", {}, breakable(d, /(?=\.)/)),
        h("button", { onclick: () => { net.allow = net.allow.filter((x) => x !== d); changed(); } }, "Remove"))),
    h("div", { class: "row add" }, input, h("button", { onclick: add }, "Add")),
    h("p", { class: "muted small" }, "Every website you add is a place data could be sent to. Connections made straight to an IP address are blocked, but not shown in the live view."),
    h("label", { class: "toggle" },
      h("input", { type: "checkbox", checked: net.serverSideTools, onchange: () => { net.serverSideTools = !net.serverSideTools; changed(); } }),
      h("span", {}, "Allow web search and web fetch", h("br"),
        h("span", { class: "muted small" }, "These run on the provider's servers, around the box: your firewall can't see or block them."))));
}

function keysPanel() {
  const env = S.config.secrets.env;
  const input = h("input", { type: "text", placeholder: "GH_TOKEN", "aria-label": "Add a secret variable name" });
  const add = () => {
    const name = input.value.trim();
    input.value = "";
    if (name && !env.includes(name)) env.push(name);
    changed();
  };
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter") add(); });
  return h("div", { class: "card" },
    h("h2", {}, "Secrets"),
    env.length ? env.map((n) => h("div", { class: "domain" }, h("code", {}, n),
      h("button", { onclick: () => { S.config.secrets.env = env.filter((x) => x !== n); changed(); } }, "Remove")))
      : h("p", { class: "muted" }, "None. That's the safest choice."),
    h("div", { class: "row add" }, input, h("button", { onclick: add }, "Add")),
    h("p", { class: "muted small" }, "The agent can read every secret you pass in. Only the variable's name is saved; its value is taken from your environment when the box starts."));
}

// MCP servers installed in the box (plan Phase 17a). The page only collects
// the fields; config.py checks them, and a problem shows in the banner.
const SOURCES = { npm: { word: "npm", example: "some-server@1.2.3" }, pip: { word: "PyPI", example: "some-server==1.2.3" } };
const mcpServers = () => (S.config.mcp ? S.config.mcp.servers : []);
const serverText = (server) => {
  const [source, pkg] = Object.entries(server.install)[0];
  return `${pkg} from ${SOURCES[source] ? SOURCES[source].word : source}`;
};

function removeServer(name) {
  S.config.mcp.servers = mcpServers().filter((x) => x.name !== name);
  if (!S.config.mcp.servers.length) delete S.config.mcp; // as the saved config has it
  changed();
}

function mcpPanel() {
  const form = S.mcpForm;
  const field = (label, key, placeholder) => h("label", { class: "field" }, h("span", { class: "small" }, label),
    h("input", { type: "text", placeholder, "aria-label": label, "data-key": key }));
  const name = field("Server name", "mcp:name", "files");
  const pkg = field("Package and exact version", "mcp:package", SOURCES[form.source].example);
  const command = field("Command and its arguments", "mcp:command", "some-server /workspace");
  const sites = field("Websites it needs (optional)", "mcp:sites", "api.example.org");
  const value = (label) => label.querySelector("input").value.trim();
  const add = () => {
    const missing = [name, pkg, command].find((f) => !value(f));
    if (missing) { missing.querySelector("input").focus(); return; }
    S.config.mcp ??= { servers: [] };
    S.config.mcp.servers.push({
      name: value(name),
      install: { [form.source]: value(pkg) },
      // ponytail: split on spaces; an argument with a space needs the config file
      command: value(command).split(/\s+/),
      env: S.config.secrets.env.filter((n) => form.secrets.has(n)),
      domains: value(sites).toLowerCase().split(/[\s,]+/).filter(Boolean),
      ask: form.ask,
    });
    for (const f of [name, pkg, command, sites]) f.querySelector("input").value = "";
    form.secrets.clear();
    form.ask = true;
    changed();
  };
  for (const f of [name, pkg, command, sites]) f.querySelector("input").addEventListener("keydown", (ev) => { if (ev.key === "Enter") add(); });
  const env = S.config.secrets.env;
  return h("div", { class: "card" },
    h("h2", {}, "MCP servers"),
    mcpServers().length ? mcpServers().map((server) => h("div", { class: "domain" },
      h("span", { class: "server" }, h("strong", {}, server.name), h("br"),
        h("span", { class: "muted small" }, breakable(serverText(server), /(?<=[/@])/)),
        server.domains.length ? [h("br"), h("span", { class: "muted small" }, "Websites: ", breakable(server.domains.join(", "), /(?=\.)/))] : null,
        server.env.length ? [h("br"), h("span", { class: "muted small" }, `Secrets: ${server.env.join(", ")}`)] : null,
        askToggle(server.ask, `mcp-ask:${server.name}`, () => { server.ask = !server.ask; changed(); })),
      h("button", { "data-key": `mcp-remove:${server.name}`, onclick: () => removeServer(server.name) }, "Remove")))
      : h("p", { class: "muted" }, "None. No MCP server loads in the box."),
    h("details", { class: "add-server", open: form.open, ontoggle: (ev) => { form.open = ev.target.open; } },
      h("summary", { "data-key": "mcp:open" }, "Add a server"),
      name,
      h("label", { class: "field" }, h("span", { class: "small" }, "Installed from"),
        h("select", { "aria-label": "Installed from", "data-key": "mcp:source", onchange: (ev) => { form.source = ev.target.value; render(); } },
          Object.entries(SOURCES).map(([key, { word }]) => h("option", { value: key, selected: form.source === key }, word)))),
      pkg, command,
      env.length ? h("div", { class: "field" }, h("span", { class: "small" }, "Secrets it gets"),
        env.map((n) => h("label", { class: "toggle" },
          h("input", { type: "checkbox", checked: form.secrets.has(n), "data-key": `mcp:secret:${n}`,
            onchange: () => { if (!form.secrets.delete(n)) form.secrets.add(n); } }),
          h("code", {}, n)))) : null,
      sites,
      askToggle(form.ask, "mcp:ask", () => { form.ask = !form.ask; }),
      h("button", { "data-key": "mcp:add", onclick: add }, "Add server")),
    h("p", { class: "muted small" }, "A server runs inside the box like the agent: it sees what the agent sees and reaches only the allowed websites. It's downloaded when the box is built, outside the firewall, and only its own version is fixed: pick servers you trust. Claude Code starts it after you answer its \u201ctrust this folder?\u201d question in the box. Servers on your computer can never be reached."));
}

// Ask before each use: a locked rule in the box, so even auto mode asks you
function askToggle(on, key, flip) {
  return h("label", { class: "toggle" },
    h("input", { type: "checkbox", checked: on, "data-key": key, onchange: flip }),
    h("span", {}, "Ask before each use", h("br"),
      h("span", { class: "muted small" }, "Claude Code asks you before every call to this server, even in auto mode.")));
}

function details() {
  const entry = S.data.entries.find((e) => e.path === S.selected);
  if (!entry) {
    return h("div", {}, h("h2", {}, "Choose something"),
      h("p", { class: "muted" }, "Click a file or folder in the list or the picture to decide what the agent can do with it."));
  }
  const { look, rule } = stateOf(entry.path);
  const protectedWhy = S.preview && S.preview.protected[entry.path];
  const own = ruleFor(entry.path);
  const outsideLink = entry.kind === "symlink" && entry.outside;
  const isDir = entry.kind === "dir" || (entry.kind === "symlink" && !entry.outside);
  const choices = ["hidden", "read-only", "read-write", "scratch"];
  return h("div", {},
    h("h2", {}, h("code", {}, breakable(entry.path))),
    h("p", { class: "muted small" }, `${entry.kind}, ${size(entry.size)}`,
      entry.gitignored ? ", ignored by git" : ""),
    entry.kind === "symlink" ? h("p", {}, icon("link"), " A link to ", h("code", {}, entry.link_target),
      entry.outside ? ", outside the project. In the box it leads nowhere unless you open it." : ".") : null,
    entry.warnings.length ? h("ul", { class: "plain warnings" }, entry.warnings.map((w) => h("li", {}, icon("warn"), ` ${w}`))) : null,
    h("div", { class: "explain" },
      h("b", {}, `In the box: ${LOOK[look].name}. `), LOOK[look].words, " ",
      h("span", { class: "muted small" }, rule ? `Decided by the rule “${rule}”.` : `Decided by the ${S.config.mode} mode.`)),
    protectedWhy ? (UNLOCKABLE.includes(baseName(entry.path)) && !entry.path.startsWith(".claude/")
      ? h("p", {}, icon("lock"), ` Protected: ${protectedWhy}. Read only in the box, unless you choose Read & write for this exact file.`)
      : h("p", {}, icon("lock"), ` Protected: ${protectedWhy}. It is never writable in the box.`)) : null,
    protectedWhy && look === "read-write" ? h("div", { class: "explain warn" },
      "Unlocked: any agent you run in this folder outside the box will follow what the agent writes here. ",
      "After each run, coopedup shows you every change.") : null,
    S.data.new.includes(entry.path) && !own ? h("div", { class: "explain new" },
      S.visible.has(entry.path)
        ? "New since the last run, and you made it visible: it follows the folder above it."
        : "New since the last run: hidden until you decide. Make it visible, or choose a state below.",
      " ", h("button", { class: "small", "data-key": `new:toggle:${entry.path}`, onclick: () => toggleVisible(entry.path) },
        S.visible.has(entry.path) ? "Hide it again" : "Make visible")) : null,
    // Solid outline: this path's own rule. Dashed: what it gets now from a
    // wider rule, the mode or a protection.
    h("div", { class: "state-buttons" }, choices.map((access) => h("button", {
      class: own && own.access === access ? "chosen" : look === access ? "inherited" : null,
      "aria-pressed": String(look === access),
      disabled: (outsideLink && access !== "hidden") || (access === "scratch" && !isDir),
      title: LOOK[access].words,
      onclick: () => setRule(entry.path, access),
    }, h("span", { class: `chip st-${access}` }), LOOK[access].name))),
    !own && choices.includes(look) ? h("p", { class: "muted small" },
      "The dashed button is what it gets now. Click one to give this path its own rule.") : null,
    outsideLink ? h("p", { class: "muted small" }, "Opening paths outside the project isn't supported yet.") : null,
    own ? h("button", { onclick: () => removeRule(entry.path) }, "Remove this rule") : null,
    wildcards(entry, own));
}

function wildcardsFor(path) {
  const parts = path.split("/");
  const found = new Set();
  for (let i = 0; i < parts.length - 1; i++) {
    found.add(parts.map((p, j) => (j === i ? "*" : p)).join("/"));
  }
  if (parts.length > 1) found.add(`**/${parts[parts.length - 1]}`);
  return [...found];
}

async function loadCounts(path) {
  const patterns = wildcardsFor(path).filter((p) => !(p in S.counts));
  if (!patterns.length) return;
  const result = await api("/api/expand", patterns);
  if (!result.error) Object.assign(S.counts, result.counts);
  render();
}

function wildcards(entry, own) {
  const patterns = wildcardsFor(entry.path);
  if (!patterns.length) return null;
  return h("div", {},
    h("h2", {}, "Same rule for every one like this"),
    own ? null : h("p", { class: "muted small" }, "Choose a state above first."),
    patterns.map((p) => h("div", { class: "domain pattern" },
      h("span", {}, h("code", {}, breakable(p)), " ", h("span", { class: "muted small" },
        p in S.counts ? `matches ${S.counts[p]} now` : "…")),
      h("button", { disabled: !own || ruleFor(p), onclick: () => setRule(p, own.access) },
        ruleFor(p) ? "In use" : "Use this rule"))));
}

// ---------- 3. review ----------

// Short list of names, as code
const names = (paths) => paths.slice(0, 20).flatMap((p, i) => [i ? ", " : "", h("code", {}, p)])
  .concat(paths.length > 20 ? [` and ${paths.length - 20} more`] : []);


function review() {
  const c = S.config;
  const words = S.data.accessWords;
  const preview = S.preview;
  const seen = S.data.entries.filter((e) => !e.path.includes("/")
    && ["read-write", "read-only"].includes(stateOf(e.path).look)).map((e) => e.path);
  const waiting = undecided();
  return h("div", { class: "stack narrow" },
    h("div", {}, h("h1", {}, "Review"),
      h("p", { class: "lead" }, "What the box will be, in plain words, and every file that will change.")),
    h("div", { class: "card" },
      h("h2", {}, "In plain words"),
      h("ul", { class: "plain" },
        h("li", {}, c.mode === "sealed"
          ? "Sealed: everything at the top of the project is hidden, except what is opened below."
          : "Open: the whole project is in the box, except what is hidden below."),
        seen.length ? h("li", {}, "Visible at the top of the project: ", ...names(seen), ".") : null,
        h("li", {}, "The agent sees the names of hidden files and folders, never what's inside them."),
        waiting.length ? h("li", {}, `${count(waiting.length, "item")} added since the last run ${waiting.length === 1 ? "stays" : "stay"} hidden until you decide: `, ...names(waiting), ".") : null,
        c.paths.map((r) => h("li", {}, h("code", {}, r.pattern), `: ${plain(words[r.access])}.`)),
        h("li", {}, `It can reach ${preview ? count(preview.domains.length, "website") : "? websites"}, over HTTPS only.`),
        h("li", {}, c.network.serverSideTools ? "Web search and fetch are allowed (outside your firewall)." : "Web search and fetch are blocked."),
        h("li", {}, c.secrets.env.length ? `Secrets passed in: ${c.secrets.env.join(", ")}.` : "No secrets are passed in."),
        h("li", {}, mcpServers().length
          ? ["MCP servers in the box: ", ...mcpServers().flatMap((x, i) => [i ? "; " : "", h("code", {}, x.name), ` (${serverText(x)}${x.domains.length ? `, reaches ${x.domains.join(", ")}` : ""}${x.ask ? ", asks before each use" : ""})`]), "."]
          : "No MCP server loads in the box."),
        h("li", {}, "Git hooks and config, Claude and editor settings, .env and .envrc files are never writable in the box. CLAUDE.md and AGENTS.md only if you unlock them."))),
    preview && preview.notes.length ? h("div", { class: "card" }, h("h2", {}, "Notes"),
      h("ul", { class: "plain" }, preview.notes.map((n) => h("li", {}, n)))) : null,
    h("div", { class: "card soft" },
      h("h2", {}, "Known limits"),
      h("ul", { class: "plain" },
        h("li", {}, "Files ever committed stay in git history: run coopedup verify, which checks it."),
        h("li", {}, "The agent's own logs contain whatever it read."),
        mcpServers().length ? h("li", {}, "MCP servers are downloaded outside the firewall when the box is built; only their own version is fixed.") : null,
        h("li", {}, "Code the agent writes runs when you run it outside the box: review changes first."),
        h("li", {}, "Files you add while the box is running are visible to the agent at once. Add confidential files while it's stopped."))),
    h("div", { class: "card" },
      h("h2", {}, preview && preview.changed.length ? `Files that will change (${preview.changed.length})` : "Nothing to change"),
      preview && preview.changed.length ? h("ul", { class: "plain small" }, preview.changed.map((f) => h("li", {}, h("code", {}, f)))) : null,
      preview && preview.diff ? diffView(preview.diff) : null),
    h("div", { class: "row" },
      h("button", { onclick: () => { S.step = 1; render(); } }, "Back"),
      finishButton()));
}

// The diff with added lines green and removed lines red (text only, no HTML)
function diffView(diff) {
  return h("pre", { class: "diff" }, diff.split("\n").map((line) => h("span", {
    class: /^(\+\+\+|---|@@)/.test(line) ? "head" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : null,
  }, line)));
}

async function doSave() {
  const result = await api("/api/save", body());
  if (result.error) { S.error = result.error; render(); return; }
  S.visible.clear();
  S.data.new = result.new;
  S.data.unreviewed = false;
  S.saved = result.written;
  S.savedConfig = JSON.stringify(S.config);
  S.notice = null;
  S.step = 3;
  await refresh();
}

// ---------- 4. next steps ----------

function nextSteps() {
  const copy = (command) => h("div", { class: "copy" }, h("code", {}, command),
    h("button", { onclick: (ev) => {
      navigator.clipboard.writeText(command).then(() => { ev.target.textContent = "Copied"; });
    } }, "Copy"));
  return h("div", { class: "stack narrow" },
    h("div", {}, h("h1", {}, "Saved"),
      h("p", { class: "lead" }, "These files are meant to be committed, so your teammates get the same box.")),
    h("div", { class: "steps-grid" },
      h("div", { class: "card soft" },
        h("span", { class: "num" }, "1"),
        h("h2", {}, "Prove the box holds"),
        h("p", { class: "muted" }, "Plants test files in the hidden places and searches the box for them. Run it in your terminal, in the project folder:"),
        copy("coopedup verify")),
      h("div", { class: "card soft" },
        h("span", { class: "num" }, "2"),
        h("h2", {}, "Start the agent in the box"),
        h("p", { class: "muted" }, "Then watch it in the Live tab of this page."),
        copy("coopedup run"))),
    h("div", { class: "card" },
      h("h2", {}, S.saved && S.saved.length ? `Wrote ${count(S.saved.length, "file")}` : "Everything was already up to date"),
      S.saved && S.saved.length ? h("ul", { class: "plain small" }, S.saved.map((f) => h("li", {}, h("code", {}, f)))) : null));
}

// ---------- 5. live view ----------
// For awareness, not security: the box is the protection. Everything shown
// here comes from the session log the server streams; the server has already
// labelled each event with what the box gives that path.

function openSession(id) {
  const live = S.live;
  if (live.source) live.source.close();
  Object.assign(live, { id, events: [], ended: false, flash: {}, tile: null });
  live.source = new EventSource(`/api/events?token=${encodeURIComponent(TOKEN)}&session=${encodeURIComponent(id)}`);
  live.source.onmessage = (message) => {
    let event;
    try { event = JSON.parse(message.data); } catch { return; }
    live.events.push(event);
    const top = topOf(event);
    if (top) live.flash[top] = { wall: !!event.wall, until: Date.now() + 1500 };
    scheduleRender();
  };
  live.source.addEventListener("end", () => {
    live.ended = true;
    live.source.close();
    scheduleRender();
  });
  render();
}

let renderQueued = false;
function scheduleRender() { // at most a few redraws a second, however busy
  if (renderQueued) return;
  renderQueued = true;
  setTimeout(() => { renderQueued = false; render(); }, 250);
}
setInterval(() => { // let flashes fade
  if (S.step === 4 && Object.values(S.live.flash).some((f) => f.until > Date.now() - 600)) render();
}, 500);

function topOf(event) {
  return event.kind === "file" && event.path ? event.path.split("/")[0] : null;
}

function flashClass(path) {
  if (S.step !== 4) return "";
  const flash = S.live.flash[path];
  if (!flash || flash.until < Date.now()) return "";
  return flash.wall ? "flash-wall" : "flash-ok";
}

const SOURCE_WORDS = { observed: "seen by coopedup", reported: "reported by the agent", system: "coopedup" };
const OP_WORDS = { open: "opened", read: "read", write: "changed", create: "created", delete: "deleted" };

function describe(event) {
  if (event.kind === "file") {
    const look = LOOK[event.access || "out"];
    return [`${OP_WORDS[event.op] || event.op} ${event.path || "/workspace"}${event.n > 1 ? ` (×${event.n})` : ""}`,
      event.wall ? `${look.name}: it found nothing` : look.name];
  }
  if (event.kind === "dns") return [`looked up ${event.name}`, event.allowed ? "allowed" : "blocked"];
  if (event.kind === "tool") {
    const phase = { try: "wants to use", ok: "used", failed: "failed with" }[event.phase] || event.phase;
    return [`${phase} ${event.tool}${event.detail ? `: ${event.detail}` : ""}`, event.phase === "failed" ? "failed" : ""];
  }
  if (event.kind === "start") return ["the box started", `${event.watched} folders watched`];
  return [event.message || event.kind, "warning"];
}

// The live screen's top part changes only when these do
const liveHead = () => `${S.live.id}|${S.live.ended}|${S.data.sessions.length}|${!!S.report}`;

function liveScreen() {
  const live = S.live;
  const sessions = S.data.sessions;
  return h("div", { class: "stack", "data-head": liveHead() },
    h("div", { class: "row" },
      h("h1", {}, "Live view"),
      live.id ? h("span", { class: `pill ${live.ended ? "" : "live"}` }, live.ended ? "finished" : "● live") : null,
      h("select", { "aria-label": "Session", onchange: (ev) => openSession(ev.target.value) },
        h("option", { value: "", disabled: true, selected: !live.id }, "Choose a session…"),
        sessions.map((x) => h("option", { value: x.id, selected: x.id === live.id },
          `${x.id.replace(/(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})\d{2}/, "$1-$2-$3 $4:$5")} · ${x.mode}${x.ended ? "" : " (running)"} · ${count(x.events, "event")}`)))),
    h("p", { class: "lead" }, "This shows what the agent tried and what it got. It is for awareness: the box itself is what protects you. Connections made straight to an IP address, without a name, are blocked but not shown here."),
    reportCard(),
    liveBody());
}

// Rule 12b: sent once by the server when the run ends, and kept only here
function watchReport() {
  const source = new EventSource(`/api/report?token=${encodeURIComponent(TOKEN)}`);
  source.onmessage = (message) => {
    source.close(); // or it would connect again and get the same report
    S.report = JSON.parse(message.data);
    if (stopped) showClosed(); // add it to the last screen
    else render();
  };
}

function reportCard() {
  if (!S.report) return null;
  const { changes, diff } = S.report;
  return h("div", { class: "card report", role: "alert" },
    h("div", { class: "row" },
      h("h2", {}, "Look before you go on"),
      h("span", { class: "badge bad" }, icon("warn"), "After the run")),
    changes.length ? h("p", {}, "These could run on your computer later. Look before you open or commit them:") : null,
    changes.length ? h("ul", { class: "plain small" }, changes.map((line) => h("li", {}, h("code", {}, breakable(line))))) : null,
    diff ? h("p", {}, "The agent changed files you unlocked. Any agent you run here outside the box will follow them:") : null,
    diff ? diffView(diff) : null,
    h("p", { class: "muted small" }, "This isn't saved: it's only here and in your terminal."));
}

function liveBody() {
  const live = S.live;
  const walls = live.events.filter((e) => e.wall);
  const shown = live.events
    .filter((e) => !live.onlyWalls || e.wall)
    .filter((e) => !live.tile || topOf(e) === live.tile)
    .slice(-300).reverse();
  const names = new Map();
  for (const e of live.events.filter((e) => e.kind === "dns")) {
    const seen = names.get(e.name) || { allowed: e.allowed, n: 0 };
    seen.n += 1;
    names.set(e.name, seen);
  }
  return !live.id ? h("div", { class: "card soft" }, h("p", {}, "Start the agent with coopedup run to watch it here, or pick a past session above.")) :
    h("div", { class: "layout live" },
      h("div", { class: "card" },
        h("h2", {}, "Counts"),
        h("p", { class: "big" }, String(live.events.length), h("span", { class: "muted small" }, ` event${live.events.length === 1 ? "" : "s"}`)),
        h("p", { class: `big ${walls.length ? "bad" : ""}` }, String(walls.length), h("span", { class: "muted small" }, ` blocked attempt${walls.length === 1 ? "" : "s"}`)),
        h("h2", {}, "Websites it looked up"),
        names.size ? h("ul", { class: "plain small" }, [...names].map(([name, x]) => h("li", {},
          icon(x.allowed ? "allowed" : "blocked", x.allowed ? "allowed" : "blocked"), " ", h("code", {}, name), ` ×${x.n} `,
          x.allowed ? null : h("button", { onclick: () => allowWebsite(name) }, "Allow next time"))))
          : h("p", { class: "muted small" }, "None yet.")),
      h("div", { class: "card picture" },
        picture(),
        h("p", { class: "muted small" }, "Cells flash green when the agent uses something, dashed red when it hits a wall. Click a tile to see only its events.")),
      h("div", { class: "card" },
        h("h2", {}, "What happened"),
        h("div", { class: "row" },
          h("label", { class: "toggle" },
            h("input", { type: "checkbox", checked: live.onlyWalls, onchange: () => { live.onlyWalls = !live.onlyWalls; render(); } }),
            h("span", {}, "Only things that hit a wall")),
          live.tile ? h("button", { onclick: () => { live.tile = null; render(); } }, `Showing ${live.tile} only ✕`) : null),
        h("table", { class: "events" }, h("tbody", {}, shown.map((e) => {
          const [what, result] = describe(e);
          return h("tr", { class: e.wall ? "wall" : null },
            h("td", { class: "time" }, new Date(e.t * 1000).toLocaleTimeString()),
            h("td", {}, what, h("div", { class: "muted small" }, SOURCE_WORDS[e.src] || e.src)),
            h("td", {}, result,
              e.wall && e.kind === "file" && e.path ? h("div", {}, h("button", { onclick: () => openInBox(e.path) }, "Open in the box editor")) : null));
        }))),
        shown.length ? null : h("p", { class: "muted small" }, "Nothing yet.")));
}

function allowWebsite(name) {
  if (!S.config.network.allow.includes(name)) S.config.network.allow.push(name);
  S.notice = `${name} will be allowed after you save and start the agent again.`;
  S.step = 2;
  changed();
}

function openInBox(path) {
  const parts = path.split("/");
  for (let i = 1; i < parts.length; i++) S.open.add(parts.slice(0, i).join("/"));
  S.selected = S.data.entries.some((e) => e.path === path) ? path : parts[0];
  S.step = 1;
  loadCounts(S.selected);
  render();
}

// ---------- closing ----------

let pinger = null;
let stopped = false;
let closeAsked = false;

const UNSAVED = "Your choices aren't saved yet. Click “Close without saving” to stop anyway, or go to Review.";
const unsaved = () => !!S.config && (JSON.stringify(S.config) !== S.savedConfig || S.visible.size > 0);
function closeArmed() { // called by render; drops the question once nothing is unsaved
  if (closeAsked && !unsaved()) {
    closeAsked = false;
    if (S.notice === UNSAVED) S.notice = null;
  }
  return closeAsked;
}

// Choices live only in this page until saved: the first Close asks, in the
// page (no browser dialog), the second one stops.
function onClose() {
  setMenu(false); // so the question below can be seen
  if (unsaved() && !closeAsked) {
    closeAsked = true;
    S.notice = UNSAVED;
    render();
    return;
  }
  closeApp();
}

window.addEventListener("beforeunload", (ev) => { // closing or reloading the tab
  if (!stopped && unsaved()) ev.preventDefault();
});

function showClosed() {
  stopped = true;
  clearInterval(pinger);
  document.body.replaceChildren(h("main", { class: S.report ? "closed wide" : "closed" },
    h("h1", {}, "coopedup has stopped"),
    h("p", { class: "muted" }, "You can close this tab. To open the setup page again, run coopedup gui in your project folder."),
    reportCard()),
    document.querySelector("footer")); // every page ends with it
  if (!S.report) window.close(); // browsers allow this only for some tabs
}

async function closeApp() {
  try { await api("/api/close", {}); } catch { /* already gone */ }
  showClosed();
}

function watchServer() {
  let misses = 0;
  pinger = setInterval(async () => {
    try {
      const response = await fetch("/api/ping", { headers: { "X-Coopedup-Token": TOKEN } });
      misses = response.ok ? 0 : misses + 1;
      const answer = response.ok ? await response.json() : {};
      if (answer.live && S.data && !S.data.live) goLive(answer.live);
    } catch {
      misses += 1;
    }
    if (misses >= 2) showClosed(); // Ctrl+C in the terminal, or the computer slept
  }, 2000);
}

// `coopedup run` started the agent: this page becomes its live view
function goLive(session) {
  S.data.live = session;
  S.data.canStart = S.starting = false;
  S.notice = null;
  S.step = 4;
  openSession(session);
  render();
}

// ---------- start ----------

document.getElementById("close").addEventListener("click", onClose);
document.getElementById("menu").addEventListener("click", () => setMenu(!document.body.classList.contains("menu-open")));
document.addEventListener("keydown", (ev) => {
  if (ev.key !== "Escape" || !document.body.classList.contains("menu-open")) return;
  setMenu(false);
  document.getElementById("menu").focus();
});
matchMedia("(max-width: 767px)").addEventListener("change", () => setMenu(false));
addEventListener("resize", () => { if (fitPicture()) render(); });
setMenu(false);
watchServer();
watchReport();

(async () => {
  try {
    S.data = await api("/api/state");
    if (S.data.error) throw new Error(S.data.error);
    S.config = S.data.config;
    S.savedConfig = JSON.stringify(S.config);
    S.step = S.data.live ? 4 : S.data.configExists && !S.data.configError ? 1 : 0;
    if (S.data.live) openSession(S.data.live);
    await refresh();
    if (S.data.configError) {
      S.notice = `Your .coopedup/config.json can't be used (${S.data.configError}). ` +
        "The page starts from a fresh, safe setup; saving replaces that file, and you see the change first.";
      render();
    }
  } catch (e) {
    S.error = String(e.message || e);
    render();
  }
})();
