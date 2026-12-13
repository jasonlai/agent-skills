# GitHub Copilot app adapter

How the core procedure in `SKILL.md` maps onto the GitHub Copilot app. The coordinator is a persistent Project; children are sessions that each run in their own worktree and report up to it. Triggers are mostly events: a child that lands on the base branch messages the coordinator.

## Operations

| Operation | Copilot app |
| --- | --- |
| Who is idle | `get_sessions_status` |
| Send to child | `send_session_message`; when replying to an assignment, include its `assignment_id` |
| Schedule a tick | `save_session_automation` on the coordinator, `interval: minutes` (for example every 10). It can only wake the coordinator. Only when the user asks. |
| Report to user | The coordinator's chat, once |

## Role signals

- **Child:** the session context says it belongs to a persistent Project, or the work arrived as a cross-session message carrying `from_session_id` and `assignment_id`. Report results to that `from_session_id` with the same `assignment_id`.
- **Coordinator:** the Project session, where `get_sessions_status` lists the children.

## Routing

- Route each follow-up to the child that owns the workstream, using the session that owns the worktree, not whichever session is idle.
- Branch prefix for Copilot sessions: `branch_prefixes.copilot` in the config (for example `<user>/<topic>`).

## Relaying user messages

- Pass the user's message source reference so the child receives the verbatim text.
- Source references go stale. If a relay is refused, send coordinator-only context that states the request is user-directed and paraphrases it faithfully.

## Landing notice

After a child fast-forwards the base branch, it sends the coordinator one message: the branch, the new base SHA, and that the user approved. The coordinator treats that notice as the approval for syncing (see "The approval gate" in `SKILL.md`).

## Prune pitfall

Copilot keeps its worktrees under `$HOME/.copilot/...`. Sandboxed tools that cannot see that directory report them as `prunable`. Never run `git worktree prune` from such a tool.

## Automation poller (only on request)

Build this only when the user types `/tree-sentinel poll on`; remove it on `poll off`. Each tick:

1. Run `tree-sentinel check -o json` and `get_sessions_status`.
2. If `base.sha` is unchanged since the last tick, stay silent.
3. If it moved, take the approval from the child's landing notice, or from the landed branch matching `pre_approved_prefixes`. Without either, ask the user and stop.
4. Send ff-only (`git merge --ff-only <base>`) to every idle, clean, behind-only child. Skip and report busy, dirty, ahead, diverged, and pinned ones.
5. Never touch worktrees owned by another harness (for example `claude/*` branches).
6. Report once, as in `SKILL.md`.
