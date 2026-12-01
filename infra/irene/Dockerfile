# syntax=docker/dockerfile:1
#
# IRENE (it4lia/irene, FBK): il nowcast appreso dell'ARCO Data Hub, servito
# in HTTP. Il codice è quello del repository Hugging Face, fermo a un commit;
# i pesi NON sono nell'immagine: li scarica `irene-pesi` (vedi
# docker-compose.irene.yml) e qui sono montati in sola lettura.
#
# È il Dockerfile degli autori con due differenze:
# - gcc e libmagic per compilare pysteps, che non ha wheel aarch64 per
#   Python 3.13 (un Mac Apple Silicon o un server ARM non lo costruirebbero);
# - si avvia uvicorn dal venv, non `uv run`, che all'avvio risincronizza
#   anche le dipendenze di sviluppo.

ARG IRENE_COMMIT=6a37e54cebe0b5bb876490e88d4facc13197666e

FROM alpine/git:2.47.2 AS sorgente
ARG IRENE_COMMIT
# Senza git-lfs i file grandi restano puntatori di pochi byte: i pesi non
# entrano nemmeno qui.
RUN git init -q /src && cd /src \
    && git remote add origin https://huggingface.co/it4lia/irene \
    && git fetch -q --depth 1 origin "${IRENE_COMMIT}" \
    && git checkout -q FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "${IRENE_COMMIT}"

FROM python:3.13-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev libmagic1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv

COPY --from=sorgente /src/pyproject.toml /src/uv.lock ./
RUN uv sync --locked --extra serve --no-dev --no-install-project
COPY --from=sorgente /src/convgru_ensemble/ ./convgru_ensemble/
RUN uv sync --locked --extra serve --no-dev

ENV MODEL_CHECKPOINT=/pesi/model.ckpt \
    DEVICE=cpu

RUN useradd --system --no-create-home irene
USER irene

EXPOSE 8000
ENTRYPOINT ["/app/.venv/bin/uvicorn", "convgru_ensemble.serve:app", "--host", "0.0.0.0", "--port", "8000"]
