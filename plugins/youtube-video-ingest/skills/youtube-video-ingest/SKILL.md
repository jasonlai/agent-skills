---
name: youtube-video-ingest
description: Ingest YouTube videos as durable, source-grounded knowledge by fetching metadata and captions with yt-dlp, preserving subtitle provenance and timestamped source snapshots, extracting claims, and updating the smallest relevant wiki notes, indexes, and ingest log. Use when a user asks to ingest, clip, archive, summarize into a knowledge base, or create lasting notes from a youtube.com, youtu.be, Shorts, or YouTube Live URL.
---

# YouTube Video Ingest

Preserve the source before synthesizing it. Treat captions as evidence with provenance, not as a ready-made knowledge note.

## Workflow

1. Read the target repository's `AGENTS.md`, root index, ingest contract, and matching templates before writing.
2. Resolve the canonical video URL and check whether the source is already held. Never overwrite an existing snapshot silently.
3. Fetch metadata and captions into a scratch directory. Run every script in this skill from the **plugin root** — the directory holding `pyproject.toml`, three levels above this file — so `uv` resolves the plugin's own locked environment:

   ```bash
   cd /path/to/youtube-video-ingest
   uv run --locked skills/youtube-video-ingest/scripts/fetch_youtube_source.py "VIDEO_URL" \
     --output-dir "/tmp/youtube-video-ingest-run" \
     --lang en
   ```

   The plugin's `pyproject.toml` and `uv.lock` pin `yt-dlp`. `uv` builds an isolated environment inside the plugin directory without touching the target repository. Running from anywhere else resolves the wrong project and creates a stray `.venv` there, so never omit the `cd`. Add `--allow-auto` only when manual captions are unavailable and automatic captions are acceptable.
4. Inspect the emitted manifest and VTT. Confirm title, channel, publication date, duration, chapters, selected language, and whether captions are manual or automatic.
5. Copy the VTT unchanged into the repository's raw/source area. Keep the full `info.json` in scratch unless the repository explicitly wants it; it contains bulky, ephemeral extraction data.
6. Create a compact source record that links the immutable caption snapshot and records provenance. Follow [references/wiki-ingest.md](references/wiki-ingest.md).
7. Read the relevant transcript sections. For long videos, extract ranges without rewriting the source:

   ```bash
   cd /path/to/youtube-video-ingest
   uv run --locked skills/youtube-video-ingest/scripts/read_vtt_range.py path/to/captions.vtt \
     --start 00:03:02 --end 00:15:00
   ```
8. Identify important takeaways before editing established synthesis. Attach timestamps to load-bearing claims.
9. Update the smallest relevant set of knowledge pages and backlinks. Update the root index only when the repository uses it for the resulting canonical note; do not add raw-source duplicates.
10. Append the ingest entry at the true end of the repository log, run its validator/linter, and inspect the diff. Commit only when asked.

## Evidence rules

- Prefer publisher/manual captions over automatic captions. Record the actual choice.
- Do not claim to have watched visuals when only captions were inspected. If a claim depends on a diagram, animation, equation, or on-screen demonstration, inspect the video or mark the limitation.
- Separate what the speaker states, what a cited upstream paper establishes, and the synthesis inferred from the video.
- Treat educational videos, interviews, podcasts, and research talks according to their evidence strength. Follow cited primary sources for consequential empirical claims.
- Preserve exact subtitle text only in the raw snapshot. Write downstream notes as synthesis with short quotations only when wording is load-bearing.
- Do not bypass authentication, paywalls, DRM, geographic restrictions, or unavailable captions. Do not download audio or video unless the user explicitly requests it.
- Respect copyright and access terms. Keep source snapshots within the authorized knowledge base; do not republish full captions.

## Failure handling

- If no manual captions exist, report the available languages. Use automatic captions only with `--allow-auto` or explicit user direction.
- If no captions exist, stop before synthesis unless the user authorizes an audio-transcription workflow. This skill does not invent a transcript.
- If the URL is a playlist, ingest one explicitly selected video at a time. The fetcher passes `--no-playlist` deliberately.
- If upstream captions change, create a dated or versioned snapshot and relate it to the earlier copy.
- If the locked `yt-dlp` version stops working, update and re-lock it in the plugin's `pyproject.toml`, validate on a real video, and release a new plugin version. Do not mutate an installed plugin or weaken provenance checks to force an output.

## Resources

- `scripts/fetch_youtube_source.py` — fetch metadata and one caption track, then emit a compact manifest.
- `scripts/read_vtt_range.py` — render a timestamp range for efficient source reading without modifying the VTT.
- [references/wiki-ingest.md](references/wiki-ingest.md) — source-record fields, claim discipline, and repository integration checklist.
