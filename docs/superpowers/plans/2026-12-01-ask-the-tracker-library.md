# Ask the Tracker: Library and Retrieval Implementation Plan (LT-31)

> **Revised 2026-12-02 (Tanner: "Yes, switch to Pagefind").** Tasks 4 and 5 (embedding index,
> parity, threshold, retrieval eval) were built, reviewed, then removed: the portfolio now renders
> each report as a page and searches them with Pagefind (design doc, "Revision"). Tasks 1-3, 6 and
> 7 stand, with `build-library` writing only `data/library/reports.jsonl` and the Worker logging
> a result count instead of a score. The search eval moves to the portfolio (PORT-38).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the report library, its embedding index, the retrieval eval and the question-log
Worker, so a visitor's question can be matched to a report or logged.

**Architecture:**
- **Text and quotes:** a one-time backfill stores filing text and quotes in
  `data/sections.parquet`. The monthly DAG then extends it from the SEC cache.
- **Reports and index:** a new `build-library` step renders company, month and topic reports from
  the data, and embeds each report's summary with a pinned ONNX model. It writes
  `data/library/`, which the existing `publish` step pushes.
- **Retrieval:** at question time, the browser embeds the question with the same weights and takes
  the nearest report above a threshold that was tuned on a frozen question set.
- **Logging:** questions are logged to a free Cloudflare Worker.

**Tech Stack:**
- Python 3.12, polars, onnxruntime, tokenizers, pytest.
- Airflow `KubernetesPodOperator` on k3s.
- Cloudflare Workers (TypeScript, D1, the Rate Limiting binding), vitest.
- `@huggingface/transformers` 3.x, used only for the parity fixture.

**Spec:** `docs/superpowers/specs/2026-12-01-ask-the-tracker-design.md`, approved 2026-12-01.
This plan covers sections 1–4 and 8 (retrieval). The monthly agent, sections 5, 6 and 9, gets its
own plan as LT-38. The portfolio ask box is PORT-37.

**Branch:** `feature/ask-library`, cut from `main`, which has the 2026-10 data. Open the pull
request against `dev`, following the repo's flow. Commit per task. Push and open the pull request
only when Tanner asks.

**Onigiri:** Task 1 = LT-33 · Task 2 = LT-37 · Task 3 = LT-43 · Task 4 = LT-44 · Task 5 = LT-45 ·
Task 6 = LT-46 · Task 7 = LT-47 · LT-48 is Tanner's review. Claim each task before starting it.
Set its test target to the test named in its Interfaces block.

## Global Constraints

- **Cost:** $0. No paid service, and no billing on any account.
- **Frozen files:** this plan never writes `data/filings.parquet` or `data/latest.json`. After the
  last task, `git diff main -- data/filings.parquet data/latest.json` is empty.
- **Labels:** nothing here labels a filing. Labels come from `filings.parquet` only (ADR 0004).
- **Verbatim check:** "Verbatim" means equal after `normalize(s) = " ".join(s.split())`, applied
  to both the quote and the stored text. No other normalization is allowed.
- **Report ids:**
  - `company:<cik>`, using the 10-digit string as stored in `filings.parquet`;
  - `month:YYYY-MM`;
  - `topic:<slug>`, where the slugs are exactly `about`, `ai-share-by-year`, `ai-roles`, `method`
    and `warn`.
- **Embedding model:** `Xenova/all-MiniLM-L6-v2` at one pinned revision. The file is
  `onnx/model_quantized.onnx`, which transformers.js loads with `dtype: "q8"`. Mean pooling over
  the attention mask, L2-normalized, 384 dimensions. The browser must use the same revision and
  file.
- **Input lengths:** report summaries are at most 60 words, and questions at most 300 characters.
  This keeps every input under the tokenizer's truncation length, so Python and the browser
  tokenize identically.
- **Library files are byte-stable:**
  - reports are sorted by id;
  - JSON is written with `sort_keys=True` and `ensure_ascii=False`;
  - vectors are rounded to 4 decimals before being written.

  A re-run with no new filings must leave `data/library/` unchanged, so `publish` pushes nothing.
- **SEC requests:** go through the existing `sec.Fetcher`, with its throttle, cache and
  `SEC_USER_AGENT`.
- **Python style:** type hints everywhere, `mypy --strict`, ruff with line length 100, and
  `scripts/check.sh` green with coverage of at least 80%.
- **Worker:** stores no IP address and no contact details. Questions are at most 300 characters,
  and rows are deleted after 365 days.

## Review Focus

1. **Unresolved live filing** (`ai_reason` null): it is described as unresolved. It is never
   called "cited AI" or "did not cite AI". The test is in Task 3.
2. **Non-verbatim paper `evidence_quote`:** when it isn't found in the fetched text, the filing
   falls back to AI-term sentences. The non-verbatim quote is never shown. The test is in Task 2.
3. **Filing with no main document:** it produces a facts-only company report with no quotes and no
   crash. The tests are in Tasks 2 and 3.
4. **Re-run with no new filings:** it leaves every file in `data/library/` byte-identical. The tests
   are in Tasks 4 and 6.
5. **Bad posts to the Worker:** an empty question, a 301-character question, a non-JSON body or the
   wrong `Origin` gets 400 or 403, and nothing is stored. The test is in Task 7.

## Files

| Path | Responsibility |
|---|---|
| `evals/retrieval_questions.jsonl`, `evals/pass_bar.json` | Frozen question set and pass bar (Task 1) |
| `src/layoffs_tracker/sections.py` | Filing text, quote selection, the backfill targets (Task 2) |
| `src/layoffs_tracker/library/reports.py` | Report dataclasses and the company, month and topic templates (Task 3) |
| `src/layoffs_tracker/library/embed.py` | Model download, the embedder, index read and write, `build_library` (Task 4) |
| `src/layoffs_tracker/library/retrieve.py` | Matching, scoring, Wilson intervals, threshold tuning (Task 5) |
| `scripts/embed_reference/` | Node script that writes the transformers.js parity fixture (Task 4) |
| `src/layoffs_tracker/cli.py` | New subcommands: `backfill-text`, `fetch-model`, `build-library`, `eval-retrieval` |
| `dags/layoffs_monthly.py`, `Dockerfile` | The `build-library` step and the model baked into the image (Task 6) |
| `worker/` | Question-log Worker (Task 7) |
| `docs/decisions/0005-store-filing-text-for-quotes.md` | ADR (Task 2) |

