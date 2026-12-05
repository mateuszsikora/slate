#!/usr/bin/env python3
"""Tests for tools/docs/check.py, each against a temporary git repository.

    python3 -m unittest discover -s tools/docs -p 'test_*.py'
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402
import decisions_index  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


class Repo:
    """A scratch repository with a `main` branch and a `work` branch on top of it."""

    def __init__(self, files: dict[str, str] | None = None, branch: str = "main"):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.git("init", "-q", "-b", branch)
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.git("config", "commit.gpgsign", "false")
        for path, text in (files or {"README.md": "# Fixture\n"}).items():
            self.write(path, text)
        self.commit("base")

    def close(self) -> None:
        self._tmp.cleanup()

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                              capture_output=True, text=True).stdout

    def write(self, path: str, text: str) -> None:
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, message: str = "change") -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def branch(self, name: str = "work") -> None:
        self.git("switch", "-q", "-c", name)


def run_check(repo: Repo, *args: str, integrity: bool = False,
              env: dict[str, str] | None = None) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    patches = [mock.patch.dict(os.environ, env or {}, clear=False)]
    if not integrity:
        patches.append(mock.patch.object(check, "check_integrity", return_value=[]))
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        if env is None:
            os.environ.pop("SKIP_DOCS_CHECK", None)
            os.environ.pop("CI", None)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check.main(list(args), root=repo.root)
    return code, out.getvalue() + err.getvalue()


CODE_TREE = {
    "README.md": "# Fixture\n",
    "docs/API.md": "# API\n",
    "docs/CONFIGURATION.md": "# Configuration\n",
    "docs/guides/development.md": "# Development\n",
    "docs/features/editor-user.md": "# Editor\n",
    "docs/features/home-assistant-user.md": "# Home Assistant\n",
    "docs/features/updates-user.md": "# Updates\n",
    "docs/features/panel-user.md": "# Panel\n",
    "THIRD_PARTY_NOTICES.md": "# Notices\n",
    "firmware/components/slate_api/slate_api.c": "int api(void) { return 1; }\n",
    "firmware/components/slate_api/slate_api_test_free.c": "int other(void) { return 2; }\n",
    "editor/src/App.tsx": "export const App = 1;\n",
    "editor/src/lib/ha.ts": "export const ha = 1;\n",
    "editor/src/ui/UpdatePanel.tsx": "export const panel = 1;\n",
    "editor/src/generated/timezones.ts": "export const TIMEZONES = [];\n",
    "editor/tests/ha.test.ts": "test('ha', () => {});\n",
    "editor/package.json": '{\n  "scripts": {\n    "build": "vite build"\n  },\n'
                           '  "dependencies": {\n    "react": "^19.3.1",\n'
                           '    "vite": "^8.4.0"\n  }\n}\n',
    "editor/package-lock.json": "{}\n",
    ".github/workflows/ci.yml": "jobs:\n  a:\n    container: espressif/idf:v5.5.5\n"
                                "    steps:\n      - uses: actions/checkout@v7\n",
}


class ChangeRules(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo(CODE_TREE)
        self.repo.branch()

    def tearDown(self) -> None:
        self.repo.close()

    def append(self, path: str, text: str = "// changed\n") -> None:
        p = self.repo.root / path
        p.write_text(p.read_text() + text)

    def test_owned_path_without_its_documentation_fails(self) -> None:
        self.append("firmware/components/slate_api/slate_api.c")
        self.repo.commit()
        code, out = run_check(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("update docs/API.md [F2]", out)
        self.assertIn("AGENTS.md", out)

    def test_owned_path_with_its_documentation_passes(self) -> None:
        self.append("firmware/components/slate_api/slate_api.c")
        self.append("docs/API.md", "New route.\n")
        self.repo.commit()
        code, out = run_check(self.repo)
        self.assertEqual(code, 0, out)
        self.assertIn("each with the documentation it needs", out)

    def test_a_change_to_tests_only_passes(self) -> None:
        self.append("editor/tests/ha.test.ts")
        self.repo.commit()
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_lock_file_alone_passes(self) -> None:
        self.repo.write("editor/package-lock.json", '{"x": 1}\n')
        self.repo.commit()
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_nested_firmware_test_needs_no_documentation(self) -> None:
        self.repo.write("firmware/tests/esp32tl/test_actions.py", "def test_tap(): pass\n")
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_firmware_harness_support_needs_its_feature_document(self) -> None:
        for path in ("slate_support.py", "conftest.py", "pytest.ini",
                     "requirements.txt", "boards/slate.toml"):
            with self.subTest(path=path):
                full_path = "firmware/tests/esp32tl/" + path
                self.repo.write(full_path, "changed\n")
                code, out = run_check(self.repo)
                self.assertEqual(code, 1, out)
                self.assertIn("[F15]", out)
                self.assertNotIn("[F0]", out)
                (self.repo.root / full_path).unlink()

        self.repo.write("firmware/tests/esp32tl/slate_support.py", "changed\n")
        self.repo.write("docs/API.md", "# API\nUnrelated update.\n")
        self.assertEqual(run_check(self.repo)[0], 1)
        self.repo.write("docs/features/firmware-testing-technical.md", "# Harness\n")
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_an_untracked_document_counts(self) -> None:
        self.append("firmware/components/slate_api/slate_api.c")
        self.repo.commit()
        (self.repo.root / "docs/API.md").unlink()
        self.repo.git("rm", "-q", "--cached", "docs/API.md")
        self.repo.commit("drop api doc from the index")
        self.repo.write("docs/API.md", "# API again\n")  # untracked now
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_unstaged_source_change_counts(self) -> None:
        self.append("firmware/components/slate_api/slate_api.c")
        self.assertEqual(run_check(self.repo)[0], 1)

    def test_staged_documentation_counts(self) -> None:
        self.append("firmware/components/slate_api/slate_api.c")
        self.append("docs/API.md", "staged\n")
        self.repo.git("add", "docs/API.md")
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_an_untracked_source_file_counts(self) -> None:
        self.repo.write("firmware/components/slate_api/new.c", "int n;\n")
        self.assertEqual(run_check(self.repo)[0], 1)

    def test_a_deletion_needs_its_documentation(self) -> None:
        self.repo.git("rm", "-q", "firmware/components/slate_api/slate_api_test_free.c")
        self.repo.commit()
        code, out = run_check(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("[F2]", out)

    def test_a_rename_needs_its_documentation(self) -> None:
        self.repo.git("mv", "firmware/components/slate_api/slate_api.c",
                      "firmware/components/slate_api/slate_api_v2.c")
        self.repo.commit()
        self.assertEqual(run_check(self.repo)[0], 1)

    def test_a_pure_action_bump_passes(self) -> None:
        p = self.repo.root / ".github/workflows/ci.yml"
        p.write_text(p.read_text().replace("checkout@v7", "checkout@v8"))
        self.repo.commit()
        code, out = run_check(self.repo, "-v")
        self.assertEqual(code, 0, out)
        self.assertIn("bump", out)

    def test_a_pure_npm_bump_passes(self) -> None:
        p = self.repo.root / "editor/package.json"
        p.write_text(p.read_text().replace('"^8.4.0"', '"^8.5.1"'))
        self.repo.commit()
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_a_pin_the_documentation_cites_is_not_a_bump(self) -> None:
        p = self.repo.root / "editor/package.json"
        p.write_text(p.read_text().replace('"^19.3.1"', '"^19.4.0"'))
        self.repo.commit()
        code, out = run_check(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("[C3]", out)

    def test_the_flasher_pin_the_notices_cite_is_not_a_bump(self) -> None:
        self.repo.write("flasher/package.json",
                        '{\n  "dependencies": {\n    "esp-web-tools": "10.5.2"\n  }\n}\n')
        self.repo.commit("flasher")
        self.repo.write("flasher/package.json",
                        '{\n  "dependencies": {\n    "esp-web-tools": "10.6.0"\n  }\n}\n')
        code, out = run_check(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("[C3]", out)

    def test_the_toolchain_pin_is_not_a_bump(self) -> None:
        p = self.repo.root / ".github/workflows/ci.yml"
        p.write_text(p.read_text().replace("idf:v5.5.5", "idf:v5.5.6"))
        self.repo.commit()
        code, out = run_check(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("[C1]", out)

    def test_a_bump_together_with_another_change_fails(self) -> None:
        p = self.repo.root / "editor/package.json"
        p.write_text(p.read_text().replace('"^8.4.0"', '"^8.5.1"')
                     .replace('"vite build"', '"vite build --mode x"'))
        self.repo.commit()
        self.assertEqual(run_check(self.repo)[0], 1)

    def test_a_crashing_filter_fails_the_check(self) -> None:
        p = self.repo.root / ".github/workflows/ci.yml"
        p.write_text(p.read_text().replace("checkout@v7", "checkout@v8"))
        self.repo.commit()
        broken = [(r"^\.github/workflows/", r"^.*uses.*$")]  # no group "v": raises
        with mock.patch.object(check, "BUMP_RULES", broken):
            code, out = run_check(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("the filter crashed", out)

    def test_each_carve_out_goes_to_its_own_owner(self) -> None:
        cases = {
            "editor/src/lib/ha.ts": ("docs/features/home-assistant-user.md", "[F4]"),
            "editor/src/ui/UpdatePanel.tsx": ("docs/features/updates-user.md", "[F12]"),
            "editor/src/generated/timezones.ts": ("docs/features/panel-user.md", "[F11]"),
        }
        for source, (doc, rule) in cases.items():
            with self.subTest(source=source):
                self.repo.git("reset", "-q", "--hard", "main")
                self.append(source)
                self.append("docs/features/editor-user.md", "not the owner\n")
                code, out = run_check(self.repo)
                self.assertEqual(code, 1)
                self.assertIn(rule, out)
                self.assertNotIn("[F14]", out)
                self.append(doc, "the owner\n")
                self.assertEqual(run_check(self.repo)[0], 0)

    def test_the_rest_of_the_editor_belongs_to_the_editor(self) -> None:
        self.append("editor/src/App.tsx")
        code, out = run_check(self.repo)
        self.assertIn("[F14]", out)
        self.append("docs/features/editor-user.md", "x\n")
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_a_file_with_several_owners_accepts_any_of_their_documents(self) -> None:
        p = self.repo.root / "editor/package.json"
        p.write_text(p.read_text().replace('"vite build"', '"vite build --mode x"'))
        self.append("docs/guides/development.md", "x\n")  # C3's, not F14's
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_the_catch_all_needs_a_new_feature_document(self) -> None:
        self.repo.write("firmware/components/slate_new/slate_new.c", "int n;\n")
        code, out = run_check(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("[F0]", out)
        self.append("docs/features/editor-user.md", "\n")  # an edit is not enough
        self.assertEqual(run_check(self.repo)[0], 1)
        self.repo.write("docs/features/new-user.md", "# New\n")
        self.assertEqual(run_check(self.repo)[0], 0)

    def test_a_moved_document_is_not_new(self) -> None:
        self.repo.write("firmware/components/slate_new/slate_new.c", "int n;\n")
        self.repo.git("mv", "docs/features/panel-user.md", "docs/features/moved-user.md")
        self.repo.commit()
        code, out = run_check(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("[F0]", out)

    def test_unowned_paths_outside_the_package_pass(self) -> None:
        self.repo.write("LICENSE", "MIT\n")
        self.repo.write(".gitignore", "build/\n")
        self.assertEqual(run_check(self.repo)[0], 0)


SELFTEST_C = """int api(void) { return 1; }
#ifdef SLATE_API_SELFTEST
static void case_one(void) { check(1); }
#if CONFIG_X
static void nested(void) {}
#endif
#else
static void production_only(void) {}
#endif
int tail(void) { return 0; }
#ifndef SLATE_API_SELFTEST
static int not_test = 1;
#else
static int test_side = 1;
#endif
"""


class SelftestBlocks(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo({"README.md": "x\n", "docs/API.md": "# API\n",
                          "firmware/components/slate_api/slate_api.c": SELFTEST_C})
        self.repo.branch()
        self.path = self.repo.root / "firmware/components/slate_api/slate_api.c"

    def tearDown(self) -> None:
        self.repo.close()

    def edit(self, old: str, new: str) -> int:
        self.path.write_text(SELFTEST_C.replace(old, new))
        return run_check(self.repo)[0]

    def test_a_change_inside_a_selftest_block_passes(self) -> None:
        self.assertEqual(self.edit("check(1);", "check(1); check(2);"), 0)

    def test_a_change_in_a_nested_conditional_inside_it_passes(self) -> None:
        self.assertEqual(self.edit("static void nested(void) {}", "static void nested(void) { x(); }"), 0)

    def test_the_else_branch_is_production(self) -> None:
        self.assertEqual(self.edit("production_only(void) {}", "production_only(void) { y(); }"), 1)

    def test_a_change_outside_the_block_fails(self) -> None:
        self.assertEqual(self.edit("return 0;", "return 1;"), 1)

    def test_ifndef_puts_the_test_on_the_else_side(self) -> None:
        self.assertEqual(self.edit("test_side = 1", "test_side = 2"), 0)
        self.assertEqual(self.edit("not_test = 1", "not_test = 2"), 1)

    def test_selftest_lines_marks_the_body_not_the_directives(self) -> None:
        # Line 4 opens a plain conditional inside the test, so it is test code;
        # lines 8 (after #else) and 12 (the #ifndef's first branch) are production.
        self.assertEqual(sorted(check.selftest_lines(SELFTEST_C)), [3, 4, 5, 6, 14])

    def test_wrapping_production_code_in_a_selftest_block_fails(self) -> None:
        self.assertEqual(self.edit("int tail(void) { return 0; }\n",
                                   "#ifdef SLATE_API_SELFTEST\nint tail(void) { return 0; }\n#endif\n"), 1)

    def test_unwrapping_test_code_into_production_fails(self) -> None:
        self.assertEqual(self.edit("#ifndef SLATE_API_SELFTEST\nstatic int not_test = 1;\n#else\n"
                                   "static int test_side = 1;\n#endif\n",
                                   "static int not_test = 1;\nstatic int test_side = 1;\n"), 1)

    def test_adding_a_whole_selftest_block_passes(self) -> None:
        self.assertEqual(self.edit("int tail(void) { return 0; }\n",
                                   "int tail(void) { return 0; }\n#ifdef SLATE_API_SELFTEST\n"
                                   "static void new_case(void) {}\n#endif\n"), 0)

    def pure_block_repo(self, path: str) -> Repo:
        repo = Repo({"README.md": "x\n", "docs/API.md": "# API\n",
                     path: "int api(void);\n#ifdef SLATE_API_SELFTEST\nvoid api_selftest(void);\n#endif\n"})
        self.addCleanup(repo.close)
        repo.branch()
        return repo

    def test_removing_a_whole_selftest_block_passes(self) -> None:
        repo = self.pure_block_repo("firmware/components/slate_api/slate_api.c")
        (repo.root / "firmware/components/slate_api/slate_api.c").write_text("int api(void);\n")
        self.assertEqual(run_check(repo)[0], 0)

    def test_a_header_is_filtered_too(self) -> None:
        path = "firmware/components/slate_api/include/slate_api.h"
        repo = self.pure_block_repo(path)
        header = repo.root / path
        header.write_text(header.read_text().replace("void api_selftest(void);",
                                                     "void api_selftest(void);\nvoid more(void);"))
        self.assertEqual(run_check(repo)[0], 0)

    def test_branch_meaning_of_each_conditional_form(self) -> None:
        cases = {
            "#if defined(SLATE_X_SELFTEST) && !defined(FOO)\nt\n#else\np\n#endif\n": [2],
            "#ifdef SLATE_X_SELFTEST\nt\n#elif BAR\nb\n#else\np\n#endif\n": [2],
            "#if defined(SLATE_X_SELFTEST) && defined(LEAK) && LEAK > 0\nt\n#endif\n": [2],
            "#if defined(SLATE_X_SELFTEST) || FOO\nq\n#endif\n": [],
            "#if !defined(SLATE_X_SELFTEST)\np\n#else\nt\n#endif\n": [4],
            "#ifdef SLATE_X_SELFTEST\n#ifdef SLATE_Y_SELFTEST\ny\n#endif\n#endif\n": [2, 3, 4],
        }
        for text, body in cases.items():
            with self.subTest(text=text):
                self.assertEqual(sorted(check.selftest_lines(text)), body)


class Base(unittest.TestCase):
    def test_no_base_exits_2(self) -> None:
        repo = Repo(branch="trunk")
        try:
            code, out = run_check(repo)
            self.assertEqual(code, 2)
            self.assertIn("neither origin/main nor main exists", out)
        finally:
            repo.close()

    def test_an_unknown_base_exits_2(self) -> None:
        repo = Repo()
        try:
            self.assertEqual(run_check(repo, "--base", "nope")[0], 2)
        finally:
            repo.close()

    def test_base_selects_the_ref(self) -> None:
        repo = Repo(CODE_TREE, branch="release")
        try:
            repo.branch()
            repo.write("firmware/components/slate_api/slate_api.c", "int changed;\n")
            repo.commit()
            code, out = run_check(repo, "--base", "release")
            self.assertEqual(code, 1)
            self.assertIn("[F2]", out)
        finally:
            repo.close()

    def test_origin_main_comes_before_main(self) -> None:
        repo = Repo(CODE_TREE)
        try:
            repo.write("firmware/components/slate_api/slate_api.c", "int on_main;\n")
            repo.commit("main moves on")
            repo.git("update-ref", "refs/remotes/origin/main", "HEAD~1")
            repo.git("switch", "-q", "-c", "work", "HEAD")
            # Against origin/main (one commit back) the API change is on the branch.
            code, out = run_check(repo)
            self.assertEqual(code, 1)
            self.assertIn("since origin/main", out)
        finally:
            repo.close()


class Skip(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo(CODE_TREE)
        self.repo.branch()
        self.repo.write("firmware/components/slate_api/slate_api.c", "int changed;\n")

    def tearDown(self) -> None:
        self.repo.close()

    def test_skip_works_locally(self) -> None:
        code, out = run_check(self.repo, env={"SKIP_DOCS_CHECK": "1", "CI": ""})
        self.assertEqual(code, 0)
        self.assertIn("skipped", out)

    def test_skip_is_ignored_in_ci(self) -> None:
        code, out = run_check(self.repo, env={"SKIP_DOCS_CHECK": "1", "CI": "true"})
        self.assertEqual(code, 1)
        self.assertIn("ignored in CI", out)


# --- integrity --------------------------------------------------------------

SMALL_RULES = [
    check.Rule("F1", r"^src/", r"^docs/features/thing-(user|technical)\.md$",
               "Thing changed: update docs/features/thing-user.md"),
    check.Rule("C1", r"^ci/a|b$", r"^docs/guides/development\.md$", "CI changed: update it"),
]

DESIGN = """# Design

