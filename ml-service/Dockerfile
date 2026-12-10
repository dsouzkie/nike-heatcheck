# syntax=docker/dockerfile:1.7

FROM python:3.12.8-slim-bookworm AS builder

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir .

FROM python:3.12.8-slim-bookworm AS runtime

# libgomp1 is required by LightGBM's OpenMP runtime on Debian/Linux
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 appuser

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    MODEL_DIR="/app/data/models/lgbm-oof-sigmoid-v2" \
    SCORES_DIR="/app/data/scores"

WORKDIR /app
USER appuser

EXPOSE 8001

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=2)"

CMD ["uvicorn", "heatcheck_ml_service.app:get_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
