#!/usr/bin/env python3
# Dependencies come from the plugin's pyproject.toml and uv.lock, so run this
# from the plugin root: uv run --locked skills/<skill>/scripts/<script>.py
"""Fetch YouTube metadata and one VTT caption track into a scratch directory."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys

from pathlib import Path
from urllib.parse import urlparse


YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com"}


class FetchError(RuntimeError):
    pass


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, check=True, text=True, capture_output=True)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise FetchError(f"Command failed: {' '.join(command)}\n{detail}") from exc


def validate_url(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in YOUTUBE_HOSTS:
        raise FetchError(f"Expected a YouTube URL, got: {url}")


def resolve_ytdlp(args: argparse.Namespace) -> Path:
    if args.yt_dlp:
        candidate = Path(args.yt_dlp).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
        raise FetchError(f"yt-dlp is not executable: {candidate}")

    system_binary = shutil.which("yt-dlp")
    if system_binary:
        return Path(system_binary)
    raise FetchError(
        "yt-dlp was not found. Run this script with `uv run --script`, "
        "or pass --yt-dlp /path/to/yt-dlp."
    )


def choose_language(tracks: dict[str, object], requested: str) -> str | None:
    if requested in tracks:
        return requested
    requested_base = requested.split("-", 1)[0].lower()
    candidates = sorted(
        language for language in tracks
        if language.split("-", 1)[0].lower() == requested_base
    )
    return candidates[0] if candidates else None


def hms(seconds: int | float | None) -> str | None:
    if seconds is None:
        return None
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def iso_date(value: str | None) -> str | None:
    if not value or len(value) != 8 or not value.isdigit():
        return value
    return f"{value[:4]}-{value[4:6]}-{value[6:]}"


def fetch(args: argparse.Namespace) -> dict[str, object]:
    validate_url(args.url)
    ytdlp = resolve_ytdlp(args)
    version = run([str(ytdlp), "--version"]).stdout.strip()

    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    metadata = run([
        str(ytdlp), "--no-playlist", "--skip-download", "--dump-single-json", args.url,
    ])
    try:
        info = json.loads(metadata.stdout)
    except json.JSONDecodeError as exc:
        raise FetchError("yt-dlp returned invalid metadata JSON") from exc
    video_id = info.get("id")
    if not video_id:
        raise FetchError("yt-dlp metadata did not contain a video id")
    video_dir = output_dir / str(video_id)
    video_dir.mkdir(parents=True, exist_ok=True)
    info_path = video_dir / f"{video_id}.info.json"
    if info_path.exists():
        raise FetchError(
            f"Metadata snapshot already exists: {info_path}. Use a fresh output directory "
            "rather than overwriting an earlier extraction."
        )
    info_path.write_text(metadata.stdout.rstrip() + "\n", encoding="utf-8")
    template = str(output_dir / "%(id)s" / "%(id)s.%(ext)s")

    manual = info.get("subtitles") or {}
    automatic = info.get("automatic_captions") or {}
    selected = choose_language(manual, args.lang)
    caption_kind = "manual"
    caption_flag = "--write-subs"
    if selected is None and args.allow_auto:
        selected = choose_language(automatic, args.lang)
        caption_kind = "automatic"
        caption_flag = "--write-auto-subs"
    if selected is None:
        raise FetchError(
            f"No acceptable caption track for {args.lang!r}. "
            f"Manual: {sorted(manual)}. Automatic: {sorted(automatic)}. "
            "Use --allow-auto only if automatic captions are acceptable."
        )

    run([
        str(ytdlp), "--no-playlist", "--skip-download", caption_flag,
        "--sub-langs", selected, "--sub-format", "vtt", "--no-overwrites",
        "--output", template, args.url,
    ])

    caption_path = video_dir / f"{video_id}.{selected}.vtt"
    if not caption_path.is_file():
        caption_candidates = sorted(video_dir.glob(f"{video_id}.*.vtt"))
        if len(caption_candidates) != 1:
            raise FetchError(f"yt-dlp reported success but produced no unambiguous VTT under {video_dir}")
        caption_path = caption_candidates[0]

    manifest = {
        "id": info.get("id"),
        "title": info.get("title"),
        "canonical_url": info.get("webpage_url") or args.url,
        "channel": info.get("channel") or info.get("uploader"),
        "uploader": info.get("uploader"),
        "published": iso_date(info.get("upload_date")),
        "retrieved": dt.datetime.now(dt.timezone.utc).date().isoformat(),
        "duration_seconds": info.get("duration"),
        "duration": hms(info.get("duration")),
        "description": info.get("description"),
        "chapters": info.get("chapters") or [],
        "caption_language": selected,
        "caption_kind": caption_kind,
        "caption_path": str(caption_path),
        "info_path": str(info_path),
        "yt_dlp_version": version,
    }
    manifest_path = video_dir / f"{video_id}.ingest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("url", help="Canonical YouTube video URL")
    result.add_argument("--output-dir", required=True, help="Scratch output directory")
    result.add_argument("--lang", default="en", help="Requested caption language, default: en")
    result.add_argument("--allow-auto", action="store_true", help="Allow automatic captions when manual captions are unavailable")
    result.add_argument("--yt-dlp", help="Path to an existing yt-dlp executable")
    return result


def main() -> int:
    try:
        manifest = fetch(parser().parse_args())
    except FetchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
