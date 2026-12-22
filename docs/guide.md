# User guide

From a new project to a running agent, then every command, flag and setting.
Run the commands in a terminal **on your computer**, in your project's folder.
If `coopedup` isn't installed yet, follow
[Install coopedup](../README.md#install-coopedup-once) first.
You can also use it [without installing it](#without-installing-coopedup).

1. [Without installing coopedup](#without-installing-coopedup)
2. [Your first box, step by step](#your-first-box-step-by-step)
3. [Choosing the rules](#choosing-the-rules)
4. [The setup page](#the-setup-page)
5. [Working with the agent](#working-with-the-agent)
6. [Commands and flags](#commands-and-flags)
7. [The config file](#the-config-file)
8. [Where coopedup keeps things](#where-coopedup-keeps-things)
9. [When something goes wrong](#when-something-goes-wrong)
10. [Known limits](#known-limits)

## Without installing coopedup

Skip this if `coopedup --version` works. You need git, Docker and
[uv](https://docs.astral.sh/uv/). Download coopedup once:

```
git clone https://github.com/LaRambla20/coopedup.git ~/coopedup
```

Then, in **your project's folder**, put `uv run --project ~/coopedup` in front
of every command in this guide, and of every command coopedup tells you to run:

| The guide says | You run |
|---|---|
| `coopedup setup` | `uv run --project ~/coopedup coopedup setup` |
| `coopedup run -- -c` | `uv run --project ~/coopedup coopedup run -- -c` |

This `--project` belongs to uv: it says where coopedup is. coopedup's own
`--project`, which says where *your* project is, goes after the command's name;
you don't need it when you are in your project's folder.

To update: `git -C ~/coopedup pull`.

## Your first box, step by step

**1. Check your computer.** Fix every ❌ with the command it prints. ⚠️ lines
don't stop you.

```
coopedup doctor
```

**2. Go to your project**, and look at what's in it. Lines starting with `!`
are warnings: likely secrets, folders git ignores, folders over 1 GiB, links
that lead outside.

```
cd /path/to/your/project
coopedup scan
```

**3. Choose what the agent may use.** This opens a page in your browser; see
[The setup page](#the-setup-page). Nothing is written until you save.

```
coopedup setup
```

The terminal stays busy while the page is open. When you've saved, click
**Close** on the page (or press Ctrl+C in the terminal) to get it back.

Two commands, one job each: **`coopedup setup`** chooses what the agent can
see, **`coopedup run`** starts it. `run` never opens the setup page.

**4. Prove the box holds.** Type `write` when asked, so it can plant its test
files (always removed). The first time takes a few minutes, because the box is
built. There should be no ❌ (⏭️ means skipped, with the reason).

```
coopedup verify
```

**5. Start the agent.** The first time, Claude Code asks you to log in. The
login is kept for this project only. The live view opens in your browser.

```
coopedup run
```

**6. Review the work.** When the agent stops, read any red lines in the
terminal, or the red card on the page: they list files that could run something
on your computer later. Review the agent's
changes (`git diff`) before you run its code outside the box.

**7. Optional: share the box.** Commit `.coopedup/`, `.claude/settings.json`
and `.gitattributes`, and your teammates get the same box. They open
`coopedup setup` and save once before their first run.

## Choosing the rules

### Open or sealed

| Mode | What has no rule is | Good for |
|---|---|---|
| **open** | read & write | Everyday work: you hide the few things that matter |
| **sealed** (the default) | hidden | A project you haven't sorted yet: you open what the agent needs |

In both modes the agent sees the **names** of hidden files and folders, never
their contents, and it can create files at the top of the project.

Sealed hides everything at the top, including `.git`. Give `.git` a read &
write rule if the agent should use git. Its hooks and config stay locked, but
the history becomes readable: see [Known limits](#known-limits).

### The four states

| State | In the config | The agent |
|---|---|---|
| Hidden | `hidden` | sees the name, with nothing behind it |
| Read only | `read-only` | can look, not change |
| Read & write | `read-write` | can change your real files |
| Scratch | `scratch` | gets an empty folder to write in; **all of it is lost when the box stops**. Your real folder isn't touched. Folders only |

### Patterns

A rule covers the path it matches and everything below it. Paths start from
the project's folder. `*` matches within one name, `**` matches any number of
folders.

| Pattern | Matches |
|---|---|
| `docs` | the folder `docs` |
| `trials/*/msgs` | `trials/a/msgs`, `trials/b/msgs` |
| `**/*.pem` | every `.pem` file, at any depth |

Patterns are matched again at every start, so later matches are covered too.
A pattern without `*` must exist, or the box refuses to start (a typo could
leave the real path visible).

**When rules overlap:** the one matching the deepest path wins; then the one
with more names without wildcards; then the most restrictive (hidden, scratch,
read only, read & write).

### Files that are always locked 🔒

Some files could make something run on your computer later, so they are never
writable in the box: git hooks and config, `.claude/`, `.mcp.json`,
`.vscode/`, `.idea/`, `.devcontainer/`, `.env`, `.envrc`, `.coopedup/` and a
few more. They can still be **readable**: hide your `.env` yourself.

`CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md` are locked too, unless you give
that exact file a read & write rule (for `/init`, say). coopedup then shows
what the agent changed in it after each run, in the terminal and on the page.
Invisible characters and control codes show as `\x1b` or similar.

### Links

A link to a place outside the project leads nowhere in the box. For a link
inside the project, put the rule on the real path.

### Websites

The box reaches only the sites the agent needs, plus the ones you add, over
HTTPS. Write names without `https://` (`pypi.org`). Subdomains are separate
names: add each one you need. Every site you add is a place data could go.

**Web search and web fetch** run on the provider's servers, where your
firewall can't see them. They are off unless you turn them on. claude.ai
connectors are always off.

### MCP servers

An MCP server gives the agent extra tools. Only servers **installed inside the
box** can run there, and only the ones you list: on the page ("MCP servers",
under the picture, then **Add a server**), or in the config file. A server listed in the
project's `.mcp.json`, one set up on your computer, or one the agent tries to
add doesn't load. A server running *on your computer* can never be reached
from the box.

```json
"mcp": {
  "servers": [
    {
      "name": "files",
      "install": { "npm": "@modelcontextprotocol/server-filesystem@2.4.3" },
      "command": ["mcp-server-filesystem", "/workspace"],
      "env": [],
      "domains": [],
      "ask": true
    }
  ]
}
```

- `install`: the package, from `npm` or `pip` (PyPI), with its **exact
  version**: `name@1.2.3` for npm, `name==1.2.3` for pip.
- `command`: the program the package installs, without a folder, then its
  arguments. The project is at `/workspace` in the box.
- `env`: names of secrets the server needs. Each one must also be in
  `secrets.env`.
- `domains`: websites the server needs, added to the box's list.
- `ask`: `true` (the default, also when left out) makes Claude Code ask you
  before **every** call to this server's tools, even in auto mode. The rule
  is locked in the box, so the agent can't turn it off. On the page it's the
  **Ask before each use** box. Turn it off for servers you trust; with it on,
  "don't ask again" doesn't stop the questions.

On the page, type the command and its arguments separated by spaces (an
argument that contains a space needs the config file). After you save, the
next `run` rebuilds the box with the server in it; if you edited the config
file, run `coopedup generate` first. To turn a server off, remove it from the list. Claude Code starts the
servers only after you answer its "trust this folder?" question, the first
time you start the agent in the box. With `ask` off, whether it asks before
using a server's tool depends on its permission mode, as for other tools (in
auto mode, the default, a checker decides instead of you). The box limits
what the server can do either way.

What to know:

- The server runs as the agent does: it sees only what the agent sees and
  reaches only the allowed websites. It can read every secret passed in.
- The package is downloaded when the box is built, **outside the firewall**.
  Only its own version is fixed, not the packages it needs. Pick servers you
  trust.
- What a server answers goes to the agent and can steer it, like any file.
- Servers that download themselves when they start (`npx -y …`, `uvx …`)
  don't work in the box. List the package instead.
- The box runs Node 24. An npm server that needs a newer one stops the build,
  with npm's message saying so.

### Secrets

Add the **name** of an environment variable, never its value. coopedup takes
the value from your terminal when the box starts, so set it in that terminal:

```
export GH_TOKEN="$(gh auth token)"
coopedup run
```

The agent can read every secret you pass in. Passing secret *files* isn't
supported yet.

## The setup page

`coopedup setup` opens it. Only this computer can, through the link with its
token. It reads names and sizes, never your files' contents.

1. **Welcome.** Shows the `doctor` checks. Choose open or sealed.
2. **Your box.** Click a file or folder, then a state. "Same rule for every
   one like this" turns it into a pattern and shows how many paths it matches.
   Below are Websites (with ready-made groups for Python packages, npm and
   GitHub), Secrets and [MCP servers](#mcp-servers). The key under the picture (open until you first save)
   explains every look and badge: ◆ something inside is handled differently,
   an arrow for a link, a padlock for a locked file, **New** added since the
   last run, a warning triangle for what looks sensitive. Blue is read only,
   orange read & write, dashed teal scratch, grey hidden.
3. **Review.** What the agent can see, the box in plain words, the known limits,
   and the change to each file. Then one button: **Save**.
4. **Next steps.** **Close** the page first, to get the terminal back, then the
   commands to copy.

The **Live** tab, next to the steps, shows the running agent or replays a past
session.

If the config can't be read, the page says why and starts from a fresh, safe
setup. Saving replaces the old file, and you see the change first.

## Working with the agent

| You want to | Run |
|---|---|
| Start the agent | `coopedup run` |
| Continue the last session | `coopedup run -- -c` |
| Pass anything else to the agent | `coopedup run -- <its arguments>` |
| Look around in the box yourself | `coopedup run --shell`, then `exit` |
| Run one command in the box | `coopedup exec -- npm test` |
| Change what the agent can see | `coopedup setup`, then `coopedup verify` |

A change to the rules applies from the **next** start.

### The live view

`coopedup run` opens a page in your browser (without a desktop, it only prints
the link: "watch the agent live at …"). It shows the files the agent touches,
the tools it uses and the websites it looks up.

- Tiles flash green when something is used, dashed red when the agent hits a
  wall. Click a tile to see only its events.
- **Only things that hit a wall** filters the timeline.
- **Allow next time** adds a blocked website; **Open in the box editor** takes
  you to a file's rule. Save, then start the agent again.
- "seen by coopedup" was observed from outside the agent; "reported by the
  agent" is what the agent's tools said.

When the run ends, the page also shows what the terminal prints: files the
agent left that could run on your computer, and what it changed in unlocked
instruction files. It stays until you close the tab and is never saved, so a
replayed session doesn't have it.

It is for awareness: the box is what protects you. Closing the tab doesn't
stop the agent, which runs in your terminal.

### New files since the last run

Files and folders you add **while the box is stopped** are hidden from the
agent until you decide. (In sealed mode, the top level is hidden anyway.)
`coopedup run` lists them and pauses:

```
coopedup: 2 new item(s) since the last run, hidden from the agent:
  notes.txt
  data/
  To show them: run 'coopedup setup' in another terminal, and save.
  Press Enter to start, or Ctrl+C to stop:
```

- To show them, open a second terminal, run `coopedup setup` there, make them
  visible or give them a rule, and save. Then press Enter in the first
  terminal: `run` reads your choices again before it starts.
- To start with them hidden, just press Enter.
- Ctrl+C stops: the box doesn't start.

In `exec`, or without a terminal, it doesn't pause: they are just hidden. Over 300 new items, the box refuses to start until you look at
them in `coopedup setup`. Files the agent makes are never "new".

**This is a safety net, not a rule.** It depends on a list in coopedup's state
folder. Give every confidential file a **Hidden** rule.

### No record of the project

The list is first made when you save on the setup page. Without it (a new
project, or one that was moved, renamed or cloned, or the list was deleted or
damaged),
coopedup can't know which items were undecided. `run`, `exec` and `verify`
then refuse to start: run `coopedup setup`, check what the agent will see,
hide what it shouldn't, and save, even if nothing changed.

### Working with hidden data

The agent is told to work with made-up data instead of data it can't see, and
not to ask for the real thing. Run the finished code on the real data yourself,
and describe any problem in your own words.

If you still decide to show the agent something about hidden data, make it
the very last resort. What you paste is sent to the model's provider, and a
script you run yourself runs **outside the box**, with all your rights:

1. Read the script first. Don't run it if you don't understand all of it, or
   if it uses the internet or changes files.
2. Read the output before you paste it. Remove names, IDs, rows, small groups
   and error messages. Anonymized data can sometimes be traced back.
3. Check that your data's rules allow sharing even a summary.

Data can also come back **without you pasting it**. A script, test or `make`
you run in your own terminal isn't behind the box's firewall, so it can send
data over the internet. It can also write it into a file the agent can read.
With confidential data, run the agent's code in the box, on made-up data:
`coopedup exec -- python3 script.py fake.txt`.

### What the agent is told

At the start, the agent gets these instructions (the `claudeMd` key of the
generated managed settings, which it can't change). They are advice: an agent
can ignore them. What hides and blocks things is the box itself. The text
is the same in every project:

```markdown
# You are in a coopedup box

The user chose what you can see and reach.

- An empty file that is a character device (1,3), or an empty read-only
  folder owned by root, is probably hidden on purpose. The real content is
  safe outside the box. Don't say it is lost or was never saved, and don't try
  to delete, replace or recover it.
- Some folders are read-only. Others are scratch: they start empty, and what
  you write there is lost when the box stops.
- Some websites are blocked on purpose. Don't try to get around it.
- Never ask for hidden content, and never offer it as an option: don't suggest
  that the user paste, summarize, upload or copy any part of it, even a small
  one. Don't suggest unhiding it just because you were asked to read it: say
  it's hidden, and offer to work with made-up data.
- If the user wants you to see a hidden path or reach a blocked website, they
  can change it with `coopedup setup`.

## Working without hidden data

- Work with made-up data. Build it from what you can see: the code, the
  documentation, the formats it expects. Make it clearly fake, and say what
  you assumed. Don't try to work out the real values.
- If you need a detail, such as a column's type, ask the user to describe it
  in general terms, with made-up examples. Never ask for real data or secrets.
- Make the code easy to check against the real data later: clear errors that
  don't print data values, and the assumptions in one place.
- Don't propose that the user run something on the hidden data to show you its
  output. If they suggest it themselves, keep the script short, readable and
  read-only, with no network. Print only the minimum: never rows, names, IDs,
  or error messages that may contain data. Remind them to read the script
  first, and to check its output before pasting it.
- Never present results from made-up data as real results.
```

### What the box keeps

| What | When the box stops |
|---|---|
| Changes in read & write paths | kept: they are your real files |
| The agent's login and past conversations | kept, per project |
| Scratch folders, `/tmp`, the home folder | lost |
| Packages installed outside the project | lost (install in the project, e.g. a `.venv`) |

The box's system files are read-only and there is no `sudo`, so `apt install`
doesn't work in it. From your git settings, the box gets only your name and
email. It doesn't get your `~/.claude` or SSH keys.

## Commands and flags

`coopedup --help` and `coopedup <command> --help` show a short version of
this. `coopedup --version` prints the version.

Every command except `doctor` takes **`--project <folder>`**: the project to
work on, instead of the current folder. It goes before any `--`.

### `coopedup doctor`

Checks Docker, git, your user id and the file-watch limit, and prints the fix
for each problem. No flags. Ends with code 1 if something required fails.

### `coopedup scan`

Lists the top level of the project, and deeper items with warnings. Changes
nothing.

### `coopedup setup`

Opens the setup page, where you choose what the agent can see. It never starts
the agent. It keeps the terminal busy until you click **Close** on the page or
press Ctrl+C. Its old name, `coopedup gui`, still works.

| Flag | What it does |
|---|---|
| `--no-browser` | only prints the link |

### `coopedup generate`

Writes the box's files from `.coopedup/config.json`, after showing the change
and asking you to type `write`. Without a config it creates a safe one (sealed,
nothing open). You need it after editing the config by hand, or after updating
coopedup; the page does it for you when you save.

| Flag | What it does |
|---|---|
| `--dry-run` | only shows the change |
| `--yes` | writes without asking (needed in scripts) |

For a project coopedup hasn't seen, save once in `coopedup setup` before the
first start: `generate` alone isn't enough.

### `coopedup run [-- agent arguments]`

Starts the agent in the box. Everything after `--` goes to the agent.

| Flag | What it does |
|---|---|
| `--shell` | a plain shell in the box, no agent (takes no agent arguments) |
| `--no-gui` | no live page |

Example, from another folder: `coopedup run --project ~/work/app -- -c`

### `coopedup exec -- <command>`

Runs one command in the box, without the agent or a live page. For pipes and
`&&`, use a shell: `coopedup exec -- bash -c "npm ci && npm test"`

### `coopedup verify`

Plants a random test string in every hidden and scratch folder, searches the
whole box for it, and tries to escape: writing to locked files, reaching
blocked websites, getting admin rights. Asks Claude Code which MCP servers
load, and expects exactly the ones in the config, and that the ones set to
ask have their rule in the box. Whether they *start* is
checked only after you've started the agent once in the box and answered its
"trust this folder?" question; until then that line is ⏭️ skipped. Also checks git history and
hard links. Each line is ✅ passed, ❌ failed, ⚠️ worth a look or ⏭️ skipped. Ends
with code 1 if anything failed. If you don't type `write`, the search is
skipped and the rest still runs. It's also skipped when you have no hidden or
scratch folder to plant a string in; hidden files still get their own line, and
so do new items you haven't decided on.

| Flag | What it does |
|---|---|
| `--yes` | allows the test files without asking |

Run it after each change of rules. It may need the secrets you listed set in
your terminal, like `run`.

## The config file

`.coopedup/config.json`. The page writes it for you; you can also edit it and
run `coopedup generate`. All keys are required, except `note` and `mcp`.

```json
{
  "version": 1,
  "agent": "claude-code",
  "mode": "sealed",
  "paths": [
    { "pattern": "src", "access": "read-write" },
    { "pattern": "docs", "access": "read-only", "note": "reference only" },
    { "pattern": "results", "access": "scratch" }
  ],
  "network": { "allow": ["pypi.org", "files.pythonhosted.org"], "serverSideTools": false },
  "secrets": { "env": ["GH_TOKEN"], "files": [] }
}
```

| Key | Values |
|---|---|
| `version` | `1` |
| `agent` | `claude-code` (the only one for now) |
| `mode` | `open` or `sealed` |
| `paths` | rules: `pattern`, `access` (`hidden`, `scratch`, `read-only`, `read-write`), optional `note` |
| `network.allow` | extra websites; the agent's own are always added. Not `example.com` or its subdomains |
| `network.serverSideTools` | `true` allows web search and web fetch |
| `secrets.env` | variable names |
| `secrets.files` | must be `[]` for now |
| `mcp.servers` | optional: MCP servers installed in the box, each with `name`, `install`, `command`, `env`, `domains` and optional `ask` ([MCP servers](#mcp-servers)) |

## Where coopedup keeps things

- **In your project**, only: `.coopedup/` (config, generated files, a README
  about this box), deny rules in `.claude/settings.json`, one line in
  `.gitattributes`. Don't edit `.coopedup/generated/`.
- **In `~/.local/state/coopedup/<project>/`** (or under `$XDG_STATE_HOME`):
  past sessions, `verify` reports, the list of known file names. Nothing
  deletes old sessions; you can.
- **In Docker:** one image per project (older ones are removed) and one login
  volume. `docker volume ls --filter name=coopedup-claude-code` lists the
  volumes. Removing one forgets that login and its past conversations.

Moving or renaming the project makes it a new one to coopedup: you log in
again, past sessions don't show, and you check it in `coopedup setup` and save
once.

## When something goes wrong

coopedup doesn't start the box if anything looks wrong.

| Message | What to do |
|---|---|
| `no box set up here yet` | `coopedup setup`, choose, save |
| `these files don't match the config` | `coopedup generate` |
| `… is not in the project` | fix or remove that rule |
| `secret … is not set in your environment` | `export` it in this terminal, or remove it from the config |
| `… is a link to …` | put the rule on the real path |
| `'scratch' works only on folders` | use another state for that file |
| `no record of the files you've seen here` | `coopedup setup`, check what the agent will see, save |
| `stopped before the start` | you pressed Ctrl+C at the pause for new items: run `coopedup run` again |
| `canary not found…` is skipped in `verify` | nothing to test: you have no hidden or scratch folder. The `hidden: …` lines still check files |
| `… new items since the last run: too many` | review them in `coopedup setup` |
| `Docker is not installed`, or Docker errors | `coopedup doctor` |
| `the image build failed` | read the lines above it; check your internet connection |
| `… can't be allowed: the box uses example.com` | remove it: the box needs it blocked, to check its firewall |
| `example.com is reachable` | an allowed website probably shares its address: remove the one you added last. If you added none, the firewall isn't working |
| the agent can't reach a website | the live view shows blocked names: **Allow next time**, save, start again |
| `not in git history` fails in `verify` | the file was committed once: hide `.git`, or clean the history |

## Known limits

- **Git history.** A hidden file that was ever committed can be read from
  `.git`, if `.git` is in the box. `verify` checks this.
- **Code the agent writes** runs when *you* run it (`make`, `npm test`, …).
  Review it first: outside the box it can read your hidden files, and send
  them out or leave them where the agent can read them.
- **Hiding covers a path, not its contents elsewhere**: copies, outputs made
  from it, or past conversations from when it was visible.
- **Files you add while the box runs** are visible at once. Add confidential
  files while it's stopped.
- **Shared addresses.** The firewall allows the addresses of the sites you
  chose, and other sites can share them.
- **Addresses are looked up once, at start.** If an allowed site stops
  answering in a long session, start the box again.
- **No memory limit.** A runaway program in the box can use up your
  computer's memory.
- **The instructions to the agent** are advice. It may still suggest running
  a script on hidden data: read "Working with hidden data" first.
- **The agent's own logs** contain whatever it read.
- **MCP servers are downloaded outside the firewall** when the box is built,
  and only their own version is fixed.
- **Direct connections** to a blocked IP address, with no name, are blocked
  but not shown in the live view.
- **Linux and Claude Code only**, for now.
