# RoadOS backend image: api | tracking | worker | migrate | seed | gps simulator (one image, different commands).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 roados
WORKDIR /app

FROM base AS deps
COPY services/core/pyproject.toml services/core/pyproject.toml
RUN mkdir -p services/core/roados && touch services/core/roados/__init__.py \
    && pip install --prefix=/install ./services/core

FROM base AS runtime
COPY --from=deps /install /usr/local
COPY services/core /app/services/core
COPY simulation /app/simulation
RUN pip install --no-deps ./services/core && chown -R roados:roados /app
WORKDIR /app/services/core
USER 10001
EXPOSE 8000 9100
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health/live')" || exit 1
CMD ["roados", "api", "--port", "8000"]
