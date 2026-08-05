# Wiki integration reference

## Caption selection

Use this precedence:

1. Manual/publisher caption in the requested language.
2. Manual caption in a user-approved fallback language.
3. Automatic caption only when explicitly allowed and clearly labelled.
4. Audio transcription only as a separate, user-authorized workflow.

Do not describe automatic captions as an authoritative transcript. Preserve the downloaded VTT unchanged so timestamps remain auditable.

## Minimal source record

Adapt field names to the repository's template. Do not add a status field when raw snapshots are outside the note-status schema.

```markdown
---
title: "Video title"
source: "https://www.youtube.com/watch?v=VIDEO_ID"
author:
  - "Channel name"
published: YYYY-MM-DD
retrieved: YYYY-MM-DD
upstream_version: "YouTube video VIDEO_ID; manual English subtitle track retrieved YYYY-MM-DD"
lang: en
tags:
  - video
---

# Source record

- **Canonical URL:** ...
- **Channel:** ...
- **Duration:** HH:MM:SS
- **Description:** ...
- **Transcript:** [English VTT subtitle snapshot](filename.en.vtt)
- **Transcript provenance:** Manual/publisher caption or automatic caption, with the selected language.

## Chapters

- 00:00 — Chapter title

## Source boundaries

State the source genre, what was inspected, what visual information was not inspected, and which claims require upstream verification.
```

## Claim discipline

- Cite source positions as `MM:SS–MM:SS` or `HH:MM:SS–HH:MM:SS`.
- Quote only when a number, definition, or qualification depends on exact wording.
- Mark interpretation explicitly when connecting the video to other knowledge.
- If the speaker summarizes a paper, treat the summary as evidence of what the speaker says, not automatically as evidence for the paper's result.
- Record missing demonstrations, deferred explanations, sponsor chapters, unclear caption passages, and visual-only arguments.

## Repository integration

Before writing:

- Read the root index to locate existing synthesis.
- Prefer updating an established concept over creating a near-duplicate.
- Use the repository's templates and closed status vocabularies.
- Preserve source snapshots under the repository's raw/source contract.

After writing:

- Link the canonical note to the raw video record.
- Add backlinks where they materially improve navigation.
- Update the root index only for canonical knowledge the index is meant to enumerate.
- Append an `ingest` log entry at the actual end of the log.
- Run the repository's link/schema/heading validator.
- Inspect `git diff --check`, rename detection, and working-tree scope.
- Do not commit unless asked.
