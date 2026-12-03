import { beforeEach, describe, expect, it } from "vitest";
import worker, { type Env } from "./index";

const ORIGIN = "https://tanner-k.github.io";
const TOKEN = "test-read-token";
const valid = JSON.stringify({ question: "Did Acme cite AI?", top_report: null, results: 0 });

type Call = { sql: string; args: unknown[] };

function fakeDb(rows: unknown[] = []) {
  const calls: Call[] = [];
  const db = {
    calls,
    get binds() {
      return calls.filter((c) => c.args.length > 0);
    },
    prepare(sql: string) {
      const call: Call = { sql, args: [] };
      calls.push(call);
      const stmt = {
        bind(...args: unknown[]) {
          call.args = args;
          return stmt;
        },
        run: async () => ({ success: true }),
        all: async () => ({ results: rows }),
      };
      return stmt;
    },
  };
  return db;
}

let db: ReturnType<typeof fakeDb>;
let limiter: { success: boolean; keys: string[]; limit: (o: { key: string }) => Promise<{ success: boolean }> };

function env(): Env {
  return { DB: db, LIMITER: limiter, ALLOWED_ORIGIN: ORIGIN, LOG_READ_TOKEN: TOKEN } as unknown as Env;
}

beforeEach(() => {
  db = fakeDb();
  limiter = {
    success: true,
    keys: [],
    async limit({ key }) {
      this.keys.push(key);
      return { success: this.success };
    },
  };
});

function post(body: string, opts: { origin?: string; ip?: string } = {}) {
  const headers: Record<string, string> = { "content-type": "application/json", Origin: opts.origin ?? ORIGIN };
  if (opts.ip) headers["cf-connecting-ip"] = opts.ip;
  return worker.fetch(new Request("https://ask-log.example/log", { method: "POST", headers, body }), env());
}

function get(path: string, token?: string) {
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  return worker.fetch(new Request(`https://ask-log.example${path}`, { headers }), env());
}

describe("POST /log", () => {
  it("rejects bad posts and stores nothing", async () => {
    const base = { results: 0, top_report: null };
    const bad = [
      "not json",
      JSON.stringify({ ...base, question: "" }),
      JSON.stringify({ ...base, question: "   " }),
      JSON.stringify({ ...base, question: "x".repeat(301) }),
      JSON.stringify({ ...base, question: "ok", top_report: "<script>" }),
      JSON.stringify({ ...base, question: "ok", results: -1 }),
      JSON.stringify({ ...base, question: "ok", results: 1.5 }),
      JSON.stringify({ ...base, question: "ok", results: "3" }),
      JSON.stringify({ question: "ok", top_report: null }),
      JSON.stringify({ ...base, question: "ok", pad: "y".repeat(2100) }),
      JSON.stringify(["a list"]),
    ];
    for (const body of bad) {
      expect((await post(body)).status, body.slice(0, 40)).toBe(400);
    }
    expect((await post(valid, { origin: "https://evil.example" })).status).toBe(403);
    expect(db.calls).toHaveLength(0);
  });

  it("stores a valid question without the IP", async () => {
    const res = await post(valid, { ip: "203.0.113.9" });
    expect(res.status).toBe(204);
    expect(res.headers.get("Access-Control-Allow-Origin")).toBe(ORIGIN);
    expect(db.binds).toHaveLength(1);
    expect(db.binds[0].args).toEqual(["Did Acme cite AI?", null, 0]);
    expect(JSON.stringify(db.calls)).not.toContain("203.0.113.9");
  });

  it("accepts a 300-character question and a report id", async () => {
    const body = JSON.stringify({ question: ` ${"é".repeat(300)} `, top_report: "company:0000012345", results: 12 });
    expect((await post(body)).status).toBe(204);
    expect(db.binds[0].args).toEqual(["é".repeat(300), "company:0000012345", 12]);
  });

  it("rate-limits by IP", async () => {
    limiter.success = false;
    expect((await post(valid, { ip: "203.0.113.9" })).status).toBe(429);
    expect(limiter.keys).toEqual(["203.0.113.9"]);
    expect(db.calls).toHaveLength(0);
  });

  it("answers the CORS preflight", async () => {
    const res = await worker.fetch(new Request("https://ask-log.example/log", { method: "OPTIONS" }), env());
    expect(res.status).toBe(204);
    expect(res.headers.get("Access-Control-Allow-Origin")).toBe(ORIGIN);
    expect(res.headers.get("Access-Control-Allow-Methods")).toBe("POST");
    expect(res.headers.get("Access-Control-Allow-Headers")).toBe("content-type");
  });
});

describe("GET /log", () => {
  it("needs the token to read", async () => {
    expect((await get("/log?since=2026-01-01T00:00:00Z")).status).toBe(401);
    expect((await get("/log?since=2026-01-01T00:00:00Z", "wrong")).status).toBe(401);
    expect(db.calls).toHaveLength(0);
  });

  it("returns rows since a time", async () => {
    db = fakeDb([{ id: 7, asked_at: "2026-02-01T00:00:00Z", question: "q", top_report: null, results: 0 }]);
    const res = await get("/log?since=2026-01-01T00:00:00Z", TOKEN);
    expect(res.status).toBe(200);
    const body = (await res.json()) as { questions: unknown[] };
    expect(body.questions).toEqual([{ id: 7, asked_at: "2026-02-01T00:00:00Z", question: "q", top_report: null, results: 0 }]);
    expect(db.calls[0].sql).toContain("asked_at > ?");
    expect(db.calls[0].sql).toContain("ORDER BY id");
    expect(db.calls[0].args).toEqual(["2026-01-01T00:00:00Z"]);
  });

  it("rejects a bad since", async () => {
    expect((await get("/log?since=yesterday", TOKEN)).status).toBe(400);
  });
});

describe("scheduled", () => {
  it("deletes rows older than 365 days", async () => {
    await worker.scheduled({} as ScheduledController, env(), {} as ExecutionContext);
    expect(db.calls[0].sql).toBe(
      "DELETE FROM questions WHERE asked_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-365 days')",
    );
  });
});

it("returns 404 elsewhere", async () => {
  expect((await get("/")).status).toBe(404);
});
