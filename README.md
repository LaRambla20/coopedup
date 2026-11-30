# coopedup

**Keep your agent in a cage.** A visual sandbox builder for coding agents:
choose which files and websites the agent can reach, then run it in a
Docker container that can't see anything else.

The full design is in [PLAN-coopedup.md](PLAN-coopedup.md).

## How it works

You **choose** what the agent may use: which folders, which websites, which
secrets. coopedup **saves** your choices, **builds** a box from them, and
refuses to start if anything looks wrong. The box **locks** itself before the
agent starts. Then the agent **works** inside: it sees only the folders you
allowed (hidden ones look empty), reaches only the websites you allowed, and
has no admin rights. **Afterwards**, coopedup warns you about anything the
agent left that could run on your computer later. To check it all for
yourself, `coopedup verify` hides fake secrets and searches the box for them.

![How coopedup builds and runs the box](docs/images/architecture.png)

<sub>Colours: blue = you, orange = your files, green = coopedup, purple = inside the box, red = blocked, yellow = warnings.</sub>

<sub>Edit the diagram: open [docs/images/architecture.excalidraw](docs/images/architecture.excalidraw) at excalidraw.com.</sub>

## Screenshots

The setup page (`coopedup gui`), on an example ML project.

**Your box.** Files and folders sit around the box: inside its wall when the
agent can use them, outside when it can't. Each look means one thing (read
only, read & write, scratch, hidden, out of the box), and the key below the
picture explains them. 🔒 marks files that are never writable, so the agent
can't plant anything that runs on your computer later.

![The box, its files and the websites the agent may reach](docs/images/box-overview.jpg)

**Choose a rule.** Click a folder to decide what the agent can do with it.
"Same rule for every one like this" turns it into a pattern and shows how
many folders it matches, so new trials are covered automatically.

![Hiding every trial's third-party messages with one pattern](docs/images/choose-a-rule.jpg)

**Review & save.** A summary in plain words, the known limits, and the exact
change to every file before anything is written.

![The plain-words summary and the diff before saving](docs/images/review-and-save.jpg)

## What works now

- `coopedup scan`: lists the project with warnings (likely secrets,
  git-ignored folders, very large folders, links to outside).
- `coopedup generate`: creates `.coopedup/config.json` if missing, then
  writes the sandbox files from it. `--dry-run` only shows the diff.
- `coopedup doctor`: checks your setup and prints the fix for each problem.
- `coopedup run`: starts the agent in the box (`run -- -c` continues the
  last session). `coopedup run --shell`: a plain shell in the box, no agent.
  `coopedup exec -- <cmd>`: one command in the box.
- After every run, coopedup lists anything the agent changed that could run
  on your computer later (git hooks, editor tasks, Claude files).
- `coopedup verify`: proves the box hides what it should, with a ✅/❌ per
  check. Asks before writing its test files, and always removes them.
- `coopedup gui`: the setup page in your browser. Click files and folders
  to open holes, choose websites and secrets, review the diff, save.
- Live view: `coopedup run` prints a link to a page that shows what the
  agent touches as it works, and which websites it looks up; blocked names
  get a dead-end address. Past sessions can be replayed.

## Development

```
uv sync
make test
make lint
make test-integration   # needs Docker
```
