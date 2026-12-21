# Production Deployment Guide (Neon + Always-On API + Vercel PWA)

Project X uses **same-domain API proxying** on the Next.js server so `HttpOnly` rotating refresh cookies (`Path=/api/v1/auth`) work reliably across every Android PWA tablet without cross-site cookie blocks.

---

## 1. Neon Production Database Setup

1. Create a dedicated **production branch** (or separate Neon project) in AWS `ap-south-1` (Mumbai) or `ap-southeast-1` (Singapore).
2. Enable **Point-in-Time Restore (PITR)** / daily history retention in Neon Settings.
3. Run migrations with the **owner** direct (unpooled) connection string (`ALEMBIC_DATABASE_URL`):
   ```bash
   cd apps/api
   uv run python -m alembic upgrade head
   ```
   Migration `0001_foundation` creates the non-privileged runtime role `app_user` (`NOBYPASSRLS`) and configures Row-Level Security across tenant tables. Update `app_user`'s password from the dev default before going live:
   ```sql
   ALTER ROLE app_user WITH PASSWORD '<strong-random-password>';
   ```
4. Verify RLS enforcement once deployed via:
   ```bash
   curl -fsS https://<your-api-domain>/api/v1/health
   # Must return: {"status":"ok","db":"ok","db_role":"app_user","rls_enforced":true}
   ```

> [!IMPORTANT]
> Never reuse the Neon owner password or `DEFAULT_DEV_JWT_SECRET` in production. [`Settings.validate_production_safety()`](apps/api/app/core/config.py) refuses to boot FastAPI if `APP_ENV=production` still uses default secrets or wildcard CORS (`*`).

---

## 2. Always-On FastAPI Hosting (Railway or Render Starter)

Use an **always-on** container plan — never free-tier instances that sleep after inactivity, because counter checkouts, offline sync retries, and KDS WebSockets must stay live.

### Option A: Railway (Recommended — uses root `railway.toml` + `apps/api/Dockerfile`)
1. Connect this Git repository to Railway with Root Directory left at `/` (so `railway.toml` is discovered automatically).
2. Railway builds `apps/api/Dockerfile`, runs `preDeployCommand = "alembic upgrade head"`, and polls `GET /api/v1/health`.
3. Generate an HTTPS domain under **Settings -> Networking**.

### Option B: Render (`render.yaml` Blueprint)
1. Import `render.yaml` in Render; choose **Starter** (`plan: starter` — always on, Singapore region).

### Required API Environment Variables
| Variable | Notes |
| --- | --- |
| `APP_ENV` | `production` |
| `LOG_LEVEL` | `INFO` |
| `ALEMBIC_DATABASE_URL` | Direct Neon **unpooled** owner Postgres URL (for migrations) |
| `DATABASE_URL` | Pooled Neon **`-pooler`** `postgresql+asyncpg://app_user:...` URL |
| `APP_DB_PASSWORD` | Strong >=12-char password matching `ALTER ROLE app_user` |
| `JWT_SECRET_KEY` | Random `openssl rand -hex 32` secret (>=32 chars) |
| `ALLOWED_ORIGINS` | Exact Vercel HTTPS URL (e.g. `https://projectx-pos.vercel.app`) — no `*` |
| `COOKIE_SECURE` | `true` |
| `COOKIE_SAMESITE` | `lax` |
| `SENTRY_DSN` | Optional Sentry backend DSN for uncaught errors |

---

## 3. Next.js PWA on Vercel (`apps/web`)

1. Import the Git repo in Vercel and set **Root Directory** to `apps/web`.
2. Add Vercel Environment Variables:
   - `API_INTERNAL_URL`: `https://<your-api-domain>` (no trailing slash)
   - `NEXT_PUBLIC_WS_URL`: `wss://<your-api-domain>/api/v1/ws` (live KDS push over TLS WebSocket)
   - `NEXT_PUBLIC_APP_NAME`: `Project X` (optional brand title)
3. `apps/web/vercel.json` ensures `/serwist/*` Service Worker updates validate cleanly (`max-age=0, must-revalidate`) and `/manifest.webmanifest` serves with `application/manifest+json`.
4. All browser REST calls target relative `/api/v1/*`, forwarded server-to-server by `apps/web/src/app/api/[...path]/route.ts`.

---

## 4. Monitoring, Backups & Scheduled Drills

1. **Uptime Check:** Point UptimeRobot or Better Stack at `https://<your-api-domain>/api/v1/health` every 60 seconds; alert if HTTP status != `200` or `"db": "ok"` is absent.
2. **Sentry Alerts:** Enable Sentry alert rules on FastAPI exceptions (`SENTRY_DSN`).
3. **Weekly Backup/Restore Drill:** Run [`apps/api/scripts/backup_restore_drill.py`](apps/api/scripts/backup_restore_drill.py) against a scratch Neon branch (documented in `docs/ops/backups_and_recovery.md`).

---

## 5. Post-Deploy Live Smoke Verification

Run the end-to-end live smoke check directly against the deployed Vercel origin:

```bash
uv run --directory apps/api python ../../scripts/smoke_live.py --base-url https://<your-vercel-domain>
```

Expected output: `[PASS] 1/5` through `[PASS] 5/5` (`ALL LIVE SMOKE CHECKS PASSED.`), confirming Neon RLS enforcement, Same-Origin proxy auth cookies, 3-skin demo seeding, Kirana UPI billing, Restaurant KDS KOT flow, and Medical FEFO split-strip billing in production.
