// coopedup setup page. Display only: every decision (what the box sees,
// which files change) comes from the server, which uses the same code as
// the command line. File names come from the project, so text is always
// inserted with textContent, never as HTML.
"use strict";

const TOKEN = new URLSearchParams(location.search).get("token") || "";
history.replaceState(null, "", "/"); // keep the token out of the address bar

const STEPS = ["Welcome", "Your box", "Review & save", "Next steps", "Live"];
const AGENTS = { "claude-code": "Claude Code", "codex": "Codex" };
const LOOK = {
  "hidden": { name: "Hidden", short: "hidden", words: "The agent sees an empty place here: a solid wall." },
  "read-only": { name: "Read only", short: "window", words: "The agent can look, not change: a window." },
  "read-write": { name: "Read & write", short: "door", words: "The agent can read and change it: an open door." },
  "scratch": { name: "Scratch", short: "dashed door", words: "The agent sees an empty folder it can write in. Everything written there is lost when the box stops." },
  "out": { name: "Out of the box", short: "not there", words: "Not in the box at all (sealed mode). The agent can't even see its name." },
};
const S = {
  step: 0, data: null, config: null, preview: null, error: null,
  selected: null, open: new Set(), counts: {}, saved: null, savedConfig: null, notice: null,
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
    result = await api("/api/preview", S.config);
  } catch (e) {
    error = String(e.message || e);
  }
  if (mine !== asked) return; // a newer request is on its way
  document.body.classList.remove("busy");
  if (error || result.error) S.error = error || result.error;
  else { S.error = null; S.preview = result; }
  render();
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

