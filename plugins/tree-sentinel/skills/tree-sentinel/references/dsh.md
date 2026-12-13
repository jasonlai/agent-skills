# DeepSeek Harness adapter

DSH loads skills from disk and runs the CLI unchanged: `check`, `watch`, `poll`,
`pin`, landing with approval, and the prune pitfall all work. What differs is the
coordinator layer, so this adapter is **standalone by default** with opt-in
dispatch to session ids the user names.

## Install and invocation

DSH's filesystem skill provider scans these roots, in rank order: the project
`.dsh/skills`, the project `.agents/skills`, custom directories, the user
`~/.dsh/skills`, and `~/.agents/skills`. A skill is a directory bundle
`<root>/<name>/SKILL.md`; discovery is one level deep, so a nested tree is not
found. Link this skill into the user root:

```bash
ln -sfn <repo>/plugins/tree-sentinel/skills/tree-sentinel ~/.dsh/skills/tree-sentinel
```

The provider watches existing roots and probes a missing one until it appears, so
the skill joins the catalog without a restart. Invoke it by name (`tree-sentinel`)
through the skill tool, or by describing the task; DSH has no namespaced slash
command and natural language is the reliable trigger.

Because the skill arrives through a symlink, resolve the real path before running
the CLI so `uv` finds the plugin's `pyproject.toml`. The plugin root is two
directories above the skill directory, three levels above `SKILL.md`:

```bash
cd "$(dirname "$(readlink -f ~/.dsh/skills/tree-sentinel/SKILL.md)")/../.."
uv run --locked skills/tree-sentinel/scripts/tree_sentinel.py check --repo <worktree> -o json
```

`readlink -f` is the portable form on macOS 13 and later; `realpath` also works.

## Role detection

DSH has two kinds of child, and only one is a worktree session:

- **Subagent** (spawned with the subagent tool): a task-scoped context, not a
  long-lived worktree session. `send_message` reaches it, `session_send_message`
  rejects it, and it is never a tree-sentinel child.
- **Ordinary session**: a full session with its own chat and cwd. This is the only
  thing that can own a worktree the way a child owns one.

A session is a child when work arrived as a cross-session message naming a sender
session id, and git confirms a linked worktree
(`git rev-parse --git-dir` differs from `git rev-parse --git-common-dir`). A
coordinator is an ordinary session that the user has put in charge of named ids.
Everything else is standalone, which is the normal case.

## Operations

| Operation | DSH |
| --- | --- |
| Who is idle | Unknown: no tool lists sessions or exposes idle/busy |
| Send to child | `session_send_message` with a target session id, only when the user asks and only when the tool is enabled (below) |
| Schedule a tick | `schedule_create` targeting this session, or a background job running `tree-sentinel poll`; only when the user asks |
| Report to user | This session's chat, once |

There is no discovery API: session ids come from the user, the Web UI, or the
session store under `~/.dsh/storages/session_projcache/sessions/`. Never guess an
id and never broaden a request to "the other session".

## Cross-session messages (opt-in)

`session_send_message` ships disabled. It is provided by
`@deepseek-ai/dsh-tool-session-control` if the profile loads the `dsh-web-app`
bundle; the `headless`, `sdk`, `sdk-minimal`, and `acp` profiles do not have the
row at all. Enable it by appending to the profile's `cordis.patch.yml`:

```yaml
- id: tool-session-control
  disabled: false
```

Semantics that constrain this adapter:

- One-way inbox insertion. Success returns a `message_id` and never a reply; a
  running recipient takes the text as steering at its next input opportunity, an
  idle recipient starts a turn, an inactive one resumes and stays loaded.
- Subagents are not valid targets, in either direction, so a child cannot reply to
  a coordinator with this tool.
- No message-rate or hop limit. Two sessions that answer each other automatically
  keep waking and spending tokens, so send only what the user asked for.

Without this tool enabled, DSH is always standalone: land after approval, then
list the behind worktrees with the exact command for each clean, behind-only one.

## Procedure (standalone)

1. Land only after user approval, as in `SKILL.md`.
2. Run `check -o json` and list the behind worktrees for the user, with the exact
   command per clean, behind-only worktree:

   ```bash
   git -C <worktree> merge --ff-only <base>
   ```

3. Never run that on another session's worktree unless the user says so. Pinned,
   dirty, ahead, and diverged worktrees are listed with their reason.

## Coordinator, when the user sets one up

With `session_send_message` enabled and ids in hand, the flow matches
`claude.md`: watch the base branch with `tree-sentinel poll` as a background job,
apply the approval gate, message each idle, clean, behind-only child to
`git merge --ff-only <base>`, wait for any confirmation the user provides,
verify with `check`, then report once. Treat idle state as unknown: a child that
is mid-task refuses the fast-forward itself, so never assume silence means idle.

## Worktrees and the prune pitfall

DSH worktree tooling can keep worktrees outside the workspace directory. Add that
directory to `worktree_filters` if you filter, expect `unreachable` entries for
paths the session's sandbox cannot see, and never run `git worktree prune` from a
session that cannot see all of them.

## Per-user settings

DSH sets neither `PLUGIN_DATA` nor `CLAUDE_PLUGIN_DATA`, so settings resolve to
`$XDG_CONFIG_HOME/tree-sentinel/settings.json` or
`$HOME/.config/tree-sentinel/settings.json` (see `config.md`). A branch prefix
such as `dsh/<topic>` fits `branch_prefixes`.
