# Strict PR templates: approaches and linter architecture

This document answers two questions: what options exist for making PR authors
fill in the description, and why the implementation in this repository is
built the way it is.

## 1. What GitHub does and does not do natively

A PR template is a plain markdown file (`.github/pull_request_template.md`, or
several templates under `.github/PULL_REQUEST_TEMPLATE/`). GitHub pre-fills the
description field with it when a pull request is created. That is the end of
the feature set:

- required fields cannot be declared;
- field types (text, dropdown, checkbox) cannot be defined;
- a pull request with an empty or overwritten description cannot be rejected;
- the template has no effect on merge.

Issue forms (`.github/ISSUE_TEMPLATE/*.yml`) provide `validations.required`,
dropdowns, checkboxes and other fields, but they do not apply to pull requests.
GitHub's documentation states it directly: "Issue forms are not supported for
pull requests. You can create pull request templates in your repositories for
collaborators to use."

The only path is an external check of the PR body. At a minimum that is a
status check which fails until the description matches the rules.

## 2. Requirements for the linter

Strict-template practice suggests the following requirements:

1. Required sections that survive heading renames.
2. Size checks: not "ok", not an empty comment, not a copy of the template.
3. Checklist semantics: minimum items, "exactly one", "all ticked".
4. Required issue references and no placeholders.
5. Re-run when the description is edited, without a new commit.
6. One updated comment instead of a stream of messages.
7. A way to observe first and enforce later.
8. Safety for pull requests from forks.
9. Protection against template/config drift.
10. Predictability: the same input produces the same verdict.

Items 1–3 and 8–10 are the reason the core is deterministic rules rather than
an LLM.

## 3. Existing solutions

### 3.1. roryq/checkmate

A GitHub Action written in Go/JS, an "automated checklist inspector". A
`<!--Checkmate-->` marker is placed above a checklist block, and validation
fails until every item is ticked. It supports
`<!--Checkmate select=1-->` for single-choice lists, automatic checklists
based on changed files (the action writes a comment and validates it), and job
summaries. The examples use `edited, opened, reopened` triggers.

Strengths: a narrow problem solved carefully, minimal setup, single-choice
semantics. Limitations: only checklists are checked. There are no required
text sections, minimum length, template comparison or arbitrary regex rules.

### 3.2. @elsikora/prlint

An npm CLI with deterministic rules: presence and order of required body
sections, PR title format, forbidden placeholders, branch-to-ticket
correlation. It provides JSON output that can be used as a check result in
Actions. According to its package description it is close in spirit; before
adopting it, verify the current rule set and config schema against the
published version.

Strengths: a ready CLI for local and CI use. Limitations: less control over
structure (checklists, section size), and a dependency on an npm package and
its release cycle.

### 3.3. Danger JS

Danger runs in CI and provides a DSL for PR checks: `danger.github.pr.body`,
`fail`, `warn`, `message`. The official `danger-plugin-pull-request` plugin
covers description length, title format, PR size and reviewer assignment, but
not template structure. Section checks are implemented as regular expressions
in a `Dangerfile` — a common pattern, not a built-in feature.

Strengths: one tool for all review rules (not just the PR body), a large
ecosystem, flexibility. Limitations: a Ruby or JS runtime and a custom
`Dangerfile`; the template structure is not modelled, so rules become a pile of
regexes; reporting and comment updates belong to Danger.

### 3.4. A custom actions/github-script workflow

The common pattern: on `pull_request` with
`opened, edited, synchronize, reopened, ready_for_review`, strip HTML
comments, check for headings, non-empty sections and at least one ticked box,
then fail with a non-zero code or apply a label. Many repositories do this;
`pull_request_target` is added only when comments on fork PRs are needed.

Strengths: no dependencies and full control. Limitations: the logic is
duplicated in every repository; the PR body is easy to interpolate into a
script and create an injection; there is no config schema, report or drift
check; tests are usually missing.

### 3.5. Probot / a custom GitHub App

A GitHub App installed at the organization level can check dozens of
repositories, create check runs, comments and organization-wide settings. It
is the best fit when many teams need one product. The cost is a server,
upgrades, app permissions and maintenance.

### 3.6. Workarounds outside the PR body