function render() {
  const steps = document.getElementById("steps");
  steps.replaceChildren(...STEPS.map((name, i) => h("button", {
    class: i === S.step ? "current" : null,
    disabled: !S.data || (i === 3 && !S.saved) || (i === 4 && !S.data.sessions.length && !S.data.live),
    onclick: () => { S.step = i; render(); },
  }, `${i + 1}. ${name}`)));
  if (S.data) { // only the folder name: screenshots shouldn't show your home path
    const project = document.getElementById("project");
    project.textContent = `📁 ${baseName(S.data.project)}`;
    project.title = S.data.project;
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
  const screen = app.firstElementChild;
  if (S.step === 4 && screen && screen.dataset.head === liveHead()) {
    // Live updates redraw only the body, so the session menu stays open.
    screen.lastElementChild.replaceWith(liveBody());
  } else {
    app.replaceChildren([welcome, mainScreen, review, nextSteps, liveScreen][S.step]());
  }
  restore(app, keep);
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
  return h("div", { class: "stack" },
    h("h1", {}, "Set up a box for your coding agent"),
    h("p", { class: "muted" }, "The box starts sealed. You choose what the agent can see and which websites it can reach. Nothing is written until you save, and you see every change first."),
    h("div", { class: "card" },
      h("h2", {}, "Your computer"),
      h("ul", { class: "checks" }, checks.map((c) => h("li", {},
        `${c.ok ? "✅" : c.required ? "❌" : "⚠️"} ${c.what}`,
        c.ok ? null : h("code", { class: "fix" }, c.fix))))),
    h("div", { class: "card" },
      h("h2", {}, "How should the box start?"),
      h("div", { class: "modes" },
        modeCard("sealed", "Sealed (recommended)", "Only what you open is in the box. Anything new in the project stays out automatically. New top-level files the agent creates are lost when the box stops."),
        modeCard("open", "Open", "The whole project is in the box, except what you hide. Simpler, but anything new you add is visible until you hide it."))),
    h("div", { class: "row" },
      h("button", { class: "primary", onclick: () => { S.step = 1; render(); } }, "Continue")));
}

function modeCard(mode, title, words) {
  const sealed = mode === "sealed";
  const drawing = s("svg", { viewBox: "0 0 260 90", role: "img", "aria-label": title },
    s("rect", { x: 80, y: 10, width: 100, height: 70, rx: 8, fill: "#fff", stroke: "#4a5260", "stroke-width": 3 }),
    s("circle", { cx: 155, cy: 45, r: 12, fill: "#2f5bd3" }),
    [0, 1, 2].map((i) => {
      const y = 18 + i * 22;
      const inBox = sealed ? i === 1 : i !== 2;
      return s("rect", {
        x: inBox ? 88 : 14, y, width: 40, height: 14, rx: 3,
        fill: inBox ? "#d4f0df" : "#4a5260", stroke: inBox ? "#2e9a5b" : "#4a5260",
      });
    }));
  const pick = () => { S.config.mode = mode; changed(); };
  return h("div", {
    class: `card mode ${S.config.mode === mode ? "chosen" : ""}`,
    role: "button", tabindex: 0, "aria-pressed": String(S.config.mode === mode), "data-key": `mode:${mode}`,
    onclick: pick, onkeydown: onEnter(pick),
  }, h("h2", {}, title), drawing, h("p", { class: "small" }, words));
}

// ---------- 2. the box ----------

function mainScreen() {
  return h("div", { class: "stack" },
    h("div", { class: "row" },
      h("h1", {}, "Your box"),
      h("span", { class: "muted" }, `Mode: ${S.config.mode}.`),
      h("button", { onclick: () => { S.config.mode = S.config.mode === "sealed" ? "open" : "sealed"; changed(); } },
        `Switch to ${S.config.mode === "sealed" ? "open" : "sealed"}`)),
    h("div", { class: "layout" },
      h("div", { class: "card tree" }, h("h2", {}, "Project"), h("div", { role: "tree", "aria-label": "Project" }, tree())),
      h("div", {},
        h("div", { class: "card picture" }, picture(), legend()),
        h("div", { class: "panels" }, cloudPanel(), keysPanel())),
      h("div", { class: "card" }, details())),
    h("div", { class: "row" },
      h("button", { class: "primary", disabled: !!S.error, onclick: () => { S.step = 2; render(); } }, "Review & save")));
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
    entry.kind === "symlink" ? h("span", { class: "badge link", title: `points to ${entry.link_target}` }, "↗ link") : null,
    protectedWhy ? h("span", { class: "badge lock", title: protectedWhy }, "🔒") : null,
    entry.warnings.length ? h("span", { class: "badge warn", title: entry.warnings.join("\n") }, "⚠") : null,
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

function picture() {
  const top = S.data.entries.filter((e) => !e.path.includes("/"));
  const shown = top.slice(0, 16);
  const left = shown.filter((_, i) => i % 2 === 0);
  const right = shown.filter((_, i) => i % 2 === 1);
  const domains = S.preview ? S.preview.domains : S.data.requiredDomains;
  const box = { x: 230, y: 150, w: 180, h: 230 };
  const items = [];

  // The cloud and its lines
  items.push(s("path", {
    d: "M250 70 a28 28 0 0 1 40 -30 a34 34 0 0 1 60 0 a28 28 0 0 1 40 30 z",
    fill: "#eef3fc", stroke: "#9bb4e6", "stroke-width": 2,
  }), s("text", { x: 320, y: 62, "text-anchor": "middle" }, "Internet"));
  const lineCount = Math.min(domains.length, 6);
  for (let i = 0; i < lineCount; i++) {
    const x = box.x + 20 + (i * (box.w - 40)) / Math.max(lineCount - 1, 1);
    items.push(s("line", { x1: x, y1: box.y, x2: 280 + i * 16, y2: 72, stroke: "#2e9a5b", "stroke-width": 1.5 }));
  }
  items.push(s("text", { x: 400, y: 56, class: "label-muted" },
    `${domains.length} website${domains.length === 1 ? "" : "s"} allowed (HTTPS only)`));
  if (S.config.network.serverSideTools) {
    items.push(s("path", {
      d: `M${box.x - 12} ${box.y + box.h} V${box.y - 12} Q${box.x - 12} 60 250 60`,
      fill: "none", stroke: "#d2861e", "stroke-width": 2, "stroke-dasharray": "6 5",
    }), s("text", { x: box.x - 16, y: 128, "text-anchor": "end", fill: "#a0620e" }, "web search: around the box"));
  }

  // The box and the agent
  items.push(
    s("rect", { x: box.x, y: box.y, width: box.w, height: box.h, rx: 14, fill: "#fff", stroke: "#4a5260", "stroke-width": 5 }),
    agentSymbol(box.x + box.w / 2, box.y + 92),
    s("text", { x: box.x + box.w / 2, y: box.y + 145, "text-anchor": "middle" }, AGENTS[S.config.agent]),
    s("text", { x: box.x + box.w / 2, y: box.y + 162, "text-anchor": "middle", class: "label-muted" },
      S.config.mode === "sealed" ? "sealed box" : "open box"));

  // Top-level files and folders around the box
  const place = (entries, side) => entries.forEach((entry, i) => {
    const { look } = stateOf(entry.path);
    const inBox = ["read-only", "read-write", "scratch"].includes(look);
    const y = box.y + 8 + i * 28;
    const width = 130;
    const x = side === "left" ? (inBox ? box.x - width + 26 : box.x - width - 24) : (inBox ? box.x + box.w - 26 : box.x + box.w + 24);
    const colors = {
      "hidden": ["#7d8593", "#5f6775", "#fff"], "out": ["#20252d", "#20252d", "#e7eaee"],
      "read-only": ["#d6e6fb", "#3d7fd9", "#1d2430"], "read-write": ["#d4f0df", "#2e9a5b", "#1d2430"],
      "scratch": ["#ffffff", "#d2861e", "#1d2430"],
    }[look];
    const name = baseName(entry.path);
    const pick = () => {
      if (S.step === 4) { S.live.tile = S.live.tile === entry.path ? null : entry.path; render(); return; }
      choose(entry.path);
    };
    items.push(s("g", {
      class: `tile ${flashClass(entry.path)}`, tabindex: 0, role: "button",
      "aria-label": `${entry.path}: ${LOOK[look].name}`, "data-key": `tile:${entry.path}`,
      onclick: pick, onkeydown: onEnter(pick),
    },
      s("title", {}, `${entry.path}: ${LOOK[look].name}`),
      s("rect", {
        x, y, width, height: 22, rx: 4, fill: colors[0], stroke: colors[1], "stroke-width": 2,
        "stroke-dasharray": look === "scratch" ? "5 3" : null,
      }),
      tileIcon(entry, x + 7, y + 5, colors[2]),
      s("text", { x: x + 26, y: y + 15, fill: colors[2] },
        (name.length > 11 ? `${name.slice(0, 10)}…` : name) + (entry.kind === "symlink" ? " ↗" : "")),
      tileChanges(entry, x + width - 32, y + 3)));
  });
  place(left, "left");
  place(right, "right");
  if (top.length > shown.length) {
    items.push(s("text", { x: 320, y: box.y + box.h + 20, "text-anchor": "middle", class: "label-muted" },
      `+${top.length - shown.length} more in the list`));
  }

  // Keys
  const keys = S.config.secrets.env;
  items.push(s("text", { x: 320, y: box.y + box.h + 40, "text-anchor": "middle", class: "label-muted" },
    keys.length ? `🔑 ${keys.join(", ")}` : "no secrets passed in"));

  return s("svg", { viewBox: "0 0 640 440", role: "img", "aria-label": "The box, its files and the internet" }, items);
}

// A friendly, generic robot (no product logo), centred on cx, cy
function agentSymbol(cx, cy) {
  const blue = "#4f6fd6";
  return s("g", { "aria-hidden": "true" },
    s("line", { x1: cx, y1: cy - 34, x2: cx, y2: cy - 26, stroke: blue, "stroke-width": 3 }),
    s("circle", { cx, cy: cy - 37, r: 4, fill: "#f2b84b" }),
    s("rect", { x: cx - 34, y: cy - 10, width: 6, height: 16, rx: 3, fill: blue }),
    s("rect", { x: cx + 28, y: cy - 10, width: 6, height: 16, rx: 3, fill: blue }),
    s("rect", { x: cx - 28, y: cy - 26, width: 56, height: 48, rx: 14, fill: blue }),
    s("circle", { cx: cx - 11, cy: cy - 6, r: 7, fill: "#fff" }),
    s("circle", { cx: cx + 11, cy: cy - 6, r: 7, fill: "#fff" }),
    s("circle", { cx: cx - 10, cy: cy - 5, r: 3, fill: "#1d2430" }),
    s("circle", { cx: cx + 12, cy: cy - 5, r: 3, fill: "#1d2430" }),
    s("path", { d: `M${cx - 9} ${cy + 8} q9 8 18 0`, fill: "none", stroke: "#fff", "stroke-width": 3, "stroke-linecap": "round" }));
}

// A small folder or file drawing, 13 by 12
function tileIcon(entry, x, y, color) {
  const d = entry.kind === "dir"
    ? `M${x} ${y + 1} h5 l2 2 h6 v9 h-13 z`
    : `M${x + 1} ${y} h7 l4 4 v8 h-11 z M${x + 8} ${y} v4 h4`;
  return s("path", { d, fill: "none", stroke: color, "stroke-width": 1.4, "stroke-linejoin": "round" });
}

function tileChanges(entry, x, y) {
  const list = changesInside().get(entry.path);
  if (!list) return null;
  return s("g", {},
    s("title", {}, changesText(list)),
    s("rect", { x, y, width: 28, height: 16, rx: 8, fill: "#fff3c4", stroke: "#e0a800" }),
    s("text", { x: x + 14, y: y + 12, "text-anchor": "middle", fill: "#6b5200", "font-size": 11 }, `◆${list.length}`));
}

const KEY = [
  ["out", "Not in the box at all: the agent can't even see its name. In sealed mode, this is everything you didn't open.", "data/ not opened: in the box there is no data/"],
  ["hidden", "In the box, but covered: the agent sees an empty folder or an empty file.", ".env hidden: the agent opens an empty file"],
  ["read-only", "The agent can open it, but not change it.", "docs/ read only: it reads the docs, edits fail"],
  ["read-write", "The agent can read and change it. Changes land in your real project.", "src/ read & write: it edits your code"],
  ["scratch", "An empty folder the agent can write in. Everything in it is lost when the box stops; your real folder is never touched.", "results/ scratch: its outputs vanish at stop"],
];
const BADGES = [
  ["🔒", "Protected", "Never writable, so nothing can be planted there that runs on your computer later.", ".git/hooks, .vscode/, .env"],
  ["◆", "Changed inside", "Something inside this folder is handled differently. Hover the badge for the list.", "trials ◆2"],
  ["↗", "Link", "Points somewhere else. A link that leads outside the project leads nowhere in the box.", "data ↗"],
  ["⚠", "Warning", "Looks sensitive: a secret, ignored by git, or very large. Consider hiding it.", ".env ⚠"],
];

function legend() {
  return h("details", { class: "key", open: true },
    h("summary", {}, "Key: what each look means"),
    h("table", {},
      h("tbody", {},
        KEY.map(([state, meaning, example]) => h("tr", {},
          h("td", {}, h("span", { class: `chip st-${state}` })),
          h("th", { scope: "row" }, LOOK[state].name),
          h("td", {}, meaning),
          h("td", { class: "example" }, example))),
        BADGES.map(([mark, name, meaning, example]) => h("tr", {},
          h("td", { class: "mark" }, mark),
          h("th", { scope: "row" }, name),
          h("td", {}, meaning),
          h("td", { class: "example" }, example))))));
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
    h("h2", {}, "☁ Websites"),
    S.data.requiredDomains.map((d) => h("div", { class: "domain" }, h("code", {}, d), h("span", { class: "lock-note" }, "🔒 needed for the agent to work"))),
    Object.entries(S.data.groups).map(([name, domains]) => {
      const on = domains.every((d) => net.allow.includes(d));
      return h("label", { class: "toggle" },
        h("input", { type: "checkbox", checked: on, onchange: () => {
          net.allow = on ? net.allow.filter((d) => !domains.includes(d)) : [...net.allow, ...domains.filter((d) => !net.allow.includes(d))];
          changed();
        } }),
        h("span", {}, name, h("br"), h("span", { class: "muted small" }, domains.join(", "))));
    }),
    net.allow.filter((d) => !Object.values(S.data.groups).flat().includes(d)).map((d) =>
      h("div", { class: "domain" }, h("code", {}, d),
        h("button", { onclick: () => { net.allow = net.allow.filter((x) => x !== d); changed(); } }, "remove"))),
    h("div", { class: "row" }, input, h("button", { onclick: add }, "Add")),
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
    h("h2", {}, "🔑 Secrets"),
    env.length ? env.map((n) => h("div", { class: "domain" }, h("code", {}, n),
      h("button", { onclick: () => { S.config.secrets.env = env.filter((x) => x !== n); changed(); } }, "remove")))
      : h("p", { class: "muted" }, "None. That's the safest choice."),
    h("div", { class: "row" }, input, h("button", { onclick: add }, "Add")),
    h("p", { class: "muted small" }, "The agent can read every secret you pass in. Only the variable's name is saved; its value is taken from your environment when the box starts."),
    h("h2", {}, "🔌 MCP servers"),
    h("p", { class: "muted small" }, "None (can be added later)."));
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
    h("h2", {}, h("code", {}, entry.path)),
    h("p", { class: "muted small" }, `${entry.kind}, ${size(entry.size)}`,
      entry.gitignored ? ", ignored by git" : ""),
    entry.kind === "symlink" ? h("p", {}, "↗ A link to ", h("code", {}, entry.link_target),
      entry.outside ? ", outside the project. In the box it leads nowhere unless you open it." : ".") : null,
    entry.warnings.length ? h("ul", { class: "plain warnings" }, entry.warnings.map((w) => h("li", {}, `⚠ ${w}`))) : null,
    h("div", { class: "explain" },
      h("b", {}, `In the box: ${LOOK[look].name}. `), LOOK[look].words, " ",
      h("span", { class: "muted small" }, rule ? `Decided by the rule “${rule}”.` : `Decided by the ${S.config.mode} mode.`)),
    protectedWhy ? h("p", {}, `🔒 Protected: ${protectedWhy}. It is never writable in the box.`) : null,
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
    patterns.map((p) => h("div", { class: "domain" },
      h("span", {}, h("code", {}, p), " ", h("span", { class: "muted small" },
        p in S.counts ? `matches ${S.counts[p]} now` : "…")),
      h("button", { disabled: !own || ruleFor(p), onclick: () => setRule(p, own.access) },
        ruleFor(p) ? "in use" : "use"))));
}

