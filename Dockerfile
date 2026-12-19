# beacon CLI: `beacon serve`, the sample-data generator and evaluation replay.
FROM python:3.13-slim AS build
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra serve --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --extra serve

FROM python:3.13-slim
WORKDIR /app
RUN useradd --uid 10001 --no-create-home beacon
COPY --from=build /app/.venv /app/.venv
COPY --from=build /app/src /app/src
COPY fixtures ./fixtures
ENV PATH="/app/.venv/bin:$PATH" BEACON_FIXTURES_DIR=/app/fixtures PYTHONUNBUFFERED=1
USER beacon
ENTRYPOINT ["beacon"]
CMD ["sample-data"]