---

### Task 1: Freeze the retrieval question set and pass bar (LT-33)

This is a human gate: no later task starts until Tanner approves the set.

**Files:**
- Create: `evals/retrieval_questions.jsonl`, `evals/pass_bar.json`, `tests/test_eval_set.py`

**Interfaces:**
- Produces: one JSON object per line:

  ```json
  {"id": "q001", "question": "<= 300 chars", "expected": ["company:0000012345", "month:2026-03"],
   "split": "dev", "author": "claude"}
  ```

  - `expected` is empty for out-of-scope questions.
  - `split` is `dev` or `test`.
  - `author` is `claude` or `tanner`.
- Produces: `pass_bar.json`:

  ```json
  {"wrong_report_max": 0.05, "in_scope_answer_min": 0.70, "out_of_scope_shown_max": 0.10,
   "hard": ["wrong_report_max", "out_of_scope_shown_max"],
   "questions_sha256": "<sha256 of retrieval_questions.jsonl>",
   "approved_by": null, "approved_on": null}
  ```

- Test target: `tests/test_eval_set.py::test_pass_bar_is_approved_and_frozen`.

- [ ] **Step 1: Write the failing tests**

```python
QUESTIONS = Path("evals/retrieval_questions.jsonl")
BAR = Path("evals/pass_bar.json")
ID_RE = re.compile(r"^(company:\d{10}|month:\d{4}-\d{2}|topic:(about|ai-share-by-year|ai-roles|method|warn))$")

def test_question_set_shape() -> None:
    qs = [json.loads(l) for l in QUESTIONS.read_text().splitlines()]
    in_scope = [q for q in qs if q["expected"]]
    assert len(in_scope) >= 80 and len(qs) - len(in_scope) >= 40
    assert len({q["id"] for q in qs}) == len(qs)
    assert all(0 < len(q["question"]) <= 300 for q in qs)
    assert all(ID_RE.match(e) for q in qs for e in q["expected"])
    for group in (in_scope, [q for q in qs if not q["expected"]]):
        dev = sum(q["split"] == "dev" for q in group)
        assert abs(dev - len(group) / 2) <= 3

def test_every_audited_filing_has_a_question() -> None:
    seed = pl.read_parquet("data/seed/sec_8k_ai_reason_2019.parquet").filter(pl.col("audited"))
    ciks = pl.read_parquet("data/filings.parquet").join(seed.select("adsh"), on="adsh")["cik"]
    expected = {e for l in QUESTIONS.read_text().splitlines() for e in json.loads(l)["expected"]}
    assert {f"company:{c}" for c in ciks} <= expected

def test_pass_bar_is_approved_and_frozen() -> None:
    bar = json.loads(BAR.read_text())
    assert bar["approved_by"] == "Tanner" and bar["approved_on"]
    assert bar["questions_sha256"] == hashlib.sha256(QUESTIONS.read_bytes()).hexdigest()
```

- [ ] **Step 2: Run them and see them fail**
  - Run: `uv run pytest tests/test_eval_set.py -v`
  - Expected: FAIL, with `FileNotFoundError: evals/retrieval_questions.jsonl`.

- [ ] **Step 3: Draft the set**
  - **Audited filings:** one question per audited filing (60), worded like "Did {company} cite
    AI in its {Month YYYY} layoff filing?". Expected: `[company:<cik>, month:<YYYY-MM>]`.
  - **More in-scope questions:** at least 20, in varied wording, about months, topics and
    companies:
    - "How many companies filed layoff notices in April 2020?" → `[month:2020-04]`
    - "What does 'reinvest in AI' mean here?" → `[topic:ai-roles]`
    - "What share of 2026 layoffs cited AI?" → `[topic:ai-share-by-year]`
  - **Out-of-scope questions:** at least 40. Include general AI-economy questions, companies with
    no Item 2.05 filing, WARN questions about a single company, and nonsense.
  - **Split:** stratify in-scope and out-of-scope separately. Assign dev or test by the parity of
    `int(sha256(id), 16)`. Use `author: "claude"`.
  - Write `pass_bar.json` with the values above, the file's sha256 and `approved_by: null`.

- [ ] **Step 4: Run the tests**
  - Run: `uv run pytest tests/test_eval_set.py -v`
  - Expected: the two shape tests PASS. `test_pass_bar_is_approved_and_frozen` FAILS on
    `approved_by`.

- [ ] **Step 5: Commit**

```bash
git add evals tests/test_eval_set.py
git commit -m "test: draft the retrieval question set and pass bar for Tanner's review"
```

- [ ] **Step 6: STOP. Tanner reviews (about 30 minutes)**
  - He edits questions and adds about 10 of his own with `author: "tanner"`.
  - He confirms or changes the bar numbers.
  - Then set `approved_by: "Tanner"`, `approved_on: "<date>"` and the new `questions_sha256`.
  - Record his approval with `oni memory record`, quoting his words.

- [ ] **Step 7: Run the tests again and commit**
  - Run: `uv run pytest tests/test_eval_set.py -v`
  - Expected: all 3 PASS.
  - Commit: `test: freeze the retrieval question set (approved by Tanner)`

---

### Task 2: Store filing text and quotes (LT-37)

**Files:**
- Create: `src/layoffs_tracker/sections.py`, `tests/test_sections.py`,
  `docs/decisions/0005-store-filing-text-for-quotes.md`, `data/sections.parquet`
