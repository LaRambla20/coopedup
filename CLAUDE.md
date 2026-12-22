# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

coopedup ("keep your agent in a cage") runs a coding agent (Claude Code; Codex
later) in a Docker container that can only see the paths and reach the domains
the user chose. `PLAN-coopedup.md` is the design and the source of truth: read
it before a phase, and especially **section 4 (safety rules 1–13)**, which the
code must never break. Work one phase at a time (section 6); `CHANGELOG.md`
says which phases are done. The MVP (Phases 0–5b) and Phase 17a (MCP
servers inside the box, moved ahead) are done; next in the plan is Phase 6
(Codex) onwards. Ideas with no phase yet (speed limits, ideas
from agentbox/agentcage) are listed at the end of section 6.

`reference/` (gitignored, local only) holds the user's verified
`claude-devcontainer` template that the box files were ported from, the
READMEs of `fletchgqc/agentbox` and `agentcage/agentcage` the plan borrows
from, and `DESIGN-cal.md`, the style the page follows.

## Commands

```
uv sync                     # dev environment (Python 3.12+, uv)
make test                   # unit tests (stdlib unittest)
make lint                   # ruff check + ruff format --check + mypy --strict + shellcheck
make golden                 # rewrite tests/golden/ after an intended generator change; review the diff
make test-browser           # the page in the user's Chromium; see below
make test-integration       # starts real Docker boxes; see below
uv run python -m unittest tests.test_patterns.PlanTest.test_reference_case_in_open_mode   # one test
uv run coopedup <command> --project <dir>    # try the CLI on a project
XDG_STATE_HOME=<scratch dir> uv run coopedup setup --no-browser --project <dir>   # keep test sessions out of ~/.local/state
node --check src/coopedup/web/app.js   # make lint doesn't cover the page's JS
COOPEDUP_BROWSER=1 uv run python -m unittest tests.browser.test_page.BrowserTest.test_wildcard_rule   # one browser test
```

**Never use Docker yourself** (no Docker socket for the agent building this).
That includes `coopedup run`, `exec` and `verify` (they start boxes) and
`doctor` (it runs `docker info`).
Ask the user to run `make test-integration` in their own terminal and paste
the output. Those tests are skipped unless `COOPEDUP_INTEGRATION=1`. The
output is long; ask for the filtered version:
`make test-integration 2>&1 | grep -E "ERROR|FAIL|rror:|entrypoint|live-view|MCP-LIST|skipped|^Ran|^OK" | head -60`

After a change to the page, run `make test-browser`. Ask before starting the
user's Chromium (a snap). It runs with its sandbox on; don't install another.

`tests/fixtures.py` builds the reference case (a `data` link to outside the
project, `trials/*/third_party/msgs`, `results/`, `.env`); most tests use it.

## Architecture

The host-side Python package decides everything; the container and the web
page only carry decisions out or display them.

