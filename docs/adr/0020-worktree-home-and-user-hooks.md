# 0020: One ATW home per repository, user-level hooks, copies in worktrees

## Status

Accepted (0.4.0).

## Context

A local install (`git_mode: local`, ADR 0011) hides every ATW file from git. `git worktree add`
copies only tracked files, so a linked worktree (T3 Code creates one per thread) had no hooks,
skills, config, tickets or instructions. Copying the files in by hand was not enough: tickets
are local files that exist only in the main checkout, ticket numbers restarted from an empty
folder, run evidence was deleted with the worktree, and Claude Code reads hooks only at session
start. The backend harness solved this with junctions (`link_worktree.py`), which forces a
special cleanup, because `git worktree remove --force` deletes through a junction into the main
checkout.

## Decision

- **Home and code root.** The main checkout (first entry of `git worktree list`) is the ATW home.
  Config, core, tickets and their numbering, Jira imports, runs, plan stamps and packets live only
  there. The checkout a command or hook runs in (hook payload `cwd`, else the git toplevel of the
  cwd, before `$CLAUDE_PROJECT_DIR`) is the code root. Each run records its `worktree`; gates,
  diffs and tests run there. Runs are chosen per checkout, an unbound session falls back only to
  a run of its own checkout, and unbound plan stamps are keyed by checkout (worktrees can share a
  branch, or have none).
- **User-level hooks** (`claude_settings: "user"`). The installer writes `~/.atw/atw-hook.py`,
  registers the home in `~/.atw/homes.json` and merges one set of entries into
  `~/.claude/settings.json` (theirs kept, a backup first). The shim runs the home's core only for
  a registered home, so a checkout that merely contains `.atw/core/atw.py` runs nothing. The
  project-level entries are removed, so no hook runs twice. A SessionStart entry repairs a
  worktree whose copies are missing.
- **Copies, never links.** A worktree gets the installer-owned files hosts read from the
  checkout (skills, instruction files, config, presets, `.atw/local/`) and a launcher stub at
  `.atw/core/atw.py` that runs the home's core. `.atw/worktree.json` records what sync wrote;
  sync never writes a tracked file or a file edited in the worktree. A `post-checkout` block
  (added to an existing shell hook, never replacing it) syncs a new worktree before a session
  starts in it; install syncs every existing worktree; `atw worktree sync` repairs one.
- **Cleanup.** `atw worktree remove` refuses while a run is open there, while files are modified
  or untracked, or while HEAD has commits on no other branch or remote; it copies `.atw/tmp/`
  notes to home, then runs a plain `git worktree remove`. Native git removal stays possible and
  is safe, because there is nothing to delete through.
- `install.py` and `atw apply` run from a worktree install into the home.

## Consequences

Every worktree, subagent and T3 child sees the same tickets and runs. ATW now writes outside the
repository (user settings, `~/.atw/`), only with `claude_settings: "user"`, which the setup asks
for. A session that started before its worktree was synced gets the files at its next start; the
SessionStart hook says so and points at the home's instructions for the current session.