- Modify: `src/layoffs_tracker/cli.py` (the `backfill-text` subcommand),
  `docs/architecture.md` (the `data/` paragraph and a link to ADR 0005)

**Interfaces:**
- Consumes:
  - `sec.Fetcher`, `sec.Listing`, `sec.list_filings(fetch, months)`;
  - `sec.main_doc_text`, `sec.item_205_section`, `sec.ex99_text`, `sec.AI_TERMS`;
  - `jev.label.split_sentences`;
  - `months.month_end`.
- Produces:
  - `SECTIONS_SCHEMA = {"adsh": Utf8, "item_205_text": Utf8, "ex99_text": Utf8, "quotes": List(Utf8), "quote_source": Utf8}`
    - `quote_source` is one of `"paper_evidence"`, `"ai_sentences"` or `"none"`.
  - `SECTIONS_PATH = Path("data/sections.parquet")`
  - `normalize(s: str) -> str`
  - `is_verbatim(quote: str, *texts: str) -> bool`
  - `ai_sentences(item_205: str, ex99: str, limit: int = 3) -> list[str]`
  - `filing_text(fetch: Fetcher, listing: Listing) -> tuple[str, str] | None`
    - Returns `None` when there is no main document.
  - `section_row(adsh: str, texts: tuple[str, str] | None, evidence: str | None) -> dict[str, object]`
  - `build_sections(listings: Sequence[Listing], fetch: Fetcher, evidence: Mapping[str, str]) -> pl.DataFrame`
  - `merge_sections(old: pl.DataFrame, new: pl.DataFrame) -> pl.DataFrame`
    - Keeps every old row, adds new `adsh` values, and sorts by `adsh`.
  - `listings_from(raw: pl.DataFrame) -> list[Listing]`
    - Rows of `FILINGS_RAW_SCHEMA` become `Listing` values. Task 6 uses it.
  - `backfill_targets(seed: pl.DataFrame) -> set[str]`
    - Every 2026 filing, every AI-cited filing (`ai_reason_audited`) and every audited filing.
- Test target: `tests/test_sections.py::test_non_verbatim_evidence_falls_back_to_ai_sentences`.

- [ ] **Step 1: Write the failing tests**

```python
def test_evidence_quote_used_when_verbatim() -> None:
    row = section_row("a-1", ("We  will invest in\nAI tools. Other text.", ""), "will invest in AI tools.")
    assert row["quotes"] == ["will invest in AI tools."] and row["quote_source"] == "paper_evidence"

def test_non_verbatim_evidence_falls_back_to_ai_sentences() -> None:
    row = section_row("a-1", ("Costs fall. Automation will handle intake.", ""), "AI will replace staff.")
    assert row["quotes"] == ["Automation will handle intake."] and row["quote_source"] == "ai_sentences"

def test_missing_main_document_gives_an_empty_row() -> None:
    row = section_row("a-1", None, "anything")
    assert (row["item_205_text"], row["ex99_text"], row["quotes"], row["quote_source"]) == ("", "", [], "none")

def test_ai_sentences_take_item_205_before_ex99_and_cap_at_three() -> None:
    item = "AI one. Plain. AI two."
    ex99 = "AI three. AI four."
    assert ai_sentences(item, ex99) == ["AI one.", "AI two.", "AI three."]

def test_merge_keeps_existing_rows() -> None:
    old = pl.DataFrame([section_row("a", ("Old AI text.", ""), None)], schema=SECTIONS_SCHEMA)
    new = pl.DataFrame([section_row("a", ("New AI text.", ""), None), section_row("b", None, None)], schema=SECTIONS_SCHEMA)
    out = merge_sections(old, new)
    assert out["adsh"].to_list() == ["a", "b"] and out["item_205_text"][0] == "Old AI text."

def test_backfill_targets_cover_2026_ai_and_audit() -> None:
    seed = pl.read_parquet("data/seed/sec_8k_ai_reason_2019.parquet")
    t = backfill_targets(seed)
    assert set(seed.filter(pl.col("file_date").dt.year() == 2026)["adsh"]) <= t
    assert set(seed.filter(pl.col("ai_reason_audited").fill_null(False))["adsh"]) <= t
    assert set(seed.filter(pl.col("audited"))["adsh"]) <= t

def test_backfill_cli_writes_sections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ...  # FakeFetcher with one search hit and one doc; a seed with that adsh as a target;
    # run main(["backfill-text", "--work", ..., "--out", out, "--seed", seed_path]);
    # assert one row, quote_source "ai_sentences" and the quote verbatim in item_205_text.
```

- [ ] **Step 2: Run them and see them fail**
  - Run: `uv run pytest tests/test_sections.py -v`
  - Expected: FAIL, with `ModuleNotFoundError: layoffs_tracker.sections`.

- [ ] **Step 3: Implement `sections.py` and `cmd_backfill_text`**
  - `backfill-text --work DIR --out PATH --seed PATH`. The defaults are `SECTIONS_PATH` and
    `seed.AI_REASON_SEED`.
  - It lists the months that contain a target, via `list_filings` with `(month_start,
    month_end)` pairs.
  - It keeps listings whose `adsh` is a target, then builds rows. `evidence` comes from the seed's
    non-null `evidence_quote`.
  - It merges with the existing `--out` file, writes, and logs the targets that were not found.

- [ ] **Step 4: Run the tests**
  - Run: `uv run pytest tests/test_sections.py -v`
  - Expected: PASS.

- [ ] **Step 5: Run the real backfill**
  - It uses the approved `SEC_USER_AGENT` from `.env`:

```bash
set -a; . ./.env; set +a
uv run layoffs-tracker backfill-text --work /tmp/lt-backfill --out data/sections.parquet
```

  - Expected:
    - about 200 targets;
    - a log line `N targets not found`, with N small and listed;
    - `uv run python -c "import polars as pl; d=pl.read_parquet('data/sections.parquet'); print(d.height, d['quote_source'].value_counts())"`
      shows rows for at least 95% of the targets.

