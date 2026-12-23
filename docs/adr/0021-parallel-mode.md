# 0021: Parallel mode

## Status

Accepted (0.4.0). Model tiers added in 0.5.0.

## Context

The backend harness added a parallel mode: read-only work fans out, a plan gets a review by the
other model family before the user sees it, and the first audit round runs from three angles.
The user reads mostly the top of a plan, and one reviewer misses what a second model family
sees. ATW needed the same behavior for every project, on Claude Code and Codex, without a
per-project merge script.

## Decision

- **Switch.** `parallel.default` in the config (`on` unless a project sets `off`).
  `atw parallel on|off` sets a global marker in the home (`.atw/runs/parallel-mode.json`);
  `--run <ref>` sets it for one run only. The mode is read at each dispatch point, never cached
  in the conversation.
- **Plan review.** While the mode is on, a code plan needs `atw plan-review-packet` (one review
  plus one re-review at most) with a report whose last line is `VERDICT: CLEAN|FINDINGS`, or
  `atw plan-review-skip --why` when no other provider is available. `atw plan` refuses without
  one; in T3 Code the `Plan` question is denied too. The review is advisory: the author fixes
  or declines each finding and shows the table to the user. The `plan-review` skill holds both
  the author's and the reviewer's part.
- **Angle round.** While the mode is on, review round 1 writes one packet per angle
  (`parallel.angles`, default correctness, intent, integration) on one patch, recorded as a
  roster. On the Claude host the gate passes with every angle accepted, or with two or more
  accepted and each missing angle recorded (`accept-review --missing --why`), never for an
  angle whose report has an open item. Other hosts need every angle. `review-packet --whole`
  replaces a pending roster, and a retired roster's reports are refused. Rounds 2+ are normal
  delta rounds. This replaces the backend's merge script: each angle report is accepted on its
  own, so nothing is merged or reworded.
- **Model tiers (0.5.0).** A Claude child without a model runs on the author's model, which is
  slow for a data pull. Before each dispatch the author gives each Claude child a tier and sets
  its model explicitly: `light` gets data, `standard` explains code, `critical` gives a verdict
  for a gate or analyzes a critical area. A standard child goes up to critical in one of
  `parallel.critical_areas` or across 3 or more files; each review is critical. The models are
  `parallel.tiers` (`agent` for a native `Agent` call, `delegate` for `delegate_task`), and
  `atw parallel tiers` prints them. Codex children keep `parallel.reviewers`. Adopted from the
  backend harness, where it made fan-out cheaper and faster.
- **No pinned Claude version (0.6.1).** A pinned id goes stale with each model release. The
  default Claude models for `delegate_task` are family patterns (`claude-opus-*`). ATW cannot list
  models, so it prints the pattern and how to resolve it, and the session takes the newest id that
  `orchestrator_capabilities` lists. A full id in a project's config stays valid.
- **Fan-out rules are instruction text.** Explorers, investigation hypotheses, the findings
  cross-check and non-ticket rules live in the ticket skill and the AGENTS block. Gates act only
  on an open run.
- **Fan-out is a permission, not a mandate (0.6.0).** Explorers and investigators run only when
  a few direct reads cannot answer the question. Zero is a valid number. A fixed count cost time
  on small tickets. The plan review and the angle round stay, because a gate checks them.
- **Angles are kept, but not measured here (0.6.0).** In the backend harness, a measurement of
  the three angles found that the intent angle raised no Critical or Warning item in 3 runs, and
  only 2 of 12 items were unique to one angle. The sample is small. Measure before you change
  the angles.

## Consequences

- With the mode on, a code run outside T3 Code (no other provider) records a plan-review skip
  before `atw plan`.
- Projects that want the 0.3 behavior set `parallel.default` to `off`.
- A project that wants every Claude child on one model sets all three tiers to it.
