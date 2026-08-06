# Jason Lai's Agent Skills

Reusable Agent Skills distributed as independently versioned, skill-only plugins for Codex and Claude Code.

## Catalog

| Plugin | Skill | Description |
| --- | --- | --- |
| `youtube-video-ingest` | `youtube-video-ingest` | Preserve YouTube captions and ingest source-grounded video knowledge. |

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
```

The full URL clones over HTTPS. The `jasonlai/agent-skills` shorthand also works, but Claude Code clones GitHub shorthand sources over SSH by default, which fails without a GitHub SSH key.

Refresh the marketplace later with `/plugin marketplace update jasonlai-agent-skills`.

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

Declare each skill script's runtime dependencies with PEP 723 inline metadata and commit its adjacent lockfile:

```bash
uv add --script path/to/script.py dependency-name
uv lock --script path/to/script.py
uv run --script path/to/script.py --help
```

This keeps a script self-contained when its plugin is installed outside this repository and prevents the host project's Python environment from leaking into the skill.

## Release

Use semantic versions in each plugin's `.codex-plugin/plugin.json`. Tag independent releases as `<plugin-name>-v<version>`, for example `youtube-video-ingest-v0.1.0`.