- [ ] **Step 6: Write ADR 0005**
  - Context: the site needs verbatim quotes, but `filings.parquet` holds no text.
  - Decision: store the Item 2.05 and EX-99 text plus the chosen quotes. The backfill fetches text
    only and never changes a label.
  - Consequences: about 1 MB of public SEC text is added to the repo. ADR 0004 is unchanged.
  - Link it from `docs/architecture.md`.

- [ ] **Step 7: Run the full check and commit**
  - Run: `scripts/check.sh`
  - Expected: green.

```bash
git add src/layoffs_tracker/sections.py src/layoffs_tracker/cli.py tests/test_sections.py data/sections.parquet docs/decisions/0005-store-filing-text-for-quotes.md docs/architecture.md
git commit -m "feat: store filing text and verbatim quotes, with a one-time backfill"
```

---

### Task 3: Company, month and topic reports (LT-43)

**Files:**
- Create: `src/layoffs_tracker/library/__init__.py` (empty),
  `src/layoffs_tracker/library/reports.py`, `tests/test_reports.py`

**Interfaces:**
- Consumes:
  - `sections.SECTIONS_SCHEMA`, `sections.is_verbatim`;
  - `schema.FILINGS_SCHEMA`;
  - `metrics.FIRST_MONTH`;
  - the shape of `latest.json` (`sec_monthly`, `ai_yearly`, `warn_monthly`, `method_switch`,
    `data_through`).
- Produces:
  - `@dataclass(frozen=True) class Citation: adsh: str; quote: str`
  - `@dataclass(frozen=True) class Report`, with fields:
    - `id: str`
    - `kind: Literal["company", "month", "topic", "answer"]`
    - `title: str`
    - `summary: str`
    - `body_md: str`
    - `url: str | None`
    - `citations: tuple[Citation, ...]`
  - `ROLE_WORDS: dict[str, str]`, which maps:
    - `ai_does_work` → "AI or automation will do the work";
    - `reinvest_in_ai` → "savings moved into AI";
    - `ai_strategy_framing` → "AI-era strategy framing".
  - `label_words(ai_reason: bool | None, ai_role: str | None) -> str`
  - `edgar_index_url(cik: str, adsh: str) -> str`
    - Returns `https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh without dashes}/{adsh}-index.htm`.
  - `company_reports(filings: pl.DataFrame, sections: pl.DataFrame) -> list[Report]`
  - `month_reports(filings: pl.DataFrame, sections: pl.DataFrame, latest: dict[str, Any]) -> list[Report]`
  - `topic_reports(latest: dict[str, Any]) -> list[Report]`
  - `build_reports(filings, sections, latest) -> list[Report]`
    - The concatenation of the above, sorted by `id`.
  - `write_reports(reports: Sequence[Report], path: Path) -> None`
    - One JSON object per line.
  - `read_reports(path: Path) -> list[Report]`
  - `MAX_SUMMARY_WORDS = 60`
- Copy rules:
  - Each summary starts with the title.
  - Company summaries name every company name the CIK has used.
  - Filing months are written as "March 2026".
  - Citations appear only for filings where `ai_reason` is true or null.
- Test target: `tests/test_reports.py::test_unresolved_is_never_called_cited_or_not_cited`.

- [ ] **Step 1: Write the failing tests**

```python
def test_unresolved_is_never_called_cited_or_not_cited() -> None:
    w = label_words(None, None)
    assert "unresolved" in w and "cited AI" not in w and "did not cite" not in w
    assert label_words(True, "reinvest_in_ai") == "cited AI: savings moved into AI"
    assert label_words(False, None) == "did not cite AI"

def test_company_report_uses_latest_name_and_lists_old_names() -> None:
    # two filings, same cik, names "Old Co" (2020) and "New Co" (2026)
    r = company_reports(filings, sections)[0]
    assert r.id == "company:0000012345" and r.title == "New Co" and "Old Co" in r.summary

def test_quotes_only_for_cited_or_unresolved_filings() -> None:
    # a cited, an unresolved and a not-cited filing, each with AI sentences stored
    cited = {c.adsh for c in company_reports(filings, sections)[0].citations}
    assert cited == {"cited-adsh", "unresolved-adsh"}

def test_company_without_text_has_facts_and_no_quotes() -> None:
    r = company_reports(filings_one_row, sections_empty_row)[0]
    assert r.citations == () and "March 2026" in r.body_md and r.url

def test_month_counts_match_latest() -> None:
    filings, sections, latest = real_data()
    by_id = {r.id: r for r in month_reports(filings, sections, latest)}
    for m in latest["sec_monthly"]:
        assert f"{m['filings']} " in by_id[f"month:{m['month']}"].summary

def test_summaries_are_short_and_citations_verbatim() -> None:
    filings, sections, latest = real_data()
    text = {r["adsh"]: (r["item_205_text"], r["ex99_text"]) for r in sections.iter_rows(named=True)}
    for r in build_reports(filings, sections, latest):
        assert len(r.summary.split()) <= MAX_SUMMARY_WORDS and r.summary.startswith(r.title)
        assert all(is_verbatim(c.quote, *text[c.adsh]) for c in r.citations)

def test_topic_ids_are_exactly_the_five_slugs() -> None:
    _, _, latest = real_data()
    assert [r.id for r in topic_reports(latest)] == ["topic:about", "topic:ai-roles", "topic:ai-share-by-year", "topic:method", "topic:warn"]

def test_reports_write_identical_bytes_twice(tmp_path: Path) -> None:
    reports = build_reports(*real_data())
    write_reports(reports, tmp_path / "a.jsonl"); write_reports(reports, tmp_path / "b.jsonl")
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()
    assert read_reports(tmp_path / "a.jsonl") == reports
```

  - `real_data()` reads `data/filings.parquet`, `data/sections.parquet` and `data/latest.json`.

