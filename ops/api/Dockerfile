FROM ghcr.io/astral-sh/uv:0.13 AS uv
# the web build is platform-independent (static files): native on the build machine, no arm64 emulation
FROM --platform=$BUILDPLATFORM node:24-slim AS web
WORKDIR /web
COPY server/web/package.json server/web/package-lock.json ./
RUN npm ci
COPY server/web ./
RUN npm run build

FROM python:3.13-slim
COPY --from=uv /uv /bin/uv
ENV UV_PROJECT_ENVIRONMENT=/venv UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
WORKDIR /src
COPY pyproject.toml uv.lock .python-version ./
COPY server/plugin server/plugin
COPY server/api server/api
RUN uv sync --frozen --no-dev --package keyconnect-api
COPY --from=web /web/dist /web
# Families failing their openai-responses conformance run (checked in as `[]`; no workflow writes it yet): /api/web/access and /v1/models `recommended_api`. Outside /etc/keyconnect, which deployments
# mount a config directory over; KEYCONNECT_CHAT_FAMILIES_FILE points here by default.
COPY ops/api/chat-completions-families.json /usr/share/keyconnect/chat-completions-families.json
# Settings of a new server that brings no seed.yaml of its own (keyconnect_api.seed)
COPY ops/api/seed.yaml /usr/share/keyconnect/seed.yaml
RUN useradd --system --uid 10001 kc
USER kc
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --retries=20 CMD ["/venv/bin/python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"]
# WP-websec: no proxy headers; keyconnect-api trusts X-Forwarded-For only from Caddy (security/ratelimit.ClientIP)
CMD ["/venv/bin/uvicorn", "keyconnect_api.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
