"""Load and check ``.coopedup/config.json`` (plan section 3.2).

The check is hand-written (no dependency) so that every error names the
exact key and says what is allowed. ``schema/config.v1.json`` describes the
same format for editors; ``tests/test_config.py`` keeps the two in sync.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(".coopedup") / "config.json"
VERSION = 1
MODES = ("sealed", "open")
# Most restrictive first. On a precedence tie the more restrictive one wins.
ACCESS_LEVELS = ("hidden", "scratch", "read-only", "read-write")
# The agent can't work without these, so they are always allowed and are not
# part of network.allow. Source: the reference template's allowed-domains.txt.
REQUIRED_DOMAINS: dict[str, tuple[str, ...]] = {
    "claude-code": (
        "api.anthropic.com",
        "claude.ai",
        "console.anthropic.com",
        "platform.claude.com",
    ),
}
AGENTS = tuple(REQUIRED_DOMAINS)

# The box checks at start, and verify checks again, that this one is blocked.
# Subdomains too: they can share its IP addresses, which the firewall goes by.
TEST_DOMAIN = "example.com"

_DOMAIN = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
)
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# MCP servers (plan Phase 17a). Names: Claude Code's own rule for server names
# (https://code.claude.com/docs/en/managed-mcp, checked 2026-12-14).
MCP_SOURCES = ("npm", "pip")
_MCP_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
# Exact versions only, and strict enough to go into the Dockerfile unquoted.
_MCP_SPECS = {
    "npm": re.compile(
        r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*"
        r"@[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?"
    ),
    "pip": re.compile(
        r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?==[0-9][0-9A-Za-z.]*"
    ),
}
_MCP_SPEC_EXAMPLES = {"npm": "'some-server@1.2.3'", "pip": "'some-server==1.2.3'"}
_PROGRAM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# Only * and ** are wildcards; these would be wildcards in other tools.
_BAD_PATTERN_CHARS = frozenset("?[]{}\\")


class ConfigError(ValueError):
    """The config is missing or wrong. The message is meant for the user."""


@dataclass(frozen=True)
class PathRule:
    pattern: str
    access: str
    note: str = ""


@dataclass(frozen=True)
class McpServer:
    """An MCP server installed in the box at a fixed version (Phase 17a)."""

    name: str
    source: str  # "npm" or "pip"
    package: str  # with its exact version, e.g. "some-server@1.2.3"
    command: tuple[str, ...]  # program name, then its arguments
    env: tuple[str, ...] = ()  # secret names, also in secrets.env
    domains: tuple[str, ...] = ()
    ask: bool = True  # Claude Code asks before each use, even in auto mode

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "install": {self.source: self.package},
            "command": list(self.command),
            "env": list(self.env),
            "domains": list(self.domains),
            "ask": self.ask,
        }


@dataclass(frozen=True)
class Config:
    agent: str = "claude-code"
    mode: str = "sealed"
    paths: tuple[PathRule, ...] = ()
    allow: tuple[str, ...] = ()
    server_side_tools: bool = False
    secret_env: tuple[str, ...] = ()
    mcp_servers: tuple[McpServer, ...] = ()

    @property
    def domains(self) -> tuple[str, ...]:
        """Required domains first, then the user's extras and the MCP servers'
        websites, without repeats."""
        servers = tuple(d for s in self.mcp_servers for d in s.domains)
        return tuple(dict.fromkeys(REQUIRED_DOMAINS[self.agent] + self.allow + servers))

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": VERSION,
            "agent": self.agent,
            "mode": self.mode,
            "paths": [
                {"pattern": r.pattern, "access": r.access}
                | ({"note": r.note} if r.note else {})
                for r in self.paths
            ],
            "network": {
                "allow": list(self.allow),
                "serverSideTools": self.server_side_tools,
            },
            "secrets": {"env": list(self.secret_env), "files": []},
        } | (
            {"mcp": {"servers": [s.to_dict() for s in self.mcp_servers]}}
            if self.mcp_servers
            else {}
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2) + "\n"


def load_config(path: Path) -> Config:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(
            f"{path} not found. Run 'coopedup generate' to create one."
        ) from None
    except json.JSONDecodeError as e:
        raise ConfigError(
            f"{path} is not valid JSON (line {e.lineno}: {e.msg})"
        ) from None
    return parse_config(data)


def parse_config(data: object) -> Config:
    top = _object(
        data,
        "config",
        {"version", "agent", "mode", "paths", "network", "secrets"},
        optional={"mcp"},
    )
    if top["version"] != VERSION:
        raise ConfigError(f"version must be {VERSION}, got {top['version']!r}")
    agent = _choice(top["agent"], "agent", AGENTS)
    mode = _choice(top["mode"], "mode", MODES)

    rules: list[PathRule] = []
    for i, item in enumerate(_list(top["paths"], "paths")):
        where = f"paths[{i}]"
        rule = _object(item, where, {"pattern", "access"}, optional={"note"})
        pattern = check_pattern(rule["pattern"], f"{where}.pattern")
        if any(r.pattern == pattern for r in rules):
            raise ConfigError(f"{where}.pattern {pattern!r} is listed twice")
        access = _choice(rule["access"], f"{where}.access", ACCESS_LEVELS)
        note = _string(rule.get("note", ""), f"{where}.note")
        rules.append(PathRule(pattern, access, note))

    network = _object(top["network"], "network", {"allow", "serverSideTools"})
    allow = _domains(network["allow"], "network.allow")
    server_side_tools = network["serverSideTools"]
    if not isinstance(server_side_tools, bool):
        raise ConfigError("network.serverSideTools must be true or false")

    secrets = _object(top["secrets"], "secrets", {"env", "files"})
    env = []
    for i, name in enumerate(_list(secrets["env"], "secrets.env")):
        where = f"secrets.env[{i}]"
        name = _string(name, where)
        if "=" in name:
            raise ConfigError(
                f"{where} must be only the variable's name, never its value. "
                "The value is read from your environment when the box starts."
            )
        if not _ENV_NAME.fullmatch(name):
            raise ConfigError(f"{where} {name!r} is not a variable name")
        env.append(name)
    if _list(secrets["files"], "secrets.files"):
        raise ConfigError("secrets.files is not supported yet; leave it empty")

    servers: list[McpServer] = []
    if "mcp" in top:
        mcp = _object(top["mcp"], "mcp", {"servers"})
        for i, item in enumerate(_list(mcp["servers"], "mcp.servers")):
            server = _mcp_server(item, f"mcp.servers[{i}]", env)
            if any(s.name == server.name for s in servers):
                raise ConfigError(
                    f"mcp.servers[{i}].name {server.name!r} is used twice"
                )
            servers.append(server)

    return Config(
        agent=agent,
        mode=mode,
        paths=tuple(rules),
        allow=tuple(allow),
        server_side_tools=server_side_tools,
        secret_env=tuple(env),
        mcp_servers=tuple(servers),
    )


def _domains(value: object, where: str) -> tuple[str, ...]:
    domains = []
    for i, domain in enumerate(_list(value, where)):
        at = f"{where}[{i}]"
        domain = _string(domain, at)
        if not _DOMAIN.fullmatch(domain):
            raise ConfigError(
                f"{at} {domain!r} is not a domain name. Write it in lower "
                "case without https:// or a path, e.g. 'pypi.org'"
            )
        if domain == TEST_DOMAIN or domain.endswith(f".{TEST_DOMAIN}"):
            raise ConfigError(
                f"{at} {domain!r} can't be allowed: the box uses {TEST_DOMAIN} "
                "to check that its firewall blocks websites"
            )
        domains.append(domain)
    return tuple(domains)


def _mcp_server(value: object, where: str, secret_env: list[str]) -> McpServer:
    item = _object(
        value, where, {"name", "install", "command", "env", "domains"}, {"ask"}
    )
    name = _string(item["name"], f"{where}.name")
    if not _MCP_NAME.fullmatch(name):
        raise ConfigError(
            f"{where}.name {name!r} may use only letters, numbers, - and _ (at most 64)"
        )
    install = item["install"]
    if not (isinstance(install, dict) and len(install) == 1):
        raise ConfigError(
            f'{where}.install must name one source: {{"npm": ...}} or {{"pip": ...}}'
        )
    source = _choice(next(iter(install)), f"{where}.install", MCP_SOURCES)
    package = _string(install[source], f"{where}.install.{source}")
    if not _MCP_SPECS[source].fullmatch(package):
        raise ConfigError(
            f"{where}.install.{source} {package!r} must be a package with its "
            f"exact version, like {_MCP_SPEC_EXAMPLES[source]} (no ranges, "
            "tags, URLs or paths)"
        )
    command = tuple(
        _string(c, f"{where}.command[{i}]")
        for i, c in enumerate(_list(item["command"], f"{where}.command"))
    )
    if not command or not _PROGRAM.fullmatch(command[0]):
        raise ConfigError(
            f"{where}.command must start with the name of a program the package "
            "installs, without a folder (no /)"
        )
    if not all(c.isprintable() for c in command):
        raise ConfigError(f"{where}.command must not contain control characters")
    env = tuple(
        _string(n, f"{where}.env[{i}]")
        for i, n in enumerate(_list(item["env"], f"{where}.env"))
    )
    for n in env:
        if n not in secret_env:
            raise ConfigError(
                f"{where}.env {n!r} must also be in secrets.env: only secrets "
                "passed into the box can reach a server"
            )
    if len(set(env)) != len(env):
        raise ConfigError(f"{where}.env lists a name twice")
    domains = _domains(item["domains"], f"{where}.domains")
    ask = item.get("ask", True)  # left out: ask, the safe choice
    if not isinstance(ask, bool):
        raise ConfigError(f"{where}.ask must be true or false")
    return McpServer(name, source, package, command, env, domains, ask)


def _object(
    value: object,
    where: str,
    required: set[str],
    optional: Collection[str] = (),
) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a JSON object")
    unknown = sorted(set(value) - required - set(optional))
    if unknown:
        raise ConfigError(f"{where} has an unknown key: {unknown[0]!r}")
    missing = sorted(required - set(value))
    if missing:
        raise ConfigError(f"{where} is missing the key {missing[0]!r}")
    return value


def _list(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        raise ConfigError(f"{where} must be a list")
    return value


def _string(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{where} must be a string")
    return value


def _choice(value: object, where: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ConfigError(f"{where} must be one of {', '.join(allowed)}; got {value!r}")
    return str(value)


def check_pattern(value: object, where: str) -> str:
    pattern = _string(value, where)
    problem = None
    segments = pattern.split("/")
    if not pattern or pattern != pattern.strip():
        problem = "must not be empty or start/end with spaces"
    elif pattern.startswith("/"):
        problem = "must be relative to the project (no leading /)"
    elif pattern.endswith("/"):
        problem = "must not end with /"
    elif _BAD_PATTERN_CHARS & set(pattern):
        problem = "may only use * and ** as wildcards (no ? [ ] { } or \\)"
    elif any(s in ("", ".", "..") for s in segments):
        problem = "must not contain empty, '.' or '..' parts"
    elif any("**" in s and s != "**" for s in segments):
        problem = "may use ** only as a whole part, like 'a/**/b'"
    elif all(s == "**" for s in segments):
        problem = "must name something (use mode 'sealed' to hide everything)"
    if problem:
        raise ConfigError(f"{where} {pattern!r} {problem}")
    return pattern