- [ ] **Step 2: Run them and see them fail**
  - Run: `uv run pytest tests/test_reports.py -v`
  - Expected: FAIL, with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `reports.py`**
  - Month counts must use the same filter as `metrics.sec_monthly`: original, non-amendment
    filings. Read that function and reuse its filter.
  - Topic copy is fixed text plus numbers from `latest`. The `method` topic explains:
    - paper-audited labels run through 2026-09;
    - Jev labels run from 2026-10, with a low-to-high band for unresolved filings;
    - recent months can still rise as late filings arrive.
  - Tanner reviews all topic copy at LT-48.

- [ ] **Step 4: Run the tests**
  - Run: `uv run pytest tests/test_reports.py -v`
  - Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/layoffs_tracker/library tests/test_reports.py
git commit -m "feat: company, month and topic reports with verbatim citations"
```

---

### Task 4: Embedding index and browser parity (LT-44)

**Files:**
- Create: `src/layoffs_tracker/library/embed.py`, `tests/test_embed.py`,
  `scripts/embed_reference/package.json`, `scripts/embed_reference/index.mjs`,
  `tests/fixtures/embed_reference.json`
- Modify:
  - `pyproject.toml` / `uv.lock`: run `uv add onnxruntime tokenizers`.
  - `src/layoffs_tracker/cli.py`: add `fetch-model` and the `make_embedder()` factory.
  - `tests/fakes.py`: add `FakeEmbedder`.
  - `.github/workflows/ci.yml`: add `actions/cache` for `~/.cache/layoffs-tracker`, keyed on
    `MODEL_REVISION`.
  - `.gitignore`: add `scripts/embed_reference/node_modules`.

**Interfaces:**
- Consumes: `reports.Report`, `reports.build_reports`, `reports.write_reports`,
  `sections.SECTIONS_PATH`.
- Produces:
  - Model constants:
    - `MODEL_REPO = "Xenova/all-MiniLM-L6-v2"`;
    - `MODEL_REVISION = "<40-char commit, pinned in Step 3>"`;
    - `MODEL_FILES: dict[str, str]`, which maps `onnx/model_quantized.onnx` and `tokenizer.json`
      to their sha256 hashes;
    - `DIM = 384`;
    - `JS_PACKAGE = "@huggingface/transformers@<exact 3.x version>"`.
  - `model_dir() -> Path`: `$LAYOFFS_MODEL_DIR`, or else
    `~/.cache/layoffs-tracker/model/<MODEL_REVISION>`.
  - `fetch_model(dest: Path) -> Path`
    - Downloads `https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{file}` with
      `urllib`.
    - Verifies sha256 and raises `ValueError` on a mismatch.
    - Skips files that are already present and valid.
  - `class Embedder(Protocol)`: `def embed(self, texts: Sequence[str]) -> np.ndarray`
    - Returns shape `(n, DIM)`, float32, unit rows.
  - `class OnnxEmbedder`: `__init__(self, model: Path)`, and `embed` as above.
    - Inputs are `input_ids`, `attention_mask` and `token_type_ids` (zeros), padded per batch.
    - Mean-pool `last_hidden_state` over the mask, then L2-normalize.
  - `LIBRARY_DIR = Path("data/library")`
  - `write_index(ids: Sequence[str], vectors: np.ndarray, out_dir: Path, threshold: float) -> None`
    - Writes `index.bin`: float32 little-endian, row-major, rounded to 4 decimals.
    - Writes `index.json`: `{"model", "revision", "file", "dtype": "q8", "js_package", "dim", "count", "ids", "threshold"}`.
  - `read_index(out_dir: Path) -> tuple[list[str], np.ndarray, float]`
  - `build_library(filings: pl.DataFrame, sections: pl.DataFrame, latest: dict[str, Any], embedder: Embedder, out_dir: Path, threshold: float) -> int`
    - Writes `reports.jsonl`, `index.bin` and `index.json`, and returns the report count.
- Test target: `tests/test_embed.py::test_matches_transformers_js_reference`.

- [ ] **Step 1: Write the failing tests**

```python
def test_fetch_model_rejects_a_bad_checksum(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(embed, "_download", lambda url: b"not the model")
    with pytest.raises(ValueError, match="sha256"):
        fetch_model(tmp_path)

def test_vectors_are_unit_rows(embedder: OnnxEmbedder) -> None:
    v = embedder.embed(["Acme cut 300 jobs.", "Did Acme cite AI?"])
    assert v.shape == (2, DIM) and np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-5)

def test_matches_transformers_js_reference(embedder: OnnxEmbedder) -> None:
    ref = json.loads(Path("tests/fixtures/embed_reference.json").read_text())
    assert (ref["model"], ref["revision"], ref["dtype"]) == (MODEL_REPO, MODEL_REVISION, "q8")
    v = embedder.embed(ref["texts"])
    assert all(float(a @ np.array(b)) >= 0.999 for a, b in zip(v, ref["vectors"], strict=True))

def test_index_round_trips(tmp_path) -> None:
    vecs = np.eye(3, DIM, dtype=np.float32)
    write_index(["a", "b", "c"], vecs, tmp_path, 0.5)
    ids, back, t = read_index(tmp_path)
    assert ids == ["a", "b", "c"] and np.array_equal(back, vecs) and t == 0.5

def test_build_twice_is_byte_identical(tmp_path, embedder: OnnxEmbedder) -> None:
    for out in ("a", "b"):
        build_library(*real_data(), embedder, tmp_path / out, 0.5)
    for f in ("reports.jsonl", "index.bin", "index.json"):
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes()
```

  - `embedder` is a session-scoped fixture: `OnnxEmbedder(fetch_model(model_dir()))`.

- [ ] **Step 2: Run them and see them fail**
  - Run: `uv run pytest tests/test_embed.py -v`
  - Expected: FAIL, with `ModuleNotFoundError`.

- [ ] **Step 3: Pin the model**
  - Look up the current commit of `Xenova/all-MiniLM-L6-v2`:
    `curl -s https://huggingface.co/api/models/Xenova/all-MiniLM-L6-v2 | jq -r .sha`.
  - Download both files at that commit, and record their sha256 hashes in `MODEL_FILES`.

