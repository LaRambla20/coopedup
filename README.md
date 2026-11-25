# coopedup

**Keep your agent in a cage.** A visual sandbox builder for coding agents:
choose which files and websites the agent can reach, then run it in a
Docker container that can't see anything else.

The full design is in [PLAN-coopedup.md](PLAN-coopedup.md).

## What works now

- `coopedup --version` (Phase 0: project skeleton). Nothing else yet.

## Development

```
uv sync
make test
make lint
```
