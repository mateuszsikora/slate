# Documentation

How Slate keeps its documentation current, and why the check that enforces it works the way it does. What the check does is in the [documentation guide](../guides/documentation.md); this file says what was rejected on the way.

## Documentation is written by hand, and only the decisions index is generated

Status: decided (this pull request)

Every feature has a user document and a technical document, written by whoever changes the feature, in the same pull request. The check makes sure the right document changed; review makes sure what it says is true.

**Rejected:** documentation generated from the code, such as reference pages from comments or types, because it can only restate what the code already says. What a user sees, why a module is shaped the way it is, and what fails and how are exactly what the code does not hold.

## The check uses the Python standard library only

Status: decided (this pull request)

`tools/docs/check.py` and `tools/docs/decisions_index.py` run with the system's `python3` and nothing installed, on a contributor's machine and in CI alike. They read Markdown with a few regular expressions for links, headings and fences, and git through its command line.

**Rejected:** a Markdown parser or a YAML library, because either needs a virtual environment or an install step before the check can run, for a job a few regular expressions do. **Rejected:** a Makefile target as the entry point, because the repository has no Makefile, and `python3 tools/docs/check.py` is as short as `make docs-check`.

## The ownership map lives in the script, and the table must match it

Status: decided (this pull request)

`RULES` in `check.py` is the map. The table in [`features/README.md`](../features/README.md#ownership-map) is the same map for people to read, and the check fails when the two differ. `AGENTS.md` restates it once more as a table, which nothing checks; the rule for the check itself (C5) is what keeps it in step.

**Rejected:** the Markdown table as the source, read by the script, because a regular expression in a table cell needs `|` escaped, and a typo there would silently change what the check enforces. **Rejected:** a separate YAML or JSON map, because it is one more file to keep in step and YAML needs a library.

## A directory is owned whole, minus its exceptions

Status: decided (this pull request)

A rule matches a whole directory and carves out the parts another rule owns: F14 owns `editor/` except the Home Assistant, update and generated files that F4, F12 and F11 own. A new file in the directory is then owned from its first line. Files are named one by one only where a directory really has several owners, such as `.github/`.

**Rejected:** listing the files each rule owns, because a new file would then match no rule until somebody remembered to add it, and nothing would notice.

## A path no rule owns needs a new feature document

Status: decided (this pull request)

Under `firmware/`, `editor/`, `flasher/` and `tools/`, a changed path that no other rule owns (F0) needs a feature document added on the branch. A document moved with `git mv` is not new.

**Rejected:** accepting an edit to any existing feature document, because a blank line would satisfy it and the new code would stay undocumented.

## Test files, lock files and pure version bumps need no documentation

Status: decided (this pull request)

These are set aside on the source side before any rule runs. A test describes behaviour rather than changing it. A lock file follows its manifest, which has its own rule. A bump whose only change is a version, of an Action or of an npm dependency, changes nothing a document says.

A version the documentation names is not a pure bump: ESP-IDF and Node in the workflows, every `idf_component.yml`, React, React-DOM and ESP Web Tools. `THIRD_PARTY_NOTICES.md` and the guides state those versions, so a bump has to edit them too. If the bump filter fails, the check fails.

**Rejected:** filtering every version-only change, because the notices would then go stale on the next Dependabot pull request. **Rejected:** a filter that passes when it cannot read the diff, because an error would then let any change through.

## Firmware self-tests stay inline, and the check reads their conditionals

Status: decided (this pull request)

The firmware self-tests are compiled into the files they test, inside `#ifdef SLATE_<X>_SELFTEST`, because they test `static` functions. The check sets aside a change only when it lies wholly inside the branch that compiles with the self-test on, and counts any condition it cannot be sure of as production code.

**Rejected:** moving the self-tests into separate files so a file-name pattern could see them, because they are about 7,200 lines in 40 files and they test `static` functions: every one of those functions would have to lose `static` or gain a test-only header, and the image would change shape to suit the check.

## Agents read the contract from AGENTS.md alone

Status: decided (this pull request)

`AGENTS.md` carries the contract and its "You changed → You must also update" table, and `CLAUDE.md` is a symlink to it, so Claude Code, Codex and any other agent read one file. It stays short and links into `docs/` for the reasoning.

**Rejected:** a path-scoped rule file for Claude Code (`.claude/rules/` with `paths:`) that restates the table when a source file is edited, because it would be a third copy of the map that nothing checks, read by one agent only, while `tools/docs/check.py` already names the document a change needs.

## The check runs in CI, not as a git hook

Status: decided (this pull request)

The check looks at the whole branch against its base, so a branch is judged as the pull request will be.

**Rejected:** a pre-commit hook, because it would block a code-only commit whose documentation comes in the next commit of the same pull request.

## The check runs on pull requests and on pushes to main

Status: decided (this pull request)

On a pull request the job compares the branch with its base. On a push to `main` the branch is `main`, so no path has changed and only the integrity checks run. Those are what two pull requests can break together while each passes alone: both take the same invariant number, or one renames a heading the other links to. `main` does not require a branch to be up to date before it merges, so both land, and without the run on the push the breakage would surface in the next, unrelated pull request, failing for an author who did not cause it. The run on the push turns `ci` red on the merge that broke the tree.

**Rejected:** pull requests only, for the reason above. **Rejected:** requiring branches to be up to date before merging, because every pull request would then need an update and a fresh CI run, firmware builds included, whenever anything else merged first.

## The check is required through the ci gate

Status: decided (this pull request)

The documentation job is one of the jobs the `ci` gate waits on, and `ci` is the only required check on `main`. A failed documentation job fails the gate.

**Rejected:** making the job a required check of its own, because `main` requires the gate and nothing else, so that renaming a job never blocks every merge until the branch protection is edited ([development guide](../guides/development.md#ci)). Inside the gate the job is just as required.

## SKIP_DOCS_CHECK works locally and never in CI

Status: decided (this pull request)

`SKIP_DOCS_CHECK=1` lets work in progress run other tools without the check failing. When `CI` is set, the check ignores it and says so.

**Rejected:** honouring it in CI, because it would then switch the contract off for any pull request that sets it.

## The decisions index is generated

Status: decided (this pull request)

`docs/decisions/README.md` is written by `tools/docs/decisions_index.py`, and the check fails when it is stale.

**Rejected:** a hand-kept index, because it goes stale, and a stale index answers "no such decision" for one that exists, which is worse than having no index.

## Paths to documents are checked everywhere but in history

Status: decided (this pull request)

Code comments, Kconfig help and workflows name documents by repository path, and a document that moves would otherwise leave those paths behind. So every `docs/<file>.md` named in the tree must exist, in a link or in plain text. The decisions and the records are exempt for plain text, because they are history: a decision names what it rejected or replaced, and a record names what existed when it was measured. Their links are still checked.

**Rejected:** checking only Markdown links, because the paths in code comments are the ones nobody would find. **Rejected:** checking history as well, because every move would then mean rewriting records that are not rewritten.

## Nothing points into a document by line number

Status: decided (this pull request)

References to a document use its heading anchors. The check fails on `file.md:12` and `#L12`.

**Rejected:** line numbers, because they move with every edit above them, and a reference that points at the wrong line looks as good as one that points at the right one.
