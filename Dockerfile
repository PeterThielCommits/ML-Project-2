FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS build
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM build AS verify
COPY tests ./tests
RUN uv sync --locked --no-editable
RUN .venv/bin/ruff check . && .venv/bin/ruff format --check . && \
    .venv/bin/pytest --cov=demand_planning --cov-report=term-missing --cov-fail-under=80

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS runtime
ENV PATH="/app/.venv/bin:$PATH" \
    DEMAND_STORE=/var/lib/demand/store \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
COPY --from=build /app/.venv /app/.venv
RUN groupadd --gid 10001 planning && useradd --uid 10001 --gid planning --no-create-home planning && \
    mkdir -p /var/lib/demand && chown planning:planning /var/lib/demand
USER 10001:10001
WORKDIR /var/lib/demand
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://localhost:3000/healthz', timeout=2).close()"]
CMD ["demand-plan", "serve", "--host", "0.0.0.0", "--port", "3000"]
