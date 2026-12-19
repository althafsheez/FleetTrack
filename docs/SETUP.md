# Setup and deployment

## Local development

### Backend

```bash
cd "FleetTrack Backend"
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then edit it (below)
uvicorn app.main:app --reload --port 8000
```

API docs: http://127.0.0.1:8000/docs. Health: `/health` (process up) and `/health/ready` (database answers).

SQL Server needs Microsoft **ODBC Driver 18 for SQL Server** on the machine.

**Without SQL Server**, create a local SQLite database with demo data. It refuses to run against SQL Server.
Then sign in as `admin` / `admin`:

```bash
DATABASE_URL=sqlite:///./balance_dev.db python scripts/init_dev_db.py
DATABASE_URL=sqlite:///./balance_dev.db uvicorn app.main:app --reload --port 8000
```

### Frontend

```bash
cd "FleetTrack Frontend"
pnpm install
pnpm dev                      # http://localhost:3000
```

The frontend calls `/api/...`. `next.config.ts` forwards that to the backend at `BACKEND_API_URL` (default
`http://127.0.0.1:8000`), so the session cookie stays same-site. If the frontend is opened from another
address (a tunnel, another machine), add that origin to `CORS_ORIGINS` in the backend `.env`.

## Settings (`FleetTrack Backend/.env`)

All settings are environment variables; `.env.example` lists them. Never commit `.env`.

| Setting | Purpose |
|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USERNAME`, `DB_PASSWORD`, `DB_TRUST_SERVER_CERTIFICATE` | SQL Server connection (or `DATABASE_URL` for a full URL) |
| `SESSION_SECRET` | 32+ random characters; signs the session cookie. Changing it signs everyone out. |
| `SESSION_TTL_SECONDS`, `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_SAMESITE` | Cookie lifetime and flags. `SECURE=true` needs HTTPS; use `false` for local http. |
| `CORS_ORIGINS` | Comma-separated frontend addresses allowed to call the API |
| `ENVIRONMENT` | `production` refuses to start with the built-in session secret |
| `LOG_LEVEL` | `INFO` by default |
| `UPLOAD_DIR`, `MAX_UPLOAD_MB` | Where vehicle / contract documents are stored, and the size limit |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` | Outgoing email; leave `SMTP_HOST` empty to turn email off |
| `LEGACY_*` | Override fixed ids ([DATABASE.md](DATABASE.md#fixed-ids)) |

For local testing over http set `ENVIRONMENT=development` and `SESSION_COOKIE_SECURE=false`: the example file
holds production values.

## Production

### Docker

```bash
cd "FleetTrack Backend"
docker build -t balance-api .
docker run -d --name balance-api --env-file .env -p 8000:8000 -v /srv/balance/uploads:/srv/app/uploads balance-api
```

The image includes ODBC Driver 18, runs as a non-root user with 2 workers, and has a health check on
`/health`. The build has not been tested yet (no Docker daemon was available).

### Without Docker

`deploy/balance-api.service` is a systemd unit: copy the backend to `/srv/balance`, create a virtualenv there,
put the settings in `/srv/balance/.env`, and follow the comments at the top of the file.

### Checklist

- Run the backend behind HTTPS (a reverse proxy such as nginx or Caddy), with `SESSION_COOKIE_SECURE=true`.
- Set a new random `SESSION_SECRET` and `ENVIRONMENT=production`.
- Set `CORS_ORIGINS` to the real frontend address only.
- Give the database login only the rights it needs on the Balance database.
- Back up `UPLOAD_DIR` with the database: the document rows point at those files.
- Build the frontend with `pnpm build` and run `pnpm start`, with `BACKEND_API_URL` pointing at the backend.
- Logs: one line per request with method, path, status, time and `X-Request-ID`. Bodies and query strings are
  never logged. Unexpected server errors (500) include the request id in the response, so it can be found in the log.
