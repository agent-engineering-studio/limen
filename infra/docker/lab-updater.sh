#!/bin/sh
# Il laboratorio segue main da solo (#866): a ogni giro scarica l'immagine
# del suo tag (di solito `latest`, l'ultimo main verde) e, se è cambiata e il
# laboratorio non ha una corsa in corso, ricrea i container `lab` e `lab-api`.
# API, worker, mappa e `lab-agents` restano al tag del deploy, manuale:
# `lab-agents` scrive testo pubblico contro lo schema di core (R39).
# Il codice nuovo può chiedere migrazioni che il database non ha: allora il
# laboratorio aspetta il deploy invece di correre (`lab.attende_migrazioni`).
set -eu
img="${LIMEN_IMAGE_PREFIX:-limen/}api:${LIMEN_LAB_IMAGE_TAG:?serve LIMEN_LAB_IMAGE_TAG}"
cd "$LIMEN_REPO_DIR"
while true; do
  if docker pull -q "$img" >/dev/null 2>&1; then
    nuova=$(docker image inspect -f '{{.Id}}' "$img")
    attuale=$(docker inspect -f '{{.Image}}' limen-lab 2>/dev/null || echo "")
    if [ "$nuova" != "$attuale" ]; then
      occupato=$(docker exec limen-postgres psql -U "${POSTGRES_USER:-limen}" -d "${POSTGRES_DB:-limen}" -Atc \
        "SELECT count(*) FROM esperimenti WHERE stato = 'in_corso'" 2>/dev/null || echo "?")
      if [ ! -f .env ]; then
        # Mancante, o un link fuori dalla cartella montata: senza, compose userebbe
        # i default e il laboratorio girerebbe da proprietario del database.
        echo "lab-updater: .env non leggibile in $LIMEN_REPO_DIR, non ricreo niente" >&2
      elif [ "$occupato" = "0" ]; then
        echo "lab-updater: nuova immagine $img, ricreo il laboratorio"
        # Come `scripts/env.sh`: `env/` sta accanto al .env vero, anche se è un link.
        contesti="$(dirname "$(readlink -f .env)")/env"
        set --
        for f in "$contesti"/*.env .env; do if [ -f "$f" ]; then set -- "$@" --env-file "$f"; fi; done
        docker compose "$@" -f infra/docker/docker-compose.demo.yml -f infra/docker/docker-compose.geoserver.yml \
          -f infra/docker/docker-compose.meteo.yml -f infra/docker/docker-compose.irene.yml \
          -p limen up -d --no-deps lab lab-api
      else
        echo "lab-updater: nuova immagine $img, il laboratorio è occupato ($occupato): al prossimo giro"
      fi
    fi
  else
    echo "lab-updater: pull di $img fallito, riprovo al prossimo giro"
  fi
  sleep "${LAB_UPDATER_INTERVAL_SECONDS:-900}"
done