// ---------- 3. review & save ----------

function review() {
  const c = S.config;
  const words = S.data.accessWords;
  const preview = S.preview;
  return h("div", { class: "stack" },
    h("h1", {}, "Review & save"),
    h("div", { class: "card" },
      h("h2", {}, "In plain words"),
      h("ul", { class: "plain" },
        h("li", {}, c.mode === "sealed"
          ? "Sealed: only the paths below are in the box. Everything else, including anything new, stays out."
          : "Open: the whole project is in the box, except what is hidden below."),
        c.paths.map((r) => h("li", {}, h("code", {}, r.pattern), `: ${plain(words[r.access])}.`)),
        h("li", {}, `It can reach ${preview ? preview.domains.length : "?"} website(s), over HTTPS only.`),
        h("li", {}, c.network.serverSideTools ? "Web search and fetch are allowed (outside your firewall)." : "Web search and fetch are blocked."),
        h("li", {}, c.secrets.env.length ? `Secrets passed in: ${c.secrets.env.join(", ")}.` : "No secrets are passed in."),
        h("li", {}, "Git hooks and config, Claude and editor settings, .env and .envrc files are never writable in the box."))),
    preview && preview.notes.length ? h("div", { class: "card" }, h("h2", {}, "Notes"),
      h("ul", { class: "plain" }, preview.notes.map((n) => h("li", {}, n)))) : null,
    h("div", { class: "card" },
      h("h2", {}, "Known limits"),
      h("ul", { class: "plain small" },
        h("li", {}, "Files ever committed stay in git history: run coopedup verify, which checks it."),
        h("li", {}, "The agent's own logs contain whatever it read."),
        h("li", {}, "Code the agent writes runs when you run it outside the box: review changes first."))),
    h("div", { class: "card" },
      h("h2", {}, preview && preview.changed.length ? `Files that will change (${preview.changed.length})` : "Nothing to change"),
      preview && preview.changed.length ? h("ul", { class: "plain small" }, preview.changed.map((f) => h("li", {}, h("code", {}, f)))) : null,
      preview && preview.diff ? h("pre", { class: "diff" }, preview.diff) : null),
    h("div", { class: "row" },
      h("button", { onclick: () => { S.step = 1; render(); } }, "Back"),
      h("button", { class: "primary", disabled: !!S.error || !preview, onclick: doSave }, "Save these files")));
}

