# Codex adapter (standalone mode)

Codex installs this plugin from the same marketplace, so the CLI and the core procedure work unchanged: `check`, `watch`, `poll`, `pin`, landing with approval, and the prune pitfall. Mention the skill as `$tree-sentinel` or `/tree-sentinel`.

## Why standalone

Codex's documentation describes one worktree per thread, automations on background worktrees, and subagents that a parent spawns and waits on. It does not describe one top-level thread seeing another thread's state or messaging it, and that has not been verified on a real machine. Until it is, a Codex thread is always **standalone**, even when other Codex threads work on sibling worktrees:

| Operation | Codex |
| --- | --- |
| Who is idle | Unknown: no known API |
| Send to child | None: subagents can be routed follow-ups, but they are not long-lived worktree sessions |
| Schedule a tick | A Codex automation, inform-only, and only when the user asks |
| Report to user | The thread's chat, once |

If thread-to-thread messaging turns out to exist, replace this file with a full adapter like `copilot.md` and `claude.md`.

## Procedure

1. Land only after user approval, as in `SKILL.md`.
2. After landing, run `tree-sentinel check -o json` and list the behind worktrees for the user, with the exact command for each clean, behind-only one:

   ```bash
   git -C <worktree> merge --ff-only <base>
   ```

3. Never run that command on another thread's worktree unless the user says so. Pinned, dirty, ahead, and diverged worktrees are listed with their reason, never fast-forwarded.

## Codex worktrees

Codex-managed worktrees live outside the repository directory (typically under the Codex home, for example `$HOME/.codex/worktrees/`; check `git worktree list` on the machine) and may be disposable. Add that directory to `worktree_filters` in the config if you filter at all, and expect the prune pitfall: a tool that cannot see it reports those worktrees as `prunable`, and `check` lists them under `unreachable`. Never run `git worktree prune` from such a tool.

## Automation (only on request)

A Codex automation could run `tree-sentinel check -o json` on a schedule and report behind worktrees. It can only inform, not sync other threads. Build it last, and only when the user asks.

## Per-user settings

Codex sets `PLUGIN_DATA` (and `CLAUDE_PLUGIN_DATA` for compatibility); `tree-sentinel` reads `settings.json` there (see `config.md`).
