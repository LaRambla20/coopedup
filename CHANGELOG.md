# Changelog

## After Phase 17a: one command per job

- **`coopedup setup`** chooses what the agent can see; **`coopedup run`**
  starts it. `setup` is the new name of `coopedup gui`, which still works.
- `run` never opens the setup page anymore. With new files since the last
  run, it lists them and pauses: press Enter to start with them hidden, or
  first make them visible in `coopedup setup` from a second terminal and
  save; `run` reads your choices again when you press Enter. Ctrl+C stops.
  No pause in `exec` or without a terminal. The page's **Save and start the
  agent** button, and typing `start`, are gone.
- `run` in a project with no box yet, or no record of what you've seen,
  refuses and tells you to run `coopedup setup`. (Before, it said to run
  `coopedup generate`, which wasn't enough.)
- `coopedup setup` says in the terminal when to close the page and what to
  run next. The page's last step starts with **Close this page**, since its
  terminal is needed for the next commands.
- The live page says that closing it doesn't stop the agent.
- `coopedup` alone lists the commands in the order you use them, and ends
  with where to start.

## After Phase 17a: MCP servers ask before each use

- Each MCP server has an **Ask before each use** switch (`"ask"` in the
  config), on by default and for configs saved before. It puts a locked rule
  in the box so Claude Code asks you before every call to that server's
  tools, even in auto mode, the default, where a checker would otherwise
  decide. Turn it off for servers you trust.
- `verify` checks that the rule is in the box for each server that asks.
- Fix: in a box with your login, `verify`'s MCP lines were always skipped:
  `claude mcp list` waited for input until it timed out. A skipped line now
  also says why (timed out, or the exit code and first line of output).

## Phase 17a, step 2: MCP servers on the page

- "Your box" has an **MCP servers** card: the servers with **Remove**, and
  **Add a server** (name, npm or PyPI, package with its exact version,
  command, which of your secrets it gets, its websites), with the limits in
  plain words. A wrong entry shows in the problem bar, with the same message
  as the CLI.
- The picture shows the servers inside the box, and Review lists them with
  their websites.
- Fix: the page no longer says "MCP servers: none" when the config lists
  some.

## Phase 17a, step 1: MCP servers inside the box

- A new optional `mcp.servers` list in the config: MCP servers installed in
  the box when it's built, from npm or PyPI at an exact version. Each one runs
  as the agent does, and its websites join the allowed list. Secrets reach it
  by name only. The page doesn't show them yet (step 2).
- Only the listed servers load: coopedup writes Claude Code's
  `managed-mcp.json` into the box. Servers in the project's `.mcp.json`, on
  your computer, or added by the agent don't load. With no servers listed the
  file is empty, a stronger lock than before. Run `coopedup generate` once in
  projects already set up; the next run rebuilds the box.
- `verify` asks Claude Code which MCP servers load, and expects exactly the
  listed ones. Before, it only checked the settings file. A second line checks
  that they start; it's skipped until you've started the agent once and
  answered Claude Code's "trust this folder?" question.
- The box is built on Node 24 instead of Node 20, which stopped getting
  security fixes in April 2026 (current MCP servers need it too). Each box
  rebuilds once. An npm server that needs a newer Node stops the build with
  a message, instead of failing when it starts.

## After Phase 5b: example.com can't be allowed

- `example.com` and its subdomains are refused in `network.allow`, with the
  reason: the box uses it to check that its firewall blocks websites. Before,
  the box refused to start and blamed the firewall.
- The firewall's message names the other cause: an allowed website that shares
  an IP address with `example.com`. Run `coopedup generate` once in projects
  already set up.

## After Phase 5b: browser tests

- `make test-browser`: four tests of the page in your own Chromium (open a
  hole, a wildcard rule, a new item, what the agent left). Skipped in
  `make test`. New development-only dependency: `playwright`.

## After Phase 5b: what the agent left, on the page

- When a run ends, the page shows what the terminal prints: files that could
  run on your computer, and what changed in unlocked instruction files. It
  stays after coopedup stops, until you close the tab, and is never saved.
- `coopedup run` opens the live page in your browser: the agent's full-screen
  display covered the link (`--no-gui` turns the page off, as before).
- Fix (security): the instruction-file diff no longer follows links, so a file
  swapped for a link to a private one isn't read.
- Fix (security): control codes and invisible characters in what the agent
  wrote, or in its file names, are shown (as `\x1b`, say) instead of obeyed, so
  they can't disguise a change in the terminal or on the page.
- Fix: a last line without a newline ran into the next line of the diff.

## After Phase 5b: small design fixes

- The page's smallest text is 13px, disabled buttons stay readable, and the
  "Your computer" card on Welcome looks like the rest of the product.
- The picture is drawn as wide as its card, so its text no longer shrinks in
  medium windows.
- README: a new "How coopedup works" diagram for non-experts.
- Website names break at a dot, not in the middle of a word, and long ones stay
  inside their card.

## After Phase 5b: tests clean up

- The Docker tests remove their login volumes (they used a wrong name, and
  hid the error), keep their records in a temporary folder, and fail if
  anything is left behind.

## After Phase 5b: one way through the page

- Choose on "Your box", then **Review**, then one finishing button: **Save**,
  or **Save and start the agent** / **the shell** when `run` is waiting. The
  start button is no longer on "Your box", where it skipped the review.
- Review lists what the agent can see at the top, and the new items by name.
- Fix: a new screen opened part-way down if you had scrolled.
- **Close** while `run` waits stops it; before, the terminal kept waiting.

## After Phase 5b: no box without a record of what you've seen

- Moving the project, or losing the list of seen files, made undecided items
  visible. Now `run` opens the page ("No record of this project") and waits
  for **Save and start**; `run --no-gui`, `exec`, `verify` and runs without a
  terminal refuse. A damaged list is treated the same way.
- Saving on the page makes the list, from what the page showed. Changed:
  after `generate` alone, or in a cloned project, save there once first.

## After Phase 5b: fixes to new items and verify

- Fix (security): a damaged list of seen files made undecided items visible.
  Now the box doesn't start and says what to do.
- Fix: `verify` left out new items; each now has its own `hidden: …` line.
- Fix: with no hidden or scratch folder, `verify` passed the canary check
  without planting anything. It now says skipped.
- Guide: new items are a safety net, and what can go wrong when you run the
  agent's scripts outside the box.

## After Phase 5b: the agent is told about the box

- The agent gets short instructions at the start (`claudeMd` in the managed
  settings): hidden files look empty on purpose and aren't lost, and it
  should work with made-up data rather than ask for the real data. The text
  is in `templates/agent-notes.md` and in the user guide. Run
  `coopedup generate` once in projects already set up.

## After Phase 5b: fixes to the page

- Fix: an allowed website from a group (such as `pypi.org`, when the rest of
  "Python packages" is not allowed) was missing from the Websites list. It
  now has its own line, with a remove button.
- The look follows its design reference more closely: 16px text, 40px
  buttons, wider padding, bigger badges, a pinned top bar on wide screens,
  the picture on a white card, the dark footer on the closed screen too.
- Fixes: a flash also outlined the ◆ badge; checkboxes had different sizes;
  Add and "Read & write" wrapped; small text under the live counts was
  squeezed; the browser's request for an icon gave an error.
- Small screens: the top bar is one row everywhere (on a phone the steps open
  from a menu button), and the picture has two columns on a phone, so its
  text stays readable.
- Readability: long paths break after a "/", and text on grey or red
  backgrounds and the marks on the status dots have more contrast.
- Colours: read & write is orange (it was green, which looked like "safe"),
  scratch is dashed teal; green now means allowed, used or OK.
- "Your box": the key starts closed once there is a saved config and stays
  as you leave it; the save buttons are always in reach.
- Drawn icons instead of emoji, real plurals, clearer button names, and
  Live set apart from the numbered steps.

## Phase 5b: one box model, and new items wait for a decision

- Both modes now mount the whole project at `/workspace`. Sealed hides every
  top-level item without a rule; open leaves it read & write. The "out of
  the box" state is gone: the agent sees the names of hidden items, never
  their contents. Files the agent creates at the top level are kept.
- `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md` can be unlocked with a
  read & write rule on that exact path (never through a parent folder's
  rule, the open-mode default, a link, or inside `.claude/`). After each
  run, coopedup prints what the agent changed in them. Rule 12a in the plan
  says so.
- New items: coopedup remembers what you've seen (`known.py`, in its state
  folder, names only). Anything added outside a box run is hidden at the
  next start until you decide; more than 300 new items refuse to start.
  `coopedup run` lists them, opens the page with "New" tags, and waits for
  **Save and start the agent** (or `start` typed in the terminal); the same
  page then turns into the live view. Files the agent made become known
  after the run.