- `config.py`: loads `.coopedup/config.json` with a hand-written validator
  (no jsonschema, by the user's choice). `schema/config.v1.json` is for
  editors only; `tests/test_config.py` keeps the two in sync. The agent's
  required domains are added by code, so `network.allow` holds extras only.
  Secrets are stored by name only. `mcp.servers` is optional and left out of
  `to_dict()` when empty, so existing configs don't change.
- `patterns.py`: the core. `expand()` matches `*`/`**` patterns against the
  real tree at every run, never following symlinks. `build_plan()` turns
  config + tree into the mount list (the precedence rules are in its module
  docstring) and fails closed (`PlanError`). Both modes bind the whole
  project; a path without a rule is read-write in open mode, hidden in
  sealed. It also holds the `PROTECTED` table (rule 12a: paths that could
  make something run on the host, never writable in the box; only
  `UNLOCKABLE` files can be, with a rule on that exact path). The same table
  drives `tripwire.py`. `explain=` lets the GUI show per-path state without
  re-implementing the logic.
- `known.py`: the list of paths the user has seen (state folder, JSON,
  names only), first made by saving on the page; without it nothing starts
  (`known.Unreviewed`). `runner.prepare()` hides items added since
  (`build_plan(new=)`); `run()` pauses for Enter when there are some (the
  user can save in `coopedup setup` meanwhile; `run` then prepares again),
  refuses when there is no list, and saves the list after each run. `run`
  never opens the setup page: one command per job, the user's choice.
- `scanner.py`: the project tree for `scan` and the page (kind, size, link
  target, git-ignored, warnings); never reads contents (rule 7).
  `doctor.py`: host checks with the fix for each. `cli.py`: the commands.
- `generator.py`: config → `.coopedup/generated/*` (copied from
  `templates/`: Dockerfile, entrypoint, firewall, mask check, monitor,
  hook), the Claude managed settings (with `templates/agent-notes.md` as
  `claudeMd`; a test keeps the copy in `docs/guide.md` the same),
  `.coopedup/README.md`, a merge into `.claude/settings.json`,
  `.gitattributes`. It may write only the paths in `WRITABLE` (rule 8).
  MCP servers: an install step per server replaces the Dockerfile
  template's `# MCP servers: none` line, and `managed-mcp.json` (always
  written, empty map when none) is the only list Claude Code loads.
  `project_files()` computes everything in memory, so callers can diff before
  writing.
- `runner.py`: `prepare()` runs every fail-closed check (stale generated
  files, missing secrets, unsafe paths), builds the image (tag = hash of the
  generated files, build context `.coopedup/generated/` only) and returns
  the `docker run` arguments. `run()` wraps the run with the tripwire, whose
  list and diff go to the terminal and, with `GuiServer.publish()`, to open
  pages (`/api/report`; in memory only, sent before the server stops). Text
  and file names from the agent go through `tripwire.printable()` first. The
  mount plan reaches the box as a read-only `mounts.tsv`, which
  `verify-masks.sh` checks at every start.
- In the box, `entrypoint.sh` runs as root (firewall, mask check, then the
  monitor), checks that the agent's DNS goes through the monitor, then drops
  to uid 1000 with `setpriv` and no capabilities. No sudo in the image.
- `templates/monitor.py` (stdlib only, root in the box) is the live view's
  source: inotify on /workspace, the box's only DNS server
  (`--dns 127.0.0.1`; allowed names go to the real servers that
  `runner.host_dns_servers()` passes in, others get the sinkhole
  198.51.100.1), and tool calls from `templates/coopedup-hook` (managed
  hooks). It writes to /run/coopedup (root-only); `live.Recorder` copies the
  lines out with `docker exec` into
  `~/.local/state/coopedup/<project-id>/sessions/<time>/`, labelling each
  file event with its access. The host user and the agent share uid 1000,
  so nothing the agent can write is trusted as an observed event.
- `verify.py`: canaries in hidden/scratch folders (with consent, always
  removed, cleanup record for crashes), a full-box `grep` as uid 1000 in exec
  mode (never through the agent), escape checks, host-side git-history and
  hard-link checks. `mcp_check()` reads `claude mcp list` in the box; its
  unit test fakes `claude` with a script on `PATH`.
