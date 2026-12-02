/**
 * Question log for the layoffs tracker's ask box (design §4).
 *
 * POST /log stores a visitor's question with no IP address or contact details. GET /log returns
 * questions since a time to the monthly agent, behind a bearer token. A daily cron deletes rows
 * older than 365 days.
 */

export interface Env {
  DB: D1Database;
  LIMITER: RateLimit;
  ALLOWED_ORIGIN: string;
  LOG_READ_TOKEN: string;
}

const MAX_BODY_BYTES = 2048;
const MAX_QUESTION_CHARS = 300;
const READ_LIMIT = 1000;
const REPORT_ID = /^(company|month|topic|answer):[A-Za-z0-9._-]+$/;
const INSERT = "INSERT INTO questions (question, top_report, score, shown) VALUES (?, ?, ?, ?)";
const SELECT =
  "SELECT id, asked_at, question, top_report, score, shown FROM questions " +
  `WHERE asked_at > ? ORDER BY id LIMIT ${READ_LIMIT}`;
const PURGE =
  "DELETE FROM questions WHERE asked_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-365 days')";

type Logged = { question: string; top_report: string | null; score: number; shown: boolean };

function cors(env: Env): Record<string, string> {
  return { "Access-Control-Allow-Origin": env.ALLOWED_ORIGIN, Vary: "Origin" };
}

function status(code: number, headers: Record<string, string> = {}): Response {
  return new Response(null, { status: code, headers });
}

/** The logged fields, or null when any is missing or out of range. */
export function parseLogged(body: unknown): Logged | null {
  if (typeof body !== "object" || body === null || Array.isArray(body)) return null;
  const b = body as Record<string, unknown>;
  if (typeof b.question !== "string") return null;
  const question = b.question.trim();
  const chars = Array.from(question).length; // code points, as SQLite's length() counts
  if (chars < 1 || chars > MAX_QUESTION_CHARS) return null;
  const top = b.top_report;
  if (top !== null && (typeof top !== "string" || !REPORT_ID.test(top))) return null;
  const score = b.score;
  if (typeof score !== "number" || !Number.isFinite(score) || score < -1 || score > 1) return null;
  if (typeof b.shown !== "boolean") return null;
  return { question, top_report: top, score, shown: b.shown };
}

async function logQuestion(request: Request, env: Env): Promise<Response> {
  if (request.headers.get("Origin") !== env.ALLOWED_ORIGIN) return status(403);
  const headers = cors(env);
  const key = request.headers.get("cf-connecting-ip") ?? "unknown";
  if (!(await env.LIMITER.limit({ key })).success) return status(429, headers);
  if (Number(request.headers.get("content-length") ?? 0) > MAX_BODY_BYTES) {
    return status(400, headers);
  }
  const text = await request.text();
  if (new TextEncoder().encode(text).length > MAX_BODY_BYTES) return status(400, headers);
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    return status(400, headers);
  }
  const q = parseLogged(body);
  if (q === null) return status(400, headers);
  await env.DB.prepare(INSERT).bind(q.question, q.top_report, q.score, q.shown ? 1 : 0).run();
  return status(204, headers);
}

/** Constant-time token check: compare SHA-256 digests, so length leaks nothing either. */
async function sameToken(given: string, expected: string): Promise<boolean> {
  if (!expected) return false;
  const enc = new TextEncoder();
  const digest = async (s: string) =>
    new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s)));
  const [a, b] = await Promise.all([digest(given), digest(expected)]);
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

/** `since` in the stored 'YYYY-MM-DDTHH:MM:SSZ' form, or null if it is not a date. */
function sinceParam(url: URL): string | null {
  const raw = url.searchParams.get("since");
  const t = raw === null ? NaN : Date.parse(raw);
  return Number.isNaN(t) ? null : new Date(t).toISOString().replace(/\.\d{3}Z$/, "Z");
}

async function readQuestions(request: Request, env: Env, url: URL): Promise<Response> {
  const auth = request.headers.get("Authorization") ?? "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7) : "";
  if (!(await sameToken(token, env.LOG_READ_TOKEN))) return status(401);
  const since = sinceParam(url);
  if (since === null) return status(400);
  const { results } = await env.DB.prepare(SELECT).bind(since).all<Record<string, unknown>>();
  return Response.json({ questions: results.map((r) => ({ ...r, shown: r.shown === 1 })) });
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname !== "/log") return status(404);
    switch (request.method) {
      case "OPTIONS":
        return status(204, {
          ...cors(env),
          "Access-Control-Allow-Methods": "POST",
          "Access-Control-Allow-Headers": "content-type",
          "Access-Control-Max-Age": "86400",
        });
      case "POST":
        return logQuestion(request, env);
      case "GET":
        return readQuestions(request, env, url);
      default:
        return status(405, { Allow: "GET, POST, OPTIONS" });
    }
  },

  async scheduled(_controller: ScheduledController, env: Env, _ctx: ExecutionContext): Promise<void> {
    await env.DB.prepare(PURGE).run();
  },
} satisfies ExportedHandler<Env>;
