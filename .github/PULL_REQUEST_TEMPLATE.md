<!--
The sections below are what CONTRIBUTING.md asks a pull request to carry —
docs/guides/agent-workflow.md §8 is the same list for an agent working the backlog.
Delete the comments as you fill them in; delete a heading only if it genuinely
does not apply, and say why rather than leaving it blank.
-->

Closes #

## What changed and why

<!--
In prose. The diff shows what moved; this says what problem it solves and which
approach was taken over which alternative. If docs/DESIGN.md governs the change,
name the section.
-->

## How this was verified

<!--
The commands actually run and what was observed — not what should happen.

A successful build is not verification of firmware behaviour. CI compiles every
pull request, and a green check means the image links, not that the panel does
anything. If the change touches the firmware, flash a panel and say what
appeared on the screen.

If you could not test on hardware, write that here in plain words instead of
leaving the section thin. An unverified change is reviewable; an unverified
change described as working is not.
-->

## Documentation

<!--
Every change that alters behaviour updates the document that owns it, in this
pull request: AGENTS.md, "Documentation contract", says which. Tick what holds
and fill in the blanks; delete the lines that do not apply.
-->

- [ ] `python3 tools/docs/check.py` passes on this branch, rebased on or merged with the current `main`
- [ ] The documents this changes say what is now true: …
- [ ] Removed behaviour is removed from the documentation too
- [ ] No behaviour changes, so no documentation: …

## Left open

<!--
Anything deliberately not done, any deviation from docs/DESIGN.md, and anything a
reviewer should sanity-check rather than take on trust. "Nothing" is a fine
answer.
-->
