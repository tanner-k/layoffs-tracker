# 0005 — Store filing text so reports can quote filings verbatim

**Status:** Accepted
**Date:** 2026-12-02

## Context
The "Ask the tracker" library (design: `docs/superpowers/specs/2026-12-01-ask-the-tracker-design.md`) shows company reports that quote what each filing said about AI. `data/filings.parquet` holds labels and counts but no text. The paper's `evidence_quote` covers only 19 of the 51 AI-cited filings, and a quote must match the filing word for word.

## Decision
Store each filing's Item 2.05 section, its first EX-99 exhibit and up to 3 chosen quotes in `data/sections.parquet`:
- the paper's `evidence_quote` when it is verbatim in the fetched text, after whitespace normalization only;
- otherwise the first 3 sentences with an AI term, Item 2.05 first, then EX-99;
- otherwise no quote.

A one-time `backfill-text` command fetches every 2026 filing, every AI-cited filing and every audited filing. After that, the monthly `build-library` step adds each new month's filings from the SEC cache. Both fetch text only and never change a label.

## Consequences
- (positive) Every quote on the site can be checked against stored public SEC text.
- (tradeoff) About 1 MB of public SEC text is added to the repo. Older filings that are not AI-cited, not audited and not from 2026 get facts-only reports.
- (followup) ADR 0004 is unchanged: labels still come only from `filings.parquet`.

## Alternatives considered
- **Fetch text at question time** — needs a live server and SEC calls per visitor.
- **Paper quotes only** — would leave 32 of the 51 AI-cited filings without a quote.
