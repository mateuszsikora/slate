---
name: create-pr
description: Open a pull request on Slate (mateuszsikora/slate), the ESP32-S3 dashboard panel firmware and editor, or rewrite the title and description of an existing one, following this repository's CONTRIBUTING.md. Use whenever the user asks to open, create or ship a PR, push work for review, or fix up a PR's title or description in this repository. Prefer it over generic PR or commit skills here.
allowed-tools: Read, Grep, Glob, Write, Bash(git status:*), Bash(git fetch:*), Bash(git log:*), Bash(git diff:*), Bash(git show:*), Bash(git rev-list:*), Bash(git rev-parse:*), Bash(git merge-base:*), Bash(git merge-tree:*), Bash(git branch --show-current), Bash(git branch -m:*), Bash(git switch -c:*), Bash(git ls-files:*), Bash(git ls-remote:*), Bash(git remote get-url:*), Bash(git add --:*), Bash(git commit -F:*), Bash(git commit --amend -F:*), Bash(git push -u origin:*), Bash(git config --get:*), Bash(gpgconf --kill gpg-agent), Bash(gh auth status:*), Bash(gh repo view:*), Bash(gh pr list:*), Bash(gh pr view:*), Bash(gh pr create:*), Bash(gh pr edit:*), Bash(gh issue list:*), Bash(gh issue view:*), Bash(gh label list:*), Bash(tools/editor/build.sh), Bash(tools/fonts/generate.sh), Bash(tools/tz/generate.sh), Bash(tools/flasher/build.sh:*), Bash(npm test), Bash(node --version), Bash(idf.py build), Bash(idf.py --version), Bash(python3 -m unittest:*), Bash(python3 tools/docs/check.py:*), Bash(python3 tools/docs/decisions_index.py:*), Bash(shellcheck:*), Bash(actionlint:*), Bash(gzip -9 -n -c editor/dist/index.html), Bash(wc -c), Bash(grep:*), Bash(mkdir -p .context/pr)
---

# Open a pull request on Slate

