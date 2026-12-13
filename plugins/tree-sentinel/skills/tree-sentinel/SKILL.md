---
name: tree-sentinel
description: Coordinate long-lived agent sessions that each own a git worktree and branch, gate landing on the base branch behind user approval, and fast-forward sibling worktrees after the base branch moves. Use when the user says sync, sync to main, land, land this, ff to main, fast-forward, worktree status, which worktrees are behind, pin or unpin a worktree, or invokes /tree-sentinel; when a child session is ready to land; when the base branch has moved and other worktrees need syncing; or when a coordinator relays messages to worktree sessions. Works in the GitHub Copilot app, Claude, Codex, and DeepSeek Harness.
---

# Tree Sentinel

One coordinator, many long-lived sessions, one git worktree and branch per session. The base branch (often `main`, but never assume it) only moves after explicit user approval, and every other worktree is then brought up to date through the session that owns it.

## Running the CLI

Every state question goes through one entry point, called `tree-sentinel` below. Run it from the **plugin root** (the directory holding `pyproject.toml`, three levels above this file), never from the repository, so `uv` resolves the plugin's own locked environment and leaves no `.venv` in the user's repository:

```bash
cd <plugin-root>
uv run --locked skills/tree-sentinel/scripts/tree_sentinel.py check --repo <any-worktree-of-the-repo> -o json
```

- **Always pass `--repo`.** It has no default, because the working directory is the plugin root, not the repository. Any worktree of the repository works; reports cover all of them.
- Subcommands: `init`, `check`, `watch`, `poll`, `pin`, `unpin`. Each has `--help`. Shared options: `--repo`, `--base`, `--config`, `-o table|json|yaml`.
- Parse `-o json` yourself; show the user a short summary in their chat language, not the JSON.
- Exit codes: `0` success, `1` runtime error, `2` usage error (including a base branch that cannot be resolved: ask the user for it and pass `--base`, or suggest `tree-sentinel init`), `3` `poll` timed out.
- The CLI only reads git state and writes its own config and pin files. Landing and syncing are the procedures below, and the agent runs their git commands itself.

`check -o json` gives the resolved base branch (`base.name`, `base.resolved_by`, `base.sha`), one entry per worktree (`path`, `name`, `branch`, `head`, `behind`, `ahead`, `dirty`, `state`, `pin`, `pin_expired`), `unreachable` worktree paths, and the effective `config`. `state` is one of `pinned` > `diverged` > `dirty` > `behind` > `ahead` > `current`, in that precedence.

**The base branch.** Wherever this skill says "the base branch" or `<base>`, use `base.name` from `check`, never a literal `main`. The user's phrase "sync to main" means "sync from the base branch", whatever it is called. Compare against the local branch, because landing fast-forwards the local branch.

## Identify your role first

Before landing, syncing, or messaging, decide which session you are from observable signals, not memory:

- **Child of a coordinator:** the session context says it belongs to a persistent project or parent session, or work arrived as a cross-session message (for example with a sender session id and an assignment id). Confirm with git: `git rev-parse --git-dir` differs from `git rev-parse --git-common-dir` (a linked worktree) and `git branch --show-current` is not the base branch. Report results to the sender, quoting the same assignment id where the harness has one.
- **Coordinator:** a persistent project or parent session whose session tools list coordinated children. It owns sync orchestration.
- **Standalone (no coordinator):** neither of the above. Land only after user approval, then list which other worktrees are behind and let the user decide. Do not message sessions you do not coordinate.

If the signals conflict or are missing, ask the user which role applies instead of guessing. Only the coordinator path has been observed working end to end; treat the child and standalone paths with extra care.

Then read the adapter for your harness: [references/copilot.md](references/copilot.md), [references/claude.md](references/claude.md), [references/codex.md](references/codex.md), or [references/dsh.md](references/dsh.md). Config keys are in [references/config.md](references/config.md).

## Roles

- **Coordinator:** read-only discovery, routing, and sync orchestration. It never edits files, commits, merges, rebases, or stashes in any worktree, and it never lands.
- **Child:** owns exactly one workstream, one worktree, and one named branch. Keep it alive across follow-ups.
- Route each follow-up to the child that owns that workstream, not to whichever session is idle or convenient. Start a new child only for a genuinely new workstream.
- Use one consistent branch prefix per tool, from `branch_prefixes` in the config (for example `<user>/<topic>` for one tool and `claude/<topic>` for another). A branch can be checked out in only one worktree at a time.