- [ ] **Step 4: Implement `embed.py`, `fetch-model` and `FakeEmbedder`**
  - `fetch-model --dest DIR` calls `fetch_model`.
  - `FakeEmbedder` returns deterministic unit vectors from a sha256 of each text, for CLI tests.

- [ ] **Step 5: Write the parity fixture**
  - `scripts/embed_reference/package.json` pins `JS_PACKAGE` exactly.
  - `index.mjs` builds:
    `pipeline("feature-extraction", MODEL_REPO, { revision: MODEL_REVISION, dtype: "q8" })`.
  - It embeds these 5 texts with `{ pooling: "mean", normalize: true }`:
    - a company summary;
    - a month summary;
    - a short question;
    - a 300-character question;
    - a text with curly quotes.
  - It prints `{model, revision, dtype, texts, vectors}`.
  - Run:

```bash
npm --prefix scripts/embed_reference ci && node scripts/embed_reference/index.mjs > tests/fixtures/embed_reference.json
```

- [ ] **Step 6: Run the tests**
  - Run: `uv run pytest tests/test_embed.py -v`
  - Expected: PASS. If the parity test fails, the Python pooling or tokenization differs from
    transformers.js. Fix the Python side; never loosen 0.999.

- [ ] **Step 7: Run the full check and commit**
  - Run: `scripts/check.sh`
  - Expected: green.

```bash
git add src/layoffs_tracker/library/embed.py src/layoffs_tracker/cli.py tests scripts/embed_reference pyproject.toml uv.lock .github/workflows/ci.yml .gitignore
git commit -m "feat: embed reports with a pinned ONNX model that matches transformers.js"
```

---

### Task 5: Retrieval eval, threshold and CI gate (LT-45)

**Files:**
- Create: `src/layoffs_tracker/library/retrieve.py`, `tests/test_retrieve.py`,
  `evals/results/retrieval-test-<date>.json`, and the first `data/library/*` files
- Modify: `src/layoffs_tracker/cli.py` (the `build-library --local` and `eval-retrieval`
  subcommands)

**Interfaces:**
- Consumes: `embed.read_index`, `embed.build_library`, `embed.OnnxEmbedder`, and Task 1's files.
- Produces:
  - `@dataclass(frozen=True) class Question: id: str; question: str; expected: tuple[str, ...]; split: str; author: str`
  - `load_questions(path: Path) -> list[Question]`
  - `top_match(ids: Sequence[str], vectors: np.ndarray, q: np.ndarray) -> tuple[str, float]`
    - Uses the dot product, since rows are unit length.
  - `wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]`
  - `@dataclass(frozen=True) class Rates`, with fields:
    - `wrong_report: float`, `wrong_report_ci: tuple[float, float]`, `n_shown: int`
    - `in_scope_answer: float`, `in_scope_answer_ci: tuple[float, float]`, `n_in: int`
    - `out_of_scope_shown: float`, `out_of_scope_shown_ci: tuple[float, float]`, `n_out: int`
  - `score(questions: Sequence[Question], matches: Mapping[str, tuple[str, float]], threshold: float) -> Rates`
    - A report is shown when `score >= threshold`.
    - "Wrong" means a shown in-scope report whose id is not in `expected`.
    - `wrong_report` is wrong in-scope shows divided by all in-scope shows.
    - A rate with a zero denominator is `0.0`, and `wilson(0, 0)` returns `(0.0, 1.0)`.
  - `tune_threshold(questions: Sequence[Question], matches: Mapping[str, tuple[str, float]], bar: dict[str, Any]) -> float`
    - Returns the lowest candidate (the distinct match scores, ascending) whose `wrong_report` and
      `out_of_scope_shown` meet the bar.
  - `THRESHOLD: float`, set in Step 6.
- CLI:
  - `build-library --local` builds from `data/` in the working tree into `data/library/`, with
    `THRESHOLD`.
  - `eval-retrieval --split dev|test [--tune]` prints `Rates` as JSON. Without `--tune`, it writes
    `evals/results/retrieval-<split>-<date>.json`.
- Test target: `tests/test_retrieve.py::test_retrieval_meets_hard_bars`.

- [ ] **Step 1: Write the failing tests**

```python
def test_wilson_known_values() -> None:
    assert wilson(0, 40) == pytest.approx((0.0, 0.0876), abs=1e-4)
    assert wilson(5, 100) == pytest.approx((0.0215, 0.1118), abs=1e-4)

def test_score_counts_wrong_shows_and_abstentions() -> None:
    qs = [Question("a", "?", ("x",), "dev", "claude"), Question("b", "?", ("y",), "dev", "claude"),
          Question("c", "?", (), "dev", "claude")]
    r = score(qs, {"a": ("x", 0.9), "b": ("z", 0.8), "c": ("x", 0.2)}, threshold=0.5)
    assert (r.wrong_report, r.in_scope_answer, r.out_of_scope_shown) == (0.5, 1.0, 0.0)

def test_tune_picks_the_lowest_threshold_meeting_the_bar() -> None:
    qs = [Question("a", "?", ("x",), "dev", "c"), Question("b", "?", ("y",), "dev", "c")]
    bar = {"wrong_report_max": 0.0, "out_of_scope_shown_max": 0.0}
    assert tune_threshold(qs, {"a": ("x", 0.9), "b": ("z", 0.6)}, bar) == 0.9

def test_every_expected_id_exists_in_the_library() -> None:
    ids, _, _ = read_index(LIBRARY_DIR)
    assert {e for q in load_questions(QUESTIONS) for e in q.expected} <= set(ids)

def test_retrieval_meets_hard_bars(embedder: OnnxEmbedder) -> None:
    ids, vecs, threshold = read_index(LIBRARY_DIR)
    bar = json.loads(Path("evals/pass_bar.json").read_text())
    qs = load_questions(QUESTIONS)
    qv = embedder.embed([q.question for q in qs])
    matches = {q.id: top_match(ids, vecs, v) for q, v in zip(qs, qv, strict=True)}
    r = score(qs, matches, threshold)
    assert r.wrong_report <= bar["wrong_report_max"]
    assert r.out_of_scope_shown <= bar["out_of_scope_shown_max"]
```