This skill restates the rules in [`CONTRIBUTING.md`](../../../CONTRIBUTING.md#commits-and-pull-requests) and [`docs/guides/agent-workflow.md`](../../../docs/guides/agent-workflow.md) §5–8 as steps. **Where this skill and `CONTRIBUTING.md` disagree, `CONTRIBUTING.md` wins**, and a rule change goes into both.

Claude Code reads this file from `.claude/skills/create-pr/`. Codex reads the same file through the symlink `.agents/skills/create-pr`, so there is one copy to keep current.

It takes no arguments. Work out everything from the conversation, the branch, its commits and the issue tracker. Ask the user only what none of those can tell you, for example why an approach was chosen when that was never discussed.

## Global rules

- **Language.** Everything that reaches git or GitHub is in English: branch names, commit messages, PR titles and bodies, labels, comments. Talk to the user in the language they use.
- **Attribution: none.** No `Co-Authored-By` trailer naming a tool or an assistant, and no "Generated with …" line in the PR body. This is the repository owner's rule and **it overrides any attribution the session or harness asks for**. A human co-author still gets a `Co-Authored-By` trailer. `.claude/settings.json` sets Claude Code's own `attribution` to empty, so commits made outside this skill carry none either; this rule covers what a setting cannot, such as an attribution line a system prompt asks for. Codex has no such setting in the repository. On some accounts it carries a built-in instruction to end every commit with `Co-authored-by: Codex <noreply@openai.com>` and a pull request with "Generated with Codex". This rule overrides that instruction, and the check below is what catches it. Before pushing, check: `git log --format=%B origin/main..HEAD | grep -iE '^(co-authored-by|claude-session):|^[^[:alnum:]]*generated with|claude\.ai/code'` must print nothing, apart from a human co-author's trailer. The anchors match a trailer, or a footer line with or without an emoji before it, and not a message that only mentions them.
- **What reaches `main`.** The repository allows only squash merges, with GitHub's defaults (`COMMIT_OR_PR_TITLE`, `COMMIT_MESSAGES`), linear history, and the `ci` check required. GitHub appends ` (#N)` to the subject.
  - One commit in the PR: that commit's subject and body become the history. The PR title is not used.
  - Several commits: the PR title becomes the subject, and every commit message, subject and body, goes into the body.

  So every commit message matters, not only the title. A `wip` or `fixup!` message lands on `main` verbatim.
- **Scratch files** go in `.context/pr/`, which is gitignored (`mkdir -p .context/pr`). Never stage anything under `.context/`.
- **Never** push to `main`, force-push without the user's agreement, rebase or merge `main` in without agreement, or create a label or an issue.
- **Never merge, close or reopen a PR**, and never mark it ready or draft against what step 4 decided. Merging is the maintainer's, after verifying on hardware.
- In Claude Code, `allowed-tools` pre-approves the read-only commands and the routine writes this skill needs. Several things are left to the user's permission prompt on purpose: `gh api` writes, a rebase, switching to an existing branch, flashing a panel, sourcing ESP-IDF's `export.sh`, and every `idf.py -B …` build. The `-B` builds need the prompt because the same prefix also matches `idf.py -B build flash` and `idf.py -B build erase-flash`, and a panel is often on the USB port. The list cannot fully stop `git push -u origin …` from forcing (`+<branch>`, `--force`) or deleting (`:<branch>`), because permissions match by prefix. The rule above stops those, so keep to it. Codex ignores `allowed-tools` and asks according to its own approval policy, so there the written rules are the only guard.

## 1. Preflight

Run as one batch:

```bash
gh auth status
gh repo view "$(git remote get-url origin)" --json nameWithOwner,defaultBranchRef,isFork,parent -q '{repo: .nameWithOwner, default: .defaultBranchRef.name, fork: .isFork, parent: .parent.nameWithOwner}'
git status --short --branch
git fetch origin --prune
git log --oneline origin/main..HEAD
git rev-list --left-right --count origin/main...HEAD    # behind <tab> ahead
git merge-tree --write-tree --name-only origin/main HEAD >/dev/null && echo "merge: clean" || echo "merge: CONFLICTS"
git diff --stat origin/main...HEAD
owner=$(git remote get-url origin | sed -E 's#^.*[:/]([^/]+)/[^/]+$#\1#')
gh pr list --repo mateuszsikora/slate --head "$(git branch --show-current)" --state all --json number,state,isDraft,title,url,headRefName,headRepositoryOwner -q ".[] | select(.headRepositoryOwner.login == \"$owner\")"
gh label list --repo mateuszsikora/slate --limit 100 --json name -q '.[].name'
```

Stop and tell the user when:

- `gh` is not authenticated;
- the repository is not `mateuszsikora/slate` and not a fork of it;
- there are no commits ahead and nothing uncommitted: there is nothing to propose.

**From a fork**, `origin/main` is the fork's `main`, which can lag behind or differ from the target's. A range against it would then include upstream commits that are not part of this change. Add the target once (`git remote add upstream https://github.com/mateuszsikora/slate.git`), `git fetch upstream`, and read every `origin/main` in this skill as `upstream/main`. `origin` stays the push destination. Every `gh` command here names `--repo mateuszsikora/slate`, because without it `gh` picks a repository from the remotes and can land on the fork. The PR lookup filters on `headRepositoryOwner` because `--head` matches a branch name from any fork. In step 9, pass `--repo mateuszsikora/slate --head <fork-owner>:<branch>`.

Then:

- **Behind with conflicts:** tell the user which files conflict and ask how to proceed. Never rebase or merge without agreement. Behind without conflicts needs nothing; squash merging handles it.
- **An open PR for this branch:** this run updates it. Push to it and rewrite its title and body (step 9). Do not open a second one.
- **A merged or closed PR for this branch:** warn that the branch is probably stale (`deleteBranchOnMerge` is on, so a merged branch usually no longer exists remotely), and ask before going on.

## 2. Gather context

- Read the full diff (`git diff origin/main...HEAD`, plus uncommitted changes) and every commit message (`git log --format='%H%n%B' origin/main..HEAD`).
- Go back over the conversation for the why: the problem, rejected alternatives with their reasons, measurements, panel logs, and anything the user ruled out of scope. These feed "What changed and why" and "How this was verified". Do not invent reasons that were never given; ask.
- **Find the issue yourself**, in this order:
  1. the number in the branch name (`fix/183-…`);
  2. `Closes #N` or `Refs #N` in the commits;
  3. the conversation;
  4. `gh issue list --repo mateuszsikora/slate --state open --search "<key terms from the change>"`, matched against what the diff does.

  Then `gh issue view N --repo mateuszsikora/slate --comments` and read every comment: decisions are made in the comments, and the latest maintainer comment overrides the body (`docs/guides/agent-workflow.md` §3).
- **Never invent an issue number, and never ask the user to create an issue.** If none fits, the PR says so in its opening line ("No issue behind this one — …", as #192 did).
- Note which "Done when" items of the issue this PR completes. All of them → `Closes #N`. Some → `Refs #N`, and the PR names what remains.
- If [`docs/DESIGN.md`](../../../docs/DESIGN.md) governs the change, note the section. A change to the device API (§4, ADR-4), the configuration shape or an ADR in [`docs/decisions/architecture.md`](../../../docs/decisions/architecture.md) needs an issue behind it. If there is none, flag it in "Left open".

## 3. Verify

Run what the change touches, from the repository root unless a command says otherwise. **Read the output, not only the exit code.** Never claim that something passes unless it was run in this session, and quote the command with its result.

| Change touches | Run | Look for |
|---|---|---|
| `editor/**` | `tools/editor/build.sh`, then `npm test` in `editor/` | No `tsc` errors; `vite build` writes `dist/index.html`; `# fail 0`. Bundle budget: `gzip -9 -n -c editor/dist/index.html \| wc -c` must be under 409600 (DESIGN.md §10). |
| `firmware/**` | Prerequisites first (see traps). `. "$HOME/esp/esp-idf/export.sh"`, then `idf.py --version` must say `v5.5.5`. Then in `firmware/`: `idf.py build` | No new warnings in touched files; the size line at the end. |
| `firmware/**`, release variant | `idf.py -B build-release -DSDKCONFIG=build-release/sdkconfig -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;../.github/sdkconfig.ci-release" build` | Same, `-Os`. |
| `firmware/**/idf_component.yml`, or any firmware build | `git status --porcelain firmware/dependencies.lock` after building | Empty. A rewritten lock must be committed; CI fails otherwise. |
| A component with a self-test (`SLATE_<X>_SELFTEST` in its `CMakeLists.txt`) | `idf.py -B build-selftest-<x> -DSDKCONFIG=build-selftest-<x>/sdkconfig -DSLATE_<X>_SELFTEST=1 build`, one directory per self-test; on a panel, the boot log | It compiles; on hardware, `selftest: 0 failure(s)` from that self-test alone. |
| `slate_brightness`, `slate_display`, `CONFIG_SLATE_BACKLIGHT_PWM` | `idf.py -B build-pwm -DSDKCONFIG=build-pwm/sdkconfig -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;../.github/sdkconfig.ci-pwm" build` | It compiles; neither shipped image contains this variant. |
| Firmware behaviour | If a panel is reachable and you have its token: back up its configuration, then `SLATE_TOKEN=… tools/ota/upload.sh <host> firmware/build/slate.bin` and read the logs and the screen. Restore the configuration and a non-selftest image afterwards. | What appeared on the screen or in the log. No panel → say so (step 4). |
| `tools/fonts/**` | `tools/fonts/generate.sh`, then a firmware build | It fails hard on an icon the pinned MDI release lacks. |
| `tools/tz/**` | `tools/tz/generate.sh`, then `npm test` in `editor/` | Both outputs are committed: `firmware/components/slate_time/slate_time_zones.inc` and `editor/src/generated/timezones.ts`. |
| `tools/direct/**` | `python3 -m unittest discover -s tools/direct -p 'test_*.py'` | `OK` and a test count above 0. |
| `tools/flasher/**`, `tools/ota/manifest.py`, `flasher/**`, `firmware/partitions.csv` | After the release build: `tools/flasher/build.sh 0.0.0-ci firmware/build-release` | The manifest offsets check passes; `flasher/dist/manifest.json` is written. |
| `*.sh` | `shellcheck <file>` | No findings in changed lines. |
| `.github/workflows/**` | `actionlint` | Clean. The real run is the PR's own CI. |
| Any change | `python3 tools/docs/check.py`, on the branch as it will be pushed, rebased on or merged with the current `main` | `docs-check: … each with the documentation it needs`. Otherwise update each document it names, per `AGENTS.md`, "Documentation contract", and run it again. |
| `tools/docs/**` | `python3 -m unittest discover -s tools/docs -p 'test_*.py'` | `OK`. |
| Markdown | The documentation check covers links, anchors and paths. `grep -rn` for other places that state what you changed | No older text left contradicting the new one (the #194 lesson). |
| A new library, font or seeded asset in the firmware image | Check `THIRD_PARTY_NOTICES.md` and `LICENSES/` | An entry plus the licence text, in this PR. |
| A spike (`spike:`) | `docs/spikes/s<n>.md` | The written answer with measured numbers. |

Traps specific to this repository:

- **A clean checkout cannot build the firmware.** The fonts (`firmware/components/slate_theme/assets/`) and the editor bundle (`editor/dist/index.html`) are generated and gitignored. If either is missing, run `tools/fonts/generate.sh` and `tools/editor/build.sh` first; the firmware build stops and names the script.
- **`idf.py` is not on `PATH`** until `export.sh` is sourced. `command not found` means the check was not run; it does not mean the check passed.
- **A stale `firmware/sdkconfig`** makes a `sdkconfig.defaults` change silently do nothing, because ESP-IDF reads the defaults only when no `sdkconfig` exists. Delete `firmware/sdkconfig` (gitignored) and rebuild.
- **`-DSLATE_<X>_SELFTEST=` with an empty value does not turn a self-test off.** Components test `if(DEFINED …)`, the CMake cache keeps the definition, and the "production" image goes on running tests at every boot. The same cache makes self-tests pile up: building `ONKYO` and then `TUYA` in one directory gives an image with both, and its `0 failure(s)` no longer speaks for one component. Build each self-test in its own `build-selftest-<x>/`, never in `build/`. To check: `grep SELFTEST firmware/build/CMakeCache.txt`.
- **CI compiles only 12 of the 18 self-tests.** `ONKYO`, `SHELLY`, `TUYA`, `STORE`, `TIME` and `OTA_ROLLBACK` are in no CI build. If the change touches one of those components, compile its self-test locally.
- **`npm run check` is only the type-check half.** It passes on a change that breaks the bundle or exceeds the 400 KB budget, and the budget is enforced only by the firmware build (`firmware/cmake/gzip.cmake`).
- **`npm test` needs Node 24** (`node --version`). The tests are TypeScript run by `node --test`.
- **Green CI is not verification of firmware behaviour.** It proves the image links.
- **Redact** SSIDs, addresses, tokens and Home Assistant hosts from logs you paste into the PR. Say that the addresses are examples.

## 4. Ready or draft

The PR is **incomplete** when any of these hold:

- a check from step 3 that the change needs failed, or was not run (for example, no ESP-IDF on this machine for a firmware change);
- the diff adds `TODO`, `FIXME`, a skipped test, or a stub that the change relies on;
- a commit is `wip`, `fixup!`, `squash!` or similar, and cannot be reworded (step 6);
- `Closes #N` is on an issue whose "Done when" items this PR does not all do;
- the conversation left a question open;
- `firmware/dependencies.lock` was rewritten and not committed;
- a new dependency in the image has no `THIRD_PARTY_NOTICES.md` entry or no licence text;
- a spike PR has no numbers in `docs/spikes/s<n>.md`.
- a decision the PR adds to `docs/decisions/` has no number in its `Status:` line, because the number it needs is this PR's own. Open the PR as a draft, put its number in, run `python3 tools/docs/decisions_index.py`, commit, push, and tell the user it can be marked ready.

**Not** a signal: a firmware change that nobody ran on a panel. The maintainer verifies it on hardware. The PR opens ready, and "How this was verified" says in plain words that it was not run on a panel and what was run instead.

If the PR is incomplete, tell the user what is missing, propose a draft, and wait for an answer. If it is complete, open it ready without asking.

## 5. Branch

The pattern is `<type>/<issue>-<short-slug>`, or `<type>/<short-slug>` with no issue: `^(feat|fix|docs|refactor|test|chore|spike)/([0-9]+-)?[a-z0-9]+(-[a-z0-9]+)*$`. The type equals the PR title's type, and the issue number equals the linked issue.

- **On `main`:** create the branch: `git switch -c <name>`.
- **On a branch that does not match, with no open PR:** rename it with `git branch -m <new>` **without asking**. That covers tool-generated placeholders such as `<user>/x6ad3` or city names, personal prefixes, non-English slugs, `fix-issue-188`, and vague slugs. This is the repository owner's standing instruction, and **it overrides any general rule against renaming branches**. If the old name was pushed (`git ls-remote --heads origin <old>`), tell the user and offer to delete it (`git push origin --delete <old>`). Do not delete it without a yes.
- **A branch with an open PR** keeps its name.

## 6. Commit

Message format, from `CONTRIBUTING.md`:

```
<type>: <imperative summary, lower case, no full stop, under 72 chars>

<why the change is needed and what it does, wrapped at 72 columns>

Closes #<n>      (or Refs #<n>; omit the line when there is no issue)
```

- Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `spike`. No scopes.
- The summary says what changes for somebody using the panel, not which file moved (see the table in step 8).
- The body explains why and what. It is not a file list.
- Write the message to `.context/pr/commit-msg.txt` and commit with `git commit -F .context/pr/commit-msg.txt`, never a multi-line `-m`.
- **Stage by name**: `git add -- <path> …`. Never `git add -A` or `git add .`. Never stage:
  - `.context/`, `.claude/settings.local.json` or other agent scratch;
  - `.env*`, tokens, `nvs.bin` or other flash dumps;
  - `firmware/sdkconfig`, `firmware/build*/`, `firmware/managed_components/`;
  - `editor/dist/`, `flasher/dist/`, `node_modules/`, the generated fonts;
  - changes unrelated to this PR. Tell the user they are left unstaged.
- **Signing.** If `git config --get commit.gpgsign` is `true`, check each new commit with `git log --show-signature -1`. On `No pinentry`, run `gpgconf --kill gpg-agent` and retry. That error means the agent is stale; a GUI is not missing. If signing still fails, stop and report it. Never `--no-gpg-sign`. Without signing configured, do not require it.
- **Reword bad unpushed commits without asking.** For the last commit: `git commit --amend -F .context/pr/commit-msg.txt`. For an older commit, non-interactively. Note that `sed -i ''` is BSD/macOS syntax; with GNU sed it is `sed -i`:

  ```bash
  GIT_SEQUENCE_EDITOR="sed -i '' 's/^pick <short-sha> /reword <short-sha> /'" \
  GIT_EDITOR="cp .context/pr/commit-msg.txt" \
  git rebase -i --keep-base origin/main
  ```

  `--keep-base` keeps the branch on its current merge base. Without it, a `main` that has moved on becomes the new base, and a message-only reword changes the tree that step 3 verified. Reword one commit per rebase: one `GIT_EDITOR` file serves every `reword` in the run. Ask first if `git log --merges origin/main..HEAD` shows a merge commit in range.
- **Pushed commits** are rewritten only with the user's agreement, followed by `--force-with-lease`. Without agreement, leave them and say in "Left open" what the squash message needs fixed before merge.

## 7. Push

If anything changed since step 3, run `python3 tools/docs/check.py` again first; push only when it passes, or when the PR opens as a draft that says it does not.

```bash
git push -u origin <branch>
```

Never force without agreement; with agreement, use `--force-with-lease`. Never push to `main`; branch protection rejects it anyway.

## 8. Title and description

**Title:** `<type>: <summary>`, imperative, lower case after the colon, no full stop, under 72 characters. It says what changes for the panel or its user. **On a one-commit branch the title equals the commit subject.** On a multi-commit branch it summarises the whole.

| Avoid | Prefer |
|---|---|
| `fix: update slate_brightness.c` | `fix: light the first frame at the level the schedule last applied` |
| `feat: add onkyo component` | `feat: drive an Onkyo receiver from the panel, over a socket it listens on` |
| `fix: setup AP changes` | `fix: keep the setup page reachable while the station retries` |
| `docs: update CONFIGURATION.md` | `docs: stop recommending the tile size the last commit ruled out` |
| `chore: gitignore fixes` | `chore: ignore build output wherever a build leaves it` |

**Body:** fill [`.github/PULL_REQUEST_TEMPLATE.md`](../../../.github/PULL_REQUEST_TEMPLATE.md) in this shape:

```markdown
<Opening paragraph(s): the outcome first, meaning what the panel or its user gets that it did not before, then the problem it solves. For a multi-commit PR, one line on what the commits are.>

Closes #<n>      (or Refs #<n> and what remains; or "No issue behind this one — <why>.")

## What changed and why

<Changes grouped by meaning, not a list of files. For several commits, a ### subsection per commit with its short SHA, as #192 does. Copy #192's shape, not its hard-wrapped lines, which predate the no-wrapping rule.>

<Decisions: **the choice in bold**, then the alternative that was rejected and why. Name the DESIGN.md section that governs the change.>

## How this was verified

<The exact commands from step 3 and what they printed: test counts, sizes, `selftest: 0 failure(s)`, log excerpts in fenced blocks. Then, plainly, what was not verified. "Not run on a panel" belongs here when it is true.>

## Documentation

<The template's checkboxes, ticked only where true: the documentation check passed (quote its last line), the documents that now say what is true and what each gained, removed behaviour removed from them, or why no behaviour changed. Delete the lines that do not apply.>

## Left open

<For a draft: what is missing, first. Then out-of-scope work with its issue number, follow-ups, deviations from DESIGN.md, and anything a reviewer should check rather than trust. "Nothing." is a fine answer.>
```

- Delete the template's HTML comments. Delete a heading only if it genuinely does not apply, and say why, as the template asks. "Left open" always applies: "Nothing." is its answer when there is nothing.
- Write what can be checked: SHAs, versions, counts, sizes, durations, exact messages in code spans.
- Use plain words. No "comprehensive", "robust", "seamless", "enhance", "leverage", and no emoji.
- **No line breaks inside a paragraph.** GitHub wraps it.
- Scale the length to the change. A one-line docs fix gets a few sentences, not the full apparatus.
- Contracts this repository adds, when they apply:
  - a new dependency in the image → say that the `THIRD_PARTY_NOTICES.md` entry and the licence are included;
  - a rewritten `dependencies.lock` → say that it is committed and why it changed;
  - a spike → link `docs/spikes/s<n>.md` and give its numbers.

**Pre-submit checklist.** Go through all of it before step 9:

- [ ] The title is `<type>: <summary>`, under 72 characters, and its type matches the branch.
- [ ] One commit: the title equals that commit's subject.
- [ ] Every commit in range follows step 6: format, imperative mood, body wrapped at 72, why rather than what, `Closes`/`Refs` last.
- [ ] Someone who never saw this conversation understands the PR.
- [ ] Every verification claim was run in this session, and what was not run is stated.
- [ ] `python3 tools/docs/check.py` passed on the branch as pushed, and the Documentation section names the documents that changed.
- [ ] `Closes` only if the issue is fully done; otherwise `Refs`. No invented issue.
- [ ] Applicable contracts are met: notices and licence, lock committed, spike numbers.
- [ ] No `Co-Authored-By` naming a tool, and no "Generated with" line, in the commits or the body.
- [ ] No secrets, real SSIDs, addresses or tokens in the diff or in pasted logs.
- [ ] Everything that goes to GitHub is in English.

## 9. Create or update

Write the title and body to files and pass them as files:

```bash
# .context/pr/title.txt and .context/pr/body.md written with the Write tool
gh pr create --repo mateuszsikora/slate --base main --head <branch> \
  --title "$(cat .context/pr/title.txt)" --body-file .context/pr/body.md \
  [--draft] --label <label> [--label <label> …]
```

Labels add up. Use only labels that `gh label list` shows, and never create one.

| Diff touches, or title type | Label |
|---|---|
| `firmware/` | `firmware` |
| `firmware/components/slate_{ui,config,theme}/` | `ui-runtime` |
| `firmware/components/slate_ha/` | `ha` |
| `firmware/components/slate_{ota,update,coredump}/`, `tools/ota/`, `tools/coredump/` | `ota` |
| `firmware/components/slate_{api,ws,config_api,control_api}/`, `docs/API.md` | `api` |
| `editor/`, `tools/editor/` | `editor` |
| `docs/`, Markdown at the root | `docs` |
| `.github/workflows/`, `.github/dependabot.yml` | `ci` |
| `fix` | `bug` |
| `feat` | `enhancement` |
| `spike` | `spike` |

Never put these on a PR: `dependencies` and `javascript` (Dependabot's), `in-progress` and `decision` (issues), `documentation` (it duplicates `docs`).

**Existing PR:**

```bash
gh pr edit <N> --repo mateuszsikora/slate --title "$(cat .context/pr/title.txt)" --body-file .context/pr/body.md --add-label <label>
```

If `gh pr edit` fails with "Projects (classic) is being deprecated", use the API:

```bash
gh api -X PATCH repos/mateuszsikora/slate/pulls/<N> -f title="$(cat .context/pr/title.txt)" -F body=@.context/pr/body.md
gh api -X POST repos/mateuszsikora/slate/issues/<N>/labels -f 'labels[]=<label>'
```

Do not change a ready PR to a draft, or the reverse, without telling the user.

**A `Refs` PR on a claimed issue.** If the PR says `Refs #N` and the issue carries `in-progress` for this work, release the claim: `gh issue edit N --repo mateuszsikora/slate --remove-label in-progress --remove-assignee @me`. Then comment on the issue with the PR link and what remains. The issue stays open after the merge, so nobody else would ever remove the label or the assignment, and either one keeps agents off the issue. While the PR is open, it keeps other agents off the issue (`docs/guides/agent-workflow.md` §2). A `Closes` PR needs nothing: the issue closes on merge.

## 10. Report

Answer in the user's language:

- the PR URL;
- whether it is a draft, and why;
- the branch name, and whether it was renamed (and from what), with any offer to delete the old remote branch;
- the title;
- the linked issue with `Closes` or `Refs`, or the fact that no issue fit;
- the labels;
- what was verified, with the commands, and what was not, panel included.

If the PR's branch is not the one checked out, check it out (`git switch <branch>`) so the IDE or Conductor shows the PR.
