# Gazzly

A personal evening newspaper. Gazzly collects news all day, picks what matters to one reader, and opens a finished edition at 20:00 in the reader's time zone. Reactions (👍 / 👎) teach it what to choose next.

The interface is in Russian. Stories are summarised in Russian or English, following the source language.

## How it works

1. Every 30 minutes the worker reads a catalog of news sites, plus any sites the reader has added.
2. Articles are embedded and grouped into stories, so one event covered by several outlets appears once.
3. From 19:00 a language model rates the candidates against the reader's interests, removes repeats and writes one-sentence summaries.
4. An edition is published only when it is complete. If the model is unavailable, Gazzly keeps trying and opens the edition as soon as it is ready.

## Stack

- **web**: Waku, React 19, Tailwind 4
- **api**: Python 3.13, Litestar, SQLAlchemy
- **worker**: the same Python package plus the Codex CLI
- **db**: PostgreSQL 17 with pgvector
- **caddy**: a single entry point on port 8080

## Running it

You need Docker, a Google OAuth client, an OpenRouter API key (embeddings) and an OpenAI API key (Codex).

1. Copy the settings and fill them in:

   ```sh
   cp .env.example .env
   ```

   `GAZZLY_SECRET_KEY` must be at least 32 characters long. In the Google console, add `http://localhost:8080/api/auth/google/callback` as an authorised redirect URI.

2. Start the services:

   ```sh
   docker compose up -d --build --wait
   ```

3. Sign the worker in to Codex:

   ```sh
   printenv OPENAI_API_KEY | docker compose exec -T worker codex login --with-api-key
   ```

4. Create an invite and open the link it prints. New accounts can only join by invite:

   ```sh
   docker compose exec api gazzly invite create --label me
   ```

## Development

The tests need the `db` service. They create their own `gazzly_test` database.

```sh
cd backend
uv run pytest -q -W ignore
uv run ruff check .
uvx ty check

cd ../web
npm ci
npm run build
npx tsc
```
