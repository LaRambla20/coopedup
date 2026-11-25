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
- Not yet: running the box (`coopedup run`, Phase 2).

## Development

```
uv sync
make test
make lint
```
