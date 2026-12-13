# Configuration

Every subcommand works with no config at all, using the resolved defaults, and prints one line suggesting `tree-sentinel init`. Config only records what detection cannot know.

## Files and precedence

Later files override earlier ones, key by key:

1. **Per-user settings:** `settings.json` in the plugin data directory (`$PLUGIN_DATA`, else `$CLAUDE_PLUGIN_DATA`, else `$XDG_CONFIG_HOME/tree-sentinel/` or `$HOME/.config/tree-sentinel/`). Edit it by hand.
2. **Shared repository settings:** `.tree-sentinel.json` committed at the root of the worktree passed as `--repo`, for teams that want to share settings.
3. **Local repository settings:** `<git common dir>/tree-sentinel.json`, written by `tree-sentinel init`. Every worktree shares it; it is never committed and needs no `.gitignore` entry. `--config <file>` uses another file in its place.

`check -o json` prints the effective values under `config` and the files read under `config_sources`.

## Keys

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `base` | string | none | Base branch name. Used when `--base` is not given; must be a local branch. |
| `strip_prefix` | string | `""` | Removed from the start of worktree directory names for display. |
| `worktree_filters` | list of globs | `[]` | If set, only linked worktrees whose absolute path matches one are reported (the main checkout always is). `~` is expanded. |
| `branch_prefixes` | object | `{}` | Branch prefix per tool, for example `{"copilot": "<user>/", "claude": "claude/"}`. |
| `pre_approved_prefixes` | list of globs | `[]` | Landed branches matching one count as approved for syncing, for example `["claude/*"]`. |
| `approval_phrases` | list of strings | `[]` | Phrases from the user that count as approval to land, besides invoking `/tree-sentinel` after an offer to land. |
| `commit_is_branch_only` | boolean | `false` | When true, "commit" means commit on the branch only, never land. |
| `append_only` | list of globs | `[]` | Files whose past entries are never edited, for example `["log.md"]`. |

Unknown keys are ignored.

## Base branch resolution

Resolved once per run, in this order; `check` reports the rule as `base.resolved_by`:

1. `--base <branch>` (`flag`)
2. `base` in the config (`config`)
3. The remote default, `refs/remotes/origin/HEAD` without `origin/`, if that local branch exists (`origin-head`)
4. `git config init.defaultBranch`, if that local branch exists (`init-default`)
5. `main`, else `master`, if it exists locally (`main`, `master`)
6. Otherwise exit 2 and ask for `--base` or a config entry.

## Examples

Local repository config written by `init`, with a display prefix added by hand:

```json
{
  "base": "trunk",
  "strip_prefix": "myrepo-"
}
```

Per-user settings:

```json
{
  "branch_prefixes": {"copilot": "<user>/", "claude": "claude/"},
  "pre_approved_prefixes": ["claude/*"],
  "approval_phrases": ["land it", "ff to main"],
  "append_only": ["log.md"]
}
```
