# Claude adapter

How the core procedure in `SKILL.md` maps onto Claude (Claude Desktop and Claude Code). The coordinator has no worktree of its own: it watches the base branch with a background poller and notifies the sibling sessions that own the other worktrees directly.

## Operations

| Operation | Claude |
| --- | --- |
| Who is idle | The sibling sessions' state, from the harness's session list (in Claude Code, `ListAgents`). If it does not show idle or busy, treat the state as unknown and let the child refuse a sync while it is mid-task. |
| Send to child | Notify the sibling session that owns the worktree (in Claude Code, `SendMessage` to the name the session list prints) |
| Schedule a tick | A background command running `tree-sentinel poll` (below). Only when the user asks. |
| Report to user | The coordinator's chat, once |

## Invocation

Claude Code may show the skill as `/tree-sentinel:tree-sentinel`; the plugin and skill share one name so the short `/tree-sentinel` works wherever it is offered.

Branch prefix for Claude sessions: `branch_prefixes.claude` in the config (for example `claude/<topic>`). Landings from branches matching `pre_approved_prefixes` (for example `claude/*`) count as approved for syncing, because the approval happened in the Claude session that landed them.

## Background poller (only on request)

Start it only when the user types `/tree-sentinel poll on`. It replaces a shell loop of the form `until [ "$(git rev-parse <base>)" != "$prev" ]; do sleep 10; done`:

```bash
cd <plugin-root>
uv run --locked skills/tree-sentinel/scripts/tree_sentinel.py poll --repo <repo> --interval 10 -o json
```

Run it as a background command (in Claude Code, with `run_in_background`), so the session is re-invoked when it exits instead of polling its output.

- Exit `0` prints `{"base", "old", "new"}`. Then run `check -o json`, apply the approval gate, notify each idle, clean, behind-only sibling to `git merge --ff-only <base>`, wait for replies, verify, and report once.
- After handling a move, start the next `poll --since <new>` only if the user asked for continuous polling.
- `poll off`: stop the background command.
- Plugin monitors are not used in this version.

## Per-user settings

Claude Code sets `CLAUDE_PLUGIN_DATA` for the plugin; `tree-sentinel` reads per-user settings from `settings.json` there (see `config.md`). It survives plugin updates and is deleted on uninstall.

## Prune pitfall

Claude sessions may run in a sandbox that cannot see another harness's worktree directory. `check` lists such worktrees under `unreachable`. Never run `git worktree prune` from here.
