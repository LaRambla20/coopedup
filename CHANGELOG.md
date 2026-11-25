# Changelog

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