- [ ] **Step 2: Run them and see them fail**
  - Run: `uv run pytest tests/test_retrieve.py -v`
  - Expected: FAIL, with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `retrieve.py` and the two subcommands**
  - Set `THRESHOLD = 1.0` for now.

- [ ] **Step 4: Run the unit tests**
  - Run: `uv run pytest tests/test_retrieve.py -k "wilson or score or tune" -v`
  - Expected: PASS.

- [ ] **Step 5: Build the library and tune on dev only**
  - Run:
    `uv run layoffs-tracker build-library --local && uv run layoffs-tracker eval-retrieval --split dev --tune`
  - Expected: it prints the chosen threshold and the dev `Rates`.
  - If no candidate meets the bar on dev, STOP and report the dev numbers to Tanner. Don't change
    the bar.

- [ ] **Step 6: Set the threshold, rebuild and score test once**
  - Set `THRESHOLD` to the tuned value, then run:
    `uv run layoffs-tracker build-library --local && uv run layoffs-tracker eval-retrieval --split test`
  - Expected: `evals/results/retrieval-test-<date>.json` is written.
  - This is the one scored test run for this version. If a hard bar fails, STOP and report to
    Tanner. Don't retune on the test numbers. Per the spec, a fresh test set is written if tuning
    continues.

- [ ] **Step 7: Run the full check and commit**
  - Run: `scripts/check.sh`
  - Expected: green, with `test_retrieval_meets_hard_bars` included.

```bash
git add src/layoffs_tracker/library/retrieve.py src/layoffs_tracker/cli.py tests/test_retrieve.py data/library evals/results
git commit -m "feat: retrieval eval with a dev-tuned threshold; first report library"
```

---

### Task 6: `build-library` in the image and the monthly DAG (LT-46)

**Files:**
- Modify:
  - `src/layoffs_tracker/cli.py`: `cmd_build_library` for the DAG path.
  - `dags/layoffs_monthly.py`: add the step and change the success text to "All seven steps
    succeeded."
  - `tests/test_dag.py`: update `STEPS`.
  - `tests/test_cli.py`: `run_month` runs `build-library`, and `make_embedder` is patched to
    `FakeEmbedder`.
  - `Dockerfile`: bake the model in.
  - `README.md` and `docs/architecture.md`: the seventh step.

**Interfaces:**
- Consumes:
  - `sections.listings_from`, `sections.build_sections`, `sections.merge_sections`;
  - `embed.build_library`, `embed.LIBRARY_DIR`;
  - `retrieve.THRESHOLD`;
  - `cli.make_fetcher`, `cli.make_embedder`, `cli.NEW`.
- Produces:
  - `build-library --work DIR`:
    - If `work/new_filings.parquet` exists, it builds sections for those listings through the
      cached fetcher and merges them into `repo/data/sections.parquet`.
    - It then rebuilds `repo/data/library/` from the repo's `filings.parquet`,
      `sections.parquet` and `latest.json`.
  - DAG order:
    `checkout → fetch_sec → label → fetch_warn → build_metrics → build_library → publish`.
    `build_library` gets only `SEC_USER_AGENT`, for cache misses.
- Test target: `tests/test_cli.py::test_pipeline_publishes_once_and_reruns_are_no_ops`, which is
  extended for the library.

- [ ] **Step 1: Write the failing tests**
  - In `tests/test_dag.py`:
    - `STEPS = ["checkout", "fetch_sec", "label", "fetch_warn", "build_metrics", "build_library", "publish"]`
    - `test_build_library_gets_only_the_sec_user_agent`: the task's `env_vars` names equal
      `{"SEC_USER_AGENT"}`, and it has no deploy-key mount.
  - In `tests/test_cli.py`, extend `test_pipeline_publishes_once_and_reruns_are_no_ops`:
    - after the first month, the origin has `data/library/index.json` and
      `data/sections.parquet`;
    - their `count` and rows include the new `a-1` filing;
    - the second, identical run still pushes nothing.

- [ ] **Step 2: Run them and see them fail**
  - Run: `uv run pytest tests/test_dag.py tests/test_cli.py -v`
  - Expected: FAIL. The step list differs, and there's no `index.json` in the origin.

- [ ] **Step 3: Implement**
  - Add the step to the DAG.
  - Add `cmd_build_library`.
  - Add to the `Dockerfile`, before `USER 10001`:
    `RUN /app/.venv/bin/layoffs-tracker fetch-model --dest /app/model`
  - Add `ENV LAYOFFS_MODEL_DIR=/app/model`.

- [ ] **Step 4: Run the tests**
  - Run: `uv run pytest tests/test_dag.py tests/test_cli.py -v`
  - Expected: PASS.

- [ ] **Step 5: Check the image**
  - Run:
    `docker build -t lt:ask . && docker run --rm lt:ask build-library --help && docker image ls lt:ask`
  - Expected: help prints. Note the image size in the commit body.
  - The pod limit stays 768Mi. Measure memory on the first live run (runbook §7).

- [ ] **Step 6: Run the full check and commit**
  - Run: `scripts/check.sh`
  - Expected: green.

```bash
git add src/layoffs_tracker/cli.py dags/layoffs_monthly.py tests Dockerfile README.md docs/architecture.md
git commit -m "feat: build the report library as the seventh monthly step"
```

---

### Task 7: Question-log Worker (LT-47)

