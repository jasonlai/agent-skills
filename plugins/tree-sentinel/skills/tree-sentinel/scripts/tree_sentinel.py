#!/usr/bin/env python3
# Run from the plugin root so uv resolves the plugin's locked environment:
# uv run --locked skills/tree-sentinel/scripts/tree_sentinel.py <subcommand> --repo <path>
"""tree-sentinel: keep watch over a repository's base branch and its worktrees.

Subcommands only read git state or write this plugin's own files (the
per-repository config and per-worktree pins). They never run a git command
that changes refs, the index, or worktrees; landing and syncing are agent
procedures described in SKILL.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import subprocess
import sys
import time

from pathlib import Path



EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_USAGE = 2
EXIT_TIMEOUT = 3

PIN_FILE = "tree-sentinel-pin.json"
LOCAL_CONFIG = "tree-sentinel.json"
SHARED_CONFIG = ".tree-sentinel.json"
USER_SETTINGS = "settings.json"
STATE_ORDER = ("pinned", "diverged", "dirty", "behind", "ahead", "current")
DURATION_RE = re.compile(r"^(\d+)([mhdw])$")
DURATION_UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 604800}

# Keys a config file may set, with their defaults. Per-user settings and the
# repository files share one schema; later sources override earlier ones.
DEFAULT_CONFIG: dict[str, object] = {
    "base": None,
    "strip_prefix": "",
    "worktree_filters": [],
    "branch_prefixes": {},
    "pre_approved_prefixes": [],
    "approval_phrases": [],
    "commit_is_branch_only": False,
    "append_only": [],
}


class UsageError(Exception):
    """Bad arguments or an unresolvable base branch: exit 2."""


class RuntimeFailure(Exception):
    """Git or file failure while running: exit 1."""


# ---------------------------------------------------------------------------
# git


def git(cwd: Path | str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a read-only git command. Optional locks are off so status never writes."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        env=env,
    )
    if check and proc.returncode != 0:
        raise RuntimeFailure(f"git {' '.join(args)} failed in {cwd}: {proc.stderr.strip()}")
    return proc


def git_out(cwd: Path | str, *args: str) -> str:
    return git(cwd, *args).stdout.strip()


def branch_exists(repo: Path, name: str) -> bool:
    return git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}^{{commit}}", check=False).returncode == 0


def open_repo(path: str) -> tuple[Path, Path]:
    """Return (worktree top level or path, absolute git common dir) for --repo."""
    target = Path(path).expanduser()
    if not target.is_dir():
        raise UsageError(f"--repo {path}: not a directory")
    probe = git(target, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
    if probe.returncode != 0:
        raise UsageError(f"--repo {path}: not inside a git repository")
    common = Path(probe.stdout.strip()).resolve()
    top = git(target, "rev-parse", "--show-toplevel", check=False)
    root = Path(top.stdout.strip()).resolve() if top.returncode == 0 else target.resolve()
    return root, common


# ---------------------------------------------------------------------------
# config


def user_settings_path() -> Path:
    for var in ("PLUGIN_DATA", "CLAUDE_PLUGIN_DATA"):
        value = os.environ.get(var)
        if value:
            return Path(value) / USER_SETTINGS
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "tree-sentinel" / USER_SETTINGS


def local_config_path(common: Path, override: str | None) -> Path:
    return Path(override).expanduser().resolve() if override else common / LOCAL_CONFIG


def read_json_file(path: Path) -> dict[str, object] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeFailure(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise RuntimeFailure(f"{path}: expected a JSON object")
    return data


def load_config(root: Path, common: Path, override: str | None) -> tuple[dict[str, object], list[dict[str, str]]]:
    """Merge per-user settings < committed repo file < local repo file."""
    config = dict(DEFAULT_CONFIG)
    sources: list[dict[str, str]] = []
    if override and not Path(override).expanduser().is_file():
        raise UsageError(f"--config {override}: file not found")
    candidates = [
        ("user", user_settings_path()),
        ("shared", root / SHARED_CONFIG),
        ("local", local_config_path(common, override)),
    ]
    for kind, path in candidates:
        data = read_json_file(path)
        if data is None:
            continue
        sources.append({"kind": kind, "path": str(path)})
        for key, value in data.items():
            if key in DEFAULT_CONFIG:
                config[key] = value
    return config, sources


# ---------------------------------------------------------------------------
# base branch


def resolve_base(repo: Path, flag: str | None, config: dict[str, object]) -> tuple[str, str]:
    """Resolve the base branch and the rule that matched. Never guess past rule 5."""
    if flag:
        if not branch_exists(repo, flag):
            raise UsageError(f"--base {flag}: no local branch with that name")
        return flag, "flag"
    configured = config.get("base")
    if isinstance(configured, str) and configured:
        if not branch_exists(repo, configured):
            raise UsageError(f"config base {configured!r} is not a local branch; fix the config or pass --base")
        return configured, "config"
    head = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False)
    if head.returncode == 0:
        name = head.stdout.strip()
        name = name[len("origin/"):] if name.startswith("origin/") else name
        if name and branch_exists(repo, name):
            return name, "origin-head"
    default = git(repo, "config", "--get", "init.defaultBranch", check=False)
    if default.returncode == 0:
        name = default.stdout.strip()
        if name and branch_exists(repo, name):
            return name, "init-default"
    for name in ("main", "master"):
        if branch_exists(repo, name):
            return name, name
    raise UsageError(
        "cannot resolve the base branch: pass --base <branch> or set \"base\" in the config (tree-sentinel init)"
    )


# ---------------------------------------------------------------------------
# time helpers


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso_z(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> dt.datetime:
    moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.astimezone()  # naive means local time
    return moment.astimezone(dt.timezone.utc)


def parse_until(value: str) -> dt.datetime:
    """ISO 8601 date-time, or a bare date meaning the end of that day, local time."""
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            day = dt.date.fromisoformat(value)
            return dt.datetime.combine(day, dt.time(23, 59, 59)).astimezone().astimezone(dt.timezone.utc)
        return parse_iso(value)
    except ValueError as error:
        raise UsageError(f"--until {value}: not an ISO 8601 date or date-time") from error


def parse_duration(value: str) -> dt.timedelta:
    match = DURATION_RE.fullmatch(value.strip())
    if not match or int(match.group(1)) == 0:
        raise UsageError(f"--for {value}: expected a positive duration such as 30m, 12h, 3d or 2w")
    return dt.timedelta(seconds=int(match.group(1)) * DURATION_UNITS[match.group(2)])


def human(delta: dt.timedelta) -> str:
    seconds = max(0, int(delta.total_seconds()))
    for unit, size in (("w", 604800), ("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


# ---------------------------------------------------------------------------
# report


def worktree_entries(repo: Path) -> list[dict[str, object]]:
    """Parse `git worktree list --porcelain` in its own order."""
    entries: list[dict[str, object]] = []
    current: dict[str, object] = {}
    for line in git_out(repo, "worktree", "list", "--porcelain").splitlines() + [""]:
        if not line:
            if current:
                entries.append(current)
            current = {}
            continue
        key, _, value = line.partition(" ")
        current[key] = value if value else True
    return entries


def read_pin(worktree: Path) -> tuple[dict[str, object] | None, bool]:
    """Return (pin record or None, expired)."""
    git_dir = Path(git_out(worktree, "rev-parse", "--absolute-git-dir"))
    path = git_dir / PIN_FILE
    if not path.is_file():
        return None, False
    try:
        pin = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(pin, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        # An unreadable pin still blocks syncing: fail safe, never fail open.
        return {"reason": "unreadable pin file", "pinned_by": None, "pinned_at": None,
                "base_sha": None, "until": None, "invalid": True}, False
    until = pin.get("until")
    expired = False
    if isinstance(until, str) and until:
        try:
            expired = parse_iso(until) <= utc_now()
        except ValueError:
            expired = False
    return pin, expired


def derive_state(behind: int, ahead: int, dirty: int, pinned: bool) -> str:
    if pinned:
        return "pinned"
    if behind and ahead:
        return "diverged"
    if dirty:
        return "dirty"
    if behind:
        return "behind"
    if ahead:
        return "ahead"
    return "current"


def display_name(path: Path, strip_prefix: str) -> str:
    name = path.name
    if strip_prefix and name.startswith(strip_prefix) and len(name) > len(strip_prefix):
        name = name[len(strip_prefix):]
    return name


def path_selected(path: Path, filters: list[str], primary: bool) -> bool:
    if primary or not filters:
        return True
    text = str(path)
    return any(fnmatch.fnmatch(text, str(Path(pattern).expanduser())) for pattern in filters)


class Context:
    """Everything a subcommand needs, resolved once from the shared options."""

    def __init__(self, args: argparse.Namespace, need_base: bool = True):
        self.root, self.common = open_repo(args.repo)
        self.config, self.sources = load_config(self.root, self.common, getattr(args, "config", None))
        self.base: str | None = None
        self.resolved_by: str | None = None
        if need_base:
            self.base, self.resolved_by = resolve_base(self.root, getattr(args, "base", None), self.config)
        self.args = args

    @property
    def base_ref(self) -> str:
        return f"refs/heads/{self.base}"

    def hint_init(self) -> None:
        if not any(source["kind"] in ("local", "shared") for source in self.sources):
            print("tree-sentinel: no repository config yet; run `tree-sentinel init` to record the base branch.",
                  file=sys.stderr)


def build_report(ctx: Context) -> dict[str, object]:
    base_sha = git_out(ctx.root, "rev-parse", ctx.base_ref)
    subject = git_out(ctx.root, "log", "-1", "--format=%s", ctx.base_ref)
    strip = str(ctx.config.get("strip_prefix") or "")
    filters = [str(item) for item in ctx.config.get("worktree_filters") or []]
    worktrees: list[dict[str, object]] = []
    unreachable: list[dict[str, str]] = []
    for index, entry in enumerate(e for e in worktree_entries(ctx.root) if "bare" not in e):
        path = Path(str(entry["worktree"]))
        if not path_selected(path, filters, primary=index == 0):
            continue
        if not path.is_dir():
            # Another harness's directory may be invisible from here. Report,
            # never prune: see the prune pitfall in SKILL.md.
            unreachable.append({"path": str(path), "reason": "path not visible from this environment"})
            continue
        head = git(path, "rev-parse", "HEAD", check=False)
        if head.returncode != 0:
            unreachable.append({"path": str(path), "reason": "HEAD does not resolve"})
            continue
        counts = git_out(path, "rev-list", "--left-right", "--count", f"{ctx.base_ref}...HEAD").split()
        behind, ahead = int(counts[0]), int(counts[1])
        dirty = len([line for line in git_out(path, "status", "--porcelain").splitlines() if line.strip()])
        pin, expired = read_pin(path)
        branch = entry.get("branch")
        branch_name = str(branch)[len("refs/heads/"):] if isinstance(branch, str) else None
        worktrees.append({
            "path": str(path.resolve()),
            "name": display_name(path, strip),
            "branch": branch_name,
            "head": head.stdout.strip(),
            "behind": behind,
            "ahead": ahead,
            "dirty": dirty,
            "state": derive_state(behind, ahead, dirty, pin is not None and not expired),
            "pin": pin,
            "pin_expired": expired,
        })
    return {
        "repo": str(ctx.common),
        "base": {"name": ctx.base, "resolved_by": ctx.resolved_by, "sha": base_sha, "subject": subject},
        "worktrees": worktrees,
        "unreachable": unreachable,
        "config": {key: ctx.config[key] for key in DEFAULT_CONFIG if key != "base"},
        "config_sources": ctx.sources,
    }


# ---------------------------------------------------------------------------
# output


RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
COLORS = {
    "current": "\033[32m",
    "behind": "\033[31m",
    "ahead": "\033[33m",
    "dirty": "\033[33m",
    "diverged": "\033[35m",
    "pinned": "\033[34m",
}
RED, YELLOW = COLORS["behind"], COLORS["ahead"]


def use_color() -> bool:
    return "NO_COLOR" not in os.environ and sys.stdout.isatty()


# Characters a YAML reader rejects raw, plus the ones it treats as line breaks
# (NEL, LS, PS) and the byte order mark. JSON leaves these unescaped.
YAML_UNSAFE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\x85  ﻿\ud800-\udfff￾￿]")


def yaml_quote(text: str) -> str:
    """A JSON-encoded string, with what YAML cannot read raw escaped as \\xXX or \\uXXXX."""
    def escape(match: re.Match[str]) -> str:
        code = ord(match.group())
        return f"\\x{code:02x}" if code < 0x100 else f"\\u{code:04x}"
    return YAML_UNSAFE.sub(escape, json.dumps(text, ensure_ascii=False))


def yaml_scalar(value: object) -> str | None:
    """Plain or quoted scalar text, or None for a non-empty container.

    Every string is written as a JSON-encoded double-quoted scalar, which YAML
    reads back unchanged, so no string can turn into a bool, number or date.
    """
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = repr(value)
        if "e" in text and "." not in text:
            text = text.replace("e", ".0e", 1)  # YAML 1.1 floats need a dot
        return text
    if isinstance(value, str):
        return yaml_quote(value)
    if isinstance(value, (dict, list)) and not value:
        return "{}" if isinstance(value, dict) else "[]"
    if isinstance(value, (dict, list)):
        return None
    raise TypeError(f"cannot write {type(value).__name__} as YAML")


def yaml_block(value: dict | list) -> list[str]:
    """Block-style lines for a non-empty mapping or sequence, keys in insertion order."""
    lines: list[str] = []
    items = value.items() if isinstance(value, dict) else ((None, item) for item in value)
    for key, item in items:
        lead = f"{json.dumps(str(key), ensure_ascii=False)}:" if isinstance(value, dict) else "-"
        scalar = yaml_scalar(item)
        if scalar is not None:
            lines.append(f"{lead} {scalar}")
        elif isinstance(value, dict):
            lines.append(lead)
            lines.extend("  " + line for line in yaml_block(item))
        else:
            nested = yaml_block(item)
            lines.append(f"- {nested[0]}")
            lines.extend("  " + line for line in nested[1:])
    return lines


def to_yaml(data: object) -> str:
    scalar = yaml_scalar(data)
    return (scalar if scalar is not None else "\n".join(yaml_block(data))) + "\n"  # type: ignore[arg-type]


def emit(data: object, fmt: str) -> None:
    if fmt == "json":
        print(json.dumps(data, indent=2))
    elif fmt == "yaml":
        sys.stdout.write(to_yaml(data))
    else:
        raise AssertionError(fmt)


def sync_token(behind: int, ahead: int) -> str:
    if behind and ahead:
        return f"-{behind}+{ahead}"
    if behind:
        return f"-{behind}"
    if ahead:
        return f"+{ahead}"
    return "="


def pin_cell(wt: dict[str, object], now: dt.datetime) -> str:
    pin = wt.get("pin")
    if not isinstance(pin, dict):
        return "-"
    parts: list[str] = []
    pinned_at = pin.get("pinned_at")
    if isinstance(pinned_at, str):
        try:
            parts.append(f"{human(now - parse_iso(pinned_at))} old")
        except ValueError:
            pass
    until = pin.get("until")
    if wt.get("pin_expired"):
        parts.append("expired")
    elif isinstance(until, str) and until:
        try:
            parts.append(f"{human(parse_iso(until) - now)} left")
        except ValueError:
            parts.append("bad until")
    else:
        parts.append("no expiry")
    text = ", ".join(parts)
    if pin.get("reason"):
        text += f": {pin['reason']}"
    return text


def render_table(report: dict[str, object], color: bool) -> str:
    now = utc_now()
    base = report["base"]
    assert isinstance(base, dict)
    lines = [
        f"{BOLD if color else ''}base{RESET if color else ''} {base['name']} "
        f"{str(base['sha'])[:8]}  {base['subject']}  (resolved by {base['resolved_by']})",
        "",
    ]
    header = ["WORKTREE", "BRANCH", "HEAD", "SYNC", "DIRTY", "PIN"]
    rows: list[tuple[list[str], dict[str, object]]] = []
    for wt in report["worktrees"]:  # type: ignore[union-attr]
        rows.append(([
            str(wt["name"]),
            str(wt["branch"] or "(detached)"),
            str(wt["head"])[:8],
            sync_token(int(wt["behind"]), int(wt["ahead"])),
            str(wt["dirty"]),
            pin_cell(wt, now),
        ], wt))
    widths = [max(len(header[i]), *(len(r[0][i]) for r in rows)) if rows else len(header[i])
              for i in range(len(header))]

    def join(cells: list[str]) -> str:
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(cells)).rstrip()

    lines.append(join(header))
    for cells, wt in rows:
        if not color:
            lines.append(join(cells))
            continue
        row_color = COLORS[str(wt["state"])]
        padded = [cell.ljust(widths[i]) for i, cell in enumerate(cells)]
        if wt["state"] == "diverged":
            behind, ahead = f"-{wt['behind']}", f"+{wt['ahead']}"
            pad = padded[3][len(behind) + len(ahead):]
            padded[3] = f"{RED}{behind}{YELLOW}{ahead}{row_color}{pad}"
        lines.append(row_color + "  ".join(padded).rstrip() + RESET)
    for item in report.get("unreachable") or []:  # type: ignore[union-attr]
        lines.append(f"{DIM if color else ''}not visible: {item['path']} ({item['reason']}); "
                     f"do not prune from here{RESET if color else ''}")
    return "\n".join(lines)


def legend(color: bool) -> str:
    if not color:
        return "SYNC: = current, -N behind, +N ahead, -N+M diverged"
    return (f"{DIM}SYNC:{RESET} {COLORS['current']}= current{RESET}  {RED}-N behind{RESET}  "
            f"{YELLOW}+N ahead{RESET}  {COLORS['diverged']}-N+M diverged{RESET}  "
            f"{COLORS['pinned']}pinned{RESET}  {YELLOW}dirty{RESET}")


# ---------------------------------------------------------------------------
# subcommands


def cmd_check(args: argparse.Namespace) -> int:
    ctx = Context(args)
    report = build_report(ctx)
    ctx.hint_init()
    if args.output == "table":
        print(render_table(report, use_color()))
    else:
        emit(report, args.output)
    return EXIT_OK


def cmd_watch(args: argparse.Namespace) -> int:
    ctx = Context(args)
    color = use_color()
    try:
        while True:
            report = build_report(ctx)
            clock = dt.datetime.now().strftime("%H:%M:%S")
            recent = git_out(ctx.root, "log", "--format=%h %<(12,trunc)%cr %s", "-8", ctx.base_ref)
            title = f"{ctx.root.name} worktrees   {clock}   refresh {args.interval:g}s"
            frame = "\n".join([
                f"{BOLD}{title}{RESET}" if color else title,
                "",
                render_table(report, color),
                "",
                legend(color),
                "",
                f"{BOLD}recent {ctx.base}{RESET}" if color else f"recent {ctx.base}",
                recent,
            ])
            if args.once:
                print(frame)
                return EXIT_OK
            sys.stdout.write("\033[H\033[2J" + frame + "\n")
            sys.stdout.flush()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        sys.stdout.write(RESET + "\n" if color else "\n")
        return EXIT_OK


def cmd_poll(args: argparse.Namespace) -> int:
    ctx = Context(args)
    old = args.since or git_out(ctx.root, "rev-parse", ctx.base_ref)
    if args.since:
        full = git(ctx.root, "rev-parse", "--verify", "--quiet", f"{args.since}^{{commit}}", check=False)
        if full.returncode == 0:
            old = full.stdout.strip()
    deadline = time.monotonic() + args.timeout if args.timeout > 0 else None
    try:
        while True:
            new = git_out(ctx.root, "rev-parse", ctx.base_ref)
            if new != old:
                result = {"base": ctx.base, "old": old, "new": new}
                if args.output == "table":
                    print(f"{ctx.base} moved: {old[:8]} -> {new[:8]}")
                else:
                    emit(result, args.output)
                return EXIT_OK
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    print(f"tree-sentinel: {ctx.base} did not move within {args.timeout:g}s", file=sys.stderr)
                    return EXIT_TIMEOUT
                time.sleep(min(args.interval, remaining))
            else:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        return EXIT_TIMEOUT


def cmd_pin(args: argparse.Namespace) -> int:
    ctx = Context(args)
    now = utc_now()
    if args.until:
        until: dt.datetime | None = parse_until(args.until)
        if until <= now:
            raise UsageError(f"--until {args.until}: already in the past")
    elif args.duration:
        until = now + parse_duration(args.duration)
    else:
        until = None
    name = git(ctx.root, "config", "--get", "user.name", check=False).stdout.strip()
    record = {
        "reason": args.reason,
        "pinned_by": name or os.environ.get("USER") or os.environ.get("USERNAME") or "unknown",
        "pinned_at": iso_z(now),
        "base_sha": git_out(ctx.root, "rev-parse", ctx.base_ref),
        "until": iso_z(until) if until else None,
    }
    path = Path(git_out(ctx.root, "rev-parse", "--absolute-git-dir")) / PIN_FILE
    try:
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        raise RuntimeFailure(f"{path}: {error}") from error
    if args.output == "table":
        print(f"pinned {ctx.root} at {record['base_sha'][:8]} "
              f"({'until ' + record['until'] if record['until'] else 'no expiry'})")
    else:
        emit(record, args.output)
    return EXIT_OK


def cmd_unpin(args: argparse.Namespace) -> int:
    root, _ = open_repo(args.repo)
    path = Path(git_out(root, "rev-parse", "--absolute-git-dir")) / PIN_FILE
    try:
        path.unlink()
        print(f"unpinned {root}")
    except FileNotFoundError:
        print(f"{root} was not pinned")
    except OSError as error:
        raise RuntimeFailure(f"{path}: {error}") from error
    return EXIT_OK


def detect(ctx: Context) -> dict[str, object]:
    entries = [e for e in worktree_entries(ctx.root) if "bare" not in e]
    linked = [Path(str(e["worktree"])) for e in entries[1:]]
    dirs = sorted({str(p.parent) for p in linked})
    prefixes: dict[str, int] = {}
    for entry in entries:
        branch = entry.get("branch")
        if isinstance(branch, str):
            name = branch[len("refs/heads/"):]
            if "/" in name:
                prefix = name.split("/", 1)[0] + "/"
                prefixes[prefix] = prefixes.get(prefix, 0) + 1
    names = [p.name for p in linked]
    common_prefix = os.path.commonprefix(names) if len(names) > 1 else ""
    common_prefix = common_prefix[: common_prefix.rfind("-") + 1] if "-" in common_prefix else ""
    return {
        "base": ctx.base,
        "resolved_by": ctx.resolved_by,
        "worktree_dirs": dirs,
        "branch_prefixes_seen": dict(sorted(prefixes.items())),
        "suggested_strip_prefix": common_prefix,
        "unreachable": [str(p) for p in linked if not p.is_dir()],
    }


def cmd_init(args: argparse.Namespace) -> int:
    ctx = Context(args)
    found = detect(ctx)
    path = local_config_path(ctx.common, args.config)
    existing = read_json_file(path) or {}
    proposed = dict(existing)
    proposed["base"] = ctx.base
    content = json.dumps(proposed, indent=2, sort_keys=True) + "\n"
    current = path.read_text(encoding="utf-8") if path.is_file() else None

    print(f"base branch: {found['base']} (resolved by {found['resolved_by']})")
    print(f"worktree directories: {', '.join(found['worktree_dirs']) or 'none besides the main checkout'}")
    seen = found["branch_prefixes_seen"]
    assert isinstance(seen, dict)
    print("branch prefixes seen: " + (", ".join(f"{k} ({v})" for k, v in seen.items()) or "none"))
    if found["suggested_strip_prefix"]:
        print(f"worktree names share the prefix {found['suggested_strip_prefix']!r}; "
              "set \"strip_prefix\" to hide it")
    for missing in found["unreachable"]:
        print(f"not visible from here (do not prune): {missing}")
    print(f"config file: {path}")
    if current == content:
        print("config already up to date; nothing to write")
        return EXIT_OK
    print("would write:\n" + content.rstrip())

    if not args.yes:
        if not sys.stdin.isatty():
            print("not written: pass --yes to write it")
            return EXIT_OK
        answer = input(f"Write {path}? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("not written")
            return EXIT_OK
    try:
        path.write_text(content, encoding="utf-8")
    except OSError as error:
        raise RuntimeFailure(f"{path}: {error}") from error
    print(f"wrote {path}")
    print("tip: to make agents load this skill reliably, name the coordinator role and /tree-sentinel "
          "in the Project's or repository's custom instructions (not written automatically)")
    return EXIT_OK


# ---------------------------------------------------------------------------
# CLI


def positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number") from error
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return number


def non_negative_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number") from error
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or greater")
    return number


def build_parser() -> argparse.ArgumentParser:
    repo = argparse.ArgumentParser(add_help=False)
    repo.add_argument("--repo", required=True,
                      help="any worktree of the repository to inspect (required; there is no cwd default)")
    common = argparse.ArgumentParser(add_help=False, parents=[repo])
    common.add_argument("--base", help="base branch, overriding config and detection")
    common.add_argument("--config", help="repository config file to use instead of <git-common-dir>/tree-sentinel.json")
    output = argparse.ArgumentParser(add_help=False)
    output.add_argument("-o", "--output", choices=("table", "json", "yaml"), default="table",
                        help="output format (default: table; agents should parse json)")

    parser = argparse.ArgumentParser(
        prog="tree-sentinel",
        description="Keep watch over a repository's base branch and its worktrees. Read-only except for "
                    "this plugin's own config and pin files.",
        epilog="Exit codes: 0 success, 1 runtime error, 2 usage error, 3 poll timed out.",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="<subcommand>")

    p = sub.add_parser("init", parents=[common], help="detect settings and write the repository config after confirmation")
    p.add_argument("--yes", action="store_true", help="write without asking")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("check", parents=[common, output], help="status of the base branch and every worktree")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("watch", parents=[common], help="live terminal view; view-only, Ctrl-C to stop")
    p.add_argument("--interval", type=positive_float, default=5, help="refresh interval in seconds (default: 5)")
    p.add_argument("--once", action="store_true", help="render one frame and exit")
    p.set_defaults(func=cmd_watch)

    p = sub.add_parser("poll", parents=[common, output], help="block until the base branch moves")
    p.add_argument("--since", help="SHA to compare against (default: the base branch's current SHA)")
    p.add_argument("--interval", type=positive_float, default=10, help="seconds between checks (default: 10)")
    p.add_argument("--timeout", type=non_negative_float, default=0,
                   help="give up after this many seconds and exit 3 (default: 0, no limit)")
    p.set_defaults(func=cmd_poll)

    p = sub.add_parser("pin", parents=[common, output], help="pin this worktree so syncs and pollers skip it")
    p.add_argument("--reason", help="why the worktree stays on an older base")
    expiry = p.add_mutually_exclusive_group()
    expiry.add_argument("--until", help="ISO 8601 date-time, or a date meaning the end of that day, local time")
    expiry.add_argument("--for", dest="duration", help="duration such as 30m, 12h, 3d or 2w")
    p.set_defaults(func=cmd_pin)

    p = sub.add_parser("unpin", parents=[repo], help="remove this worktree's pin (exits 0 if there was none)")
    p.set_defaults(func=cmd_unpin)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except UsageError as error:
        print(f"tree-sentinel: {error}", file=sys.stderr)
        return EXIT_USAGE
    except RuntimeFailure as error:
        print(f"tree-sentinel: {error}", file=sys.stderr)
        return EXIT_RUNTIME


if __name__ == "__main__":
    raise SystemExit(main())
