# ask-log: the tracker search's question log

A Cloudflare Worker (free plan) with D1. It stores questions visitors send with "Ask us instead" when search didn't answer them,
with no IP address or contact details, and deletes rows after 365 days.

| Route | Who calls it | Result |
|---|---|---|
| `POST /log` | the portfolio page, from `https://tanner-k.github.io` | `204`; `400` bad body; `403` wrong origin; `429` over 10 a minute per IP |
| `GET /log?since=<ISO time>` | the monthly agent, with `Authorization: Bearer <LOG_READ_TOKEN>` | `{"questions": [...]}`, oldest first, at most 1,000 |
| cron `17 4 * * *` | Cloudflare | deletes rows older than 365 days |

## Develop

```bash
npm ci
npx tsc --noEmit && npx vitest run
printf 'LOG_READ_TOKEN=local-dev-token\n' > .dev.vars   # git-ignored
npx wrangler d1 migrations apply ask-log --local
npx wrangler dev
```

## Deploy (Tanner, with your Cloudflare login)

1. `npx wrangler login`
2. `npx wrangler d1 create ask-log`, then paste the printed `database_id` into `wrangler.jsonc` and commit it.
3. `npx wrangler d1 migrations apply ask-log --remote`
4. `npx wrangler secret put LOG_READ_TOKEN` with a long random value (`openssl rand -hex 32`).
   Keep it: the monthly agent reads it from `layoffs-secrets` (LT-41).
5. `npx wrangler deploy`
6. Smoke test against the URL deploy prints:

   ```bash
   curl -i -X POST https://ask-log.<your-subdomain>.workers.dev/log \
     -H 'Origin: https://tanner-k.github.io' -H 'content-type: application/json' \
     -d '{"question":"Did Acme cite AI?","top_report":null,"results":0}'
   ```

   It returns `204`. A `GET /log?since=2026-01-01T00:00:00Z` with the bearer token returns that row.

## Gotchas

- The rate limit is approximate and per Cloudflare location, not exact.
- `ALLOWED_ORIGIN` is the page's origin, with no path (`/portfolio` is not part of it).
