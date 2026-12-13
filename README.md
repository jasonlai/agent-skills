# Jason Lai's Agent Skills

Reusable Agent Skills distributed as independently versioned plugins for Codex, Claude Code, and DeepSeek Harness, each carrying one or more skills and the scripts they use.

## Catalog

| Plugin | Skill | Description |
| --- | --- | --- |
| `youtube-video-ingest` | `youtube-video-ingest` | Preserve YouTube captions and ingest source-grounded video knowledge. |
| `tree-sentinel` | `tree-sentinel` | Coordinate worktree agent sessions: gate landing on the base branch behind approval and fast-forward sibling worktrees after it moves. |

## Install in Codex

Add this repository as a marketplace:

```bash
codex plugin marketplace add https://github.com/jasonlai/agent-skills.git --ref main
```

The Git URL identifies the marketplace source. Codex registers it under the `jasonlai-agent-skills` name declared in `.agents/plugins/marketplace.json`.

Then install individual plugins from **Jason Lai's Agent Skills** in the Plugins Directory. Refresh the marketplace later with:

```bash
codex plugin marketplace upgrade jasonlai-agent-skills
```

## Install in Claude Code

Add this repository as a marketplace, then install individual plugins:

```text
/plugin marketplace add https://github.com/jasonlai/agent-skills.git
/plugin install youtube-video-ingest@jasonlai-agent-skills
/plugin install tree-sentinel@jasonlai-agent-skills
```

The full URL clones over HTTPS. The `jasonlai/agent-skills` shorthand also works, but Claude Code clones GitHub shorthand sources over SSH by default, which fails without a GitHub SSH key.

Refresh the marketplace later with `/plugin marketplace update jasonlai-agent-skills`.

## Install in DeepSeek Harness

DeepSeek Harness discovers skills from disk, so it needs no marketplace entry. Link the skill into a scanned root, for example the user root:

```bash
ln -sfn "$PWD/plugins/tree-sentinel/skills/tree-sentinel" ~/.dsh/skills/tree-sentinel
```

DSH watches that root and picks the skill up without a restart. The core procedure and the CLI work as-is; the coordinator layer needs the optional `session_send_message` tool, which ships disabled. See [references/dsh.md](plugins/tree-sentinel/skills/tree-sentinel/references/dsh.md) for the one-line profile patch, the session-id limits, and the standalone fallback.

## Install a standalone skill

Agents that consume the Agent Skills directory format can install a skill directly from its repository subdirectory. For example:

```text
https://github.com/jasonlai/agent-skills/tree/main/plugins/youtube-video-ingest/skills/youtube-video-ingest
```

## Repository layout

Each directory under `plugins/` is independently installable and carries one or more self-contained skills under its own `skills/` directory.

The repository root holds one catalog per ecosystem. Each plugin has a single manifest, which both ecosystems read:

```text
.agents/plugins/marketplace.json           Codex catalog
.claude-plugin/marketplace.json            Claude Code catalog
plugins/<plugin>/.codex-plugin/plugin.json
plugins/<plugin>/.claude-plugin/plugin.json → ../.codex-plugin/plugin.json
plugins/<plugin>/skills/<skill>/SKILL.md
```

Adding a plugin means writing one manifest, symlinking it into `.claude-plugin/`, and listing the plugin in both catalogs.

The shared manifest is limited to Codex's schema, because Codex rejects fields it does not recognize while Claude Code ignores them. Claude Code metadata outside that schema, such as `displayName`, goes in its marketplace entry instead. A plugin that needs a Claude Code manifest field with no marketplace-entry equivalent has outgrown the symlink and should carry two real manifests.

`scripts/validate_repo.py` enforces all of this: the catalogs match `plugins/`, the symlink resolves to the Codex manifest, and the manifest declares no field outside Codex's schema.

## Validate

```bash
uv sync --locked
uv run --locked ruff check .
uv run --locked python scripts/validate_repo.py
```

## Python dependencies

The root `pyproject.toml` and `uv.lock` manage repository development tools only. They are not a runtime environment for installed plugins.

A plugin whose skills ship Python scripts declares their dependencies once, in its own `pyproject.toml`, and commits the adjacent `uv.lock`:

```bash
cd plugins/<plugin>
uv add yt-dlp
uv run --locked skills/<skill>/scripts/<script>.py --help
```

Set `package = false` under `[tool.uv]`; the project exists to pin a runtime, not to be built or published. Its `version` is inert — the plugin's real version lives in `plugin.json`.

Scripts must not carry PEP 723 inline metadata. It would put `uv` into single-script mode and silently bypass the plugin lock, so `scripts/validate_repo.py` rejects it.

**Always run these scripts from the plugin root.** `uv` discovers its project from the working directory, so running from elsewhere resolves the wrong environment and leaves a stray `.venv` in whatever repository the agent happens to be in. The skill instructions say this too, and the validator runs every script this way.

## Release

Use semantic versions in each plugin's `.codex-plugin/plugin.json`. Tag independent releases as `<plugin-name>-v<version>`, for example `youtube-video-ingest-v0.1.0`.
