import copy
import json
import unittest
from pathlib import Path
from typing import Any

from coopedup.config import (
    ACCESS_LEVELS,
    AGENTS,
    MCP_SOURCES,
    MODES,
    VERSION,
    Config,
    ConfigError,
    parse_config,
)

SCHEMA = Path(__file__).parent.parent / "schema" / "config.v1.json"

VALID: dict[str, Any] = {
    "version": 1,
    "agent": "claude-code",
    "mode": "sealed",
    "paths": [
        {"pattern": "src", "access": "read-write"},
        {"pattern": "trials/*/third_party/msgs", "access": "hidden"},
        {"pattern": "data", "access": "hidden", "note": "link to outside"},
    ],
    "network": {"allow": ["pypi.org"], "serverSideTools": False},
    "secrets": {"env": ["GH_TOKEN"], "files": []},
    "mcp": {
        "servers": [
            {
                "name": "files",
                "install": {"npm": "@modelcontextprotocol/server-filesystem@2.4.3"},
                "command": ["mcp-server-filesystem", "/workspace"],
                "env": ["GH_TOKEN"],
                "domains": ["api.github.com"],
                "ask": False,
            },
            {
                "name": "py_tool",
                "install": {"pip": "some-mcp==1.0.2"},
                "command": ["some-mcp"],
                "env": [],
                "domains": [],
                "ask": True,
            },
        ]
    },
}


def changed(path: str, value: object) -> dict[str, Any]:
    """VALID with one key replaced; path like 'network.allow'."""
    data = copy.deepcopy(VALID)
    *parents, last = path.split(".")
    target: Any = data
    for key in parents:
        target = target[int(key)] if key.isdigit() else target[key]
    if value is DELETE:
        del target[last]
    else:
        target[int(last) if last.isdigit() else last] = value
    return data


DELETE = object()