## Chat verbs

The skill is invoked as `/tree-sentinel` with an optional verb (some harnesses namespace it, for example `/tree-sentinel:tree-sentinel`; Codex mentions it as `$tree-sentinel`). Natural language works too. The role decides what a verb does; if a verb does not apply to your role, say so and name the one that does.

| Invocation | Child | Coordinator | Standalone |
| --- | --- | --- | --- |
| no verb | Land, if your own last reply offered to land; otherwise `status` | `status`, then offer `sync` if anything is behind | `status` |
| `status` | Role, base branch, this worktree's behind/ahead/dirty/pin | `check` table plus each owning session's idle/busy state | `check` table |
| `land` | See "Landing" | Not applicable: the coordinator never lands | Same as child, then list behind worktrees instead of notifying |
| `sync` | Fast-forward this worktree only (see "Sync to main") | See "Syncing after the base branch moves" | Print the exact ff command per clean, behind-only worktree |
| `pin [reason]` / `unpin` | Pin or unpin this worktree | Not applicable: only the owning session or the user pins | Pin or unpin the current worktree |
| `init` | Run `tree-sentinel init` | Same | Same |
| `watch` | Open `tree-sentinel watch` in a terminal canvas or panel if the harness has one; otherwise print the command | Same | Same |
| `poll on` / `off` | Not applicable | Create or remove the scheduled tick, per the adapter, only when the user typed it | Not applicable |
| `help` (also `--help`, `-h`, `?`) | See "Help" below | Same | Same |

A bare `/tree-sentinel` lands only when this session itself offered to land in its last reply. Anything older or ambiguous falls back to `status`.

### Help

`help`, `--help`, `-h` and `?` are the same verb, and it works the same way in every role. It is read-only: run nothing but `tree-sentinel check -o json` and the harness's session status.

1. Detect the role first, as in "Identify your role first".
2. Reply briefly, in the user's chat language, with:
   - the detected role and the base branch (`base.name` from `check`);
   - every row of the "Chat verbs" table above, read from the table each time rather than from a list kept here, with what it does in the detected role. Mark a verb that does not apply as "not applicable" and name the role that can use it;
   - the CLI invocation from the plugin root (`uv run --locked skills/tree-sentinel/scripts/tree_sentinel.py <subcommand> --repo <path>`), the six subcommands, read from the list in "Running the CLI", and that each takes `--help`.

If `check` cannot resolve the base branch, say so and still list the verbs.

## The approval gate

