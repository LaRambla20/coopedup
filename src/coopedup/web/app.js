// coopedup setup page. Display only: every decision (what the box sees,
// which files change) comes from the server, which uses the same code as
// the command line. File names come from the project, so text is always
// inserted with textContent, never as HTML.
"use strict";

const TOKEN = new URLSearchParams(location.search).get("token") || "";
history.replaceState(null, "", "/"); // keep the token out of the address bar

const STEPS = ["Welcome", "Your box", "Review & save", "Next steps"];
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
  selected: null, open: new Set(), counts: {}, saved: null, notice: null,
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

async function refresh() {
  try {
    const result = await api("/api/preview", S.config);
    if (result.error) S.error = result.error;
    else { S.error = null; S.preview = result; }
  } catch (e) {
    S.error = String(e.message || e);
  }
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
    disabled: !S.data || (i === 3 && !S.saved),
    onclick: () => { S.step = i; render(); },
  }, `${i + 1}. ${name}`)));
  if (S.data) { // only the folder name: screenshots shouldn't show your home path
    const project = document.getElementById("project");
    project.textContent = `📁 ${baseName(S.data.project)}`;
    project.title = S.data.project;
  }
  const banner = document.getElementById("banner");
  const message = S.error || S.notice;
  banner.hidden = !message;
  banner.textContent = message ? `Problem: ${message}` : "";
  const app = document.getElementById("app");
  if (!S.data) return;
  app.replaceChildren([welcome, mainScreen, review, nextSteps][S.step]());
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
  return h("div", {
    class: `card mode ${S.config.mode === mode ? "chosen" : ""}`,
    onclick: () => { S.config.mode = mode; changed(); },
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
      h("div", { class: "card tree" }, h("h2", {}, "Project"), tree()),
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
  return h("div", {
    class: `node ${S.selected === entry.path ? "selected" : ""}`,
    style: null,
    onclick: () => { S.selected = entry.path; loadCounts(entry.path); render(); },
  },
    indent(depth),
    h("span", { class: "twist", onclick: (ev) => {
      if (!hasKids) return;
      ev.stopPropagation();
      S.open.has(entry.path) ? S.open.delete(entry.path) : S.open.add(entry.path);
      render();
    } }, hasKids ? (S.open.has(entry.path) ? "▾" : "▸") : ""),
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
    items.push(s("g", {
      class: "tile", tabindex: 0,
      onclick: () => { S.selected = entry.path; loadCounts(entry.path); render(); },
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
    if (domain && !net.allow.includes(domain)) { net.allow.push(domain); changed(); }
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
    if (name && !env.includes(name)) { env.push(name); changed(); }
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
    h("div", { class: "state-buttons" }, choices.map((access) => h("button", {
      class: own && own.access === access ? "chosen" : null,
      disabled: (outsideLink && access !== "hidden") || (access === "scratch" && !isDir),
      title: LOOK[access].words,
      onclick: () => setRule(entry.path, access),
    }, h("span", { class: `chip st-${access}` }), LOOK[access].name))),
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
    h("h2", { style: null }, "Same rule for every one like this"),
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

// ---------- closing ----------

let pinger = null;

function showClosed() {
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

document.getElementById("close").addEventListener("click", closeApp);
watchServer();

(async () => {
  try {
    S.data = await api("/api/state");
    if (S.data.error) throw new Error(S.data.error);
    S.config = S.data.config;
    S.step = S.data.configExists && !S.data.configError ? 1 : 0;
    await refresh();
    if (S.data.configError) {
      S.notice = `your .coopedup/config.json can't be used (${S.data.configError}). ` +
        "The page starts from a fresh, safe setup; saving replaces that file, and you see the change first.";
      render();
    }
  } catch (e) {
    S.error = String(e.message || e);
    render();
  }
})();
