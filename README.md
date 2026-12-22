<div align="center">

<img src="docs/images/logo-purple.png" alt="coopedup logo: a purple box with its lid ajar and two eyes looking out" width="200">

# coopedup

*Keep your agent in a cage*

![Last commit](https://img.shields.io/github/last-commit/LaRambla20/coopedup)
[![License: MIT](https://img.shields.io/badge/license-MIT-brightgreen)](LICENSE)

</div>

---

A visual sandbox builder for coding agents:
choose which files and websites the agent can reach, then run it in a
Docker container that can't see anything else.

The full design is in [PLAN-coopedup.md](PLAN-coopedup.md).

## How it works

1. **You choose** in a page in your browser: which files, websites and secrets
   the agent may use. Nothing starts until you have saved there once.
2. **coopedup builds the box** from your choices, and refuses to start if
   anything looks wrong.
3. **The box locks itself** before the agent starts.
4. **The agent works inside**: it can use the files you allowed (of hidden ones
   it sees the names, not the contents) and reach the websites you allowed, and
   it has no admin rights. Files you add later start hidden. You can watch it
   live.
5. **Afterwards, you check its work**: coopedup warns you about files the agent
   left that could run by themselves on your computer.

To check the box yourself, `coopedup verify` hides fake secrets and searches
the box for them.

![How coopedup works, in five steps: you choose, coopedup builds the box, the box locks itself, the agent works inside, and afterwards you check its work](docs/images/architecture.png)

<sub>Colours: blue = you, green = coopedup, purple = the box, orange = your files, grey = allowed websites, red = blocked, yellow = check afterwards.</sub>

<sub>Edit the diagram: open [docs/images/architecture.excalidraw](docs/images/architecture.excalidraw) at excalidraw.com.</sub>

## Getting started

The short version is below. The [user guide](docs/guide.md) covers every
command, flag and setting.

### What you need

- **Linux** (Ubuntu is tested). Windows and macOS come later.
- **Docker**, and your user allowed to use it.
- **git** and **[uv](https://docs.astral.sh/uv/)** (uv also fetches Python
  3.12+ if you don't have it).

### Install coopedup (once)

```
git clone https://github.com/LaRambla20/coopedup.git ~/coopedup
uv tool install ~/coopedup
coopedup doctor
```

If your terminal says `coopedup: command not found`, run
`uv tool update-shell` and open a new terminal. `coopedup doctor` checks
Docker and the rest of your setup, and prints the exact command to fix
anything missing. To update later: `git -C ~/coopedup
pull`, then `uv tool install --reinstall ~/coopedup`.

### Set up a box for a project

Run these in your project's folder.

1. **Look at what's there.** Lists your files and flags likely secrets,
   folders git ignores, very large folders and links that point outside:
   ```
   coopedup scan
   ```
2. **Choose what the agent may use.** Opens the setup page in your browser:
   ```
   coopedup setup
   ```
   Pick **open** (the agent can use the whole project, except what you
   hide) or **sealed** (everything at the top starts hidden; you open up
   what the agent needs). Either way the agent sees the names of hidden
   files and folders, never their contents. Click files and folders to
   make them hidden, read only, read & write or scratch, choose extra
   websites, then **Review** and **Save**. You see every change before it's
   written. coopedup only writes `.coopedup/`, `.claude/settings.json` and
   one line in `.gitattributes`. Then click **Close** on the page: it gives
   you the terminal back for the next steps.

   Prefer the terminal? `coopedup generate` creates a safe default
   `.coopedup/config.json` (sealed, nothing open) that you can edit; run
   `coopedup generate` again after each edit. Before the first run, open
   `coopedup setup` once to check what the agent will see, and save.
3. **Prove the box holds.** Asks before writing its test files, and always
   removes them. There should be no ❌ (⏭️ means skipped, with the reason):
   ```
   coopedup verify
   ```
4. **Start the agent in the box.** The first time takes a few minutes (the
   box is built) and Claude Code asks you to log in once; the login is kept
   for this project:
   ```
   coopedup run
   ```
   It opens the **live view**, where you can watch what the agent
   touches. When it stops, coopedup lists anything the agent left that could
   run on your computer later.

You can commit `.coopedup/` so your teammates get the same box (they check
and save it once in `coopedup setup`).

### Every day

| You want to | Run |
|---|---|
| Start the agent | `coopedup run` |
| Continue the last session | `coopedup run -- -c` |
| Look around in the box without the agent | `coopedup run --shell` |
| Run one command in the box | `coopedup exec -- npm test` |
| Change what the agent can see | `coopedup setup`, then `coopedup verify` |
| Start without the live view | `coopedup run --no-gui` |

If you change the config by hand, `coopedup run` refuses to start until you
run `coopedup generate`, so the box always matches what you chose.

## Screenshots

The setup page (`coopedup setup`), on an example ML project.

**Your box.** The agent sits in a window with the project's top-level files
and folders: what it can use is inside, what it can't is in the grey "out of
reach" panel below. Each look means one thing (read only, read & write,
scratch, hidden, a link that leads nowhere), and the key below the picture
explains them. A padlock marks files that are never writable, so the agent can't
plant anything that runs on your computer later.

![The box, its files and the websites the agent may reach](docs/images/box-overview.jpg)

**Choose a rule.** Click a folder to decide what the agent can do with it.
"Same rule for every one like this" turns it into a pattern and shows how
many folders it matches, so new trials are covered automatically.

![Hiding every trial's third-party messages with one pattern](docs/images/choose-a-rule.jpg)

**New since the last run.** Files and folders you added outside the box are
hidden from the agent until you decide: make them visible, or give them a
rule. `coopedup run` lists them and waits for Enter, so you can decide here
first.

![A folder added since the last run, hidden until you decide](docs/images/new-items.jpg)

**Review.** A summary in plain words, the known limits, and the exact
change to every file before anything is written.

![The plain-words summary before saving](docs/images/review-and-save.png)

## What works now

- `coopedup scan`: lists the project with warnings (likely secrets,
  git-ignored folders, very large folders, links to outside).
- `coopedup generate`: creates `.coopedup/config.json` if missing, then
  writes the sandbox files from it. `--dry-run` only shows the diff.
- `coopedup doctor`: checks your setup and prints the fix for each problem.
- `coopedup run`: starts the agent in the box (`run -- -c` continues the
  last session). Files and folders you added since the last run are hidden
  in the box until you decide: `run` lists them and pauses. Press Enter to
  start with them hidden, or first make them visible in `coopedup setup` (in
  a second terminal) and save. `coopedup run --shell`: a plain shell in the box, no agent.
  `coopedup exec -- <cmd>`: one command in the box.
- Without a record of what you've seen (a project that was moved or cloned,
  or the record was lost), no box starts until you look at `coopedup setup`
  and save.
- After every run, coopedup lists files the agent changed that could run by
  themselves on your computer later (git hooks, editor tasks, Claude files).
- `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md` are read only in the box,
  unless you choose read & write for that exact file (so the agent can run
  `/init`, say). Then coopedup prints what the agent changed in them after
  every run.
- The live page shows both too, when the run ends (if you leave it open).
- `coopedup verify`: proves the box hides what it should, with a ✅/❌ per
  check (⏭️ = skipped). Asks before writing its test files, and always removes
  them.
- `coopedup setup`: the setup page in your browser. Click files and folders
  to open holes, choose websites and secrets, review the diff, save.
- Live view: `coopedup run` opens a page that shows what the
  agent touches as it works, and which websites it looks up; blocked names
  get a dead-end address. Past sessions can be replayed.
- MCP servers installed inside the box, at a fixed version from npm or PyPI,
  added on the page or in the config ([how](docs/guide.md#mcp-servers)). Only
  those load: not the project's `.mcp.json`, not servers on your computer.
- The agent is told it's in a box: hidden files aren't lost, and it should
  work with made-up data ([the exact text](docs/guide.md#what-the-agent-is-told)).

## Development

This section is for people who want to change coopedup's own code. If you
only want to use coopedup, you don't need it: see
[Getting started](#getting-started).

Run these in the coopedup folder (the one you cloned).

1. **Set up, once.** Downloads the tools and packages the code needs into
   `.venv`, without touching the rest of your computer:
   ```
   uv sync
   ```
2. **Install coopedup in editable mode, once.** The normal install makes a
   copy of the code; this one points the `coopedup` command at this folder,
   so each change you make works at once, with no reinstall:
   ```
   uv tool install --editable .
   ```
3. **Check your changes.**

   | Run | What it does |
   |---|---|
   | `make test` | runs the unit tests; they don't start any box |
   | `make lint` | checks the code's style and types, and the shell scripts |
   | `make golden` | rewrites the expected output in `tests/golden/`, after you change what coopedup generates on purpose; review the diff |
   | `make test-browser` | tests the page in your own Chromium, without a window |
   | `make test-integration` | starts real boxes and tests them (needs Docker, takes longer) |