- The base branch moves only after explicit user approval. Invoking `/tree-sentinel` (or `land`) after this child has committed and offered to land counts as that approval. So do the phrases in the config's `approval_phrases`.
- A coordinator or poller only sees that the base branch moved, not why. It may sync children only when the move is approved: a landing notice from the child that says the user approved, or the landed branch matching a prefix in `pre_approved_prefixes` (for example `claude/*`, approved on that tool's side). Find the landed branch as the worktree whose `head` equals the new `base.sha`. Without either, ask the user before syncing.
- `land` and `poll on` change shared state. Never run `poll on`, or create any schedule, automation, monitor, or background poller, unless the user asked for it.
- Where `commit_is_branch_only` is true in the config, "commit" means commit on the branch only; it is never approval to land.

## Landing changes on the base branch

1. The child commits on its branch (or leaves changes uncommitted), runs the repository's lint and tests, and **stops for user review**: show what will land (`git log --oneline <base>..HEAD` and a diff summary).
2. Run `tree-sentinel check -o json`. The branch must be ahead only (`behind` = 0). If it is diverged, the owning session rebases or merges in its own worktree first, with the user's agreement on how.
3. Only after explicit approval, fast-forward the base branch from the checkout that has it checked out (normally the main checkout, the first worktree in `check`):

   ```bash
   git -C <main-checkout> merge --ff-only <branch>
   ```

   If no worktree has the base branch checked out, ask the user how to proceed instead of improvising.
4. If untracked files in the main checkout (for example editor state files) block the fast-forward, move them aside, merge, then restore them.
5. If the user wants history cleaned up, rewind the branch and redo the commits instead of adding fix-up commits.
6. **Append-only files** (for example a `log.md`, and anything listed in `append_only`): never edit past entries. On a conflict while reapplying onto a newer base, keep the upstream entries first, then put the local entry at the true end.
7. After the base branch advances, a child notifies the coordinator so it can sync the other worktrees. A standalone session instead reports the behind worktrees to the user, with the exact command for each clean, behind-only one: `git -C <worktree> merge --ff-only <base>`.

## Opening pull requests

For repositories with a remote, before opening any pull request ask the user for the branch name, commit message, and description. Do not open one unless the user asked.

## Sync to main (one worktree)

`sync` inside a child or standalone worktree means: update this worktree from the base branch only. No commit, no landing, no notifications.

- If `check` shows this worktree `pinned`, do not override it silently: say it is pinned and why, and ask whether to unpin first.
- Clean and behind only: `git merge --ff-only <base>`.
- Dirty, ahead, or diverged: stop and say so. Do not stash, rebase, or merge without the user deciding.

## Syncing after the base branch moves (coordinator)

1. Confirm the move is approved (see "The approval gate").
2. Run `tree-sentinel check -o json` and the harness's session status. For every other worktree the coordinator coordinates:
   - **Idle, clean, behind only** (`state` is `behind`; this includes a worktree whose pin has expired, `pin_expired: true`): message the owning session to run `git merge --ff-only <base>` and report the result in one line.
   - **Pinned** (`state` is `pinned`): skip it and list it under "pinned", with the reason.
   - **Busy, dirty, ahead, or diverged:** skip it and say why. Never merge, rebase, stash, or commit on a child's behalf.
   - **Owned by another harness or not coordinated by you:** leave it alone; mention it only if it is behind.
3. **Report to the user once.** After dispatching, wait silently for every reply: no interim "still waiting" or partial-progress messages. Then re-run `check` to verify each HEAD and send one summary: synced, pin expired and synced, already current, skipped (with reasons), pinned, and unconfirmed (no reply after a reasonable wait).

## Pinning a worktree

Some worktrees must stay on an older base on purpose. A pin keeps syncs and pollers away from them.

```bash
uv run --locked skills/tree-sentinel/scripts/tree_sentinel.py pin --repo <worktree> --reason "repro against old base" --for 3d
uv run --locked skills/tree-sentinel/scripts/tree_sentinel.py unpin --repo <worktree>
```

- `--for` takes `30m`, `12h`, `3d`, `2w`; `--until` takes an ISO 8601 date-time or a date (end of that day, local time). With neither, the pin has no expiry.
- The pin lives in that worktree's own git dir (`tree-sentinel-pin.json`), is never committed, and survives session restarts and harness switches.
- A pinned worktree can still commit and land. Only syncing skips it.
- Once `until` passes, the pin is no longer in force: `check` reports the ordinary state with `pin_expired: true`, and it may be synced like any other clean, behind-only worktree. The expired file stays as a record until the owning session or the user runs `unpin` or a new `pin`; the coordinator never writes in a child's worktree.
- `status` and `watch` show each pin's age, reason, and time left, so forgotten pins stay visible. Mention old indefinite pins in `status`.

## Pitfall: sandboxed tools and `git worktree prune`

Tools that run in a sandbox and cannot see a harness's worktree directory report those worktrees as `prunable` (`check` lists them under `unreachable`). **Never run `git worktree prune`** from such a tool, or that harness's worktree records get deleted. Run `git worktree list` and prune only from an environment that can see every worktree path, and only when the user asks.

## Relaying user messages to children

- Pass the user's words through the harness's verbatim mechanism where it has one (see the adapter).
- If a verbatim relay is refused or unavailable, send coordinator-only context that says the request is user-directed and paraphrases it faithfully. Do not widen or narrow the user's request.
- Send only what changes the child's behavior. Skip acknowledgments and status echoes.

## Example

A local-only repository whose base branch is `trunk`: three children (`feature-a`, `tooling`, `docs`) each work in their own worktree. `feature-a` finishes, passes lint, and the user approves. `trunk` is fast-forwarded and `feature-a` notifies the coordinator. The coordinator runs `check`, finds `docs` idle and 2 behind, and asks `docs` to `merge --ff-only trunk`. `tooling` has uncommitted changes, so it is skipped. A fourth worktree, `repro`, is pinned for 3 more days. After `docs` replies, the coordinator sends one summary: `docs` synced, `tooling` skipped (dirty), `repro` pinned.
