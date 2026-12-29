FROM ghcr.io/astral-sh/uv:python3.13-trixie-slim AS base
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src src
COPY migrations migrations
RUN uv sync --locked --no-dev
RUN useradd --create-home --uid 1000 gazzly

FROM base AS api
USER gazzly
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn gazzly.api.app:create_app --factory --host 0.0.0.0 --port 8000"]

FROM node:24-trixie-slim AS codex
RUN npm install --global @openai/codex@0.180.0

FROM base AS worker
COPY --from=codex /usr/local/bin/node /usr/local/bin/node
COPY --from=codex /usr/local/lib/node_modules/@openai /usr/local/lib/node_modules/@openai
RUN ln -s /usr/local/lib/node_modules/@openai/codex/bin/codex.js /usr/local/bin/codex
RUN install -d -o gazzly -g gazzly -m 700 /codex
ENV CODEX_HOME=/codex PYTHONWARNINGS="ignore:SOCKS support"
USER gazzly
VOLUME /codex
CMD ["python", "-m", "gazzly.worker"]