**Files:**
- Create:
  - `worker/package.json`: wrangler, typescript, vitest and `@cloudflare/workers-types`, all
    pinned.
  - `worker/wrangler.jsonc`, `worker/tsconfig.json`, `worker/src/index.ts`,
    `worker/src/index.test.ts`.
  - `worker/migrations/0001_questions.sql`.
  - `worker/README.md`, with Tanner's deploy steps.
- Modify:
  - `.github/workflows/ci.yml`: a `worker` job running `npm ci`, `npx tsc --noEmit` and
    `npx vitest run` in `worker/`.
  - `.gitignore`: add `worker/.wrangler`.

**Interfaces:**
- Produces:
  - **`POST /log`** takes the body
    `{"question": string, "top_report": string | null, "score": number, "shown": boolean}`.
    - Returns `204` on success.
    - Returns `403` when `Origin !== env.ALLOWED_ORIGIN`.
    - Returns `400` for:
      - a non-JSON body;
      - a body over 2 KB;
      - a question empty or over 300 characters after trimming;
      - a `top_report` that doesn't match
        `^(company|month|topic|answer):[A-Za-z0-9._-]+$`;
      - a score outside [-1, 1];
      - a non-boolean `shown`.
    - Returns `429` when `await env.LIMITER.limit({ key: request.headers.get("cf-connecting-ip") ?? "unknown" })` gives `success: false`.
  - **`OPTIONS /log`** returns `204`, with `Access-Control-Allow-Origin: <ALLOWED_ORIGIN>`,
    `Allow-Methods: POST` and `Allow-Headers: content-type`.
  - **`GET /log?since=<ISO 8601>`** needs `Authorization: Bearer <LOG_READ_TOKEN>`, compared with
    `crypto.subtle.timingSafeEqual`.
    - Returns `401` otherwise.
    - Returns `200` with `{"questions": [{id, asked_at, question, top_report, score, shown}]}`,
      `asked_at > since`, ordered by `id`, limit 1000.
  - **`scheduled`** runs daily with cron `17 4 * * *`:
    `DELETE FROM questions WHERE asked_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-365 days')`.
  - **Schema:**

```sql
CREATE TABLE questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  asked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  question TEXT NOT NULL CHECK (length(question) BETWEEN 1 AND 300),
  top_report TEXT,
  score REAL,
  shown INTEGER NOT NULL CHECK (shown IN (0, 1))
);
CREATE INDEX questions_asked_at ON questions (asked_at);
```

  - **Config:**
    - vars: `ALLOWED_ORIGIN = "https://tanner-k.github.io"`;
    - D1 binding `DB`;
    - Rate Limiting binding `LIMITER` at 10 requests per 60 seconds. Check the current wrangler
      syntax in Cloudflare's docs.
    - secret `LOG_READ_TOKEN`.
- Test target: `worker/src/index.test.ts::rejects bad posts and stores nothing`.

- [ ] **Step 1: Write the failing tests**
  - They use vitest with a fake `env`:
    - `DB` records `prepare(sql).bind(...args)` calls;
    - `LIMITER` returns a configurable `success`.

```ts
it("rejects bad posts and stores nothing", async () => {
  for (const body of ["not json", JSON.stringify({ question: "", score: 0, shown: false, top_report: null }),
                      JSON.stringify({ question: "x".repeat(301), score: 0, shown: false, top_report: null })]) {
    expect((await post(body)).status).toBe(400);
  }
  expect((await post(valid, { origin: "https://evil.example" })).status).toBe(403);
  expect(db.binds).toHaveLength(0);
});
it("stores a valid question without the IP", async () => {
  expect((await post(valid, { ip: "203.0.113.9" })).status).toBe(204);
  expect(JSON.stringify(db.binds)).not.toContain("203.0.113.9");
});
it("rate-limits by IP", async () => { limiter.success = false; expect((await post(valid)).status).toBe(429); });
it("needs the token to read", async () => { expect((await get("/log?since=2026-01-01T00:00:00Z")).status).toBe(401); });
it("returns rows since a time", async () => { /* bearer ok → 200, SQL has "asked_at > ?" bound to since */ });
it("deletes rows older than 365 days", async () => { /* scheduled() runs the DELETE above */ });
```

- [ ] **Step 2: Run them and see them fail**
  - Run: `cd worker && npm ci && npx vitest run`
  - Expected: FAIL, because `src/index.ts` exports nothing.

- [ ] **Step 3: Implement `src/index.ts` and the migration**

- [ ] **Step 4: Run the checks**
  - Run: `cd worker && npx tsc --noEmit && npx vitest run`
  - Expected: PASS.
  - Run locally:
    `npx wrangler d1 migrations apply ask-log --local && npx wrangler dev`.
  - Then `curl -i -X POST localhost:8787/log -H 'Origin: https://tanner-k.github.io' -H 'content-type: application/json' -d '{"question":"Did Acme cite AI?","top_report":null,"score":0.31,"shown":false}'`
    returns `204`.

- [ ] **Step 5: Commit**

```bash
git add worker .github/workflows/ci.yml .gitignore
git commit -m "feat: question-log Worker with validation, IP rate limit and token-gated reads"
```

- [ ] **Step 6: Tanner deploys** (his Cloudflare login; steps in `worker/README.md`)
  1. `npx wrangler login`
  2. `npx wrangler d1 create ask-log`, then paste the id into `wrangler.jsonc` and commit it.
  3. `npx wrangler d1 migrations apply ask-log --remote`
  4. `npx wrangler secret put LOG_READ_TOKEN`. Use the same value later for
     `layoffs-secrets`, in LT-41.
  5. `npx wrangler deploy`
  6. Smoke test: the `curl` from Step 4 against the deployed URL returns `204`. A `GET` with the
     token returns that row.

---

### Done (LT-31)

- `scripts/check.sh` is green. The CI `worker` job is green.
- `git diff main -- data/filings.parquet data/latest.json` is empty.
- `evals/results/retrieval-test-<date>.json` meets the hard bars.
- Tanner's review (LT-48) covers:
  - a sample of 10 company reports;
  - all topic copy;
  - the test-split results.
