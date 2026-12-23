# agent-ticket-workflow

A portable, gated ticket workflow for AI coding agents. Install it into any project (backend or
frontend, any stack) and use it from Claude Code, Codex or another agent.

Every ticket follows the same shape:

```mermaid
flowchart TD
    start(["/ticket T-123 · /ticket new"]) --> kind["classify kind<br/>confirm when unclear"]
    kind --> ctx["load project context"]
    ctx --> route{"code?"}

    route -- "code" --> plan["plan"]
    plan --> preview["plan review by the other provider<br/><i>parallel mode</i>"]
    preview --> approve{"user approves?"}
    approve -- "no" --> plan
    approve -- "yes" --> red["prove RED on behavior<br/>proof tests fail before the change"]
    red --> impl["implement<br/>one writer"]
    impl --> gates["fresh gates<br/>tests · lint · deps"]
    gates --> review["clean-room review<br/>round 1 from several angles"]
    gates --> verify["realistic check<br/><i>big changes only</i>"]
    review -- "open Critical or Warning<br/>discuss mode when one is disputed or comes back" --> impl
    verify -- "failed" --> impl
    review -- "clean" --> close
    verify -- "passed" --> close

    route -- "investigation · docs · comms · tooling" --> deliv["deliverable at its required place"]
    deliv --> light["nocode · placement · provenance"]
    light --> present["present, hand the decision back"]
    present --> close

    close(["atw close<br/>re-checks every gate, closes with evidence"])
```

The review and the realistic check run at the same time. Each gate is a script check, not the
agent's opinion. `atw status` always names the next step.

A ticket is not done because the agent says it is done. It is done when a script has checked the
facts: the proof tests failed before the change and pass after, lint is clean on the changed
lines, new imports are declared, and a reviewer that never saw the author's reasoning found no
open Critical or Warning items. Most tickets are not code. Investigations, drafts, docs and
helper scripts take a lighter path, with their own checks.

Read [docs/workflow.md](docs/workflow.md) for the reasoning behind it.

## What you get

- **One state engine** (`.atw/core/atw.py`). Python 3.10+ standard library only, no dependencies.
  It holds every run, gate and review packet, for every host.
- **Skills** for the workflow: `ticket`, `ticket-investigation`, `ticket-audit`, `plan-review`, project-context
  load and update, an advisory writing check, and optional Jira support (`jira`) through the
  Atlassian MCP connector.
- **Host adapters.**
  - Claude Code: a Stop hook that blocks the turn while a gate is unmet (from cached results,
    so a turn end never waits on the test suite), a plan-mode marker and a guard. Parallel
    sessions on one branch (for example T3 Code threads) are kept apart: a session is gated only
    by its own ticket. In T3 Code the plan is approved with an `Approve` / `Decline` question
    (ExitPlanMode is captured there), and the review can run on another model (`audit.route`).
  - Codex and other agents: an `AGENTS.md` block. The agent runs `atw status` before it ends a
    turn.
- **Parallel mode** (on by default, `atw parallel on|off`). Read-only work can fan out to
  several agents at once, when a few direct reads cannot answer a question. A code plan gets a review by the other provider (Codex for Claude, Claude for
  Codex) before you see it, and review round 1 runs from several angles at once (correctness,
  intent, integration). Each Claude child gets a model by its task: light (Haiku) to get data,
  standard (Sonnet) to explain code, critical (Opus) for a review or a critical area. This keeps
  fan-out fast and cheap. `atw parallel tiers` prints the models. In T3 Code the session takes the
  newest listed model of the family.
- **Worktrees.** One ATW home serves every git worktree of a repository. Parallel threads in
  their own worktrees share the config and the runs. `atw worktree sync|status|remove` manages
  them, and `remove` refuses while a run is open or work is not pushed.
- **A realistic check for big changes** (`verify`). A fresh agent runs the change for real, with
  the project's own e2e, browser or integration check, in parallel with the review. Setup finds
  the check the project already has and keeps it.
- **A setup skill** (`/ticket-setup`). It looks at what your project already has, asks you about
  everything that matters, shows the exact changes, and writes nothing before you approve.
- **Stack presets**: pytest, vitest, jest, Karma (Angular), go test, ruff, eslint, `tsc --noEmit`
  as a typecheck gate, and pip / npm dependency checks. You can configure any other command, as
  long as the test runner writes JUnit XML.

## Install

You need Python 3.10+ and git. The installed workflow needs no network access and no account.

1. Get the package: clone this repository, or download it from GitHub (**Code → Download ZIP**)
   and unzip it. It does not need to be inside your project.
2. Stage it into your project:

   ```bash
   python path/to/agent-ticket-workflow/install.py path/to/your-project
   ```

   This changes very little. It stages the package in `.atw/staging/` (which ignores itself in
   git) and copies the setup skill into `.claude/skills/` and `.agents/skills/`. If you already
   have a skill called `ticket-setup`, it stops and tells you to use `--setup-name`.
3. Open your agent in the project and run the setup:
   - Claude Code: `/ticket-setup`
   - Codex: `$ticket-setup`
   - Other agents: "follow `.agents/skills/ticket-setup/SKILL.md`"

In a git repository, the setup's first question is: **local only, or committed to git?**
- **Local only** keeps everything on your machine. Nothing it adds shows up in `git status`.
  It uses `.git/info/exclude`, `.claude/settings.local.json` and `CLAUDE.local.md`, and it does
  not edit tracked files.
- **Commit** sets it up for the team to review and commit.

Either way, you can move or skip any single touchpoint (the instructions file, the Claude
bridge, the hooks file, the ignore rules). This lets you add it to an existing project with as
few changes as you want.

