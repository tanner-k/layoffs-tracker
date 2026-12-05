# data/

## Scope
- `filings.parquet` — one row per SEC 8-K Item 2.05 filing, paper rows through Sep 2026 then Jev rows
- `latest.json` — the metrics the portfolio page reads (`schema_version` 1)
- `sections.parquet` — each filing's Item 2.05 and Exhibit 99 text, plus verbatim quotes and their source; reports show only the paper's checked quote or Jev's pick ([ADR 0005](../docs/decisions/0005-store-filing-text-for-quotes.md), [ADR 0006](../docs/decisions/0006-jev-picks-the-quote.md))
- `library/reports.jsonl` — company, month and topic reports the portfolio renders as searchable pages
- `seed/` — the paper's two input files the history is built from

## Not in scope
- Raw SEC pages and Jev caches → the cluster's work volume, never committed
- Code → `src/layoffs_tracker/`

## Conventions
- Rows dated on or before 2026-09-30 are frozen paper rows; the pipeline never changes them
- Only the `publish` step commits here, as `data: refresh through YYYY-MM`; CI skips data-only commits

## Notes for agents
- A change to a past month shows up in this folder's git history; explain any you make
