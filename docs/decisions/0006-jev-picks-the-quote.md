# 0006 — Jev picks the quote when the paper has none

**Status:** Accepted
**Date:** 2026-12-05
**Amends:** [ADR 0005](./0005-store-filing-text-for-quotes.md) (which quotes reports show)

## Context
ADR 0005 fell back to the first 3 sentences with an AI term when the paper had no checked quote. Tanner's review (LT-48) found that this misled readers. Block's February 2026 filing, labeled "AI will do the work", showed three Square product sentences. The sentence that supports its label was the 192nd of 378. 33 of 52 AI-cited filings used this fallback.

## Decision
Reports show, for each filing that cited AI or is unresolved:
1. the paper's checked quote (`paper_evidence`); else
2. the sentence Jev picks (`jev_evidence`); else
3. a line saying Jev did not find a sentence that clearly ties AI to the layoff (`jev_none`).

Each quote names its source: "checked in the paper's audit" or "picked by Jev". Keyword quotes (`ai_sentences`) stay in `sections.parquet` but are never shown.

The pick comes from a second Jev question (`jev/evidence.py`). Jev chooses one sentence, or none, from the same sentences it read to label the filing. A pick is shown only when Jev puts less than 0.2 on none. Picks below that line matched across two runs of the same 34 filings on 2026-12-04. Picks at or above it changed. `build-library` asks Jev for new filings each month, so its pod now gets `TYPESAFE_API_KEY`. The answers are cached, so a rerun makes no new calls.

## Consequences
- (positive) Block and others quote the sentence that supports their label. In a trial against the paper's 19 checked quotes, Jev's pick matched 14, and the keyword fallback matched 13. The other 5 were 4 "none" answers on AI-strategy filings and one arguably stronger sentence (Latch).
- (tradeoff) Intuit, CrowdStrike and HubSpot show no quote, because Jev was unsure. Tanner accepted this on 2026-12-04.
- (tradeoff) The backfill used 3 Jev requests, and a normal month adds about 1.
- (followup) Labels are unchanged. Jev's pick never changes a label (ADR 0004).

## Alternatives considered
- **Keep the keyword quotes, labeled as unchecked** — honest, but Block's page still shows product copy.
- **Rank sentences that mention jobs first** — tried; Block still lost ("reduce costs" matched), and Intuit got worse.
- **Hand-picked quotes approved by Tanner** — accurate, but needs a review step for every new filing.
- **Paper quotes only** — 33 of 52 AI-cited filings would lose their quotes.