- The page: no more "Out of the box" button; new wording for the modes;
  a hint to make `CLAUDE.md` read only in sealed mode; a red warning when an
  instruction file is unlocked; two more known limits.
- Fix (since Phase 5): the box could stop at once with "[FATAL tini]
  Operation not permitted" when the terminal sent a resize. Root in the box
  now keeps `KILL`, so tini can pass signals to the agent; the agent still
  has zero capabilities.
- `verify`: the sealed-only checks are gone; a hidden file now checks that
  writes go nowhere (`/dev/null` takes writes even when mounted read-only).

## Phase 5: live view

- `coopedup monitor` (in the box, as root, standard library only): inotify
  on /workspace grouped per path per second; the box's only DNS server
  (`docker run --dns 127.0.0.1`), which passes allowed names to the real
  servers and answers others with the sinkhole 198.51.100.1 (this also
  closes DNS tunnelling); tool calls reported by managed hooks.
- coopedup works out the computer's real DNS servers the way Docker does
  and passes them read-only; only root in the box may use them, so the
  agent can't reach any other DNS server, over UDP or TCP.
- Events are written in the box to a root-only folder and copied out by
  coopedup with `docker exec`, into a session folder with the box's layout;
  each file event is labelled with what the box gives that path.
- `coopedup run` prints a live page link (`--no-gui` skips it). The Live
  screen: flashing tiles, websites looked up (blocked ones offer "Allow next
  time"), blocked-attempts counter, a timeline with "only things that hit a
  wall" and per-tile filters, "Open in the box editor", and session replay.
- The box now starts with `--init`, checks that the agent's DNS goes through
  the monitor, and prints `live-view: OK`.

## Phase 4: setup GUI

- `coopedup gui [--no-browser]`: a local page with the box, the project
  tree and the files around the box, the cloud of websites, and the keys.
  Screens: welcome (setup checks, sealed or open), your box, review & save
  (plain words, known limits, full diff), next steps.
- Click a file or folder to make it hidden, read-only, read & write or
  scratch; "same rule for every one like this" suggests wildcard patterns
  with how many paths each matches now. Protected paths show a lock.
- The server decides everything with the same code as the CLI; the page
  only displays. Rule 6: 127.0.0.1 only, random port, token in the URL,
  Host and Origin checks, no CORS, strict content security policy.
- A broken `config.json` is shown in plain words; the page starts fresh.
- A Close button; Ctrl+C in the terminal also stops it. Either way the
  page switches to a "coopedup has stopped" screen.
- A ◆ badge on top-level folders (on the tile and in the tree) when
  something inside is handled differently; hover it for the list.
- Folder and file icons on the tiles, and a generic agent symbol in the
  box (no product logos).
- "Out of the box" is the darkest look, "hidden" a grey wall; a key under
  the picture explains every look and badge with a short example.
- Browser (Playwright) tests are not included yet; the server has unit
  tests, including the rule 6 checks.

## Phase 3: verify ("Prove it")

- `coopedup verify [--yes]`: asks, then writes a random canary into every
  hidden and scratch folder (and the project root in sealed mode), starts
  the box in exec mode and searches the whole box for it as uid 1000.
  Canaries are always removed, also after a crash (cleanup record).
- Checks every hole and wall, the escape checks (uid, capabilities, sudo,
  Docker socket, read-only files, firewall, MCP off, login volume, no
  unexpected secrets in env), write attempts on every protected path, and
  that the tripwire catches a planted `.git/hooks`.
- On the host: git history of hidden paths (with the exact `git log`
  command) and a warning for hard links into open areas.
- Prints a ✅/❌ table and saves a JSON report in the state folder.

## Phase 2: run, run --shell, exec, doctor

- `coopedup run [-- agent args]`, `run --shell`, `exec -- <cmd>`: build the
  image (cached by a hash of the generated files; build context is
  `.coopedup/generated/` only) and start the box. Refuses to start when the
  config or generated files are out of date, a secret is missing, or a path
  can't be mounted safely.
- Box: read-only root filesystem, `--cap-drop ALL` plus only what root needs
  before dropping to uid 1000 with no capabilities, no-new-privileges, login
  volume `coopedup-<agent>-<project-id>`, git name and email only.
- Rule 12a: protected paths (git hooks and config, Claude and editor files,
  `.envrc`, `.env`, `.coopedup/`) are never writable in the box.
- Rule 12b: tripwire after every run reports changed or new protected
  files and new links to outside the project.
- `coopedup doctor`: checks Docker, git, your user id and the file-watch
  limit, with the exact fix for each.
- `make test-integration`: starts real boxes (needs Docker).

## Phase 1: config, scanner, generator

- `.coopedup/config.json` loading with a hand-written check (no dependency)
  and plain error messages; `schema/config.v1.json` for editors.
- Pattern expansion (`*` one part, `**` any depth), re-done at every run,
  never following symlinks; precedence rules (deepest match, then fewer
  wildcards, then most restrictive) and the mount plan. Fails closed on a
  missing literal path, a pattern through a link, or opening a link.
- `coopedup scan`: project tree with secret, git-ignored, large-folder and
  outside-link warnings. Never reads file contents.
- `coopedup generate [--dry-run] [--yes]`: writes `.coopedup/generated/*`,
  `.coopedup/README.md`, merges deny rules into `.claude/settings.json`,
  adds the `.gitattributes` line. Shows a diff and asks first.
- Generated image: no sudo; root entrypoint runs firewall and mask checks,
  then drops to uid 1000 with no capabilities. Firewall rejects private and
  metadata addresses, allows HTTPS only, DNS only via the resolver.
- Managed settings: absolute deny rules, all MCP servers and claude.ai
  connectors off, managed hooks only.

## Phase 0: skeleton

- Python package `coopedup` (Python 3.12+, built with `uv`).
- `coopedup --version`.
- Packaged web assets, read with `importlib.resources`.
- `make test` (unittest), `make lint` (ruff, mypy --strict, shellcheck),
  `make build`.
