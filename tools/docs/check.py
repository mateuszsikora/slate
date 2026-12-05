#!/usr/bin/env python3
"""Check that a branch changes the documentation its changes require.

    python3 tools/docs/check.py [--base REF] [-v]

Slate's documentation is written by hand, by people and agents. This script
does not write any of it. It makes sure that a change to behaviour arrives with
a change to the document that owns that behaviour, in the same branch, and that
the documentation as a whole still holds together.

What changed is everything since the merge base of HEAD and the base: commits,
staged and unstaged changes, and untracked files git does not ignore. The base
is --base REF, else origin/main, else main. Each path is checked against RULES,
the ownership map below: a rule fails when a changed path matches its source
pattern and no changed path matches its documentation pattern. Before the rules
run, these are set aside on the source side:

- test files, which describe behaviour rather than change it;
- changes that lie entirely inside a firmware self-test block
  (`#ifdef SLATE_<X>_SELFTEST`), which is test code compiled into a source file;
- lock files;
- pure version bumps of an Action, an npm dependency the documentation does not
  cite, or a similar pin (BUMP_RULES).

Then, whatever changed, the integrity checks run on the whole tree: relative
Markdown links and anchors; `docs/<file>.md` paths named anywhere but in the
records and decisions (HISTORY), and their `#anchor` references in code; no
links into Markdown by line number; `DESIGN.md §N` and `ADR-N` references that
name a heading that exists (in code, a bare `§N` counts as DESIGN.md unless an
RFC is named on that line or the five above it); the decisions index; the
ownership-map table in docs/features/README.md against RULES; and the form of
docs/invariants.md.

Exit codes:
  0  every changed path has the documentation it needs and the tree is intact
  1  at least one rule or integrity check failed; every failure is printed
  2  no base could be found, or the command line is wrong

Environment:
  SKIP_DOCS_CHECK=1  skip the check, for work in progress on your own machine.
                     Ignored when CI is set: the pull request is always checked.

Standard library only, so it runs with the system interpreter and no project
setup. What it cannot catch is in docs/guides/documentation.md, "Known limits".
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import decisions_index  # noqa: E402

AGENT_FILE = "AGENTS.md"
DOCS_GUIDE = "docs/guides/documentation.md"
MAP_FILE = "docs/features/README.md"
INVARIANTS_FILE = "docs/invariants.md"

# Documents cited by section number in code and docs, e.g. "DESIGN.md §5.3".
SECTION_DOCS = {"DESIGN.md": "docs/DESIGN.md"}
# Outside Markdown, a bare "§5.3" is a DESIGN.md section: the code cites no
# other numbered document, except an RFC named in the same comment.
BARE_SECTION_DOC = "DESIGN.md"
OTHER_SECTION_SOURCE = re.compile(r"\bRFC\s*\d+")
OTHER_SOURCE_LOOKBACK = 5
# Where `ADR-N` headings may live.
ADR_SOURCES = ("docs/DESIGN.md", "docs/decisions/*.md")


@dataclass(frozen=True)
class Rule:
    id: str
    source: str   # regex, searched against each changed path
    docs: str     # regex a changed documentation path must match
    message: str
    new_doc: bool = False  # catch-all: the documentation must be a new file


_F = r"firmware/components/"
_FEATURE_DOCS = r"^docs/features/{}-(user|technical)\.md$"


def _feature(name: str) -> str:
    return _FEATURE_DOCS.format(name)


# The ownership map. docs/features/README.md restates it as a table, and the
# integrity check fails when the two differ. AGENTS.md restates it for agents.
RULES: list[Rule] = [
    Rule("F1",
         rf"^{_F}(slate_config|slate_ui|slate_theme|slate_store)/",
         r"^docs/(CONFIGURATION\.md|features/dashboard-(user|technical)\.md)$",
         "Dashboard configuration or runtime changed: update docs/CONFIGURATION.md "
         "(the format) or docs/features/dashboard-technical.md (the runtime)"),
    Rule("F2",
         rf"^{_F}(slate_api|slate_ws|slate_config_api|slate_control_api)/",
         r"^docs/API\.md$",
         "Device API changed (routes, payloads, errors, WebSocket frames): "
         "update docs/API.md"),
    Rule("F3",
         rf"^{_F}(slate_state|slate_action|slate_integrations)/",
         _feature("providers"),
         "Provider boundary, state store or action bus changed: "
         "update docs/features/providers-technical.md"),
    Rule("F4",
         rf"^({_F}slate_ha/|editor/src/lib/ha\.ts$)",
         _feature("home-assistant"),
         "Home Assistant provider changed: update docs/features/home-assistant-user.md "
         "or docs/features/home-assistant-technical.md"),
    Rule("F5",
         rf"^({_F}slate_direct/|tools/direct/)",
         _feature("direct"),
         "External API (direct) provider changed: update docs/features/direct-user.md "
         "or docs/features/direct-technical.md"),
    Rule("F6",
         rf"^{_F}slate_shelly/",
         _feature("shelly"),
         "Shelly provider changed: update docs/features/shelly-user.md "
         "or docs/features/shelly-technical.md"),
    Rule("F7",
         rf"^{_F}slate_onkyo/",
         _feature("onkyo"),
         "Onkyo provider changed: update docs/features/onkyo-user.md "
         "or docs/features/onkyo-technical.md"),
    Rule("F8",
         rf"^{_F}slate_tuya/",
         _feature("tuya"),
         "Tuya provider changed: update docs/features/tuya-user.md "
         "or docs/features/tuya-technical.md"),
    Rule("F9",
         rf"^{_F}(slate_setup|slate_wifi|slate_mdns)/",
         _feature("setup"),
         "First run, Wi-Fi or mDNS changed: update docs/features/setup-user.md "
         "or docs/features/setup-technical.md"),
    Rule("F10",
         rf"^{_F}slate_brightness/",
         _feature("brightness"),
         "Brightness schedule changed: update docs/features/brightness-user.md "
         "or docs/features/brightness-technical.md"),
    Rule("F11",
         rf"^(firmware/main/|{_F}(slate_display|slate_touch|slate_ch422g|slate_time)/"
         r"|tools/tz/|editor/src/generated/)",
         _feature("panel"),
         "Boot, display, touch or clock changed: update docs/features/panel-user.md "
         "or docs/features/panel-technical.md"),
    Rule("F12",
         rf"^({_F}(slate_ota|slate_update)/|tools/(ota|flasher)/|flasher/"
         r"|editor/src/(lib/update\.ts|ui/UpdatePanel\.tsx)$)",
         _feature("updates"),
         "Installing or updating firmware changed: update docs/features/updates-user.md "
         "or docs/features/updates-technical.md"),
    Rule("F13",
         rf"^({_F}slate_coredump/|tools/coredump/)",
         _feature("diagnostics"),
         "Core dumps or diagnostics changed: update docs/features/diagnostics-user.md "
         "or docs/features/diagnostics-technical.md"),
    Rule("F14",
         rf"^(editor/(?!src/lib/(ha|update)\.ts$|src/ui/UpdatePanel\.tsx$|src/generated/)"
         rf"|{_F}slate_editor/)",
         _feature("editor"),
         "Editor changed: update docs/features/editor-user.md "
         "or docs/features/editor-technical.md"),
    Rule("F15",
         r"^firmware/tests/",
         _feature("firmware-testing"),
         "Firmware test infrastructure changed: update docs/features/firmware-testing-user.md "
         "or docs/features/firmware-testing-technical.md"),
    Rule("F0",
         r"^(firmware/|editor/|flasher/|tools/)",
         r"^docs/features/[^/]+-(user|technical)\.md$",
         "Code that no rule owns changed: add its feature documents "
         "(docs/features/<feature>-user.md and -technical.md) and add the path to "
         "RULES in tools/docs/check.py and to the map in docs/features/README.md",
         new_doc=True),
    Rule("C1",
         r"^\.github/(workflows/|dependabot\.yml$|sdkconfig\.ci-|release-notes\.md\.in$)",
         r"^docs/guides/(development|testing)\.md$",
         "CI or release automation changed: update docs/guides/development.md, "
         "or docs/guides/testing.md if what CI tests changed"),
    Rule("C2",
         r"^(firmware/(CMakeLists\.txt|cmake/|sdkconfig\.defaults$|partitions\.csv$)"
         r"|tools/(fonts|editor)/)",
         r"^docs/guides/development\.md$",
         "Build configuration or asset generation changed: "
         "update docs/guides/development.md"),
    Rule("C3",
         r"^(editor|flasher)/package\.json$",
         r"^(THIRD_PARTY_NOTICES\.md|docs/guides/development\.md)$",
         "An npm dependency changed: update THIRD_PARTY_NOTICES.md if it ships to users, "
         "otherwise docs/guides/development.md"),
    Rule("C4",
         r"^firmware/(main|components/[^/]+)/idf_component\.yml$",
         r"^THIRD_PARTY_NOTICES\.md$",
         "A firmware dependency changed: update THIRD_PARTY_NOTICES.md, "
         "which names every library in the image with its version"),
    Rule("C5",
         r"^tools/docs/",
         r"^(docs/guides/documentation\.md|AGENTS\.md)$",
         "The documentation check changed: update docs/guides/documentation.md "
         "or the contract in AGENTS.md"),
    Rule("C6",
         r"^firmware/main/CMakeLists\.txt$",
         r"^docs/guides/testing\.md$",
         "The firmware's build knobs changed: update docs/guides/testing.md "
         "if a self-test flag was added, removed or renamed"),
]

# Removed from the source side before any rule runs. The documentation side is
# still searched in the full changed set.
TEST_PATTERNS = [
    r"^editor/tests/",
    r"\.(test|spec)\.[jt]sx?$",
    r"(^|/)tests?/(?:[^/]+/)*test_[^/]*\.py$",
    r"^tools/[^/]+/test_[^/]*\.py$",
]
LOCK_PATTERNS = [r"(^|/)package-lock\.json$", r"(^|/)dependencies\.lock$"]

# Lines that may differ only in a version. A file is a pure bump when every
# added and removed line matches its pattern and the lines without the version
# are the same multiset. Pins the documentation states are deliberately absent:
# ESP-IDF and Node in the workflows, every idf_component.yml, React and ESP Web
# Tools. THIRD_PARTY_NOTICES.md names the version of each library it lists.
BUMP_RULES: list[tuple[str, str]] = [
    (r"^\.github/workflows/[^/]+\.ya?ml$",
     r"^\s*(?:-\s+)?uses:\s*[^@\s]+@(?P<v>\S+)\s*(?:#.*)?$"),
    (r"^(editor|flasher)/package\.json$",
     r'^\s*"(?!react"|react-dom"|esp-web-tools")[^"]+":\s*"(?P<v>[\^~]?\d[^"]*)",?\s*$'),
]

SELFTEST_FILES = r"^firmware/.*\.(c|h)$"
_SELFTEST_IF = re.compile(r"^\s*#\s*(if|ifdef|ifndef)\b(.*)$")
_PP_IF = re.compile(r"^\s*#\s*if(n?def)?\b")
_PP_ELSE = re.compile(r"^\s*#\s*(else|elif)\b")
_PP_ENDIF = re.compile(r"^\s*#\s*endif\b")

FOOTER = (f"What each change must update: {AGENT_FILE}, \"Documentation contract\".\n"
          f"How to write it: {DOCS_GUIDE}.")


class BaseError(Exception):
    pass


# --- git --------------------------------------------------------------------

def git(root: Path, *args: str, check: bool = True) -> bytes:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def _names(out: bytes) -> set[str]:
    return {p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p}


def resolve_base(root: Path, base: str | None) -> tuple[str, str]:
    """(ref, merge-base sha). Exits 2 through BaseError when there is no base."""
    candidates = [base] if base else ["origin/main", "main"]
    for ref in candidates:
        if git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False).strip():
            mb = git(root, "merge-base", "HEAD", ref, check=False).decode().strip()
            if not mb:
                raise BaseError(f"{ref} and HEAD have no merge base")
            return ref, mb
    if base:
        raise BaseError(f"base {base} does not exist")
    raise BaseError("neither origin/main nor main exists; pass --base REF")


def changed_paths(root: Path, mb: str) -> set[str]:
    paths = _names(git(root, "diff", "--name-only", "-z", "--no-renames", mb, "HEAD"))
    paths |= _names(git(root, "diff", "--name-only", "-z", "--no-renames", "HEAD"))
    paths |= _names(git(root, "diff", "--name-only", "-z", "--no-renames", "--cached"))
    paths |= _names(git(root, "ls-files", "-z", "--others", "--exclude-standard"))
    return paths


def new_paths(root: Path, mb: str) -> set[str]:
    """Files added since the merge base, a move with `git mv` not counting as new."""
    added = _names(git(root, "diff", "--name-only", "-z", "--find-renames",
                       "--diff-filter=A", mb))
    return added | _names(git(root, "ls-files", "-z", "--others", "--exclude-standard"))


def _diff_lines(root: Path, mb: str, path: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """(removed, added) as (line number, text), merge base against the working tree."""
    out = git(root, "diff", "-U0", "--no-renames", "--no-color", mb, "--", path)
    removed, added = [], []
    old = new = 0
    for raw in out.decode("utf-8", "surrogateescape").split("\n"):
        m = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", raw)
        if m:
            old, new = int(m.group(1)), int(m.group(2))
            continue
        if raw.startswith(("+++", "---", "diff ", "index ", "new file", "deleted file",
                           "old mode", "new mode", "similarity", "Binary")):
            continue
        if raw.startswith("-"):
            removed.append((old, raw[1:]))
            old += 1
        elif raw.startswith("+"):
            added.append((new, raw[1:]))
            new += 1
    return removed, added


def _tracked_at(root: Path, ref: str, path: str) -> bool:
    return bool(git(root, "ls-tree", "--name-only", ref, "--", path, check=False).strip())


# --- filters ----------------------------------------------------------------

def is_test(path: str) -> bool:
    return any(re.search(p, path) for p in TEST_PATTERNS)


def is_lock(path: str) -> bool:
    return any(re.search(p, path) for p in LOCK_PATTERNS)


def is_bump(root: Path, mb: str, path: str) -> bool:
    """True when the change to path only moves versions. Raises on a broken diff."""
    line_re = next((re.compile(r) for p, r in BUMP_RULES if re.search(p, path)), None)
    if line_re is None or not (root / path).is_file() or not _tracked_at(root, mb, path):
        return False
    removed, added = _diff_lines(root, mb, path)
    if not removed and not added:
        return False

    def strip(lines: list[tuple[int, str]]) -> Counter | None:
        out: Counter = Counter()
        for _, text in lines:
            m = line_re.match(text)
            if not m:
                return None
            out[text[:m.start("v")] + "<version>" + text[m.end("v"):]] += 1
        return out

    before, after = strip(removed), strip(added)
    return before is not None and after is not None and before == after


@dataclass
class Selftests:
    """Where a file's self-test code is.

    `body` holds the lines on a test branch. `directive` maps each line of a
    self-test conditional's own directives (#if, #elif, #else, #endif) to that
    conditional, and `span` gives every line from its #if to its #endif.
    """
    body: set
    directive: dict
    span: dict


_DEFINED = r"(?:defined\s*\(\s*SLATE_\w+_SELFTEST\s*\)|defined\s+SLATE_\w+_SELFTEST)"


def _selftest_branches(kind: str, cond: str) -> tuple[bool, bool]:
    """(is the #if branch test code, is the #else branch test code).

    Only forms whose meaning is certain count as test code: `#ifdef X`,
    `#ifndef X`, `#if defined(X)`, `#if !defined(X)`, and a positive
    `defined(X)` joined to other terms by `&&` alone, whose #if branch can only
    compile with the self-test on. Anything else is treated as production.
    """
    cond = re.sub(r"/\*.*?\*/|//.*$", "", cond).strip()
    if kind == "ifdef":
        return True, False
    if kind == "ifndef":
        return False, True
    if re.fullmatch(_DEFINED, cond) or re.fullmatch(rf"\(\s*{_DEFINED}\s*\)", cond):
        return True, False
    if re.fullmatch(rf"!\s*{_DEFINED}", cond):
        return False, True
    terms = [t.strip() for t in cond.split("&&")]
    if "||" not in cond and any(re.fullmatch(_DEFINED, t) for t in terms):
        return True, False
    return False, False


def selftest_map(text: str) -> Selftests:
    result = Selftests(set(), {}, {})
    # Stack entries: [conditional id or None, on a test branch now, #else is test, #elif seen]
    stack: list[list] = []
    next_id = 0
    for n, line in enumerate(text.split("\n"), start=1):
        m = _SELFTEST_IF.match(line)
        if m and re.search(r"SLATE_\w+_SELFTEST", m.group(2)):
            if_test, else_test = _selftest_branches(m.group(1), m.group(2))
            if any(e[0] is not None and e[1] for e in stack):
                result.body.add(n)  # a directive inside test code is test code
            next_id += 1
            stack.append([next_id, if_test, else_test, False])
            result.directive[n] = next_id
            result.span[next_id] = {n}
            for entry in stack[:-1]:
                if entry[0] is not None:
                    result.span[entry[0]].add(n)
            continue
        for entry in stack:
            if entry[0] is not None:
                result.span[entry[0]].add(n)
        if _PP_IF.match(line):
            stack.append([None, False, False, False])
            if any(e[0] is not None and e[1] for e in stack[:-1]):
                result.body.add(n)
            continue
        top = stack[-1] if stack else None
        if top is not None and top[0] is not None and (_PP_ELSE.match(line) or _PP_ENDIF.match(line)):
            result.directive[n] = top[0]
            if any(e[0] is not None and e[1] for e in stack[:-1]):
                result.body.add(n)
            if _PP_ENDIF.match(line):
                stack.pop()
            elif re.match(r"^\s*#\s*elif\b", line):
                top[1], top[3] = False, True
            else:
                top[1] = top[2] and not top[3]
            continue
        if top is not None and _PP_ENDIF.match(line):
            stack.pop()
        if any(e[0] is not None and e[1] for e in stack):
            result.body.add(n)
    return result


def selftest_lines(text: str) -> set[int]:
    """1-based line numbers of self-test code, the directives that frame it excluded."""
    return selftest_map(text).body


def _test_only(changed: set[int], tests: Selftests) -> bool:
    """Changed lines are test code, or directives of a conditional that changed whole.

    Adding a self-test block brings its #ifdef and #endif with it, and so does
    deleting one. Adding or removing only the directives around lines that stay
    would move production code into a test, or test code into production.
    """
    for n in changed:
        if n in tests.body:
            continue
        cond = tests.directive.get(n)
        if cond is None or not tests.span[cond] <= changed:
            return False
    return True


def is_selftest_only(root: Path, mb: str, path: str) -> bool:
    """True when every changed line of a firmware C file or header is self-test code."""
    if not re.search(SELFTEST_FILES, path) or not (root / path).is_file() \
            or not _tracked_at(root, mb, path):
        return False
    removed, added = _diff_lines(root, mb, path)
    if not removed and not added:
        return False
    old_text = git(root, "show", f"{mb}:{path}").decode("utf-8", "surrogateescape")
    new_text = (root / path).read_text(encoding="utf-8", errors="surrogateescape")
    return (_test_only({n for n, _ in removed}, selftest_map(old_text))
            and _test_only({n for n, _ in added}, selftest_map(new_text)))


# --- rules ------------------------------------------------------------------

def classify(root: Path, mb: str, paths: set[str]) -> tuple[dict[str, str], list[str]]:
    """Why each path is set aside ("test", "lock", "bump", "selftest"), and filter crashes."""
    reasons: dict[str, str] = {}
    errors: list[str] = []
    for path in sorted(paths):
        if is_test(path):
            reasons[path] = "test"
        elif is_lock(path):
            reasons[path] = "lock"
        else:
            try:
                if is_bump(root, mb, path):
                    reasons[path] = "bump"
                elif is_selftest_only(root, mb, path):
                    reasons[path] = "selftest"
            except Exception as exc:  # a broken filter fails the check, never passes it
                errors.append(f"✗ the filter crashed on {path}: {exc!r}; "
                              "the check cannot vouch for this change")
    return reasons, errors


def owners(path: str, rules: list[Rule]) -> list[Rule]:
    plain = [r for r in rules if not r.new_doc and re.search(r.source, path)]
    if plain:
        return plain
    return [r for r in rules if r.new_doc and re.search(r.source, path)]


def evaluate(changed: set[str], new: set[str], sources: set[str],
             rules: list[Rule]) -> list[str]:
    """One failure line per broken rule.

    A source path is satisfied when a changed path matches the documentation of
    any rule that owns it, so a file with several owners accepts any of their
    documents. The catch-all accepts only a new document.
    """
    broken: dict[str, Rule] = {}
    for path in sorted(sources):
        rs = owners(path, rules)
        if not rs:
            continue
        satisfied = False
        for r in rs:
            pool = new if r.new_doc else changed
            if any(re.search(r.docs, p) for p in pool):
                satisfied = True
                break
        if not satisfied:
            for r in rs:
                broken.setdefault(r.id, r)
    order = {r.id: i for i, r in enumerate(rules)}
    return [f"✗ {r.message} [{r.id}]" for r in sorted(broken.values(), key=lambda r: order[r.id])]


# --- integrity --------------------------------------------------------------

def tree_files(root: Path) -> list[str]:
    files = _names(git(root, "ls-files", "-z"))
    files |= _names(git(root, "ls-files", "-z", "--others", "--exclude-standard"))
    return sorted(f for f in files if (root / f).is_file())


def _read_text(root: Path, path: str) -> str | None:
    p = root / path
    try:
        if p.stat().st_size > 2_000_000:
            return None
        data = p.read_bytes()
    except OSError:
        return None
    if b"\0" in data:
        return None
    return data.decode("utf-8", "surrogateescape")


def _strip_inline_code(line: str) -> str:
    return re.sub(r"(`+)(.+?)\1", lambda m: " " * len(m.group(0)), line)


_LINK_RE = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_REFDEF_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)")
_HTML_ANCHOR_RE = re.compile(r"<a\s+[^>]*(?:name|id)\s*=\s*\"([^\"]+)\"", re.I)


def anchors_of(text: str) -> set[str]:
    return {a for _, _, a in decisions_index.headings(text)} | set(_HTML_ANCHOR_RE.findall(text))


def markdown_targets(text: str) -> list[tuple[int, str]]:
    """(line number, target) of every link outside fenced and inline code."""
    lines = text.split("\n")
    mask = decisions_index.code_mask(lines)
    out = []
    for i, line in enumerate(lines):
        if mask[i]:
            continue
        clean = _strip_inline_code(line)
        for m in _LINK_RE.finditer(clean):
            out.append((i + 1, m.group(1)))
        m = _REFDEF_RE.match(clean)
        if m:
            out.append((i + 1, m.group(1)))
    return out


def check_links(root: Path, files: list[str]) -> list[str]:
    problems = []
    cache: dict[str, set[str]] = {}

    def anchors(path: str) -> set[str]:
        if path not in cache:
            cache[path] = anchors_of(_read_text(root, path) or "")
        return cache[path]

    for md in (f for f in files if f.endswith(".md")):
        text = _read_text(root, md)
        if text is None:
            continue
        for lineno, target in markdown_targets(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("//"):
                continue
            path_part, _, anchor = target.partition("#")
            path_part = re.sub(r"\?.*$", "", path_part)
            path_part = unquote(path_part)
            if path_part:
                rel = (Path(path_part.lstrip("/")) if path_part.startswith("/")
                       else Path(md).parent / path_part)
                resolved = os.path.normpath(rel.as_posix())
            else:
                resolved = md
            if resolved.startswith("..") or not (root / resolved).exists():
                problems.append(f"✗ {md}:{lineno}: link to {target}: {resolved} does not exist")
                continue
            if anchor and resolved.endswith(".md") and (root / resolved).is_file():
                if unquote(anchor) not in anchors(resolved):
                    problems.append(f"✗ {md}:{lineno}: link to {target}: "
                                    f"{resolved} has no heading #{anchor}")
    return problems


def _scanned(f: str) -> bool:
    """Files whose references are checked. Tests are not: their fixtures are broken on purpose."""
    return not (is_test(f) or is_lock(f) or f.startswith("LICENSES/"))


def _comment_scan_files(files: list[str]) -> list[str]:
    return [f for f in files if not f.endswith(".md") and _scanned(f)]


# A repository-relative `docs/<file>.md`, or the same file in a GitHub URL to
# this repository (`https://github.com/{{REPO}}/blob/<ref>/docs/API.md`, as the
# release notes template writes it). Other repositories' docs are not ours.
REPO_SLUGS = ("mateuszsikora/slate", "{{REPO}}")
_DOC_REF = (r"(?:(?<![\w/.-])|github\.com/(?:" + "|".join(re.escape(r) for r in REPO_SLUGS)
            + r")/blob/[^/\s]+/)(docs/[\w-][\w./-]*\.md)")


def check_code_anchors(root: Path, files: list[str]) -> list[str]:
    """`docs/...md#anchor` references outside Markdown name a heading that exists."""
    problems = []
    ref_re = re.compile(_DOC_REF + r"#([\w-]+)")
    for f in _comment_scan_files(files):
        text = _read_text(root, f)
        if text is None or "docs/" not in text:
            continue
        for n, line in enumerate(text.split("\n"), start=1):
            for m in ref_re.finditer(line):
                doc, anchor = m.group(1), m.group(2)
                doc_text = _read_text(root, doc)
                if doc_text is None:
                    problems.append(f"✗ {f}:{n}: {doc}#{anchor}: {doc} does not exist")
                elif anchor not in anchors_of(doc_text):
                    problems.append(f"✗ {f}:{n}: {doc}#{anchor}: no such heading")
    return problems


_DOC_PATH_RE = re.compile(_DOC_REF + r"\b")

# History: records of what was measured, and decisions with what they rejected
# or replaced. Both name documents that no longer exist, and neither is
# rewritten as the tree changes. A link from them is still checked.
HISTORY = r"^docs/(decisions/|spikes/|m1-exit-test\.md$)"


def check_doc_paths(root: Path, files: list[str]) -> list[str]:
    """Every `docs/<file>.md` named anywhere but in history, as a link or in plain text, exists.

    Code, configuration and comments name documents by repository path. A
    document that moves or disappears would otherwise leave those paths behind
    with nothing to notice them.
    """
    problems = []
    for f in files:
        # .gitignore holds patterns, not references to documents.
        if not _scanned(f) or f.endswith(".gitignore") or re.match(HISTORY, f):
            continue
        text = _read_text(root, f)
        if text is None or "docs/" not in text:
            continue
        for n, line in enumerate(text.split("\n"), start=1):
            for m in _DOC_PATH_RE.finditer(line):
                if not (root / m.group(1)).is_file():
                    problems.append(f"✗ {f}:{n}: {m.group(1)} does not exist")
    return problems


def check_line_links(root: Path, files: list[str]) -> list[str]:
    """Nothing points into a Markdown file by line number: line numbers move."""
    problems = []
    pat = re.compile(r"[\w./-]+\.md(?::\d+\b|#L\d+\b)")
    for f in files:
        if not _scanned(f):
            continue
        text = _read_text(root, f)
        if text is None or ".md" not in text:
            continue
        lines = text.split("\n")
        mask = decisions_index.code_mask(lines) if f.endswith(".md") else [False] * len(lines)
        for n, line in enumerate(lines, start=1):
            if mask[n - 1]:
                continue
            scan = _strip_inline_code(line) if f.endswith(".md") else line
            for m in pat.finditer(scan):
                problems.append(f"✗ {f}:{n}: {m.group(0)} points at a line number; "
                                "link the heading anchor instead")
    return problems


def section_numbers(text: str) -> set[str]:
    nums = set()
    for _, title, _ in decisions_index.headings(text):
        m = re.match(r"^(\d+(?:\.\d+)*)\.?\s", title)
        if m:
            nums.add(m.group(1))
    return nums


def adr_numbers(root: Path) -> set[str]:
    nums = set()
    for pattern in ADR_SOURCES:
        for p in sorted(root.glob(pattern)):
            for _, title, _ in decisions_index.headings(p.read_text(encoding="utf-8")):
                m = re.match(r"^ADR-(\d+)\b", title)
                if m:
                    nums.add(m.group(1))
    return nums


def check_section_refs(root: Path, files: list[str]) -> list[str]:
    """`DESIGN.md §N.N` and `ADR-N` name sections and decisions that exist."""
    problems = []
    sections = {name: section_numbers(_read_text(root, path) or "")
                for name, path in SECTION_DOCS.items() if (root / path).is_file()}
    adrs = adr_numbers(root)
    adr_re = re.compile(r"\bADR-(\d+)\b")
    for f in files:
        if not _scanned(f):
            continue
        text = _read_text(root, f)
        if text is None:
            continue
        has_adr = "ADR-" in text
        names = [n for n in sections if n in text]
        if not has_adr and not names and "§" not in text:
            continue
        lines = text.split("\n")
        bare = (not f.endswith(".md") and BARE_SECTION_DOC in sections
                and SECTION_DOCS[BARE_SECTION_DOC] != f and "§" in text)
        for n, line in enumerate(lines, start=1):
            cited = [name for name in names if name in line and SECTION_DOCS[name] != f]
            if not cited and bare and "§" in line:
                window = "\n".join(lines[max(0, n - 1 - OTHER_SOURCE_LOOKBACK):n])
                if not OTHER_SECTION_SOURCE.search(window):
                    cited = [BARE_SECTION_DOC]
            for name in cited:
                for num in re.findall(r"§+\s?(\d+(?:\.\d+)*)", line):
                    if num not in sections[name]:
                        problems.append(f"✗ {f}:{n}: {name} §{num}: no such section heading")
            if has_adr:
                for num in adr_re.findall(line):
                    if num not in adrs:
                        problems.append(f"✗ {f}:{n}: ADR-{num}: no such decision heading")
    return problems


def render_map_table(rules: list[Rule]) -> str:
    """The ownership-map table as docs/features/README.md must carry it."""
    def cell(s: str) -> str:
        return "`" + s.replace("|", "\\|") + "`"
    rows = ["| # | source path regex | doc path regex | message |",
            "|---|---|---|---|"]
    for r in rules:
        rows.append(f"| {r.id} | {cell(r.source)} | {cell(r.docs)} | "
                    f"{r.message.replace('|', chr(92) + '|')} |")
    return "\n".join(rows) + "\n"


def parse_map_table(text: str) -> list[tuple[str, str, str, str]] | None:
    lines = text.split("\n")
    header = re.compile(r"^\|\s*#\s*\|\s*source path regex\s*\|\s*doc path regex\s*\|\s*message\s*\|\s*$")
    for i, line in enumerate(lines):
        if header.match(line):
            rows = []
            for row in lines[i + 2:]:
                if not row.strip().startswith("|"):
                    break
                cells = [c.strip() for c in re.split(r"(?<!\\)\|", row.strip())[1:-1]]
                if len(cells) != 4:
                    rows.append(("?", row, "", ""))
                    continue
                cells = [c.replace("\\|", "|") for c in cells]
                cells[1] = cells[1].strip("`")
                cells[2] = cells[2].strip("`")
                rows.append(tuple(cells))
            return rows
    return None


def check_map(root: Path, rules: list[Rule]) -> list[str]:
    text = _read_text(root, MAP_FILE)
    if text is None:
        return [f"✗ {MAP_FILE} does not exist; it must carry the ownership map"]
    rows = parse_map_table(text)
    if rows is None:
        return [f"✗ {MAP_FILE} has no ownership-map table "
                "(| # | source path regex | doc path regex | message |)"]
    problems = []
    counts = Counter(r[0] for r in rows)
    for rid, n in sorted(counts.items()):
        if n > 1:
            problems.append(f"✗ {MAP_FILE}: rule {rid} appears {n} times in the table")
    table = {r[0]: r for r in rows}
    for r in rules:
        row = table.get(r.id)
        if row is None:
            problems.append(f"✗ {MAP_FILE}: rule {r.id} is in RULES but not in the table")
        elif (row[1], row[2], row[3]) != (r.source, r.docs, r.message):
            problems.append(f"✗ {MAP_FILE}: rule {r.id} differs from RULES in tools/docs/check.py")
    ids = {r.id for r in rules}
    for row in rows:
        if row[0] not in ids:
            problems.append(f"✗ {MAP_FILE}: rule {row[0]} is in the table but not in RULES")
    return problems


def check_invariants(root: Path) -> list[str]:
    text = _read_text(root, INVARIANTS_FILE)
    if text is None:
        return [f"✗ {INVARIANTS_FILE} does not exist"]
    problems, seen = [], {}
    lines = text.split("\n")
    mask = decisions_index.code_mask(lines)
    current: tuple[int, str, bool] | None = None
    tests: list[str] = []

    def close() -> None:
        if current and not current[2] and not tests:
            problems.append(f"✗ {INVARIANTS_FILE}:{current[0]}: invariant {current[1]} "
                            "names no test that enforces it")

    for n, line in enumerate(lines, start=1):
        if mask[n - 1]:
            continue
        if re.match(r"^ {0,1}([-*+]|\d+[.)])\s", line):
            close()
            tests = []
            m = re.match(r"^- \*\*(\d+)\.\*\* (.*)$", line)
            if not m:
                current = None
                problems.append(f"✗ {INVARIANTS_FILE}:{n}: an invariant must start with "
                                "`- **<N>.** `; this item would go uncounted")
                continue
            num = m.group(1)
            if num in seen:
                problems.append(f"✗ {INVARIANTS_FILE}:{n}: invariant {num} is already "
                                f"used on line {seen[num]}; numbers are never reused")
            seen.setdefault(num, n)
            current = (n, num, m.group(2).lstrip().startswith("~~"))
            continue
        if current and re.match(r"^\s{2,}", line):
            for tid in re.findall(r"`([^`\s]+::[^`]+)`", line):
                tests.append(tid)
                path, _, name = tid.partition("::")
                body = _read_text(root, path)
                if body is None:
                    problems.append(f"✗ {INVARIANTS_FILE}:{n}: {tid}: {path} does not exist")
                elif name not in body:
                    problems.append(f"✗ {INVARIANTS_FILE}:{n}: {tid}: {path} has no test "
                                    f"named {name}")
        elif line.strip() and not re.match(r"^\s", line):
            close()
            current, tests = None, []
    close()
    return problems


def check_integrity(root: Path, rules: list[Rule] | None = None) -> list[str]:
    rules = RULES if rules is None else rules
    files = tree_files(root)
    problems = []
    problems += check_links(root, files)
    problems += check_code_anchors(root, files)
    problems += check_doc_paths(root, files)
    problems += check_line_links(root, files)
    problems += check_section_refs(root, files)
    problems += [f"✗ {p}" for p in decisions_index.check(root)]
    problems += check_map(root, rules)
    problems += check_invariants(root)
    return problems


# --- main -------------------------------------------------------------------

def run(root: Path, base: str | None, verbose: bool = False,
        rules: list[Rule] | None = None) -> int:
    rules = RULES if rules is None else rules
    if os.environ.get("SKIP_DOCS_CHECK") == "1":
        if os.environ.get("CI"):
            print("docs-check: SKIP_DOCS_CHECK is ignored in CI; checking anyway")
        else:
            print("docs-check: skipped (SKIP_DOCS_CHECK=1); CI will still check this branch")
            return 0
    try:
        ref, mb = resolve_base(root, base)
    except BaseError as exc:
        print(f"docs-check: {exc}", file=sys.stderr)
        return 2

    changed = changed_paths(root, mb)
    new = new_paths(root, mb)
    reasons, failures = classify(root, mb, changed)
    sources = {p for p in changed if p not in reasons}
    failures += evaluate(changed, new, sources, rules)
    failures += check_integrity(root, rules)

    if verbose:
        print(f"docs-check: changed since {ref} ({mb[:12]}):")
        for p in sorted(changed):
            mark = reasons.get(p)
            if mark is None:
                ids = ",".join(r.id for r in owners(p, rules)) or "no rule"
                mark = ids
            print(f"  {mark:<9} {p}")

    if failures:
        for f in failures:
            print(f)
        print()
        print(f"docs-check: {len(changed)} changed files since {ref} ({mb[:12]}), "
              f"{len(failures)} failure{'s' if len(failures) != 1 else ''}")
        print(FOOTER)
        return 1
    print(f"docs-check: {len(changed)} changed files since {ref} ({mb[:12]}), "
          "each with the documentation it needs")
    return 0


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check that a branch changes the documentation its changes require.",
        epilog="Exit codes: 0 pass, 1 failures, 2 no base. SKIP_DOCS_CHECK=1 skips "
               "locally; it is ignored when CI is set.")
    parser.add_argument("--base", help="base ref (default: origin/main, else main)")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="list the changed files and how each was treated")
    args = parser.parse_args(argv)
    if root is None:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True)
        if top.returncode != 0:
            print("docs-check: not inside a git repository", file=sys.stderr)
            return 2
        root = Path(top.stdout.decode().strip())
    return run(root, args.base, args.verbose)


if __name__ == "__main__":
    sys.exit(main())
