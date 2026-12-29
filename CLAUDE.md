# Gazzly

A personal evening newspaper. The worker collects news all day, builds an edition from about 19:00 in the reader's time zone, and the edition opens at 20:00. 👍/👎 reactions teach the selection. See `README.md` for setup.

## Rules
- No code comments, including the ones Alembic generates.
- Tests use pytest: plain functions, no classes.
- Check library APIs in Context7. For Waku, also check the types in `web/node_modules/waku/dist`.
- Secrets live only in `.env`. Never print, read out or move them: keys, passwords and one-time codes are entered by the user.
- Never put the project name or user data in headers of outgoing requests.
- The interface is in Russian: informal second person, and no gendered forms when addressing the reader.

## Layout
Docker Compose with one entry point: http://localhost:8080
- `caddy`: `/api/*` goes to `api`, everything else to `web`
- `web`: Waku 1.0.0-rc.7, React 19, Tailwind 4. Display only
- `api`: Litestar 2, async SQLAlchemy
- `worker`: the `api` image plus the Codex CLI. Collects every 30 minutes and runs the edition planner every minute, independently of each other
- `db`: PostgreSQL 17 + pgvector, exposed on port 55432

The backend is in `backend/src/gazzly`:
- `auth/`: Google OIDC, invites, sessions. Session and invite tokens are stored only as hashes
- `ingest/`: source discovery (RSS, news sitemap, links on a page), collection, grouping articles into stories
- `llm/`: the only place that calls Codex and OpenRouter; prompts are in `prompts.py`
- `ranking/`: profile topics, preliminary scoring, selection
- `editions/`: news window, building, summaries, schedule, reading
- `api/`: routes and DTOs

A story's path: collection → embedding → story → candidates by the reader's topics → Codex rating → search for repeats → summary → edition.

## Commands
```
docker compose up -d --build --wait
docker compose logs worker --since 10m

cd backend
uv run pytest -q -W ignore
uv run ruff check . && uv run ruff format .
uvx ty check

cd web
npm run build
npx tsc

docker compose exec worker gazzly ingest
docker compose exec worker gazzly edition <email> --replace --publish
docker compose exec api gazzly invite create --label <name>
```
Tests need a running `db`: they create the `gazzly_test` database and read the password from `.env`. Run `tsc` after the build, which generates the route types.

## Things to know
**Editions are complete or not published.** There is no fallback without the model or without summaries. The planner retries after 10, 20 and 40 minutes, then hourly, and a late edition opens as soon as it is ready. An edition that is still missing at 16:00 the next day is skipped, and its news moves to the next one.

**Migrations.** 0001–0004 are published: do not change them, start new ones from 0005. Autogenerate needs `GAZZLY_DB_PORT=55432` and `GAZZLY_DB_PASSWORD`. Remove the generated comments and replace `pgvector.sqlalchemy.vector.VECTOR` with an import.

**Codex.** Called through `codex exec`, strictly one call at a time. Each call costs at least 12 thousand tokens, so work in batches. The login is stored in the `codex` volume; do not delete it. Serving other people requires an API key.

**Untrusted text.** Everything from news and profiles enters a prompt only through `as_data`. Do not weaken the block on internal addresses in `ingest/fetcher.py`.

**Profile topics.** Queries to Qwen must include `TOPIC_INSTRUCTION`: without it, news on some topics ends up at the bottom of the list.

**Waku rc.7.** The documentation on the website lags behind this version:
- read the request with `getRequest()` from `waku/router/server`;
- `requestRedirect()` does not stop rendering, so follow it with an explicit `return`;
- a page receives `params` and `query`, not separate parameters;
- a custom `_root.tsx` replaces the default one, so it sets `charset` and `viewport` itself.

**Test reader.** Create a separate user in the database and delete it after the check. Leave real accounts, their profiles, reactions and editions alone.
