// Embed fixed texts with transformers.js the way the ask box will, one text per call, and print
// the parity fixture that tests/test_embed.py compares the Python embedder against.
// Run: npm --prefix scripts/embed_reference ci && node scripts/embed_reference/index.mjs
import { pipeline } from "@huggingface/transformers";

const MODEL_REPO = "Xenova/all-MiniLM-L6-v2";
const MODEL_REVISION = "751bff37182d3f1213fa05d7196b954e230abad9";
const DTYPE = "q8";

const texts = [
  "Cars.com Inc. filed 3 layoff notices (8-K Item 2.05): February 2019, cited AI: savings moved into AI; May 2020, did not cite AI; April 2026, cited AI: savings moved into AI.",
  "October 2026: 21 layoff filings (8-K Item 2.05), 1 citing AI, 1 with the AI label unresolved. Companies: HUBSPOT INC (cited AI), FAIR ISAAC CORP (AI label unresolved), NIKE, Inc., Foghorn Therapeutics Inc., GOODYEAR TIRE & RUBBER CO /OH/, Caribou Biosciences, Inc., Azenta, Inc., MESA LABORATORIES INC /CO/, Premier Air Charter Holdings Inc., DAKTRONICS INC /SD/, and 11 more.",
  "Did Snap blame AI?",
  "I run a small call center in Ohio and keep hearing that companies replace support staff with AI agents. Which public companies said in their SEC layoff filings that AI or automation would do the work, and when did they file? I am most curious about 2026 and whether the share of filings is rising now",
  "What does “reinvest in AI” mean when a company’s filing says it?",
];

const extract = await pipeline("feature-extraction", MODEL_REPO, { revision: MODEL_REVISION, dtype: DTYPE });
const vectors = [];
for (const text of texts) {
  const out = await extract(text, { pooling: "mean", normalize: true });
  vectors.push(Array.from(out.data));
}
process.stdout.write(JSON.stringify({ model: MODEL_REPO, revision: MODEL_REVISION, dtype: DTYPE, texts, vectors }) + "\n");