async function doSave() {
  const result = await api("/api/save", S.config);
  if (result.error) { S.error = result.error; render(); return; }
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
      navigator.clipboard.writeText(command).then(() => { ev.target.textContent = "copied"; });
    } }, "copy"));
  return h("div", { class: "stack" },
    h("h1", {}, "Saved"),
    h("div", { class: "card" },
      h("p", {}, S.saved && S.saved.length ? `Wrote ${S.saved.length} file(s):` : "Everything was already up to date."),
      S.saved && S.saved.length ? h("ul", { class: "plain small" }, S.saved.map((f) => h("li", {}, h("code", {}, f)))) : null),
    h("div", { class: "card" },
      h("h2", {}, "1. Prove the box holds"),
      h("p", { class: "muted" }, "Plants test files in the hidden places and searches the box for them. Run it in your terminal, in the project folder:"),
      copy("coopedup verify"),
      h("h2", {}, "2. Start the agent in the box"),
      copy("coopedup run"),
      h("p", { class: "muted small" }, "These files are meant to be committed, so your teammates get the same box.")));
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
const liveHead = () => `${S.live.id}|${S.live.ended}|${S.data.sessions.length}`;

function liveScreen() {
  const live = S.live;
  const sessions = S.data.sessions;
  return h("div", { class: "stack", "data-head": liveHead() },
    h("div", { class: "row" },
      h("h1", {}, "Live view"),
      live.id ? h("span", { class: `badge ${live.ended ? "lock" : "changes"}` }, live.ended ? "finished" : "● live") : null,
      h("select", { "aria-label": "Session", onchange: (ev) => openSession(ev.target.value) },
        h("option", { value: "", disabled: true, selected: !live.id }, "Choose a session…"),
        sessions.map((x) => h("option", { value: x.id, selected: x.id === live.id },
          `${x.id.replace(/(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})\d{2}/, "$1-$2-$3 $4:$5")} · ${x.mode}${x.ended ? "" : " (running)"} · ${x.events} events`)))),
    h("p", { class: "muted" }, "This shows what the agent tried and what it got. It is for awareness: the box itself is what protects you. Connections made straight to an IP address, without a name, are blocked but not shown here."),
    liveBody());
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
  return !live.id ? h("div", { class: "card" }, h("p", {}, "Start the agent with coopedup run to watch it here, or pick a past session above.")) :
    h("div", { class: "layout live" },
      h("div", { class: "card" },
        h("h2", {}, "Counts"),
        h("p", { class: "big" }, String(live.events.length), h("span", { class: "muted small" }, " events")),
        h("p", { class: `big ${walls.length ? "bad" : ""}` }, String(walls.length), h("span", { class: "muted small" }, " blocked attempts")),
        h("h2", {}, "Websites it looked up"),
        names.size ? h("ul", { class: "plain small" }, [...names].map(([name, x]) => h("li", {},
          `${x.allowed ? "✅" : "⛔"} `, h("code", {}, name), ` ×${x.n} `,
          x.allowed ? null : h("button", { onclick: () => allowWebsite(name) }, "Allow next time"))))
          : h("p", { class: "muted small" }, "None yet.")),
      h("div", { class: "card picture" },
        picture(),
        h("p", { class: "muted small" }, "Tiles flash green when the agent uses something, red when it hits a wall. Click a tile to see only its events.")),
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

const UNSAVED = "Your choices aren't saved yet. Click “Close without saving” to stop anyway, or go to Review & save.";
const unsaved = () => !!S.config && JSON.stringify(S.config) !== S.savedConfig;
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
  document.body.replaceChildren(h("main", { class: "closed" },
    h("h1", {}, "coopedup has stopped"),
    h("p", { class: "muted" }, "You can close this tab. To open the setup page again, run coopedup gui in your project folder.")));
  window.close(); // browsers allow this only for some tabs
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
    } catch {
      misses += 1;
    }
    if (misses >= 2) showClosed(); // Ctrl+C in the terminal, or the computer slept
  }, 2000);
}

// ---------- start ----------

document.getElementById("close").addEventListener("click", onClose);
watchServer();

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
