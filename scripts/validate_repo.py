#!/usr/bin/env python3
"""Validate plugin, marketplace, skill, and bundled Python structure."""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys

from pathlib import Path


NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
ROOT = Path(__file__).resolve().parent.parent

# Codex's plugin.json schema. Claude Code accepts every one of these, so a
# manifest limited to them loads in both.
CODEX_MANIFEST_FIELDS = frozenset(
    {
        "name",
        "version",
        "description",
        "author",
        "homepage",
        "repository",
        "license",
        "keywords",
        "skills",
        "hooks",
        "mcpServers",
        "apps",
        "interface",
    }
)


def fail(message: str, errors: list[str]) -> None:
    errors.append(message)


def load_json(path: Path, errors: list[str]) -> dict[str, object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        fail(f"{path.relative_to(ROOT)}: {error}", errors)
        return {}
    if not isinstance(data, dict):
        fail(f"{path.relative_to(ROOT)}: expected a JSON object", errors)
        return {}
    return data


def read_skill_name(path: Path, errors: list[str]) -> str | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        fail(f"{path.relative_to(ROOT)}: {error}", errors)
        return None
    if not text.startswith("---\n"):
        fail(f"{path.relative_to(ROOT)}: missing YAML frontmatter", errors)
        return None
    parts = text.split("---", 2)
    if len(parts) != 3:
        fail(f"{path.relative_to(ROOT)}: unterminated YAML frontmatter", errors)
        return None
    fields: dict[str, str] = {}
    for line in parts[1].splitlines():
        key, separator, value = line.partition(":")
        if separator and key in {"name", "description"}:
            fields[key] = value.strip()
    name = fields.get("name")
    if not name:
        fail(f"{path.relative_to(ROOT)}: missing name", errors)
    if not fields.get("description"):
        fail(f"{path.relative_to(ROOT)}: missing description", errors)
    return name


def validate_plugin(plugin_dir: Path, errors: list[str]) -> None:
    relative = plugin_dir.relative_to(ROOT)
    codex_path = plugin_dir / ".codex-plugin" / "plugin.json"
    claude_path = plugin_dir / ".claude-plugin" / "plugin.json"

    # One manifest serves both ecosystems. Codex reads .codex-plugin/ and Claude
    # Code reads .claude-plugin/, so the latter is a symlink rather than a copy
    # that can drift. Claude Code preserves symlinks resolving inside the plugin
    # directory when it caches an installed plugin.
    if not claude_path.is_symlink() or claude_path.resolve() != codex_path.resolve():
        fail(f"{claude_path.relative_to(ROOT)}: must symlink to ../.codex-plugin/plugin.json", errors)

    codex_relative = codex_path.relative_to(ROOT)
    manifest = load_json(codex_path, errors)
    name = manifest.get("name")
    if name != plugin_dir.name:
        fail(f"{codex_relative}: manifest name must match the plugin directory", errors)
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        fail(f"{codex_relative}: invalid plugin name", errors)
    version = manifest.get("version")
    if not isinstance(version, str) or not SEMVER_RE.fullmatch(version):
        fail(f"{codex_relative}: version must be SemVer", errors)
    if manifest.get("skills") != "./skills/":
        fail(f"{codex_relative}: skills must point to ./skills/", errors)

    # Codex rejects unsupported manifest fields, so the shared file is limited to
    # its schema. Claude Code ignores what it does not recognize, and its own
    # extras (displayName, agents, dependencies, ...) belong in the marketplace
    # entry instead. Needing one Claude Code cannot express there means this
    # plugin has outgrown the symlink and needs two real manifests again.
    unsupported = sorted(set(manifest) - CODEX_MANIFEST_FIELDS)
    if unsupported:
        fail(f"{codex_relative}: Codex rejects unsupported fields: {', '.join(unsupported)}", errors)

    skills_dir = plugin_dir / "skills"
    skill_dirs = sorted(path.parent for path in skills_dir.glob("*/SKILL.md"))
    if not skill_dirs:
        fail(f"{relative}: no skills found", errors)
    for skill_dir in skill_dirs:
        skill_name = read_skill_name(skill_dir / "SKILL.md", errors)
        if skill_name != skill_dir.name:
            fail(f"{skill_dir.relative_to(ROOT)}: skill name must match its directory", errors)

    validate_scripts(plugin_dir, errors)


def validate_scripts(plugin_dir: Path, errors: list[str]) -> None:
    """Run every skill script through the plugin's own locked environment."""
    relative = plugin_dir.relative_to(ROOT)
    scripts = sorted(plugin_dir.glob("skills/*/scripts/*.py"))
    if not scripts:
        return

    # Dependencies are declared once per plugin rather than per script, so the
    # runtime project must exist before any script can resolve.
    for required in ("pyproject.toml", "uv.lock"):
        if not (plugin_dir / required).is_file():
            fail(f"{relative}/{required}: missing; skill scripts need a locked plugin environment", errors)
            return

    uv = shutil.which("uv")
    if uv is None:
        fail(f"{relative}: uv is required to validate skill scripts", errors)
        return

    for script in scripts:
        script_relative = script.relative_to(ROOT)
        try:
            source = script.read_text(encoding="utf-8")
            ast.parse(source, filename=str(script))
        except (OSError, SyntaxError) as error:
            fail(f"{script_relative}: {error}", errors)
            continue
        # PEP 723 metadata would send uv into single-script mode and silently
        # bypass the plugin lock, so the scripts must not carry any.
        if "# /// script" in source:
            fail(f"{script_relative}: remove PEP 723 metadata; the plugin declares dependencies", errors)
        try:
            subprocess.run(
                [uv, "run", "--locked", str(script.relative_to(plugin_dir)), "--help"],
                cwd=plugin_dir,
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as error:
            fail(f"{script_relative}: {error.stderr.strip() or error}", errors)


def marketplace_entries(path: Path, errors: list[str]) -> list[dict[str, object]]:
    marketplace = load_json(path, errors)
    entries = marketplace.get("plugins")
    if not isinstance(entries, list):
        fail(f"{path.relative_to(ROOT)}: plugins must be an array", errors)
        return []
    valid: list[dict[str, object]] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            fail(f"{path.relative_to(ROOT)}: malformed plugin entry", errors)
            continue
        valid.append(entry)
    return valid


def validate_codex_marketplace(plugin_names: set[str], errors: list[str]) -> None:
    path = ROOT / ".agents" / "plugins" / "marketplace.json"
    relative = path.relative_to(ROOT)
    listed_names: set[str] = set()
    for entry in marketplace_entries(path, errors):
        name = entry["name"]
        source = entry.get("source")
        listed_names.add(name)
        expected_path = f"./plugins/{name}"
        if not isinstance(source, dict):
            fail(f"{relative}: {name} source must be an object", errors)
        elif source.get("source") != "local" or source.get("path") != expected_path:
            fail(f"{relative}: {name} must use {expected_path}", errors)
    if listed_names != plugin_names:
        fail(f"{relative}: catalog does not match plugins/", errors)


def validate_claude_marketplace(plugin_names: set[str], errors: list[str]) -> None:
    path = ROOT / ".claude-plugin" / "marketplace.json"
    relative = path.relative_to(ROOT)
    marketplace = load_json(path, errors)
    owner = marketplace.get("owner")
    if not isinstance(owner, dict) or not isinstance(owner.get("name"), str):
        fail(f"{relative}: owner.name is required", errors)
    listed_names: set[str] = set()
    for entry in marketplace_entries(path, errors):
        name = entry["name"]
        listed_names.add(name)
        # Claude Code resolves relative sources against the marketplace root.
        expected_source = f"./plugins/{name}"
        if entry.get("source") != expected_source:
            fail(f"{relative}: {name} source must be {expected_source}", errors)
    if listed_names != plugin_names:
        fail(f"{relative}: catalog does not match plugins/", errors)


def main() -> int:
    errors: list[str] = []
    plugin_dirs = sorted(path for path in (ROOT / "plugins").iterdir() if path.is_dir())
    if not plugin_dirs:
        fail("plugins/: no plugins found", errors)
    for plugin_dir in plugin_dirs:
        validate_plugin(plugin_dir, errors)
    plugin_names = {path.name for path in plugin_dirs}
    validate_codex_marketplace(plugin_names, errors)
    validate_claude_marketplace(plugin_names, errors)
    if errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"Validated {len(plugin_dirs)} plugin(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
