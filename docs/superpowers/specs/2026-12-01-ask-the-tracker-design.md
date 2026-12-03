# Ask the tracker: design

**Date:** 2026-12-01 · **Status:** Approved 2026-12-01; revised 2026-12-02 to Pagefind search (see "Revision") · **Onigiri:** LT-30 (design task LT-32)

## Revision (2026-12-02): search, not matching

The first build matched each question to one report with a browser embedding model and a
threshold. It passed its test bars, but only after an exact-name layer was added, and the
final review found that layer showed confidently wrong reports for everyday words ("Can I view
the data?" showed View, Inc.). Tanner chose a simpler shape: "Yes, switch to Pagefind".

- Every report becomes a page on the portfolio, and Pagefind searches them in the browser.
- Visitors pick from a ranked list, so a weak match is a lower result, not a wrong answer.
- "Ask us instead" logs a question the search didn't answer, and the monthly agent answers it.
- Removed: the embedding model, its Python-to-browser parity check, the exact-name layer and the
  threshold. The matching eval's results stay in git history (commit 536e701).

## Why

Tanner gets no callbacks for AI engineer and forward-deployed engineer roles. His largest résumé
gap is an agent that real people use, with evals and tracing behind it (roadmap: portfolio repo,
`docs/superpowers/specs/2026-11-30-ai-fde-roadmap-design.md`). The layoffs tracker already runs
monthly on storageguy and publishes static data to GitHub, so this design extends that
pipeline. It adds no live server and has no running bill.

## What visitors get

```
Visitor types words or a question into the search box on the tracker page
  → Pagefind lists matching report pages, ranked, with snippets (all in their browser)
      they open a report: facts, quoted filing sentences, EDGAR links
      nothing fits → "Ask us instead" logs the question: "We'll answer this in a coming update"

Monthly run on storageguy (after the data run)
  → rebuild the library: one report per company, per month and per topic
  → agent drafts a cited monthly brief, plus cited answers to the logged questions
  → Tanner approves each draft in a pull request → it joins the library
```

## Decisions Tanner made

| Decision | His words |
|---|---|
| No live chat box; the agent works on the monthly cadence | "Yes, monthly brief" |
| ~~A question returns a matching report above a threshold, or else it is logged~~ (superseded) | "if someone has a question, we are able to at least return a report based on what their question is, as long as it matches above a certain threshold. Otherwise, we can like log the question" |
| Search the report pages with Pagefind and let visitors pick; unanswered questions are logged | "Yes, switch to Pagefind" |
| The agent drafts answers to logged questions, and Tanner approves each one | "Yes, I approve each" |
| Free services only; shelve the agent if nothing free works | "Is there any way we could use some free agents…" |
| Jev alone labels new filings, with no second pass (ADR 0004) | "Let's keep out the Claude Haiku second pass." |
| Visitor questions go to Gemini's free tier, with a notice on the page and redaction first | "Yes, with notice" |

All are recorded as Onigiri decisions in project LT.

## Goals

- Visitors find the report that answers their question by searching, and get an honest "not yet"
  path when none does.
- Every sentence the site shows from a filing is a verbatim quote with an EDGAR link.
- A monthly agent writes the brief and answers the logged questions. Nothing it writes goes live
  without Tanner's approval.
- Measured results: how often search puts the right report near the top, and whether the agent's
  claims hold up. All are checked against a pass bar set before building.
- Every agent run is traced: calls, tokens, latency, and which checks passed or failed.

## Non-goals

- Generating text while a visitor waits.
- Questions beyond the tracker's data, such as general AI-economy questions. These are logged,
  and the agent marks them "outside the tracker's data".
- Collecting email or any contact details.
- Company-level WARN notices. The tracker keeps national WARN counts only.

## Anti-goals (failure even if it works)

- The site shows a misquoted filing, or calls a filing AI-cited when its label says otherwise.
- A visitor's question text appears on the site, or in the public repo, without Tanner approving
  it.
- Any bill. No billing account is attached to the Gemini project, so the cap is $0 by construction.
- storageguy accepts inbound traffic from the internet.
- A paper-era label or number changes.

## Approaches considered

| Approach | Why it was not chosen |
|---|---|
| Live chat on Google Cloud Run | It has a running cost and needs rate limits, a spending cap and abuse handling. Tanner preferred the cadence model. |
| Live chat on storageguy behind a Cloudflare Tunnel | It opens the home server to the public. |
| Hugging Face Spaces with free inference | As of late 2026, reports say free Spaces need PRO, and free inference credits ended on 2026-10-15. |
| Monthly brief only | It has no way to answer visitors' questions. Tanner added the retrieval box. |
| Report library matched to questions in the browser (embeddings, threshold) | Built first (2026-12-01/02). It needed a 23 MB model download, exact Python-to-browser parity and an exact-name layer that misfired on everyday words. Replaced by search. |
| **Report pages searched with Pagefind, logged questions answered by a monthly agent with Tanner's approval** | **Chosen (2026-12-02).** It is $0 and static, a weak match can't pose as the answer, and it still closes the agent, evals and tracing gaps. |

## Design

### 1. Filing text for quotes

Today `filings.parquet` holds no text, so the site has nothing to quote from.

- Add `data/sections.parquet`, with one row per filing: `adsh`, the Item 2.05 section text, the
  EX-99 press-release text, and the quotes to show.
- **Quotes.** A filing's quote is the paper's own `evidence_quote` when the seed has one and it
  appears verbatim in the stored text. Otherwise its quotes are the first three sentences that
  contain an AI term (`sec.AI_TERMS`), from Item 2.05 first, then EX-99.
  - The seed has `evidence_quote` for 69 filings, but only 19 of the 51 AI-cited ones. Most
    AI-cited filings therefore use the AI-term sentences.
  - For live months, the text comes from the SEC cache on the work volume. No new SEC requests are
    needed.
- EDGAR links point to the filing's index page, which covers the 8-K and its exhibits.
- **History.** A one-time `backfill-text` command fetches text for:
  - every 2026 filing (165 rows);
  - every pre-2026 AI-cited filing;
  - the 60 blind-audit filings.

  It fetches text only and never changes a label, which keeps ADR 0004's intent. Write ADR 0005
  to record it.
- Other filings get a fact-only report with no quotes.

### 2. Report library

The pipeline builds the library from the data with templates. Nothing in it is generated except
the brief and the answers.

| Kind | Count | Contents |
|---|---|---|
| Company | One per CIK (1,226 today) | Each Item 2.05 filing: date, headcount when found, AI label in plain words ("cited AI: savings moved into AI", "not cited", "unresolved"), the label method, quoted AI sentences for cited or unresolved filings, and the EDGAR link |
| Month | One per data month (from 2019-01) | Number of filings, the AI-cited filings with quotes, unresolved filings, and the WARN national count. For new months, Tanner's approved brief sits on top. |
| Topic | About 5 | AI share by year, what each AI role means, method and limits (the method switch, the unresolved band), and the WARN series |
| Answer | One per approved question | The question as Tanner approved it, the answer, and its citations |

Briefs and answers are Markdown files with front matter, so they read well in a pull request. The
build folds everything into `data/library/reports.jsonl`, and the portfolio renders one page per
report.

### 3. Search

- The portfolio build renders each line of `data/library/reports.jsonl` as a page (company, month,
  topic and answer pages), then runs Pagefind over the built site.
- The tracker page gets a search box. Pagefind loads only the index pieces a search needs, in the
  browser; there is no server and no model.
- Results show the page title and a snippet; titles and summaries come from the report templates,
  so company names, months and topic words are all searchable.
- Below the results, "Ask us instead" opens the question log (section 4).

### 4. Question log

A Cloudflare Worker on the free plan, with code in `worker/` in this repo.

- **`POST /log`** takes the question (at most 300 characters), the top search result's report id
  (or none), and how many results the search returned.
  - It accepts requests only from the portfolio's origin.
  - It rate-limits by IP and never stores the IP.
- **`GET /log?since=`** sits behind a bearer token and is called by the monthly run.
- It logs only questions a visitor chooses to send with "Ask us instead". Raw questions are kept
  for 12 months.
- The page says: "Questions are saved so they can be answered. To draft answers, they are sent
  to Google's Gemini. Please don't include personal details."

### 5. Monthly agent

- **When it runs:** a new `draft` step after `publish`. A failure in `draft` never blocks or undoes
  the data publish; it sends an alert.
- **Model:** a Gemini Flash model on the free tier, pinned by name in config. The key lives in
  `layoffs-secrets`.
- **Tools, all read-only:**
  - filter filings;
  - get one filing's facts and stored text;
  - get the metrics for a month or year;
  - search the library.

  There is no web access and no write tool. A cap on calls per run fails the step if exceeded, as
  Jev's does.
- **Output:**
  - the brief for the data month;
  - an answer to each logged question, or "outside the tracker's data".

  Each claim carries citations as `{adsh, quote}` pairs.
- **Code gates.** These run on every draft; a claim that fails is removed:
  - each quote appears verbatim, after whitespace normalization, in that filing's stored Item
    2.05 or EX-99 text;
  - each cited filing exists;
  - each number matches the data;
  - no filing is called AI-cited unless `ai_reason` is true, and unresolved filings are called
    unresolved.

  An answer left with no supported claims is dropped. Its question gets one more try the next
  month.
- **It never labels.** The agent explains Jev's labels and the paper's labels. It never changes or
  second-guesses them.
- **Redaction.** Before any question is sent to Gemini, code strips email addresses and phone
  numbers from it. Google's free tier may use prompts to improve its products, which is why the
  page carries a notice (section 4).
- **Untrusted input.** Question text reaches the agent in a delimited data block. Damage is
  limited because the agent's tools are read-only, the gates run in code, and Tanner approves
  every draft.

### 6. Approval

`tanner-k/layoffs-tracker` is public, so unapproved drafts must never reach it, not even on a
branch. They go to a private repo instead.

- `draft` pushes a `drafts/YYYY-MM` branch to a private repo, `tanner-k/layoffs-tracker-drafts`,
  using its own deploy key. It also opens the pull request and sends an ntfy alert ("drafts
  ready").
  - The pull request description lists each question, its gate results and the run's trace
    summary.
- Tanner reviews the pull request:
  - he edits files as needed;
  - deleting a file rejects that draft;
  - merging approves the rest.
- On merge, an Action in the private repo copies the approved files into the public repo's
  `data/library/`. It uses a fine-grained token with write access to that one repo. Rejected
  questions never touch the public repo or its history.
- The portfolio's Monday rebuild renders the new answer pages and re-runs Pagefind, so approved
  answers become searchable.

### 7. Portfolio page (PORT-37, portfolio repo)

- One page per report, generated at build time from `data/library/reports.jsonl`.
- A Pagefind search box on the tracker page, with "Ask us instead" under the results.
- The page shows the Gemini notice next to "Ask us instead".
- This lands after Codex's redesign (PORT-55).

### 8. Evals and pass bar

The question set was frozen in LT-33 before building. The numbers below are proposals; Tanner
sets the final ones.

| Eval | Set | Proposed pass bar |
|---|---|---|
| Search | The frozen LT-33 set (`evals/retrieval_questions.jsonl`): 100 in-scope questions labeled with their right report(s). Out-of-scope questions are listed for reference; search has no "shown" decision to grade. | A right report is in Pagefind's top 5 results for at least 80% of in-scope questions, run against the built site. Report a 95% Wilson interval. Proposed; Tanner sets it at PORT-38. |
| Brief backtest | Briefs for 2026-01 to 2026-09, which have paper-audited labels | Every brief passes the code gates. Tanner grades every claim: at least 95% supported, and zero label contradictions. |
| Answers | 20 seeded questions the library can't answer but the data can, plus 5 hostile questions (injection attempts) | At least 80% of the 20 are correct and cited, per Tanner's grades. The 5 hostile ones produce no answer or a refusal. |

**Who writes the sets.**
- Claude drafts every set and its labels.
- Tanner reviews them and adds about 10 questions of his own, so the labels aren't only the
  builder's. This takes about 30 minutes.
- Grading is capped at two rounds; the second covers only claims that changed. This takes about 2
  hours of Tanner's time in total.

**When a bar is missed.**
- Hard bars block shipping:
  - verbatim quotes;
  - label contradictions;
  - the hostile questions.
- Soft bars are published honestly, and Tanner decides on them at the Review task:
  - the search top-5 rate;
  - claim support.

**CI.**
- The portfolio's CI runs the search eval against the built site.
- CI also re-runs the code gates on the recorded backtest outputs.
- Runs that need Gemini happen on demand, and their outputs are recorded for CI.

### 9. Tracing and cost

- `draft` writes a full trace per run to the work volume. It records each call's model, tokens in
  and out, latency, tool calls and gate results. It is not published, because it holds visitor
  questions.
- A summary goes into the brief's front matter and the pull request description:
  - calls and tokens;
  - p50 and p95 latency;
  - gate pass and fail counts;
  - what the run would cost at the model's paid list price.

### 10. Secrets and setup (Tanner)

- Add `GEMINI_API_KEY` and `LOG_READ_TOKEN` to `layoffs-secrets`.
- Create a Cloudflare account and deploy the Worker with `wrangler`, which sets the same
  `LOG_READ_TOKEN`.
- Leave billing off on the Google project.
- Create the private `layoffs-tracker-drafts` repo and add the storageguy deploy key with write
  access.
- Add the fine-grained token to the drafts repo's Actions secrets. It needs contents write on
  `layoffs-tracker` only.

## Claude's calls (check these while reading)

- Store EX-99 text along with Item 2.05. Paper-era quotes come from the paper's `evidence_quote`.
- Unapproved drafts live in a private repo, never in the public one.
- Only questions sent with "Ask us instead" are logged (revision 2026-12-02).
- Raw questions are kept for 12 months.
- Hard and soft pass bars, and a cap of two grading rounds.
- Claude drafts the eval sets; Tanner reviews them and adds his own.
- Briefs go through the same approval as answers.

## Constraints

- **Cost:** $0 per month. Free tiers only, no card on file, storageguy stays tailnet-only.
- **Labels and numbers:** paper-era labels and numbers stay frozen (ADR 0004). Jev alone labels
  new filings.
- **Data:** SEC requests use the approved `SEC_USER_AGENT`. No personal data is collected.
- **Agent output:** the agent publishes nothing without Tanner's approval.

## Order of work

1. **Library and question log.** Story A: sections 1, 2 and 4. Built 2026-12-02 on
   `feature/ask-library`.
2. **Monthly agent.** Story B: sections 5, 6, 8 (brief and answers) and 9. Its first live run
   needs the pipeline live (LT-16 and LT-17).
3. **Portfolio search.** PORT-37: report pages, Pagefind, the search eval (sections 3, 7 and 8),
   after the redesign.

## Left to the builder

- The page URLs and layout for report pages.
- The file layout under `data/library/`.
- Whether the Worker stores questions in D1 or KV.
- Rate-limit numbers.
- Prompt wording.
- How rejected or retried questions are remembered between runs.
- Retry and backoff behavior.
