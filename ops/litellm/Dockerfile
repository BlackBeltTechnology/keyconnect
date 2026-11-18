# Official LiteLLM image by digest + the keyconnect-plugin wheel only (design D1). No source patch.
ARG LITELLM_IMAGE=ghcr.io/berriai/litellm@sha256:11175975a3093e05e92faee2fe2fe3412a3ae2fcaa849eb0fe25d5f0d8bcb2e9
FROM ghcr.io/astral-sh/uv:0.13 AS uv
FROM python:3.13-slim AS wheel
COPY --from=uv /uv /bin/uv
COPY server/plugin /src
RUN cd /src && uv build --wheel --out-dir /dist

FROM ${LITELLM_IMAGE}
ARG LITELLM_IMAGE
# model-map-init keys the bundled cost map by this digest (keyconnect_plugin.servedmap)
ENV KC_LITELLM_IMAGE=${LITELLM_IMAGE}
COPY --from=uv /uv /bin/uv
COPY --from=wheel /dist/*.whl /tmp/
RUN uv pip install --python /app/.venv/bin/python --no-deps /tmp/*.whl && rm /tmp/*.whl /bin/uv
COPY ops/litellm/config.yaml /app/keyconnect-config.yaml
CMD ["--port", "4000", "--num_workers", "1", "--config", "/app/keyconnect-config.yaml"]
