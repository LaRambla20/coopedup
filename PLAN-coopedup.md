# Plan: `coopedup`, keep your agent in a cage

A visual sandbox builder for coding agents.

> **For the Claude Code instance reading this:** this is the full plan for a
> new project. Read it all before writing code. Work **one phase at a time**,
> in order. At the end of each phase, run that phase's tests, show the user
> what changed, and wait for their OK before starting the next phase.
>
> The name is **`coopedup`**, with the tagline "keep your agent in a cage"
> (chosen by the user on 2026-11-25). Use it for the command, the
> `.coopedup/` folder, the Python package and the login volume. It replaced the
> placeholder `agentbox`, which `fletchgqc/agentbox` already uses, and
> `agentcage`, which `agentcage/agentcage` already uses.

---

## 1. What we are building

`coopedup` is a single program file. It helps anyone, including non-experts,
run a coding agent (Claude Code first, Codex later) in a Docker container that
can only see the files and reach the websites the user chose.

The user experience:

1. **Setup.** The user runs `coopedup setup` (called `gui` until 2026-12-18) in
   their project folder, and a page
   opens in their browser. It shows:
   - a **box** (the sandbox) with the agent's icon inside it
   - the project's **files and folders** as icons around the box
   - a **cloud** above the box, with the internet domains
   - **key icons** for secrets (environment variables, key files)

   The user picks **open** or **sealed** mode and clicks items to open **holes**
   (folder/file access) or **lines** (network access). Every choice is
   explained in plain words. Saving writes one config file plus the generated
   sandbox files into the repo.
2. **Run.** `coopedup run` starts the sandbox with the agent inside.
   `coopedup run --shell` starts the same sandbox with a plain shell for
   inspection, without the agent. `coopedup run -- <args>` passes `<args>` to
   the agent (e.g. `coopedup run -- -c` to continue the last session), and
   `coopedup exec -- <cmd>` runs one command in the box (e.g.
   `coopedup exec -- npm test`).
3. **Prove it.** `coopedup verify` checks that the sandbox really hides what
   it should. It shows a green or red result for every hole and every wall.
4. **Live view.** While the agent runs, the same picture shows what the agent
   is touching in real time, plus a list of the commands it runs.

### First version (MVP) scope

- Ubuntu only (the code must stay portable; see the Windows phase).
- Claude Code only.
- Setup from scratch (no presets yet).
- Includes `run`, `run --shell`, `exec`, `doctor`, `verify` and the live view.
  (Done: Phases 0–5, tested in real boxes on the user's machine.)
- No MCP servers (3.7). Nothing from the host's Claude home is shared
  (3.6). Skills the project needs live in the repo's `.claude/skills/`.

### Later phases

Codex, presets, the "trusted container" icon, Windows, and the ideas
borrowed from `fletchgqc/agentbox` and `agentcage/agentcage` (Phases 10–17).

---

## 2. Reference implementation

The user already has a working, verified sandbox for Claude Code (the
`claude-devcontainer` template). It is the **reference** for how mounts,
firewall and checks must work. **Ask the user to copy it into `reference/`
in this repo before Phase 1.** Read it and keep its safety properties, which
are summarized below:

- The project is bind-mounted at `/workspace`. Each hidden path is covered by
  an **empty tmpfs** (folders) or `/dev/null` (files), so inside the container
  it exists but is empty.
- A symlink that points outside the project is **not followed and not
  mounted**, so it dangles inside the container.
- Wildcard paths like `trials/*/third_party/msgs` are expanded **at every
  start**, so new folders are covered automatically.
- **Fail closed:** if a listed non-wildcard path is missing, or any mask
  check fails, the container does not start.
- Firewall: iptables + ipset allowlist, IPv6 blocked, with a self-test at
  start (`example.com` must fail, `api.anthropic.com` must work). Re-running
  the firewall script never opens the network.
- `.devcontainer/` and `.claude/settings.json` are mounted **read-only**.
  `settings.json` denies Read/Edit on hidden paths (a second layer) and denies
  `WebSearch`/`WebFetch`, because those run on Anthropic's servers where the
  firewall can't reach.
- The Docker build context is the sandbox folder only, never the project root.
- Login is kept in a Docker volume named `claude-config-<project>`.
- Its verification routine (`SETUP-UBUNTU.md`): git history check, canary
  files, `ls` checks, full-disk canary `grep`, and escape checks (`sudo -l`,
  read-only files, no Docker socket, no secrets in `env`).

**Known lessons to keep:**
- Never run the canary search through the agent: its `grep` may be replaced
  by a tool that skips gitignored files.
- Text typed into the agent ends up in its logs, which causes false positives.
  The verify search must exclude the agent's config folder, and the canary
  string must never be shown to the agent.

---

## 3. Architecture

```
coopedup (one Python package, installed with `uv tool install`; needs Docker)
├── coopedup scan       lists the project and its warnings
├── coopedup setup      local web server + embedded web page (setup editor & live view)
├── coopedup run        builds mounts from the config, starts the container
├── coopedup exec       runs one command in the box, without the agent
├── coopedup doctor     checks the host (Docker, inotify limit, …) and prints exact fixes
├── coopedup verify     runs the "Prove it" checks
├── coopedup generate   writes the generated files (also used by the GUI)
└── coopedup monitor    runs INSIDE the container as root (live-view events)
```

- **Language:** Python (chosen by the user on 2026-11-25, because they know
  it and want to review the code; it replaced Go). Minimum version **3.12**.
  Type hints everywhere, checked with `mypy --strict`.
  - **Install for users:** `uv tool install coopedup`. `uv` makes the venv
    and fetches Python if it's missing. Development uses `uv` too
    (`uv sync`, `uv run`).
  - **Templates and web assets** ship inside the package as package data,
    read with `importlib.resources`.
  - **`coopedup monitor`** is a single file, `monitor.py`, that uses the
    **standard library only** (inotify through `ctypes`, no extra package).
    The generator copies it into `.coopedup/generated/` (rule 4: that
    folder is the only build context), and the image runs it with the
    image's own `python3`. The image gains `python3` for this (Debian
    package; pin the base image).
- **Front end:** plain HTML + CSS + JavaScript with SVG for the picture.
  **No build step, no npm, no framework.** That keeps it small and easy to
  audit.
- **Web server:** `http.server.ThreadingHTTPServer` from the standard
  library. **Live updates:** Server-Sent Events from it to the page.
- **Dependencies:** standard library where possible. Runtime dependencies
  need the user's OK and a reason in the PR description. Expected candidate:
  `jsonschema` for config validation (or a hand-written check; ask).
  Development-only tools (`ruff`, `mypy`, `playwright`) go in a dev
  dependency group and are never shipped.

### 3.1 Files in the user's repo

