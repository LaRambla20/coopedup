import os
import tempfile
import unittest
from pathlib import Path

from coopedup.config import Config, PathRule
from coopedup.patterns import (
    Mount,
    PlanError,
    build_plan,
    expand,
    is_protected,
    protected_paths,
    winning_rule,
)
from tests.fixtures import make_reference_project


def rules(*pairs: tuple[str, str]) -> tuple[PathRule, ...]:
    return tuple(PathRule(p, a) for p, a in pairs)


class PrecedenceTest(unittest.TestCase):
    """Table tests for the precedence rules in patterns.py."""

    def test_table(self) -> None:
        # (rules as (matched path, pattern, access), path to decide, expected)
        cases = [
            (
                "deeper match wins",
                [("src", "src", "read-write"), ("src/secret", "src/secret", "hidden")],
                "src/secret/a.txt",
                "hidden",
            ),
            (
                "deeper match wins, even if less restrictive",
                [
                    ("msgs", "msgs", "hidden"),
                    ("msgs/public", "msgs/public", "read-write"),
                ],
                "msgs/public/x",
                "read-write",
            ),
            (
                "same depth: more literal parts win",
                [
                    ("trials/t1/x", "trials/*/x", "hidden"),
                    ("trials/t1/x", "trials/t1/x", "read-only"),
                ],
                "trials/t1/x",
                "read-only",
            ),
            (
                "full tie: hidden wins",
                [("ab", "a*", "read-write"), ("ab", "*b", "hidden")],
                "ab",
                "hidden",
            ),
            (
                "full tie: most restrictive wins",
                [("docs", "do*", "read-write"), ("docs", "*cs", "read-only")],
                "docs",
                "read-only",
            ),
            (
                "file match beats folder match",
                [("src", "src", "read-write"), ("src/k.pem", "**/*.pem", "hidden")],
                "src/k.pem",
                "hidden",
            ),
            ("no rule applies", [("src", "src", "read-write")], "docs/x", None),
        ]
        for name, matched, path, expected in cases:
            matches: dict[str, list[PathRule]] = {}
            for rel, pattern, access in matched:
                matches.setdefault(rel, []).append(PathRule(pattern, access))
            rule = winning_rule(path, matches)
            with self.subTest(name):
                self.assertEqual(rule.access if rule else None, expected)

    def test_tie_with_equal_literals_hidden_wins_both_orders(self) -> None:
        for order in (1, -1):
            pair = [PathRule("a/*", "read-write"), PathRule("*/b", "hidden")][::order]
            rule = winning_rule("a/b", {"a/b": pair})
            assert rule is not None
            self.assertEqual(rule.access, "hidden")


class ExpandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_reference_project(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_star_matches_one_part(self) -> None:
        self.assertEqual(
            expand(self.root, "trials/*/third_party/msgs"),
            ["trials/t1/third_party/msgs", "trials/t2/third_party/msgs"],
        )

    def test_double_star_matches_any_depth(self) -> None:
        self.assertEqual(expand(self.root, "**/util.py"), ["src/sub/util.py"])
        self.assertIn(".env", expand(self.root, "**/.env"))

    def test_never_walks_through_a_symlink(self) -> None:
        self.assertEqual(expand(self.root, "**/secret.csv"), [])
        self.assertEqual(expand(self.root, "data/*"), [])
        self.assertEqual(expand(self.root, "data"), ["data"])  # the link itself

    def test_new_folders_are_picked_up_at_every_run(self) -> None:
        (self.root / "trials/t3/third_party/msgs").mkdir(parents=True)
        self.assertEqual(len(expand(self.root, "trials/*/third_party/msgs")), 3)


class PlanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_reference_project(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def plan(self, mode: str, *pairs: tuple[str, str]) -> tuple[list[Mount], list[str]]:
        result = build_plan(self.root, Config(mode=mode, paths=rules(*pairs)))
        return list(result.mounts), list(result.notes)

    def test_reference_case_in_open_mode(self) -> None:
        mounts, notes = self.plan(
            "open",
            ("data", "hidden"),
            ("trials/*/third_party/msgs", "hidden"),
            ("results", "hidden"),
        )
        self.assertEqual(
            mounts,
            [
                Mount(".env", "read-only", False),  # protected (rule 12a)
                Mount("results", "hidden", True),
                Mount("trials/t1/third_party/msgs", "hidden", True),
                Mount("trials/t2/third_party/msgs", "hidden", True),
            ],
        )
        self.assertTrue(any("outside the project" in n for n in notes))

    def test_sealed_mode_hides_top_level_items_without_a_rule(self) -> None:
        mounts, _ = self.plan(
            "sealed",
            ("src", "read-write"),  # same as the project's own mount: no mount
            ("docs", "read-only"),
            ("results", "scratch"),
            ("trials/*/third_party/msgs", "hidden"),  # inside hidden trials
        )
        # data is a link to outside: it stays a link, leading nowhere.
        self.assertEqual(
            mounts,
            [
                Mount(".env", "hidden", False),
                Mount("docs", "read-only", True),
                Mount("results", "scratch", True),
                Mount("trials", "hidden", True),
            ],
        )

    def test_sealed_parent_of_an_opened_path_is_hidden(self) -> None:
        mounts, _ = self.plan("sealed", ("src/sub", "read-write"))
        self.assertIn(Mount("src", "hidden", True), mounts)
        self.assertIn(Mount("src/sub", "read-write", True), mounts)

    def test_nested_rules_mount_parent_then_child(self) -> None:
        mounts, _ = self.plan(
            "sealed",
            ("src", "read-write"),
            ("src/sub", "hidden"),
            ("**/.env", "hidden"),
        )
        self.assertEqual(
            mounts,
            [
                Mount(".env", "hidden", False),
                Mount("docs", "hidden", True),
                Mount("results", "hidden", True),
                Mount("trials", "hidden", True),
                Mount("src/sub", "hidden", True),
            ],
        )

    def test_sealed_explains_hidden_never_out(self) -> None:
        msgs = "trials/t1/third_party/msgs"
        config = Config(
            mode="sealed", paths=rules(("src", "read-write"), (msgs, "hidden"))
        )
        explained = dict(
            (rel, acc)
            for rel, acc, _ in build_plan(
                self.root, config, explain=[msgs, "src", "trials", "data"]
            ).explained
        )
        self.assertEqual(
            explained,
            {msgs: "hidden", "src": "read-write", "trials": "hidden", "data": None},
        )

    def test_hidden_file_in_open_mode(self) -> None:
        mounts, _ = self.plan("open", ("**/.env", "hidden"))
        self.assertEqual(mounts, [Mount(".env", "hidden", False)])

    def test_missing_literal_path_fails_closed(self) -> None:
        with self.assertRaisesRegex(PlanError, "not in the project"):
            self.plan("open", ("resutls", "hidden"))

    def test_missing_wildcard_is_only_a_note(self) -> None:
        _, notes = self.plan("open", ("nothing/*", "hidden"))
        self.assertEqual(notes, ["nothing matches nothing/* yet"])

    def test_pattern_through_a_link_fails_closed(self) -> None:
        with self.assertRaisesRegex(PlanError, "goes through the link data"):
            self.plan("open", ("data/secret.csv", "hidden"))

    def test_opening_an_outside_link_is_refused(self) -> None:
        with self.assertRaisesRegex(PlanError, "outside the project"):
            self.plan("sealed", ("data", "read-only"))

    def test_hidden_inside_link_hides_its_real_target(self) -> None:
        (self.root / "msgs-link").symlink_to("trials/t1/third_party/msgs")
        mounts, notes = self.plan("open", ("msgs-link", "hidden"))
        self.assertIn(Mount("trials/t1/third_party/msgs", "hidden", True), mounts)
        self.assertTrue(any("hiding its real target" in n for n in notes))

    def test_opening_an_inside_link_is_refused(self) -> None:
        # In sealed mode this would mount the link's (possibly hidden) target.
        (self.root / "msgs-link").symlink_to("trials/t1/third_party/msgs")
        with self.assertRaisesRegex(PlanError, "Put the rule on the real path"):
            self.plan("sealed", ("msgs-link", "read-only"))

    def test_scratch_on_a_file_is_refused(self) -> None:
        with self.assertRaisesRegex(PlanError, "only on folders"):
            self.plan("sealed", ("docs/guide.md", "scratch"))


class ProtectedTest(unittest.TestCase):
    """Rule 12a: no config, in any mode, makes a protected path writable."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_reference_project(Path(self.tmp.name))
        for rel in (
            ".git/hooks/pre-commit",
            ".git/config",
            "src/.vscode/tasks.json",
            ".claude/settings.json",
            "src/sub/CLAUDE.md",
            ".coopedup/config.json",
        ):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n")
        (self.root / "src/lib").mkdir()
        (self.root / "src/lib/.git").write_text("gitdir: ../../.git\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_name_filter_misses_nothing(self) -> None:
        # protected_paths skips names that can't match; it must find exactly
        # what checking every path would.
        for rel in (
            ".git/worktrees/w1/gitdir",
            ".git/modules/a/b/hooks/x",
            "a/.env.local",
            "a/my.code-workspace",
            ".mcp.json",
            ".worktreeinclude",
            "a/.envrc",
            "a/AGENTS.md",
            "a/.idea/x",
            "a/.devcontainer/x",
            "a/envrc",  # decoys
            "a/config",
        ):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n")
        every = set()
        for dirpath, dirs, files in os.walk(self.root):
            for name in dirs + files:
                path = Path(dirpath) / name
                rel = path.relative_to(self.root).as_posix()
                if is_protected(rel, is_file=path.is_file() and not path.is_symlink()):
                    every.add(rel)
        self.assertEqual(protected_paths(self.root), every)
        self.assertIn(".git/worktrees/w1/gitdir", every)
        self.assertNotIn("a/config", every)

    def test_never_writable(self) -> None:
        protected = [
            ".git/hooks",
            ".git/config",
            "src/.vscode",
            ".claude",
            "src/sub/CLAUDE.md",
            ".coopedup",
            ".env",
            "src/lib/.git",
        ]
        configs = [
            ("open", ()),
            ("open", (("src", "read-write"), (".claude", "read-write"))),
            ("sealed", ((".git", "read-write"), ("src", "read-write"))),
            ("sealed", (("src/.vscode", "read-write"), (".coopedup", "read-write"))),
        ]
        for mode, pairs in configs:
            plan = build_plan(self.root, Config(mode=mode, paths=rules(*pairs)))
            by_path = {m.path: m.access for m in plan.mounts}
            for rel in protected:
                # The nearest mount at or above rel decides what the box sees.
                parts = rel.split("/")
                decided = next(
                    (
                        by_path["/".join(parts[:d])]
                        for d in range(len(parts), 0, -1)
                        if "/".join(parts[:d]) in by_path
                    ),
                    "read-write",  # the project's own mount, in both modes
                )
                with self.subTest(mode=mode, rules=pairs, path=rel):
                    self.assertNotEqual(decided, "read-write")

    def test_explicit_write_on_protected_gives_a_note(self) -> None:
        plan = build_plan(self.root, Config(paths=rules((".claude", "read-write"))))
        self.assertIn(Mount(".claude", "read-only", True), plan.mounts)
        self.assertIn(
            ".claude is protected: read-only in the box (rule 12)", plan.notes
        )

    def test_instruction_file_unlocks_with_its_own_rule(self) -> None:
        (self.root / "CLAUDE.md").write_text("x\n")
        for mode in ("open", "sealed"):
            plan = build_plan(
                self.root, Config(mode=mode, paths=rules(("CLAUDE.md", "read-write")))
            )
            with self.subTest(mode=mode):
                self.assertEqual(plan.unlocked, ("CLAUDE.md",))
                self.assertNotIn("CLAUDE.md", plan.protected)
                self.assertFalse(any(m.path == "CLAUDE.md" for m in plan.mounts))
                self.assertTrue(any("CLAUDE.md is unlocked" in n for n in plan.notes))

    def test_instruction_file_stays_locked_without_its_own_rule(self) -> None:
        (self.root / "CLAUDE.md").write_text("x\n")
        for pairs in ((), (("src", "read-write"),), (("src/sub", "read-write"),)):
            plan = build_plan(self.root, Config(mode="open", paths=rules(*pairs)))
            with self.subTest(rules=pairs):
                self.assertEqual(plan.unlocked, ())
                self.assertIn(Mount("CLAUDE.md", "read-only", False), plan.mounts)
                self.assertIn(
                    Mount("src/sub/CLAUDE.md", "read-only", False), plan.mounts
                )

    def test_only_instruction_files_unlock(self) -> None:
        (self.root / ".claude/CLAUDE.md").write_text("x\n")
        pairs = (
            (".claude/CLAUDE.md", "read-write"),  # inside .claude: never
            (".claude/settings.json", "read-write"),
            (".env", "read-write"),
            (".git/config", "read-write"),
        )
        config = Config(mode="open", paths=rules(*pairs))
        plan = build_plan(self.root, config, explain=[r for r, _ in pairs])
        self.assertEqual(plan.unlocked, ())
        for rel, access, _ in plan.explained:
            with self.subTest(path=rel):
                self.assertEqual(access, "read-only")

    def test_instruction_link_never_unlocks(self) -> None:
        (self.root / "AGENTS.md").symlink_to("src/sub/CLAUDE.md")
        with self.assertRaisesRegex(PlanError, "Put the rule on the real path"):
            build_plan(self.root, Config(paths=rules(("AGENTS.md", "read-write"))))

    def test_git_folder_stays_writable_except_protected_parts(self) -> None:
        plan = build_plan(self.root, Config(paths=rules((".git", "read-write"))))
        # .git needs no mount of its own: the project's mount is read & write
        self.assertFalse(any(m.path == ".git" for m in plan.mounts))
        self.assertIn(Mount(".git/hooks", "read-only", True), plan.mounts)

    def test_match_agrees_with_expand(self) -> None:
        from coopedup.patterns import match

        for pattern in ("**/.git/hooks", "**/CLAUDE.md", "src/*", "**/.env"):
            for rel in expand(self.root, pattern):
                with self.subTest(pattern=pattern, rel=rel):
                    self.assertTrue(match(pattern, rel))
        self.assertFalse(match("**/.git/hooks", "a/.git/hooksX"))


if __name__ == "__main__":
    unittest.main()