- **Issue forms + `Closes #`** — required fields are collected in the issue,
  and the PR links to it. It does not guarantee that the PR description is
  meaningful.
- **PR title conventions** (conventional commits and commitlint actions) —
  structure only the title.
- **Labels via `actions/labeler`** — review routing, not content.
- **CODEOWNERS, required reviews, merge queue** — process control, not
  description text.

All of them are useful, but none solves "the author erased the template".

## 4. Comparison

| Solution | Required sections | Checklists | Size and regex | Report in PR | Dependencies | Forks | Setup effort |
| --- | --- | --- | --- | --- | --- | --- | --- |
| checkmate | no | yes, with single choice | no | comment + summary | action | depends on the workflow | low |
| @elsikora/prlint | yes, with order | no | placeholders | JSON → custom output | npm | depends on the workflow | low |
| Danger JS | via regex | via regex | yes | Danger comment | Ruby/JS + plugins | write token for same-repo PRs only | medium |
| github-script | via code | via code | via code | custom code | none | write token for same-repo PRs only | low, but duplicated |
| Probot / App | yes | yes | yes | yes | server | yes | high |
| this action | yes, with anchors | yes | yes | sticky comment + summary | none (Node 24) | check for all; comments for same-repo PRs or via `workflow_run` | low |

## 5. Architecture of this solution

### 5.1. A deterministic core

Rules are data, not per-repository code. The config describes sections, size,
checklists and forbidden patterns. The same parse produces the same result
locally and in CI, needs no keys and does not depend on a model. This matters
for a required check: a false failure blocks a merge, and non-deterministic
behaviour undermines trust in the check.