- `gui.py` + `web/`: a stdlib `ThreadingHTTPServer` on 127.0.0.1, random
  port, token, Host/Origin checks, no CORS, strict CSP (rule 6). Live and
  past sessions stream over Server-Sent Events (`/api/events`; the token is
  in the URL because EventSource can't send headers). Plain
  HTML/CSS/JS, no build step, no npm. All text from the project goes in
  with `textContent`, never as HTML. No third-party logos (the user removed
  them over IP concerns); the agent is drawn as a generic robot.

## Gotchas

- `src/coopedup/templates/` holds the box's files. `monitor.py` there is
  linted and type-checked like normal code, and tests import it with
  `importlib` (`tests/test_live.py`). After any template change run
  `make golden` (`tests/golden/` is excluded from ruff). Template changes
  also change the image tag, so the next run rebuilds the image.
- `pkill -f`/`pgrep -f` match their own shell's command line: bracket the
  first letter (`pkill -f '[c]oopedup setup'`) or the shell kills itself
  (exit 144). `pkill -f '[c]oopedup setup'` stops every setup page (live
  pages run inside `coopedup run`), so check the user has none open.
- `web/`: the CSP (`default-src 'self'`) blocks inline scripts and style
  attributes; set styles from JS (`el.style`). A CSS `fill:` rule beats an
  SVG element's `fill` attribute, so don't put colours in CSS rules that
  match SVG text or shapes coloured per element.
- Speed: the page calls `build_plan(explain=<every path>)` on each click
  and `scan` at load, and real projects have 50,000+ files. Keep per-path
  work cheap (no `Path.relative_to`, one `lstat`, cache with
  `functools.cache`) and time changes on a generated 100,000-file tree.
- `web/app.js`: `render()` rebuilds the screen; `remember`/`restore` put
  back focus, scroll and typed text, matched by `data-key`. Give new
  focusable elements a stable `data-key`: the browser tests find elements by
  it, and by button names and headings. Only the answer to the latest
  `/api/preview` counts (`asked`). The picture is drawn as wide as its card
  (`fitPicture`), so don't assume 640: check it at several window widths.
  To screenshot: a `PageCase` subclass in the scratchpad that drives
  Playwright (`chromium_sandbox=True`) at 390, 820 and 1440 px, run with
  `PYTHONPATH=. uv run python <script>` (not `-I`: it hides `tests`). The
  sticky `.actions` bar shows up inside element screenshots; that's the
  tool, not the page. Ask before starting Chromium.
- The README diagram is three files (`docs/images/architecture.excalidraw`,
  `.svg`, `.png`; the README shows the PNG). Change all three, and the
  README's "How it works", together.
- `doctor.collect()` runs `docker info`, and `gui.state` calls it. Time `scan`
  and `preview` instead. To check the page in a browser, stub `gui.collect`,
  set `XDG_STATE_HOME` to the scratchpad, and keep the browser's sandbox on
  (never `--no-sandbox`). Tests of the page must use `PageCase` (it stubs
  `gui.collect`).
- Docker tests must remove the containers and volumes they make. Name the
  login volume with `runner.login_volume()`, never by hand: a wrong name
  fails silently and volumes pile up.
- A check that tested nothing must say "skipped", never pass (`verify.py`).
- Claude Code starts a project's MCP servers only after its "trust this
  folder?" question is answered, which a fresh box hasn't. `verify` says
  skipped for "your MCP servers start" until then; coopedup never answers
  it for the user (only the integration tests mark their throwaway box
  trusted, with `TRUST_WORKSPACE`).
- `claude` commands run in the box without a terminal (like `verify`'s
  `claude mcp list`) need `< /dev/null`: with a login in the volume they
  wait for input until the timeout. The integration tests have no login, so
  they can't catch this; check on a real project.

## Rules for changes

- Before using any Claude Code or Codex setting name, hook format or path,
  check the current official docs and cite the page in a code comment.
  Long pages get cut off when fetched; the docs' search,
  `https://code.claude.com/docs/.well-known/search?q=<words>`, returns the
  matching sections.
- Ask the user before adding a dependency, changing the config format, or
  weakening any rule in PLAN section 4.
- `docs/guide.md` is the user guide. When a command, flag, config key, page
  screen, error message or known limit changes, update it in the same change.
- After each phase: update `CHANGELOG.md` and the README's "What works now",
  check `docs/guide.md`, and wait for the user's OK before the next phase.
- After any change: show the user the result. Commit and push only when they
  ask; they work directly on `main`.
- Mark deliberate shortcuts with a `ponytail:` comment naming the limit.