## 1. Decisions

### 1.1 Sub

### ADR-1: Things are data
"""

DECISIONS = """# Documentation decisions

## Write the documentation by hand

Status: decided (#1)

Because.

**Rejected:** generating it, because it says what, not why.
"""

INVARIANTS = """# Invariants

- **1.** A thing is always a thing.
  - `tests/test_thing.py::test_thing_is_thing`
- **2.** ~~A thing is blue.~~ It is not, since #3.
"""


def integrity_tree() -> dict[str, str]:
    return {
        "README.md": "# Fixture\n\nSee [design](docs/DESIGN.md#11-sub) and "
                     "[decisions](docs/decisions/README.md).\n",
        "docs/DESIGN.md": DESIGN,
        "docs/decisions/docs.md": DECISIONS,
        "docs/features/README.md": "# Features\n\n## Ownership map\n\n"
                                   + check.render_map_table(SMALL_RULES),
        "docs/invariants.md": INVARIANTS,
        "docs/features/thing-user.md": "# Thing\n",
        "docs/guides/development.md": "# Development\n",
        "tests/test_thing.py": "def test_thing_is_thing():\n    pass\n",
        "src/thing.c": "/* DESIGN.md §1.1, ADR-1. See docs/DESIGN.md#1-decisions. */\n"
                       "/* A bare §1 in code is a DESIGN.md section too. */\n",
    }


class Integrity(unittest.TestCase):
    def setUp(self) -> None:
        self.domains = mock.patch.object(decisions_index, "DOMAINS", {"docs": "Documentation"})
        self.domains.start()
        files = integrity_tree()
        self.repo = Repo(files)
        with contextlib.redirect_stdout(io.StringIO()):
            decisions_index.main([], root=self.repo.root)
        self.repo.commit("index")

    def tearDown(self) -> None:
        self.domains.stop()
        self.repo.close()

    def problems(self) -> list[str]:
        return check.check_integrity(self.repo.root, SMALL_RULES)

    def assertProblem(self, fragment: str) -> None:
        problems = self.problems()
        self.assertTrue(any(fragment in p for p in problems),
                        f"no problem containing {fragment!r} in {problems}")

    def test_the_fixture_is_clean(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_a_link_to_a_missing_file_fails(self) -> None:
        self.repo.write("docs/a.md", "[x](nope.md)\n")
        self.assertProblem("docs/nope.md does not exist")

    def test_a_link_to_a_missing_heading_fails(self) -> None:
        self.repo.write("docs/a.md", "[x](DESIGN.md#9-nothing)\n")
        self.assertProblem("has no heading #9-nothing")

    def test_links_in_code_are_ignored(self) -> None:
        self.repo.write("docs/a.md", "```\n[x](nope.md)\n```\n\n`[y](nope.md)`\n")
        self.assertEqual(self.problems(), [])

    def test_a_code_reference_to_a_missing_heading_fails(self) -> None:
        self.repo.write("src/other.c", "/* docs/DESIGN.md#7-gone */\n")
        self.assertProblem("docs/DESIGN.md#7-gone: no such heading")

    def test_a_plain_path_to_a_missing_document_fails(self) -> None:
        self.repo.write("src/other.c", "/* the recipe in docs/gone.md */\n")
        self.assertProblem("src/other.c:1: docs/gone.md does not exist")
        self.repo.write("src/other.c", "/* the recipe in docs/DESIGN.md */\n")
        self.assertEqual(self.problems(), [])

    def test_history_may_name_a_missing_document_but_not_link_it(self) -> None:
        self.repo.write("docs/decisions/docs.md",
                        "# Documentation\n\n**Rejected:** a hand-kept docs/decisions/INDEX.md.\n")
        self.repo.write("docs/spikes/s1.md", "# S-1\n\nThe rule in `docs/agent-workflow.md` §6.\n")
        self.assertNotIn("does not exist", "\n".join(self.problems()))
        self.repo.write("docs/spikes/s1.md", "# S-1\n\n[The rule](../agent-workflow.md).\n")
        self.assertProblem("docs/spikes/s1.md:3: link to ../agent-workflow.md")

    def test_a_url_to_another_repository_is_not_ours(self) -> None:
        self.repo.write("src/other.c",
                        "/* https://github.com/espressif/esp-idf/blob/v5.5.5/docs/en/gone.md#x */\n")
        self.assertEqual(self.problems(), [])
        self.repo.write("src/other.c",
                        "/* https://github.com/mateuszsikora/slate/blob/main/docs/gone.md */\n")
        self.assertProblem("src/other.c:1: docs/gone.md does not exist")

    def test_a_line_number_link_fails(self) -> None:
        self.repo.write("docs/a.md", "See docs/decisions/docs.md:12 for why.\n")
        self.assertProblem("points at a line number")
        self.repo.write("docs/a.md", "See [why](decisions/docs.md#L12).\n")
        self.assertProblem("points at a line number")

    def test_a_missing_design_section_fails(self) -> None:
        self.repo.write("src/other.c", "/* DESIGN.md §4.2 */\n")
        self.assertProblem("DESIGN.md §4.2: no such section heading")

    def test_a_bare_section_in_code_is_a_design_section(self) -> None:
        self.repo.write("src/other.c", "/* the rule in §4.2 */\n")
        self.assertProblem("DESIGN.md §4.2")

    def test_a_section_of_a_named_rfc_is_not(self) -> None:
        self.repo.write("src/other.c", "/* RFC 6455 says\n * in §5.5.3 that pongs echo */\n")
        self.assertEqual(self.problems(), [])

    def test_a_missing_adr_fails(self) -> None:
        self.repo.write("src/other.c", "/* ADR-7 */\n")
        self.assertProblem("ADR-7: no such decision heading")

    def test_a_stale_decisions_index_fails(self) -> None:
        self.repo.write("docs/decisions/docs.md", DECISIONS + "\n## Another\n\nStatus: postponed (#2)\n")
        self.assertProblem("is stale")

    def test_an_unlisted_decision_file_fails(self) -> None:
        self.repo.write("docs/decisions/extra.md", "# Extra\n")
        self.assertProblem("extra.md is not listed in DOMAINS")

    def test_a_map_table_missing_a_rule_fails(self) -> None:
        self.repo.write("docs/features/README.md",
                        "# F\n\n" + check.render_map_table(SMALL_RULES[:1]))
        self.assertProblem("rule C1 is in RULES but not in the table")

    def test_a_map_table_with_an_extra_rule_fails(self) -> None:
        extra = SMALL_RULES + [check.Rule("F9", "^x/", "^y$", "m")]
        self.repo.write("docs/features/README.md", "# F\n\n" + check.render_map_table(extra))
        self.assertProblem("rule F9 is in the table but not in RULES")

    def test_a_map_table_that_differs_fails(self) -> None:
        changed = [SMALL_RULES[0], check.Rule("C1", r"^ci/", SMALL_RULES[1].docs,
                                              SMALL_RULES[1].message)]
        self.repo.write("docs/features/README.md", "# F\n\n" + check.render_map_table(changed))
        self.assertProblem("rule C1 differs from RULES")

    def test_a_map_table_with_a_duplicate_row_fails(self) -> None:
        table = check.render_map_table(SMALL_RULES)
        self.repo.write("docs/features/README.md", "# F\n\n" + table + table.split("\n")[2] + "\n")
        self.assertProblem("rule F1 appears 2 times")

    def test_an_anchor_in_a_url_to_this_repository_is_checked(self) -> None:
        self.repo.write("ci/notes.md.in",
                        "[x](https://github.com/{{REPO}}/blob/v1/docs/DESIGN.md#7-gone)\n")
        self.assertProblem("docs/DESIGN.md#7-gone: no such heading")

    def test_the_map_table_round_trips_an_escaped_pipe(self) -> None:
        rows = check.parse_map_table(check.render_map_table(SMALL_RULES))
        self.assertEqual(rows[1][1], r"^ci/a|b$")

    def test_an_invariant_in_another_form_fails(self) -> None:
        self.repo.write("docs/invariants.md", INVARIANTS + "1. A numbered item.\n")
        self.assertProblem("would go uncounted")

    def test_a_reused_invariant_number_fails(self) -> None:
        self.repo.write("docs/invariants.md", INVARIANTS + "- **1.** Again.\n"
                        "  - `tests/test_thing.py::test_thing_is_thing`\n")
        self.assertProblem("invariant 1 is already used")

    def test_an_invariant_without_a_test_fails(self) -> None:
        self.repo.write("docs/invariants.md", INVARIANTS + "- **3.** Untested.\n")
        self.assertProblem("invariant 3 names no test")

    def test_an_invariant_naming_a_missing_test_fails(self) -> None:
        self.repo.write("docs/invariants.md", INVARIANTS + "- **3.** Rule.\n"
                        "  - `tests/test_thing.py::test_gone`\n")
        self.assertProblem("has no test named test_gone")


class RealRepository(unittest.TestCase):
    def test_the_repository_passes_its_integrity_checks(self) -> None:
        self.assertEqual(check.check_integrity(REPO), [])

    def test_the_map_table_is_generated_from_rules(self) -> None:
        self.assertIn("| F0 |", check.render_map_table(check.RULES))


if __name__ == "__main__":
    unittest.main()
