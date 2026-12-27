# Il servizio satellitare: solo CPU, niente pesi dentro (si montano in sola lettura).
FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /bin/uv
# jsonnet, una dipendenza di terratorch, non ha la ruota per arm64.
RUN apt-get update && apt-get install -y --no-install-recommends g++ make
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_PROGRESS=1
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home limen \
    && mkdir -p /runs /weights && chown limen:limen /runs
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 MPLCONFIGDIR=/tmp/mpl
USER limen
EXPOSE 8771
CMD ["uvicorn", "--factory", "limen_satellite.app:create_app", "--host", "0.0.0.0", "--port", "8771"]