```
.coopedup/
├── config.json            ← THE source of truth. The GUI edits only this.
├── generated/             ← all of these are generated; header says "do not edit"
│   ├── Dockerfile
│   ├── entrypoint.sh
│   ├── init-firewall.sh
│   ├── allowed-domains.txt
│   ├── masked-paths.txt
│   ├── verify-masks.sh
│   ├── monitor.py              (the live-view monitor, runs as root in the box)
│   ├── coopedup-hook           (reports each tool call to the monitor)
│   └── managed-settings.json   (Claude Code, root-owned in the container)
└── README.md              ← plain-language explanation of this sandbox
.claude/settings.json      ← generated deny rules (merged carefully: see 3.3)
.gitattributes             ← adds `.coopedup/** text eol=lf` (needed later for Windows)
```

All of this is meant to be committed, so teammates get the same box.

### 3.2 `config.json` (version 1, as built in Phase 1)

```json
{
  "version": 1,
  "agent": "claude-code",
  "mode": "sealed",
  "paths": [
    { "pattern": "src",                        "access": "read-write" },
    { "pattern": "docs",                       "access": "read-only" },
    { "pattern": "results",                    "access": "scratch" },
    { "pattern": "trials/*/third_party/msgs",  "access": "hidden" },
    { "pattern": "data",                       "access": "hidden", "note": "symlink to outside the project" }
  ],
  "network": {
    "allow": ["pypi.org"],
    "serverSideTools": false
  },
  "secrets": {
    "env": [],
    "files": []
  }
}
```

Changes from the first draft, approved by the user on 2026-11-25:
- `network.allow` holds only the user's **extra** domains. The agent's
  required domains are always added by the code, so they can't be removed.
- `trustedContainers` comes back in Phase 8, when it does something.
- `secrets.files` must be empty until Phase 2 decides how files are passed
  in; anything else is refused.

- `secrets.env` holds **names only** (e.g. `"GH_TOKEN"`). `run` takes each
  value from the host environment at start, and fails closed if one is
  missing. A secret value is never written to `config.json`, to a generated
  file or to the event log. The schema rejects anything that looks like a
  value (`NAME=...`).

- `mcp.servers` (Phase 17a, approved by the user on 2026-12-14): MCP servers
  installed in the box. Optional; a config without it has none. The format
  and its checks are in Phase 17a.

- `mode`:
  Since Phase 5b both modes bind the whole project read & write at
  `/workspace` and mount the rules on top; there is no "out of the box"
  state any more (only a link to outside the project leads nowhere). The
  agent sees the names of hidden items, never their contents, and the GUI
  says so.
  - `"sealed"` (default for a fresh config): every top-level item without a
    rule is hidden. The parent of an opened subfolder is hidden too, so
    only the opened part shows inside it.
  - `"open"`: anything without a rule is read & write. This is the
    reference template's way.

  **New items (Phase 5b).** coopedup keeps the list of paths the user has
  seen in its state folder (`known.py`, names only). An item added outside
  a box run is hidden at the next start, unless a rule names that exact
  path; `coopedup run` lists it and pauses, so the user can decide in
  `coopedup setup` (make it visible, or give it a rule). Files the agent makes become known at the
  end of the run. In sealed mode the top level is hidden anyway, so only
  deeper items count. The list is first made by saving on the page; without
  one (moved project, list lost or damaged) no box starts until the user
  saves there. Limit, said in the GUI and README: files added
  **while** the box runs are visible at once (the user and the agent share
  one uid, so coopedup can't tell who made them).
- `access`:
  - `hidden`: empty tmpfs, or `/dev/null` for a file
  - `read-only`: bind mount with `:ro`
  - `read-write`: normal bind mount
  - `scratch`: empty, writable tmpfs, and everything written there is lost on
    stop. This is the reference's `results/` case. The GUI must say so clearly.
- Patterns: `*` matches one path level and `**` matches any depth. Patterns are
  expanded **at every `run`**, never only at save time.
- Precedence (in `patterns.py` and the generated README): the rule matching
  the deepest path wins; at the same depth, the one with more literal parts;
  still tied, the most restrictive (hidden > scratch > read-only >
  read-write). So **`hidden` always wins a tie.**
- `serverSideTools: false` means `WebSearch`/`WebFetch` are denied in the agent
  settings.
- `schema/config.v1.json` describes the format for editors. coopedup checks
  configs with its own hand-written code (no dependency, plain messages;
  chosen by the user), and a test keeps the two in sync.

### 3.3 Generated agent settings (Claude Code)

- Put deny rules and hooks into a **root-owned managed settings file**
  (`/etc/claude-code/managed-settings.json` in the image), so the agent cannot
  edit or override them. **Verify the exact path, the precedence, and the
  setting that restricts hooks to managed ones (e.g. `allowManagedHooksOnly`)
  against the current docs at code.claude.com before relying on them.** If the
  docs differ, follow the docs and tell the user.
- Keep the project's `.claude/settings.json` too, mounted read-only, as a
  second layer. If the user already has one, **merge** it (never delete their
  rules) and show the diff before writing.
- The managed settings' `claudeMd` tells the agent about the box
  (`templates/agent-notes.md`, the same text in every project): hidden files
  aren't lost, work with made-up data, never ask for the real data. It is
  advice; nothing in the box relies on it. `docs/guide.md` shows the text.

### 3.4 Container design (changes from the reference)

- The entrypoint runs as **root**. It runs the firewall, then the mask checks,
  then starts `coopedup monitor` as root, then **drops to user `node`
  (uid 1000)** with
  `setpriv --reuid=1000 --regid=1000 --init-groups --no-new-privs --inh-caps=-all --bounding-set=-all`
  and starts the agent.
  - The agent no longer needs `sudo` at all. Remove the `sudo` package from
    the image.
  - `docker run` uses `--cap-drop ALL --cap-add NET_ADMIN --cap-add NET_RAW
    --cap-add NET_BIND_SERVICE --cap-add SETUID --cap-add SETGID --cap-add
    SETPCAP --cap-add KILL` and `--security-opt no-new-privileges`. (As built: NET_RAW as in
    the reference firewall; NET_BIND_SERVICE so the monitor can be the box's
    DNS server on port 53 (Phase 5); SETPCAP because emptying the bounding
    set needs it, prctl(2) PR_CAPBSET_DROP; KILL (Phase 5b fix) because
    tini, as root, forwards signals such as a terminal resize to the agent's
    uid 1000 process, which kill(2) allows only with it. Only root has them,
    before the drop.) Check that the agent process ends
    up with **zero** capabilities (`grep Cap /proc/<pid>/status`); add this to
    `verify`.
- Never mount the Docker socket. Never use `--privileged`.
- The event log folder (see 3.5) is mounted from the host, **writable only by
  root inside the container**. (Built in Phase 5 differently: the host user
  and the agent share uid 1000, so a host folder can't be root-only in the
  box. The monitor writes to /run/coopedup, mode 0700, inside the box, and
  coopedup copies new lines out with `docker exec` as root.)
- **Host-pivot paths** (rule 12) are mounted read-only, or hidden, on top of
  any writable mount, in both sealed and open mode. `verify-masks.sh` checks
  them at every start, the same way as hidden paths.
- **Read-only root filesystem** (`--read-only`). Writable only: the mounts
  from the config, the login volume, and tmpfs for `/tmp` and `/run`. The
  agent can't change the image's own tools during a session. **Check
  first** that Claude Code and npm/pip run with it. If one needs another
  writable path, add a tmpfs for that path only, never drop `--read-only`.
- **Git identity only:** `run` reads `user.name` and `user.email` from the
  host (`git config --get`) and passes them as `GIT_AUTHOR_*` /
  `GIT_COMMITTER_*` variables. Never mount or copy `~/.gitconfig`: it can
  hold credential helpers, tokens and commands.
- **Firewall additions** (on top of the reference's allowlist; ideas from
  `agentcage/agentcage`):
  - **No private or local addresses**, even when an allowed domain
    resolves to one: drop `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`,
    `127.0.0.0/8` (except the box's own resolver), `169.254.0.0/16` (cloud
    metadata), `100.64.0.0/10`, `0.0.0.0/8`, multicast, and the Docker host
    gateway. These rules come **before** the allowlist, with no exceptions.
  - **Only TCP 443 (and 80, if the user ticks it) to allowed IPs.** Every
    other port and protocol is dropped. A group that needs another port
    (e.g. SSH to GitHub on 22, Phase 15) adds exactly that port for exactly
    those IPs.
  - **DNS only through the box's resolver.** Port 53 to anywhere else is
    dropped, so the agent can't bypass the DNS log with its own resolver.
    (As built in Phase 5: the box's only DNS server is the monitor,
    `docker run --dns 127.0.0.1`. coopedup works out the computer's real DNS
    servers the way Docker does and passes them read-only; only root in the
    box may reach them. A first design redirected port 53 with an iptables
    nat rule; it didn't take effect on the user's machine, so it was
    replaced.)
  - **Blocked names get a sinkhole answer** (`198.51.100.1`, TEST-NET-2)
    instead of a timeout, so the agent fails fast with a clear error and
    the live view logs a clean "blocked" event. (Built in Phase 5 in the
    monitor. Because only allowed names are passed on, nothing can be
    smuggled out through lookups of made-up names either.)
  - The self-test at start also checks: a private address is blocked, port
    22 to an allowed IP is blocked, and an outside DNS server
    (`dig @1.1.1.1`) gets no answer.

### 3.5 Live view: how it works

**This is for awareness, not for security.** The box is the security
boundary. The live view shows what the agent **tried** and what it **got**.
The page must say this in one sentence.

There are two event sources, shown with different labels:

| Source | What it shows | Can the agent fake or hide it? |
|---|---|---|
| **Observed** (by `coopedup monitor`, running as root) | real file/folder opens, DNS lookups | No: it runs as root and writes to a root-only log |
| **Reported** (by the agent itself) | each tool call: commands, files read/edited, web tools | In theory yes, so label it "reported by the agent" |

**Observed events:**
- **Files:** inotify (`IN_OPEN`, `IN_ACCESS`, `IN_MODIFY`, `IN_CREATE`,
  `IN_DELETE`) on `/workspace`, recursively.
  - Inotify works without extra privileges and also sees accesses made by
    subprocesses (e.g. a Python script).
  - Opening a **hidden** folder (e.g. `ls results`) produces an open event on
    the empty tmpfs. Show it as a **red flash on the wall**: the agent looked
    there and found nothing.
  - Group events per item per second, so `IN_ACCESS` floods don't freeze the
    page.
  - Respect the `fs.inotify.max_user_watches` limit. If it's too low, warn the
    user and show the exact command to raise it.
- **Network:** run `dnsmasq` (or a tiny DNS forwarder inside `coopedup
  monitor`) as the container's resolver, logging every query. (Built as the
  forwarder inside the monitor, standard library only; see 3.4.)
  - Allowed domain: the cloud line glows green.
  - Not allowed: a red flash on the cloud. The firewall blocks the connection
    anyway.
  - Direct IP connections without DNS are not covered in the MVP. Write that
    down in the README and as a known limitation in the page's help text.
- **Never log file contents**, only paths, sizes, event types and times.

**Reported events (Claude Code):**
- A `PreToolUse` + `PostToolUse` hook, defined in the managed settings, that
  appends one JSON line per tool call (tool name, command or file path,
  allowed/denied, exit status) to a FIFO or socket read by the monitor.
  **Verify the hook input format against the current hooks docs.**
- Fallback if hooks can't be enforced: the monitor (as root) tails the
  agent's session transcript files (`~/.claude/projects/*/*.jsonl` of user
  `node`) and extracts tool calls only.

**Event log:**
- Events go to
  `~/.local/state/coopedup/<project-id>/sessions/<timestamp>/events.jsonl` on
  the host, one JSON object per line, with a schema in `schema/event.v1.json`.
- The GUI reads it and streams new lines to the page.
- Past sessions can be replayed.

**In the page:**
- Holes, walls and cloud lines light up as events arrive: green for allowed
  and used, red for blocked or hidden.
- A collapsible **command list** (the "dropdown") with time, tool,
  command/path, result and source (observed/reported). It has a filter
  "only things that touched a wall".
- Clicking an item in the picture filters the list to that item.
- A **"Blocked attempts" counter**. Clicking a blocked item offers "open this
  hole/line", which edits the config (it only takes effect at the next `run`).

### 3.6 Claude's own files outside the project

**Decided by the user (2026-11-25): nothing from the host's Claude home is
shared with the box.** No opt-in, no GUI item, no config field for it.

- Inside the box, Claude's home (`/home/node/.claude`,
  `/home/node/.claude.json`) is the login volume
  `coopedup-<agent>-<project-id>`. It starts empty. The user logs in once
  inside the box. Sessions, memory and plans made in the box stay there
  between runs, so `coopedup run -- -c` works. The host's Claude doesn't
  see them, and the box doesn't see the host's.
- **Never mount any part of the host `~/.claude` or `~/.claude.json`.** They
  hold the login, and the transcripts and history of **every** project.
- Preferences like the model are passed with `coopedup run -- --model ...`.
  Inside the box the managed settings (3.3) decide.
- **Skills, agents and commands** reach the box in two ways only:
  - **project-level**, in the repo's `.claude/skills/` (and `agents/`,
    `commands/`): visible like any project file, read-only (rule 12a), and
    shared with teammates through git. This is the recommended way.
  - **installed inside the box** by the user: they live in the volume and
    never touch the host.
- `verify` checks that the volume contains no host credentials or other
  projects' transcripts.

### 3.7 MCP servers

An MCP server is a **door in the box**: whatever the server can do, the
agent can do through it.

**Decided by the user (2026-11-25):**
- **Status (2026-12-14):** local servers inside the box are done (Phase
  17a); remote servers wait for Phase 17. The MVP text below is history.
- **MVP: no MCP servers at all.** The managed settings (3.3) deny every
  MCP server, and claude.ai connectors are turned off. **Check the docs**
  for the exact setting names (e.g. `deniedMcpServers`) and for how to turn
  connectors off reliably. `verify` checks that no MCP server loads. The
  GUI shows one line: "MCP servers: none (can be added later)".
- **Later, only two kinds may ever be added** (local servers in Phase 17a,
  moved ahead of Phase 6 on 2026-12-14; remote servers in Phase 17):
  - **Local servers running inside the box** (stdio, as uid 1000): they see
    only what the agent sees. The program is installed at image build time,
    at a pinned version. Its domains become cloud lines labelled with the
    server's name.
  - **Remote servers** (HTTP): one cloud line to their host plus a key for
    a token limited to this project (a secret name, 3.2, and later a decoy,
    Phase 11).
- **Never supported:** servers on the user's computer (`localhost`, which
  would mean opening the host gateway) and claude.ai connectors (they run
  on Anthropic's servers, out of the firewall's reach). Don't add a config
  field or a code path for them.

---

## 4. Safety rules the code must never break

Turn each rule into a test where possible.

1. **Fail closed.** Any error in config loading, pattern expansion, mounting,
   the firewall or the mask checks stops `run`, and the container is not
   started.
2. **Default deny.** A new config has no open paths except the ones the user
   clicked, no extra domains besides the agent's required ones, no secrets and
   `serverSideTools: false`.
3. **Nothing outside the project is mounted** unless the user explicitly
   picked it in the GUI and confirmed a warning. For symlinks pointing
   outside, opening one mounts the **resolved target**, and the GUI shows the
   real path before confirming.
4. **The Docker build context** is `.coopedup/generated/` only.
5. **Generated config is read-only** inside the container. No Docker socket,
   no sudo for the agent, zero capabilities for the agent process.
6. **The GUI server** listens on `127.0.0.1` only, on a random port, with a
   random token in the URL. It rejects requests with a wrong `Host` or
   `Origin` header (protection against DNS rebinding) and sends no CORS
   headers.
7. **The GUI never reads file contents** of the project, only names, sizes,
   types, symlink targets and git status. It never sends anything to the
   internet.
8. **Never write into the user's project** outside `.coopedup/`,
   `.claude/settings.json` and `.gitattributes`. Always show a diff and ask
   before writing. The one exception is `verify` canaries; see rule 9.
9. **`verify` canaries:** ask first, use a random canary string per run, write
   the canaries only into **hidden** paths, and **always remove them
   afterwards**, even if verify crashes (use a cleanup record file so a
   leftover canary is found and removed on the next run). Never print the
   canary string to the agent or into any file the agent can see.
10. **Hard links:** `verify` warns about files in open areas whose link count
    is above 1, because a hard link can expose a file from elsewhere.
11. **Honesty in the UI:** every limitation that is known (server-side web
    tools, git history, direct-IP network, the agent's own logs containing
    what it read) is shown in plain words near the item it concerns.
12. **No host pivoting.** The agent must not be able to plant something that
    runs **on the host** later, outside the box (idea taken from
    `agentcage/agentcage`). Three layers:
    - **a. Protected paths are never writable.** Whenever one is visible in
      the box, it is read-only or hidden. The GUI shows it with a lock and a
      one-line reason, and cannot make it writable. The list, as a single Python
      table with tests:
      - git: `.git/hooks/`, `.git/config`, `.git/config.worktree`,
        `.git/worktrees/*/config*`, `.git/info/`, `.git/modules/**/hooks/`,
        `.git/modules/**/config`. `config` matters as much as `hooks`:
        `core.hooksPath`, `core.fsmonitor`, `core.sshCommand`, filter
        drivers and aliases all run commands. The rest of `.git` can stay
        writable, so commits still work.
      - agent configs: `.claude/` (settings, hooks, commands, agents),
        `.mcp.json`, `CLAUDE.md`, `CLAUDE.local.md`, and later `.codex/` and
        `AGENTS.md` (Phase 6). A host-side agent reads these, so an edit is
        a prompt injection or a command that runs on the host.
      - editor and shell auto-run: `.vscode/`, `.idea/`, `.devcontainer/`,
        `.envrc`, `.env*` loaded by tools.
      - the sandbox itself: `.coopedup/`.
      - **The one exception (Phase 5b, approved by the user):** the
        instruction files `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md`
        only persuade an agent; they don't run anything by themselves. The
        user may unlock one with a `read-write` rule on **that exact path**
        (a parent folder's rule or the open-mode default never unlocks it,
        and one inside another protected folder, like `.claude/CLAUDE.md`,
        never unlocks). The page warns that any agent run in the folder
        outside the box will follow what the agent wrote, and after each
        run coopedup prints a diff of what changed in them. Everything
        else in the list stays locked with no way to unlock it.
      - **Check before coding:** confirm each entry against the current
        docs of git, Claude Code, VS Code and direnv. Add anything else they
        auto-run, and quote the doc in a code comment.
    - **b. Tripwire after every run.** Before start and after stop, the host
      side of `run` records the protected files and their SHA-256 hashes. It
      reads only these files and never logs their contents (unlocked
      instruction files are the exception: their text is kept in memory to
      print the diff from rule 12a). On stop it also
      scans the writable areas for **new** protected names anywhere (e.g.
      `src/lib/.git/hooks/`, a nested `.envrc` or `.vscode/`) and for new
      symlinks pointing outside the project. Any change or new item is
      printed in red with the exact path and a "look before you open this"
      note. The GUI shows it as a red badge.
    - **c. Honest limit, shown in the GUI and README.** The agent writes
      code that **you** will run (`make`, `npm test`, scripts, `package.json`
      scripts, CI files). No sandbox can close that. Say so in plain words:
      "review the agent's changes before running them outside the box".
13. **No secret values in files.** Secrets are referenced by name only.
    Values come from the host environment at start, and never appear in
    `config.json`, generated files, the event log or `verify` output.

---

## 5. The setup GUI (screens)

1. **Welcome.** Picks the project folder (the current one by default), runs
   the same checks as `coopedup doctor` (with the exact fix command for each
   problem) and asks open or sealed mode, explaining the difference with a
   small drawing.
2. **Main picture.** Box + agent icon + file icons around it + cloud + keys.
   - **Folders can be expanded** (drill-down), because secrets are often
     nested (e.g. `trials/*/third_party/msgs`).
   - Right-click or a menu offers "apply the same rule to every folder like
     this", which creates a wildcard pattern. Show how many folders it
     matches.
   - Each item shows its state with a distinct look:
     - `hidden`: solid wall
     - `read-only`: window
     - `read-write`: open door
     - `scratch`: dashed door with a "lost on stop" note
   - **Symlinks** are drawn with an arrow leading out of the picture, and the
     target path is shown on hover.
   - **Warnings** (yellow badge) for likely secrets, which suggest `hidden`:
     - names like `.env`, `*.pem`, `id_*`, `*.key`, `credentials*`, `.aws`,
       `.ssh`
     - gitignored folders, which often hold data
     - very large folders
     - symlinks pointing outside
     - paths that appear in git history while marked `hidden` (with the exact
       `git log` command that shows it)
   - **Cloud:**
     - the agent's required domains are locked and labelled "needed for the
       agent to work"
     - common extra groups are toggles, e.g. "Python packages" (pypi.org,
       files.pythonhosted.org), "npm" and "GitHub"
     - there is a free-text domain field
     - the server-side web tools are drawn as a separate dotted line that
       **goes around the box**, labelled "runs on the provider's servers,
       your firewall can't block it"
   - **Keys:** the environment variables and secret files to pass in. The
     default is none, with a warning that the agent can read anything passed
     in. Only names are stored (rule 13).
   - **MCP servers** (3.7): the servers installed in the box, with Remove
     and an Add form (Phase 17a).
3. **Review.** A plain-language summary ("The agent can read and change
   `src/`, can read `docs/`, cannot see `data/`…"), then the file diff, then
   one button: Save.
4. **Next steps.** Close this page first (it frees the terminal), then the
   exact commands to copy: `coopedup verify`, then `coopedup run`.

Visual identity: use a **generic agent icon** with the agent's name as text.
Do not embed third-party logos unless their brand guidelines allow it; ask the
user.

---

## 6. Build phases

Each phase ends with passing tests and a short demo for the user.

### Phase 0: Skeleton
- `pyproject.toml` (built with `uv`), the `src/coopedup/` layout, a
  console script `coopedup`, and a dev dependency group (`ruff`, `mypy`).
- A small `Makefile` as the single entry point: `make test` (standard
  `unittest`), `make lint` (`ruff check`, `ruff format --check`,
  `mypy --strict`, `shellcheck` on all shell templates),
  `make test-integration`, `make test-browser`.
- Templates and web assets as package data, loaded with
  `importlib.resources`.
- A `--version` command (`argparse` from the standard library).

### Phase 1: Config, scanner, generator (CLI only, no GUI)
- Load and validate `config.json` against the schema.
- **Scanner:** walks the project, giving the tree, symlinks (with resolved
  targets and inside/outside status), gitignored status, sizes, and secret
  heuristics. It never reads contents.
- **Pattern expansion** with the precedence rules from 3.2.
- **Generator:** writes `.coopedup/generated/*`, `.coopedup/README.md` and the
  settings merge.
- `coopedup generate --dry-run` prints the diff.
- **Tests:**
  - table tests for pattern precedence
  - golden-file tests for every generated file
  - a fixture project that recreates the reference case (a symlink `data` to
    outside, several `trials/<name>/third_party/msgs`, and `results/`)

### Phase 2: `run` and `run --shell`
- Builds the image (cached by a hash of the generated files) and the mount
  list from the expanded config, then runs `docker run` with the flags from
  3.4.
- Fail-closed checks before start.
- In-container `verify-masks.sh` runs at every start. Expected start lines:
  `init-firewall: OK` and `verify-masks: all masked paths are hidden`.
- Login volume `coopedup-<agent>-<project-id>`.
- Host-pivot protection and the stop-time tripwire (rule 12).
- Firewall additions, read-only root filesystem and git identity (3.4).
- Secrets by name from the host environment (3.2, rule 13).
- `run -- <args>`, `exec -- <cmd>` and `doctor`.
- Managed settings that deny all MCP servers and turn off connectors (3.7).
- **Tests:**
  - unit tests for the mount builder
  - a missing secret variable stops `run`. No generated file contains a
    secret value.
  - `doctor` table tests with a fake environment (Docker missing, low
    inotify limit)
  - no generated mount points into the host's `~/.claude` or
    `~/.claude.json`
  - a test that no config, in any mode, can produce a writable mount over a
    protected path (rule 12a)
  - tripwire tests: a changed `.git/hooks/pre-commit`, a new
    `src/x/.git/hooks/` and a new symlink to outside are all reported
  - an integration test (tag `integration`, needs Docker) that starts the
    fixture project in shell mode and checks every path state and the
    firewall, including the firewall additions (private address, other
    port, outside DNS, sinkhole answer) and that `/usr` is not writable

### Phase 3: `verify` ("Prove it")
- Ports the reference verification routine:
  - git history check for hidden paths
  - canaries with consent and guaranteed cleanup
  - `ls` checks
  - full-disk canary `grep` run **in shell mode, not through the agent**,
    excluding `/proc`, `/sys`, `/dev` and the agent's config folder
  - escape checks: `curl example.com` fails, the agent's domain works, no
    Docker socket, generated files are read-only, zero capabilities for uid
    1000, no unexpected secrets in `env`, private addresses and cloud
    metadata (`169.254.169.254`) unreachable, non-443 ports blocked,
    outside DNS servers blocked, root filesystem read-only, no
    `~/.gitconfig` in the box
  - home and MCP checks: no host credentials or other projects'
    transcripts in the volume, no MCP server loaded, connectors off
  - host-pivot checks: as uid 1000, try to write every protected path from
    rule 12a (each must fail), and try to create a nested `.git/hooks/` in a
    writable area (must be caught by the tripwire)
  - the hard-link warning
- Output: a table with ✅/❌ per item, plus a machine-readable JSON report
  that the GUI will display later.
- The result codes of the canary `grep` are interpreted the way the reference
  does it (`1` = safe; `2` with no file names = safe; `0` or file names =
  leak; `124` = timeout, rerun).

### Phase 4: Setup GUI
- Local server with the protections from rule 6, and the screens from
  section 5.
- The GUI calls the same Python code as the CLI (scanner, generator). No logic is
  duplicated in JavaScript besides display.
- **Tests:**
  - `unittest` tests for the HTTP handlers, including Host/Origin rejection and token checks
  - a few Playwright tests (dev-only dependency, not shipped) for: open a
    hole, add a wildcard rule, save, check `config.json`
    (Deferred in Phase 4, added after 5b: `make test-browser`, which uses the
    installed Chromium, so Playwright downloads no browser.)

### Phase 5: Live view
- `coopedup monitor` inside the container: inotify watcher, DNS logging,
  hook/transcript reader, writing to the event log.
- `coopedup run` also starts the GUI in live mode (`--no-gui` to skip it) and
  opens the page (it also prints its URL).
- Page: lighting up holes, walls and lines, the command list with filters,
  the blocked-attempts counter, and session replay.
- **Tests:**
  - unit tests for event parsing and grouping
  - an integration test that runs scripted commands in shell mode
    (`cat src/x`, `ls results`, `curl example.com`, a Python subprocess
    reading a file) and checks that the expected observed events appear

### Phase 5b: One box model, and new items wait for a decision
- Both modes mount the whole project; sealed hides every top-level item
  without a rule. The "out of the box" state is gone.
- Instruction files (`CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`) can be
  unlocked with a rule on the exact path (rule 12a's exception); the
  tripwire prints a diff of what changed in them.
- New items: hidden until decided; `coopedup run` lists them, opens the
  page and waits for **Review**, then "Save and start the agent" (or `start` typed in the
  terminal); the same page then becomes the live view.
- **Changed on 2026-12-18 (the user's choice):** one command per job.
  `coopedup setup` (was `gui`, which still works) is the only way to choose
  what the agent sees; `coopedup run` never opens that page. With no box or
  no record it refuses and names `coopedup setup`. With new items it lists
  them and pauses ("Press Enter to start, or Ctrl+C to stop"); after Enter it
  reads the setup again, so a save in `coopedup setup` from another terminal
  applies. No pause without a terminal or in `exec`. The page's "Save and
  start the agent" button and the typed `start` are gone.
- The instruction-file diff and the tripwire's list are also shown on the live
  page when the run ends (kept in memory only).

### Phase 17a: MCP servers inside the box (before Phase 6)
**Done** (2026-12-14; both steps, approved by the user). Split from Phase 17 and moved ahead of Codex by the user on 2026-12-14,
because users ask for it. Two steps, each ending with the user's OK:
**step 1** the config, generator and `verify`; **step 2** the page.

**What Claude Code offers.** Read on 2026-12-14 at
https://code.claude.com/docs/en/managed-mcp; check again before coding and
quote it in a code comment:
- `/etc/claude-code/managed-mcp.json`, in the same format as `.mcp.json`,
  takes **exclusive control**. When it exists, only its servers load: the
  servers in `.mcp.json`, `~/.claude.json`, plugins, `--mcp-config` and the
  claude.ai connectors don't.
- `allowedMcpServers` matches a stdio server with `serverCommand`, the exact
  command and arguments. `env` isn't compared.
- `${VAR}` in a server's `env` expands from Claude's environment and needs no
  allowlist entry.

**Config** (format change approved 2026-12-14; `version` stays 1, the key is
optional):
```json
"mcp": {
  "servers": [
    {
      "name": "notes",
      "install": { "npm": "@acme/notes-mcp@1.4.2" },
      "command": ["notes-mcp", "--root", "/workspace"],
      "env": ["NOTES_TOKEN"],
      "domains": ["api.acme.dev"]
    }
  ]
}
```
- `name`: letters, numbers, `-` and `_` (Claude Code's own rule). Each name
  is used once.
- `install`: exactly one of the following, at an exact version:
  - `npm`: `package@1.2.3`
  - `pip`: `package==1.2.3`

  No other source (the user's choice). Version ranges, tags like `latest`,
  URLs, git and local paths are refused. The checks are strict enough that
  the value can go into the Dockerfile without quoting problems.
- `command`: the name of a program the package installs (no `/`), then its
  arguments. coopedup turns the name into an absolute path:
  `/usr/local/bin/<name>` for npm, `/opt/coopedup-mcp/<server>/bin/<name>`
  for pip.
- `env`: secret names only (rule 13). Each name must also be in
  `secrets.env`, or the config is refused. They are written as
  `"NAME": "${NAME}"`.
- `domains`: extra websites for this server. Same checks as `network.allow`
  (`example.com` is refused). They join the firewall's list and are labelled
  with the server's name in the generated README and the page.
- **No on/off switch** (the user's choice): a server in the list is on;
  remove it to turn it off. coopedup never reads `.mcp.json`, so no
  exception to rule 7 is needed.

**Generated files**
- `Dockerfile`, one `RUN` per server, after Claude Code is installed:
  - npm: `npm install -g "<spec>"`
  - pip: a venv in `/opt/coopedup-mcp/<server>`, then
    `pip install --no-cache-dir "<spec>"`

  Each one ends with `test -x <absolute command>`, so a package without that
  program fails the build (fail closed). Everything is owned by root.
- `managed-mcp.json` (root-owned, mode 0644, next to `managed-settings.json`)
  is **always** written, with an empty server map when there are no servers.
  It is a stronger lock than today's empty allowlist, and it changes the
  image tag once.
- `managed-settings.json`:
  - `allowManagedMcpServersOnly` and `disableClaudeAiConnectors` stay.
  - `allowedMcpServers` gets one `serverCommand` entry per server, with the
    same absolute command, as a second lock that older Claude Code versions
    also obey.
  - The `mcp__*` deny rule stays only when there are no servers. Deny beats
    allow, so it would block the servers you chose; then `managed-mcp.json`
    is the lock.
- `.coopedup/README.md` lists each server: package, version, command and
  websites.

**In the box.** Claude Code starts the server as uid 1000 with no
capabilities, so it sees only the files the agent sees and reaches only the
allowed websites. Its tool calls already reach the live view through the
managed hook (matcher `*`), and its lookups show up as DNS events. Those
aren't labelled with the server's name (a limit; per-process labels would
need more in the monitor).

**`verify`.** A new check runs `claude mcp list` as uid 1000 in exec mode and
expects exactly the configured names, or none. It replaces the
`grep` of the settings file, and it also closes today's gap: proving that
nothing loads, not only that the setting is there. First check that
`claude mcp list` works in the box without a login; if not, say "skipped",
never pass.

**Found while building step 1 (2026-12-14):**
- Current MCP servers need Node 24, so the box moved from `node:20` (end of
  life since April 2026) to `node:24-bookworm-slim` (the user's choice). npm
  servers install with `--engine-strict`, so a Node mismatch stops the build.
- `claude mcp list` works without a login, but starts a project's servers
  only in a folder whose trust question was answered. `verify` therefore has
  two lines: "only your MCP servers load" (works anyway) and "your MCP
  servers start" (skipped until the user has started the agent once and
  accepted). coopedup never answers the trust question; only the
  integration tests mark their throwaway box as trusted.

**Added after 17a (2026-12-14, the user's choice):** a per-server `ask`
switch, on by default (missing means on). It adds `mcp__<server>__*` to the
managed settings' `permissions.ask`, which auto mode's classifier can't
approve, so Claude Code asks before every call. Found while testing: auto
mode is the default and had approved a call without asking. Not confirmed
in the docs: whether ask rules hold in `bypassPermissions` mode.

**Honest limits** (rule 11; page, guide and README):
- The package is downloaded when the image is built, **outside the
  firewall**. The exact version pins the package itself, not its
  dependencies. `ponytail:` no hash pinning; add `pip --require-hashes` or
  an npm lockfile if users need it.
- Whatever the server returns goes to the agent and can steer it, like any
  file in the project.
- Servers that download themselves at start (`npx -y`, `uvx`) don't work in
  the box; install the package instead.
- A server can read every secret passed into the box, as the agent can.

**Safety rules.** None weakened:
- 2: a new config has no servers.
- 4: the build context is still `.coopedup/generated/` only.
- 5: `managed-mcp.json` is root-owned and read-only.
- 12a: `.mcp.json` stays locked.
- 13: secrets go in by name only.

**Step 2, the page.** An "MCP servers" part on "Your box":
- a list with **Remove**, and an **Add** form (name, npm or PyPI, package and
  version, command, secrets from the existing list, websites)
- the limits above in plain words, next to the form
- Review lists the servers and their websites
- the picture shows each server inside the box, with its websites as lines
  labelled with its name. As built: one line inside the box naming the
  servers (like the secrets line); their websites count in "N websites
  allowed" and are listed per server in the card and in Review.

Browser test: add a server, review, save; the config holds it.

**Tests**
- Unit (step 1):
  - the validator: good and bad specs, names, duplicates, a secret missing
    from `secrets.env`, `example.com` in `domains`, a `/` in the command
  - golden files with one npm and one pip server; the golden case without
    servers gains the empty `managed-mcp.json`. As built: the case with
    servers is checked line by line in `test_generator.py`, not as golden
    files
  - managed settings with and without servers (`mcp__*` present or absent)
- Integration (the user runs it):
  - a box with one small pinned npm server: `claude mcp list` shows it, and
    its tool is called once
  - a server in the project's `.mcp.json` doesn't load
  - a box with no servers lists none

  The test server is chosen when coding; candidate:
  `@modelcontextprotocol/server-filesystem` at a fixed version.

### Phase 6: Codex
- Agent profile: required domains, config location, login volume, how to
  turn off its own internal sandbox when it already runs inside ours, and
  where its session logs live (for reported events).
- **Verify all of these against the current Codex docs before coding. Don't
  rely on memory.**

### Phase 7: Presets
- A preset is a partial `config.json`, e.g. "Python project", "Node
  project", "ML project with GPU".
- An optional "detect" step suggests one from the files present.
- From scratch stays the default.

### Phase 8: Trusted containers
- A third icon type outside the box for containers the user
  already runs, which hold the real data.
- The MVP of this phase is **display and guidance only**: the GUI lists them
  and explains "tasks that need the real data run there, by you, in a
  separate terminal". It never connects the sandbox to them automatically.

### Phase 9: Windows
- Docker Desktop with WSL2, path handling, symlink/junction detection, and
  the `.gitattributes` LF rule.
- A warning when the project sits on the Windows drive instead of inside
  WSL, because it's slow.
- The CI matrix gains `windows-latest` for unit tests.

### Phase 10: Ideas from `fletchgqc/agentbox`
[`fletchgqc/agentbox`](https://github.com/fletchgqc/agentbox) is a Bash
wrapper that runs agents in a container, with no masking, no firewall and
passwordless sudo. Do **not** copy its security model. These three
convenience ideas are worth taking, as long as each one keeps the rules in
section 4:

- **Podman support.** Detect the runtime: Docker if it's running, otherwise
  Podman, otherwise a clear error. Rootless Podman needs
  `--userns=keep-id` so files keep the user's uid.
  - **From Phase 2 on:** call the runtime through one small function and
    avoid Docker-only flags, so adding Podman later is a small change.
  - **Check before coding:** with rootless Podman, does `NET_ADMIN` still
    allow the iptables firewall inside the container? Does the cap/setpriv
    drop give zero capabilities? If either fails, Podman stays unsupported.
    Never fall back to an open network.
- **Per-project package caches** (npm, pip, …) on the host, e.g.
  `~/.cache/<tool>/<project-id>/npm`, so packages aren't downloaded again
  at every `run`.
  - **Off by default.** Each cache is a toggle in the GUI, drawn as an
    item outside the box.
  - Label it honestly: "the agent can write here, and it stays between
    runs". A cache is a channel that lasts from one session to the next.
  - Never share a cache between projects.
  - Show the matching registry domains in the cloud, because a cache is
    useless without them.
- **Age-based image rebuild.** Phase 2 already rebuilds when the hash of
  the generated files changes. Add: rebuild when the image is older than N
  hours (configurable, default 48), so security updates in the base image
  get picked up. Add `run --rebuild` to force one.
  - A rebuild that fails means no start (fail closed). Never fall back to a
    stale image without telling the user.
  - **Ask the user before** adding the config field for N; it changes the
    config format.

### Phases 11–17: ideas from `agentcage/agentcage` and `fletchgqc/agentbox`
These come after Phase 10, in this order unless the user says otherwise.
Each one keeps every rule in section 4. **Ask the user before adding a
dependency**: several of these need TLS or proxy code.

#### Phase 11: Decoy secrets
- The agent gets a **random decoy token** instead of each real secret. An
  egress proxy run by `coopedup` (outside the agent's reach, as root or in
  a second container) swaps the decoy for the real value **only** for the
  domains tied to that secret and **only** in credential headers
  (`Authorization`, `x-api-key`, …). Responses that echo the real value get
  it swapped back to the decoy.
- Needs: TLS interception with a per-box CA trusted inside the box, and a
  `secrets.env` entry format like `{ "name": "GH_TOKEN", "domains":
  ["api.github.com"] }` (a config format change: ask first).
- Result: `env`, logs and a prompt-injected `curl` only ever leak decoys.
- Honest limit for the GUI: an allowed domain can still be **used** with
  the real key through the proxy. Decoys stop theft, not misuse.

#### Phase 12: Domain requests, approved by a human
- While the agent runs, a blocked domain (or the agent itself, through a
  small local endpoint) creates a **request** with a reason. It appears in
  the live view. The user clicks allow or deny.
- An allowed request updates the firewall **live** (an `ipset` add) and
  logs it. "Save to config" makes it permanent.
- **No LLM ever decides.** The user does.

#### Phase 13: Temporary grants
- Every live grant from Phase 12 can have an expiry (e.g. 1 h). When it
  expires the firewall closes the line again and the live view shows it.

#### Phase 14: Traffic inspection and HAR export
- Builds on the proxy from Phase 11: scan outgoing requests for real
  secret values and known key formats (and block them), with optional size
  and entropy limits.
- `coopedup session har <id>` exports the HTTP traffic as HAR 1.2, with
  decoys only, never real values.

#### Phase 15: Dedicated agent credentials
- `coopedup ssh-init`: makes a **new** SSH key just for this box (never the
  user's own) and shows how to add it as a GitHub deploy key limited to
  this one repo. Opening SSH needs port 22 to GitHub's IPs only (3.4).
- When the "GitHub" group is on, the GUI shows a pre-filled link for a
  fine-grained token limited to this repo, plus the `gh` setup. The token
  goes in as a secret name (and as a decoy after Phase 11).

#### Phase 16: macOS
- Docker Desktop on macOS: path handling, the file-sharing settings, and
  whether inotify events from the host-mounted project reach the monitor
  (they may not). The same "check before coding" rule applies to every
  platform detail.

#### Phase 17: Remote MCP servers
- Local servers inside the box were split off as Phase 17a (done before
  Phase 6). This phase adds the other kind allowed by 3.7: remote servers
  with a token limited to this project. Nothing else. Reuse 17a's
  mechanism (`managed-mcp.json`, servers typed into coopedup rather than
  read from `.mcp.json`) and rethink the points below against it; note
  that `managedMcpServers` can't expand `${VAR}`, so a token from a secret
  needs `managed-mcp.json` plus a `serverUrl` allowlist entry (docs page in
  17a).
- Config: an `mcp.servers` list (a config format change: ask first).
  Every server starts off.
- The GUI lists the servers in the project's `.mcp.json`, reading **only**
  name, type, command name and URL host, never `env` values, headers or
  tokens. This is an exception to rule 7; write it into the rule when this
  phase starts. It draws each server as a plug icon with "what this server
  can reach" in plain words.
- The managed settings allow **only** the enabled servers. This also avoids
  the approval prompt not showing (Claude Code issue #6130, noted by
  `fletchgqc/agentbox`). `.mcp.json` stays read-only (rule 12a).
- Live view: MCP tool calls as reported events, and their traffic as DNS
  events on the server's line.

### Possible improvements (no phase yet)
Collected on 2026-12-01: from using and auditing the setup page, and from
the READMEs of `fletchgqc/agentbox` and `agentcage/agentcage`
(`reference/README_agentbox.md`, `reference/README_agentcage.md`). None is
needed now; pick one up when it starts to hurt. Each keeps the rules in
section 4.

**Speed on big projects.** Measured on a test project with 100,000 files,
where a click now takes about 1.2 s and opening the page 1.4 s.
- **Work out only the folders that are open.** Each click, the server works
  out the state of every path and sends it all to the page (4.7 MB for
  100,000 files), although the page shows only the opened folders. Send
  those, plus a short list for the ◆ badges, so clicks stay fast however
  big the project gets. The page loads its list the same way: one folder
  at a time, when opened (see the `ponytail:` note in `scanner.py`).
- **`**` patterns walk every folder.** `expand()` costs about 0.85 s per
  30,000 folders, on every click for each `**` rule, and once per folder
  click for the `**/name` suggestion's count. `expand()` decides the mounts
  too, so change it only with tests that show the same results.
- **The tripwire walks the whole project twice per run** (`tripwire.py`).
  Limit it to the writable mounts.

**From the reference projects.** Ideas in the two READMEs that no phase
above covers yet, most relevant first. (Podman, caches, age-based rebuild,
decoys, domain requests, grants, HAR, `ssh-init`, macOS and MCP are already
Phases 10–17.)
- **Allowed websites share IP addresses** (agentcage checks that the TLS
  name matches the `Host` header). The firewall allows the *IP addresses*
  of allowed names. Big sites sit behind CDNs that host many other sites
  on the same addresses, so allowing one can open others. Now: say so in
  plain words near the website list and in the README (rule 11). Later:
  the proxy from Phase 14 can check the name of every connection.
- **Addresses are looked up once, at start** (agentcage's DNS filter
  follows every answer). CDN addresses change during a session, and a new
  one is then blocked although its name is allowed. The monitor already
  answers every lookup: let it add the addresses it returns for allowed
  names to the firewall's ipset, the way dnsmasq's `--ipset` does. Check
  first that the monitor still has `NET_ADMIN` at that point.
- **Size limits** (agentcage's `size=512m` on `/tmp`). No tmpfs has a size,
  and the box has no `--memory` or `--pids-limit`, so a runaway process or
  a fork bomb can use up the computer's memory. Add sensible defaults;
  scratch folders hold real outputs, so a setting for their size changes
  the config format (ask first).
- **Tell the agent what it can reach** (agentcage's read-only
  `GET /v1/allowlist`). The agent guesses, hits walls and retries. A
  read-only list of allowed websites and open folders, pointed to from the
  managed settings, saves those attempts. Started: `claudeMd` in the managed
  settings carries general instructions (`templates/agent-notes.md`); the
  list itself is still to do.
- **Run one script on hidden data, safely.** A script the agent wrote runs
  outside the box with all the user's rights. A command could run it in a
  separate box: real data read-only, no network, nothing written to the
  project, and only the user sees the output. Touches the safety rules: write
  up the design and ask first.
- **Folders outside the project** (agentbox's `--add-dir`). Rule 3 already
  allows it after a warning that shows the real path; the page still says
  "isn't supported yet". Build it there, never as a quiet command-line flag.
- **Secret values from the system keyring** (agentcage keeps them
  encrypted with `systemd-creds` or the macOS Keychain). Today values come
  from the environment of the terminal that runs `coopedup run`. Reading
  them from the keyring (`secret-tool` on Linux, Keychain on macOS) keeps
  them out of shell files. Rule 13 holds; ask before adding a dependency.
- **Blocked attempts in the terminal** (agentcage's `cage audit --summary`
  and `--decision blocked`). `coopedup session list` and
  `coopedup session show <id> --blocked` for people who don't open the page.
- **Preview a dev server** (agentcage publishes ports). A web project's
  agent starts a server you want to open in your browser. Publish a port
  chosen in the page, bound to `127.0.0.1` only, never `0.0.0.0`. Inbound
  only: it opens nothing to the internet.
- **Shell history per project for `run --shell`** (agentbox keeps it).
  Like the caches in Phase 10, it lasts from one session to the next: off
  by default, labelled that way.

Deliberately not taken from them, because each breaks a rule in section
4: mounting the Docker socket (agentbox's `--dangerously-mount-docker`), a
sudo shell (`shell --admin`), mounting `~/.claude` or copying
`~/.gitconfig`, loading `.env` files into the box automatically, reaching
the host through `host-gateway`, and an LLM that grants or revokes access
(Phase 12: a person decides).

---

## 7. Working notes for the Claude Code instance

- **Build the tool itself in a normal repo.** It contains no secret data, so
  it doesn't need a strict sandbox.
  - `uv` needs network access to `pypi.org` and `files.pythonhosted.org`.
    If you run inside a firewall, ask the user to allow them.
  - Integration tests need Docker. **You must not get access to the Docker
    socket.** Ask the user to run `make test-integration` in their own
    terminal and paste the result.
- Keep the code portable from day one: use `pathlib`, no hard-coded `/`
  paths on the host side, and no bash on the host side. Run Docker with
  `subprocess` and an argument list, never `shell=True`.
- Before using any Claude Code or Codex setting name, hook format or file
  path, check the current official docs and quote the doc page in a code
  comment.
- Ask the user before:
  - adding a dependency
  - changing the config format
  - weakening any rule in section 4
- After each phase, update `CHANGELOG.md`, the README's "what works now"
  section and the user guide (`docs/guide.md`).