class ConfigTest(unittest.TestCase):
    def test_valid_config_round_trips(self) -> None:
        config = parse_config(VALID)
        self.assertEqual(json.loads(config.to_json()), VALID)

    def test_default_config_denies_everything(self) -> None:
        # Rule 2: no paths, no extra domains, no secrets, no server-side tools
        config = Config()
        self.assertEqual(config.mode, "sealed")
        self.assertEqual(config.paths, ())
        self.assertEqual(config.allow, ())
        self.assertEqual(config.secret_env, ())
        self.assertFalse(config.server_side_tools)
        self.assertEqual(parse_config(config.to_dict()), config)

    def test_required_domains_always_come_first(self) -> None:
        domains = parse_config(VALID).domains
        self.assertEqual(domains[0], "api.anthropic.com")
        self.assertEqual(domains[4:], ("pypi.org", "api.github.com"))

    def test_rejects(self) -> None:
        cases = {
            "unknown key": (changed("extra", 1), "unknown key"),
            "missing key": (changed("network", DELETE), "missing the key 'network'"),
            "version": (changed("version", 2), "version must be 1"),
            "mode": (changed("mode", "closed"), "mode must be one of"),
            "access": (changed("paths.0.access", "write"), "paths[0].access"),
            "absolute": (changed("paths.0.pattern", "/etc"), "no leading /"),
            "dotdot": (changed("paths.0.pattern", "src/../x"), "'..'"),
            "question mark": (changed("paths.0.pattern", "s?c"), "only use * and **"),
            "partial **": (changed("paths.0.pattern", "a**/b"), "whole part"),
            "only **": (changed("paths.0.pattern", "**"), "must name something"),
            "trailing slash": (changed("paths.0.pattern", "src/"), "end with /"),
            "duplicate": (changed("paths.1.pattern", "src"), "listed twice"),
            "domain url": (changed("network.allow", ["https://x.org"]), "domain"),
            "domain case": (changed("network.allow", ["PyPI.org"]), "lower case"),
            "test domain": (changed("network.allow", ["example.com"]), "firewall"),
            "test subdomain": (
                changed("network.allow", ["www.example.com"]),
                "firewall",
            ),
            "tools type": (changed("network.serverSideTools", "no"), "true or false"),
            "secret value": (
                changed("secrets.env", ["GH_TOKEN=abc"]),
                "never its value",
            ),
            "secret files": (changed("secrets.files", ["x"]), "not supported yet"),
            "mcp name": (changed("mcp.servers.0.name", "my server"), "letters"),
            "mcp twice": (changed("mcp.servers.1.name", "files"), "used twice"),
            "mcp two sources": (
                changed("mcp.servers.0.install", {"npm": "a@1.0.0", "pip": "a==1"}),
                "one source",
            ),
            "mcp source": (
                changed("mcp.servers.0.install", {"docker": "a:1"}),
                "must be one of npm, pip",
            ),
            "npm tag": (changed("mcp.servers.0.install.npm", "a@latest"), "exact"),
            "npm range": (changed("mcp.servers.0.install.npm", "a@^1.2.3"), "exact"),
            "npm no version": (changed("mcp.servers.0.install.npm", "a"), "exact"),
            "npm url": (
                changed("mcp.servers.0.install.npm", "https://x.org/a.tgz"),
                "exact",
            ),
            "npm quote": (changed("mcp.servers.0.install.npm", 'a@1.0.0"'), "exact"),
            "pip range": (changed("mcp.servers.1.install.pip", "a>=1.0"), "exact"),
            "pip wildcard": (changed("mcp.servers.1.install.pip", "a==1.*"), "exact"),
            "pip path": (changed("mcp.servers.1.install.pip", "./a"), "exact"),
            "command path": (
                changed("mcp.servers.0.command", ["/usr/bin/x"]),
                "without a folder",
            ),
            "command empty": (changed("mcp.servers.0.command", []), "program"),
            "command control": (
                changed("mcp.servers.0.command", ["x", "a\nb"]),
                "control characters",
            ),
            "mcp secret not passed": (
                changed("mcp.servers.0.env", ["OTHER"]),
                "must also be in secrets.env",
            ),
            "mcp test domain": (
                changed("mcp.servers.0.domains", ["example.com"]),
                "firewall",
            ),
            "mcp unknown key": (changed("mcp.servers.0.enabled", True), "unknown key"),
            "mcp ask": (changed("mcp.servers.0.ask", "yes"), "true or false"),
        }
        for name, (data, message) in cases.items():
            with self.subTest(name), self.assertRaises(ConfigError) as error:
                parse_config(data)
            self.assertIn(message, str(error.exception), name)

    def test_mcp_is_optional_and_left_out_when_empty(self) -> None:
        config = parse_config(changed("mcp", DELETE))
        self.assertEqual(config.mcp_servers, ())
        self.assertNotIn("mcp", config.to_dict())

    def test_mcp_server_asks_unless_told_otherwise(self) -> None:
        # Configs saved before the switch existed get the safe choice
        self.assertTrue(
            parse_config(changed("mcp.servers.1.ask", DELETE)).mcp_servers[1].ask
        )
        self.assertFalse(parse_config(VALID).mcp_servers[0].ask)

    def test_mcp_server_websites_are_allowed(self) -> None:
        self.assertEqual(parse_config(VALID).domains[-1], "api.github.com")

    def test_names_that_only_look_like_the_test_domain_are_fine(self) -> None:
        for domain in ("notexample.com", "example.com.org"):
            data = changed("network.allow", [domain])
            self.assertEqual(parse_config(data).allow, (domain,))

    def test_schema_matches_the_code(self) -> None:
        schema = json.loads(SCHEMA.read_text())
        props = schema["properties"]
        self.assertEqual(props["version"]["const"], VERSION)
        self.assertEqual(tuple(props["agent"]["enum"]), AGENTS)
        self.assertEqual(tuple(props["mode"]["enum"]), MODES)
        access = props["paths"]["items"]["properties"]["access"]["enum"]
        self.assertEqual(tuple(access), ACCESS_LEVELS)
        self.assertEqual(set(schema["required"]), set(VALID) - {"mcp"})
        self.assertEqual(set(props), set(VALID))
        for key in ("network", "secrets", "mcp"):
            self.assertEqual(set(props[key]["required"]), set(VALID[key]))
        server = props["mcp"]["properties"]["servers"]["items"]
        self.assertEqual(
            set(server["required"]), set(VALID["mcp"]["servers"][0]) - {"ask"}
        )
        self.assertEqual(set(server["properties"]), set(VALID["mcp"]["servers"][0]))
        sources = server["properties"]["install"]["propertyNames"]["enum"]
        self.assertEqual(tuple(sources), MCP_SOURCES)


if __name__ == "__main__":
    unittest.main()