An LLM layer is possible on top (for example, "the description does not
restate the title" or "the test plan matches the changed files"), but it must
not be the only source of the verdict.

### 5.2. Config is the contract, the template is human text

The template is for people: hints, comments, section order. The config is for
the machine: ids, heading aliases, constraints. The duplication is deliberate:
the template can be rewritten for its audience without changing the rules, and
vice versa.

The link between them is hidden anchors, `<!-- prlint: id=summary -->`. GitHub
does not render HTML comments, so anchors are invisible in the PR. If an
anchor is removed, the section is found by heading; if the heading is renamed
too, the section is considered missing, which is correct: headings must be
predictable.

The `--verify-template` mode compares required config sections with the
template and reports headings that are not covered by the config. This closes
the main failure mode: the template was updated and the rules were forgotten.

### 5.3. The base revision as the source of trust

The workflow checks out the base SHA. Config, template and action code come
from a trusted branch. A PR cannot weaken the rules, replace the template or
execute its own code through a head checkout. The PR body is read from the
event payload and used only as text.

On `pull_request` there is one exception — the workflow file itself: GitHub
takes it from the PR merge commit. For forks an edited workflow requires
maintainer approval; for branches inside the repository it does not. That is
why `.github/workflows/` is protected with CODEOWNERS and required reviews,
and the action is referenced by an immutable tag from a separate repository
rather than `uses: ./`.

If a guarantee that the workflow itself has not been replaced is required,
`pull_request_target` remains the option: it always runs the workflow from the
default branch. The price is a privileged context and the discipline of
"never check out the head".

### 5.4. Three levels of response

- **Status check** — the only level that actually blocks a merge (when it is
  enabled in a ruleset).
- **Sticky comment** — explains what is wrong and is updated in place instead
  of flooding the thread.
- **Label** — makes the review queue filterable and is removed automatically
  once the description is fixed.

All three are enabled by default; `fail-on-violation: false` leaves only the
comment and the label for an observation period.

### 5.5. A parser, not regexes over the whole body

Checks operate on sections: headings outside code fences, content without HTML
comments, checkboxes including `- [x]` and `- [ ]`. As a result, the template
instruction "describe the changes" never counts as a filled section, and a
code block containing `## Example` does not create a phantom section. Template
comparison normalizes checkbox state: ticking boxes without writing text is
still "the template is unfilled".

### 5.6. Comments for forks without `pull_request_target`

With `pull_request` the fork token is read-only: the status check works, the
comment does not. Instead of elevating the privileges of the whole check, a
separate `workflow_run` workflow is added. It runs after the lint job, has a
write token, checks out the default branch, resolves the PR number by head
branch and fork owner through the API, and runs the linter again. PR code is
not executed; the body is read as data.

The cost is a second workflow and a repeated parse. The benefit is that the
privileged token lives only in a small job that does nothing with PR code.
That is the trade-off implemented in `examples/pr-lint-comment.yml`.

### 5.7. Template consistency as a separate check

Drift is caught by `.github/workflows/pr-lint-verify.yml`. It runs when the
template or the config changes, and on pushes to `main`/`master`. On a pull
request it checks out the proposed files into `pr-head/` as data, while the
action still runs from the base revision, then invokes `mode: verify-template`.
The PR cannot weaken the validator by editing action code, and a heading/rule
mismatch fails before merge.

## 6. Pitfalls

| Problem | How it is handled |
| --- | --- |
| Read-only token for fork PRs | `pull_request` + check annotations; comments via `workflow_run` |
| Pwn request risk | `pull_request` by default; `pull_request_target` only with a base checkout and no head |
| Workflow file comes from the PR | CODEOWNERS on `.github/workflows/`, required reviews, action referenced by tag |
| Node 20 removed from runners | `using: node24`; self-hosted runners need 2.327.1+ |
| Editing the description does not re-run the check | `edited` trigger |
| A new commit has no status | `synchronize` trigger |
| Drafts and bots break required checks | `skip-drafts`, `skip-bots`, `skip-labels` |
| Race during rapid edits | `concurrency` with `cancel-in-progress` |
| Comment limit of 65,536 characters | report truncation, full text in the log and summary |
| Template/config drift | `--verify-template` workflow |
| Localized headings | aliases in `titles`, `title_matching: loose` if needed |
| The author removed the anchors | fallback to headings; if both are gone, an error |
| Rules too strict at the start | observation mode and an exception label |
| Renaming the job | the required check is bound to the job name; rename deliberately |

## 7. Rollout plan

1. **Observe (1–2 weeks).** Add the template, config and workflows with
   `fail-on-violation: false`. Collect false positives and tune the rules.
2. **Soft enforcement.** Enable the `needs-template-fix` label and keep the
   comments. The team gets used to the wording.
3. **Blocking.** Add the job to required status checks. From then on, a
   non-compliant description stops a merge.
4. **Drift protection.** Run `mode: verify-template` on changes to the
   template and config.
5. **Tamper protection.** CODEOWNERS and required reviews on
   `.github/workflows/`; optionally the `workflow_run` reporter for forks.
6. **Exceptions.** The `skip-pr-lint` label for dependency updates, release
   PRs and emergencies; who may apply it is decided by repository rules, not by
   the action.

## 8. When to use an existing tool

- Only checklists are needed — use `roryq/checkmate`; it does that well.
- Danger already exists and all review rules should live in one place — write
  a rule in the `Dangerfile`.
- An organization-wide product is needed — look at Probot or a custom GitHub
  App.
- Required sections, size, checklist semantics, protection against a copied
  template and drift checks without dependencies are needed — use this action.

## 9. Sources

- GitHub Docs, "Syntax for issue forms" — issue forms are not supported for PRs:
  https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms
- GitHub Docs, issue and pull request templates:
  https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests
- roryq/checkmate — README and Marketplace:
  https://github.com/roryq/checkmate
- @elsikora/prlint — npm:
  https://www.npmjs.com/package/@elsikora/prlint
- Danger JS:
  https://danger.systems/js/
- danger-plugin-pull-request:
  https://danger.systems/js/plugins/danger-plugin-pull-request
- GitHub Docs, "Events that trigger workflows" — `pull_request`,
  `pull_request_target`, `workflow_run`:
  https://docs.github.com/en/actions/reference/events-that-trigger-workflows
- GitHub Docs, "Security hardening for GitHub Actions":
  https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions
- GitHub Changelog, "Deprecation of Node 20 on GitHub Actions runners":
  https://github.blog/changelog/2026-03-19-deprecation-of-node-20-on-github-actions-runners/
- Example of a hand-written description check (Infisical):
  https://github.com/Infisical/infisical/blob/main/.github/workflows/validate-pr-description.yml
