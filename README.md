# coopedup

**Keep your agent in a cage.** A visual sandbox builder for coding agents:
choose which files and websites the agent can reach, then run it in a
Docker container that can't see anything else.

The full design is in [PLAN-coopedup.md](PLAN-coopedup.md).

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
- Not yet: the live view (Phase 5).

## Development

```
uv sync
make test
make lint
make test-integration   # needs Docker
```