The workflow's agent instructions live in one file, `AGENTS.md`, which Claude Code and Codex both read. If
your project has a `CLAUDE.md`, the setup adds only a one-line `@AGENTS.md` import to it.

The setup detects your stack, test and lint commands, CI, existing hooks, skills and instruction
files. Anything that collides with what you already have becomes a question: merge, use a
namespaced name (for example `atw-ticket`), skip, or abort. It never overwrites your files.
After you approve, it writes everything, backs up each changed file to `.atw/backup/`, and runs
`atw doctor`.

To upgrade, run `install.py` from the newer package and run the setup again. It reuses your
earlier answers and asks only about what changed.

## Daily use

```text
/ticket T-123            Claude Code
$ticket T-123            Codex
/ticket new              no ticket yet: make one from the conversation
```

With `new`, the agent drafts a ticket from what you agreed in the conversation and shows it.
After your yes, `atw new-ticket` writes it once, with the next free number, and the normal flow
starts on it. With Jira enabled, you can also ask the agent to work a Jira key. It imports the
issue and starts the flow.

The agent classifies the ticket and confirms the kind with you when it is unclear. Then it
follows the gates. When it gets stuck, `atw status` names the next step:

```bash
python .atw/core/atw.py status
```

Other commands you may need:

| Command | What it does |
|---|---|
| `atw parallel status\|on\|off` | Show or set parallel mode, for all work or one run (`--run <ref>`) |
| `atw parallel tiers` | Show the model of each child tier and the project's critical areas |
| `atw worktree sync\|status\|remove` | Keep linked worktrees in step with the ATW home |
| `atw doctor` | Check the install, hooks, config and worktrees |

## What's new

### 0.6.1

- No pinned Claude version. The default models for a delegated Claude child are family patterns
  (`claude-opus-*`), and the session takes the newest id that T3 Code lists at dispatch. An existing
  config keeps its full ids, which stay valid. To follow the newest model, replace them in
  `parallel.tiers` and `parallel.reviewers`.
- A wrong review finding is disputed from round 1. The agent checks each finding against the code,
  fixes the correct ones, and answers a wrong one with `disputed: <why>` instead of a code change. The
  gate stays unmet until a reviewer marks the item resolved. `accept-review` refuses a discuss reply
  that leaves out an item or gives no reason for `resolved`.

### 0.6.0

- Review discuss mode. When a finding comes back after a fix, the agent answers each open item
  (`fixed:` or `disputed:`, `atw review-packet --discuss <file>`), and a new reviewer replies per
  item. The user is asked only after 5 discuss rounds with items still open.
- The next review round runs at once after a fix, without a question to the user.
- Fan-out is a permission: explorers and investigators run only when a few direct reads cannot
  answer the question.
- One simplify pass per ticket, before review round 1, and none before the commit.
- A delta round now lists the open items of every angle after an angle round. It builds on the
  last round that a reviewer answered, not on a round whose child failed.

### 0.5.0

- Model tiers in parallel mode. Each Claude child agent gets light, standard or critical, and its
  model is set explicitly. Configure `parallel.tiers` and `parallel.critical_areas`.

### 0.4.0

- Parallel mode: plan review by the other provider, angle review round, read-only fan-out.
- One ATW home across every git worktree, with user-level hooks.
- In T3 Code, the plan is proposed and approved with a question, without native plan mode.
- The agent can start the ticket flow itself and import a Jira key.

### 0.3.1

- The `verify` gate: a fresh agent runs big changes for real, in parallel with the review.

Every release adds its entry here. CI fails when `VERSION` has no `### <VERSION>` entry.

## Building an offline zip

To give the package to someone who has no access to git or GitHub, build a zip from your copy:

```bash
python tools/make_dist.py
```

This writes `dist/agent-ticket-workflow-<VERSION>.zip` and `dist/SHA256SUMS`. The zip is not in
the repository, because `dist/` is ignored by git. It has an `INSTALL.txt` at the top and leaves
out `.git/`, caches and local tool folders. The same tree always gives the same zip bytes, so the
checksum can be compared.

## Experimental: spikes

`experimental/spike/` holds a workflow for multi-session measurement spikes. It was used once and
needed a lot of human steering. Read [experimental/spike/WARNING.md](experimental/spike/WARNING.md)
before you enable it. The setup asks, and recommends no.

## Repository map

| Path | What |
|---|---|
| `install.py` | Bootstrap: stages the package and copies the setup skill |
| `core/` | The state engine (`atw.py`, `atwlib/`) and stack presets |
| `skills/` | The workflow skills, rendered into your project by the setup |
| `adapters/` | Claude Code hooks fragment, the `AGENTS.md` block, the ignore block |
| `templates/` | Config, install-plan and question-sheet templates, context index |
| `experimental/` | Opt-in features that are not stable yet |
| `docs/` | [workflow](docs/workflow.md), [architecture](docs/architecture.md), [harnesses](docs/harnesses.md), [ADRs](docs/adr/) |
| `tests/` | Unit and end-to-end tests (`python -m unittest discover -s tests/unit -t tests/unit`) |
| `tools/` | `make_dist.py` (offline zip), `check_repo.py` (static checks that CI runs) |

## Contributing

Issues are welcome: bugs and proposals. Pull requests from outside contributors are not
accepted. See [CONTRIBUTING.md](CONTRIBUTING.md) and [ROADMAP.md](ROADMAP.md).

## License

MIT. See [LICENSE](LICENSE).

---

*Vibecoded by Ádám.*
