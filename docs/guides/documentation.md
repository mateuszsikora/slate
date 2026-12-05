# Documentation

For anyone, person or agent, who changes Slate and therefore its documentation. It says how to write each kind of document and how the check that enforces the contract works, including what it cannot catch. Where each kind lives is in [`docs/README.md`](../README.md).

**The contract:** every change that alters behaviour updates the document that owns that behaviour, in the same pull request. Removing behaviour removes its documentation. The [ownership map](../features/README.md#ownership-map) says which document owns which code, and `tools/docs/check.py` fails a pull request that changes the code and not the document. Documentation is written by hand; nothing generates it except the decisions index.

## Writing each kind

### Feature documents

Two per feature, in `docs/features/`, listed in [its README](../features/README.md).

**`<feature>-user.md`** is what a user can do and what they see. A reader who never opens the code can use the feature from this document alone, so it carries no implementation detail. In this order:

1. A title, and one paragraph on what the feature is for, in the user's terms.
2. `## <Task the user does>`, one section per task: the steps, the commands, the options with their defaults.
3. `## <States or outcomes>`: what the user sees in each case, with every message quoted verbatim in a code span.
4. `## See also`.

**`<feature>-technical.md`** is how the feature works, for whoever changes it. These sections in this order, leaving out any that do not apply:

1. **Data flow**: what happens, with the real module, function and type names.
2. **Schema**: formats, field by field.
3. **Interfaces**: CLI, public functions, routes, arguments, defaults.
4. **Configuration**: every Kconfig option, build flag, environment variable and setting, its default and who reads it.
5. **Failure modes**: every error message and exit code, verbatim, with its cause.
6. **Tests**: which test files and self-tests cover what, and what is not covered.
7. **See also**.

### Specifications

A wire or file format has a specification at the top of `docs/`, and it carries a version: [`API.md`](../API.md) is the device API, contract v1, served under `/api/v1/`; [`CONFIGURATION.md`](../CONFIGURATION.md) is the dashboard document, whose `schema` field is 1. **A change to a format bumps its version.** [DESIGN.md §3.4](../DESIGN.md#34-migration) says what a panel does with a configuration of another schema.

### Guides

`docs/guides/` holds how-tos: [development](development.md), [testing](testing.md), this one, [setting up a panel with a coding agent](agent-setup.md), [working the backlog as an agent](agent-workflow.md) and [the backlight modification](backlight-dimming.md). A guide follows no template beyond a title and an opening paragraph that says who it is for.

### Invariants

[`docs/invariants.md`](../invariants.md) holds numbered domain rules, each enforced by a test it names:

```markdown
- **7.** A capability the resource does not have never reaches the adapter.
  - `firmware/components/slate_action/slate_action.c::refused capability never reaches adapter`
```

- The number is bold text, not an ordered-list marker, because GitHub renumbers ordered lists. Any other list form fails the check rather than going uncounted.
- A test id is `path::name`. For a host test the name is the test function or the `test('…')` title; for a firmware self-test it is the description its `CHECK(…, "…")` logs. The check fails when the file does not exist or does not contain the name.
- **A number is never reused.** A rule that stops holding stays, struck through with the reason: `- **4.** ~~A thing is blue.~~ Not since #N, which made it green.` Old references keep their meaning.
- A rule that no test enforces is not an invariant; write it in the feature's technical document instead.

Two pull requests that each take the next free number pass alone, and `main` does not require a branch to be up to date before it merges, so both can land. The check's run on the push to `main` then fails on the duplicate and shows which merge brought it; the second pull request's author fixes it on `main` with the next free number. A pull request opened or updated after the first one merged fails on its own.

### Decisions

`docs/decisions/<domain>.md` records why things are the way they are: the alternatives that were rejected and the scope that was postponed. Read the index, `docs/decisions/README.md`, before deciding anything; the question may be settled.

```markdown
## The check runs in CI, not as a hook

Status: decided (#N)

One or two paragraphs of reasoning.

**Rejected:** a pre-commit hook, because it would block a code-only commit whose documentation comes in the next commit of the same pull request.
```

- The heading states what was decided, not the question.
- The first line under it is `Status: decided|postponed|superseded (#N)`, where `#N` is the pull request or issue that decided it; text may follow the number. The check fails without a number. A decision recorded in its own pull request gets that pull request's number, which exists only once it is open: open it as a draft, put the number in, regenerate the index and push.
- A superseded decision links its replacement by heading anchor, never by line number.
- A decision may name a path that no longer exists, in plain text: what was rejected or replaced often does not. A link from it must still resolve.

`python3 tools/docs/decisions_index.py` regenerates the index; commit it with the decision. A new domain file needs an entry in `DOMAINS` in that script, or the check fails.

### Records

[`docs/spikes/`](../spikes/s1.md) and [`m1-exit-test.md`](../m1-exit-test.md) record what was measured and when. They are not rewritten as the code changes; a later measurement is a new record. A record may therefore name a path that has since moved or gone, in plain text; a link from it must still resolve.

## Style

- Write what is true now. No roadmap: plans belong in issues.
- Use real paths, real names, real defaults. Quote messages and command output verbatim.
- Refer to code by path and symbol, never by line number, because lines move.
- Write `TODO(owner): <what is unknown>` instead of guessing.
- Every fact lives in one document. Link to it; do not restate it. The root README is an entry point that links into `docs/`.
- Use plain, precise words and measured claims with their numbers. No "comprehensive", "robust" or "seamless".

## How the check works

```bash
python3 tools/docs/check.py [--base REF] [-v]
```

Run it before you finish. It exits 0 when every changed path has the documentation it needs and the tree is intact, 1 with every failure printed, and 2 when it cannot find a base. `-v` lists the changed files and how each was treated.

**What changed** is everything since the merge base of `HEAD` and the base (`--base`, else `origin/main`, else `main`; never another branch): the commits, staged and unstaged changes, and untracked files git does not ignore. A rename counts as a deletion and an addition, so moving or deleting an owned file needs its documentation too.

**Set aside first**, on the source side only:

- test files, including `test_*.py` nested under `test/` or `tests/`; firmware test helpers, fixtures, dependency pins and board/pytest configuration are owned by F15 and still require their feature documentation;
- changes wholly inside the test code of a firmware `.c` or `.h` file: the branch of an `#if` on `SLATE_<X>_SELFTEST` that compiles only with the self-test on. The self-tests are compiled into the files they test because they test `static` functions, so the check reads the conditionals instead of the file name. It follows `#else`, `#ifndef` and nesting. A condition it cannot be sure of (`||`, `#elif`, a negation joined to other terms) counts as production. Adding or deleting a whole self-test block is test-only; adding or removing the `#ifdef` and `#endif` around lines that stay is not, because it moves code between the test and the image;
- lock files;
- pure version bumps: every added and removed line is a version line and the lines without the version are the same. That covers `uses:` in the workflows and npm dependencies, **except the pins the documentation names**: ESP-IDF and Node in the workflows, every `idf_component.yml`, React and ESP Web Tools, whose versions `THIRD_PARTY_NOTICES.md` or the guides state. If the filter itself fails, the check fails.

**Then the rules**: each rule of the [ownership map](../features/README.md#ownership-map) whose source a changed path matches needs a changed path matching its documentation. The failure names the document to update and the rule id.

**Integrity checks** run on the whole tree every time, whatever changed:

- every relative Markdown link points to a file that exists and, for a Markdown file, to a heading that exists, using GitHub's anchors; fenced and inline code are skipped;
- every `docs/<file>.md` named anywhere, in a link or in plain text such as a code comment or Kconfig help, exists, so a document cannot move and leave its old path behind. The decisions and the records are exempt, because they are history (`HISTORY` in the script). A GitHub URL counts when it points into this repository; another repository's `docs/` is not checked;
- every `docs/<file>.md#<anchor>` in code names a heading that exists;
- nothing points into a Markdown file by line number (`file.md:12`, `#L12`);
- every `DESIGN.md §N` names a numbered heading of `DESIGN.md`. In code, a bare `§N` counts as one too, unless an RFC is named within five lines above it;
- every `ADR-N` names an `ADR-N` heading in `DESIGN.md` or `docs/decisions/`;
- the decisions index is current;
- the ownership-map table matches `RULES`;
- `docs/invariants.md` items have the required form, unique numbers, and tests that exist.

**`SKIP_DOCS_CHECK=1`** skips it on your machine, for work in progress. CI ignores it and says so.

**It runs in CI, on pull requests and on pushes to `main`.** The job checks out the full history, because a shallow clone has no merge base. On a push to `main` nothing has changed against `main` itself, so only the integrity checks have anything to say: they catch two pull requests that each passed alone and broke the tree together. It is not a git hook: the check looks at the whole branch, and a hook would block a code-only commit whose documentation arrives in the next commit of the same pull request.

### Changing the map

`RULES` in `tools/docs/check.py` is the map. Change it there, then make the table in `docs/features/README.md` match; this prints the table as the check expects it:

```bash
python3 -c 'import sys; sys.path.insert(0, "tools/docs"); import check; print(check.render_map_table(check.RULES), end="")'
```

Restate the change in the "You changed → You must also update" table of `AGENTS.md`, which nothing checks. A change to the check script itself has to update this guide or `AGENTS.md` (rule C5).

## Known limits

- **It proves coverage, not correctness.** It knows that a document changed, not that what the document says is true. Review checks that.
- **It cannot tell a refactor from a behaviour change.** A change that alters nothing a user or a technical document could notice still trips its rule. Usually a technical document names the function or file that moved, and that is the edit.
- **By-name parts of the map** own only what they name. A new Home Assistant or update file in `editor/src/` belongs to the editor until somebody adds it to the right rule, and a new file under `.github/` outside what C1 lists matches no rule at all.
- **The catch-all cannot tell whether the new document describes the path that changed.**
- **A file with several owners passes with any owner's document,** right or wrong.
- **A self-test flag can bypass C6.** C6 sends a change to `firmware/main/CMakeLists.txt` to the testing guide, but a component may define its flag in its own `CMakeLists.txt`, as `slate_setup` does; that change matches only the component's rule, and the testing guide's list of flags can go stale. Extending C6 to every component's `CMakeLists.txt` would not help, because of the previous point.
- **The bare `§N` rule is a heuristic, wrong both ways.** A section of a document other than `DESIGN.md` or an RFC, cited by bare number in code, reads as a `DESIGN.md` section. And a real `DESIGN.md` section cited within five lines below a mention of an RFC is not checked at all.
- **History keeps old paths.** A decision or a record that names a document in plain text still names the old path after the document moves, and nothing flags it; only its links are checked.
- **It does not compare versions with what they describe.** It makes a pinned dependency's bump touch `THIRD_PARTY_NOTICES.md`; it does not read the version there.
- **Agent tooling restates normative files and can go stale silently.** `AGENTS.md`, `.claude/skills/create-pr/SKILL.md` and any path-scoped rules repeat parts of this guide and of `CONTRIBUTING.md`; nothing compares them. Where they disagree, this guide and `CONTRIBUTING.md` win.
