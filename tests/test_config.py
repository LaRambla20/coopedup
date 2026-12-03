import copy
import json
import unittest
from pathlib import Path
from typing import Any

from coopedup.config import (
    ACCESS_LEVELS,
    AGENTS,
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
        self.assertEqual(domains[-1], "pypi.org")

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
        }
        for name, (data, message) in cases.items():
            with self.subTest(name), self.assertRaises(ConfigError) as error:
                parse_config(data)
            self.assertIn(message, str(error.exception), name)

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
        self.assertEqual(set(schema["required"]), set(VALID))
        for key in ("network", "secrets"):
            self.assertEqual(set(props[key]["required"]), set(VALID[key]))


if __name__ == "__main__":
    unittest.main()
