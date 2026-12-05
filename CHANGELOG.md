# Changelog

> Shipped work, newest first.

## Conventions
- Group by date (ISO `YYYY-MM-DD`).
- Each entry = one shipped change, written in past tense.
- Add the entry in the same PR as the change.
- Never edit historical entries; append a follow-up entry instead.

<!-- Newest first -->

## 2026-12-05
- Reports quote the paper's checked sentence or Jev's pick of the sentence that ties AI to the layoff, and name the source; keyword-picked quotes are no longer shown (ADR 0006)

## 2026-12-03
- Added a monthly `build_library` step that stores filing text and writes `data/library/reports.jsonl`: company, month and topic reports with verbatim, cited quotes
- Added a Cloudflare Worker that logs questions visitors send with "Ask us instead" (no IP stored; 365-day purge)
- Froze a 147-question set and pass bar (approved by Tanner) for the site's search eval

## 2026-11-14
- Scaffolded project from the project template
