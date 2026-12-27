#!/usr/bin/env bash
# Produzione su un commit di main con le immagini che la CI ha già spinto su
# GHCR: sull'host non si costruisce niente. Gira dal checkout di sviluppo
# (`make deploy`), ma lo stack di produzione vive in un worktree staccato,
# DEPLOY_DIR, con il suo .env (sull'host un link a quello del checkout) e
# secrets/: qui del .env si cambia solo LIMEN_IMAGE_TAG.
#
#   DEPLOY_REF       il commit (default origin/main; un sha per tornare indietro)
#   DEPLOY_DIR       il worktree di produzione (default ../limen-stack)
#   DEPLOY_SERVICES  i servizi da ricreare (default core api lab-agents frontend-static)
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
DEPLOY_DIR=${DEPLOY_DIR:-$(dirname "$repo")/limen-stack}
DEPLOY_REF=${DEPLOY_REF:-origin/main}
DEPLOY_SERVICES=${DEPLOY_SERVICES:-core api lab-agents frontend-static}
# Il fetch passa da HTTPS: su questo host SSH verso GitHub non è autorizzato.
origin=$(git remote get-url origin | sed -E 's|^git@github.com:|https://github.com/|')
IMAGE_PREFIX="${LIMEN_IMAGE_PREFIX:-ghcr.io/agent-engineering-studio/limen}"
IMAGE_WAIT_MINUTES="${IMAGE_WAIT_MINUTES:-30}"
CORE_WAIT_MINUTES="${CORE_WAIT_MINUTES:-15}"

say() { echo "[deploy] $*"; }
die() { say "$*"; exit 1; }

[ -e "$DEPLOY_DIR/.git" ] || die "$DEPLOY_DIR non è un checkout: git worktree add --detach $DEPLOY_DIR main, poi .env e secrets/ come nel checkout di sviluppo (o DEPLOY_DIR=…)"
[ -e "$DEPLOY_DIR/.env" ] || die "$DEPLOY_DIR/.env manca"
git -C "$DEPLOY_DIR" diff --quiet HEAD || die "$DEPLOY_DIR ha modifiche non committate: non lo tocco"
if pgrep -f load_static_data.sh >/dev/null; then
  die "load_static_data.sh è in corso: un riavvio di Postgres o di core lo interromperebbe"
fi
# Il deploy riavvia solo i servizi dell'app: dopo un `make down` manca tutto il resto.
[ "$(docker inspect -f '{{.State.Running}}' limen-postgres 2>/dev/null)" = true ] \
  || die "lo stack è fermo (limen-postgres non gira): prima make up, poi make deploy"

git fetch -q "$origin" main:refs/remotes/origin/main
sha=$(git rev-parse "$DEPLOY_REF^{commit}")
tag="sha-${sha:0:7}"

if command -v gh >/dev/null 2>&1; then
  run=$(gh run list --commit "$sha" --workflow ci --json databaseId -q '.[0].databaseId' 2>/dev/null || true)
  green=$([ -n "$run" ] && gh run view "$run" --json jobs \
    -q '[.jobs[] | select(.name | test("^(backend|integration|frontend) ")) | select(.conclusion == "success")] | length' 2>/dev/null || true)
  [ "$green" = 3 ] || die "i test di ${sha:0:7} non sono verdi (${green:-0}/3 fra backend, integration, frontend): niente deploy"
else
  say "gh non c'è: la CI di ${sha:0:7} non è stata controllata"
fi

env_file=$(cd "$DEPLOY_DIR" && readlink -f .env)
grep -q '^LIMEN_IMAGE_TAG=' "$env_file" || die "manca LIMEN_IMAGE_TAG in $env_file: il deploy la aggiorna lì, non in env/*.env"
current=$(sed -n 's/^LIMEN_IMAGE_TAG=sha-//p' "$env_file")
if [ -n "$current" ] && git cat-file -e "$current^{commit}" 2>/dev/null; then
  from="$current"
else
  from=$(git rev-parse --short refs/deploy/ultimo 2>/dev/null || git -C "$DEPLOY_DIR" rev-parse --short HEAD)
fi
say "${from:0:7} → ${sha:0:7}"
git --no-pager log --oneline "$from..$sha" | head -20

git diff --quiet "$from" "$sha" -- infra/postgres \
  || die "l'immagine di Postgres è cambiata fra ${from:0:7} e ${sha:0:7}: va aggiornata a mano, fuori da make deploy"
migrations=0
git diff --quiet "$from" "$sha" -- src/limen/data/migrations || migrations=1

for image in api web; do
  deadline=$(( $(date +%s) + IMAGE_WAIT_MINUTES * 60 ))
  until docker manifest inspect "$IMAGE_PREFIX-$image:$tag" >/dev/null 2>&1; do
    [ "$(date +%s)" -lt "$deadline" ] || die "$IMAGE_PREFIX-$image:$tag non è su GHCR dopo $IMAGE_WAIT_MINUTES minuti"
    say "aspetto $image:$tag su GHCR"
    sleep 30
  done
done

git -C "$DEPLOY_DIR" checkout -q --detach "$sha"
perl -pi -e "s/^LIMEN_IMAGE_TAG=.*/LIMEN_IMAGE_TAG=$tag/" "$env_file"
# Lo stack.sh di questo checkout, puntato al worktree: c'è anche quando si
# torna a un commit di prima che esistesse.
# shellcheck source=stack.sh
STACK_ROOT="$DEPLOY_DIR"
. "$repo/scripts/stack.sh"
read -r -a services <<<"$DEPLOY_SERVICES"
compose pull -q "${services[@]}"

if [ "$migrations" = 1 ]; then
  say "migrazioni nuove: core le applica all'avvio, gli altri ripartono dopo"
  compose up -d --no-deps core
  deadline=$(( $(date +%s) + CORE_WAIT_MINUTES * 60 ))
  until [ "$(docker inspect -f '{{.State.Health.Status}}' limen-core 2>/dev/null)" = healthy ]; do
    [ "$(date +%s)" -lt "$deadline" ] || die "core non è sano dopo $CORE_WAIT_MINUTES minuti: guarda docker logs limen-core"
    sleep 10
  done
fi
compose up -d --no-deps --remove-orphans "${services[@]}"
# Il catalogo delle tile si legge all'avvio: una colonna nuova non si vede prima.
# Sempre, non solo con migrazioni: un deploy interrotto e rilanciato non le conta più.
compose restart pg_tileserv || say "riavvia pg_tileserv: le tile hanno il catalogo di prima"

ready=0
for _ in $(seq 1 40); do
  compose exec -T api python -c \
    "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8080/ready', timeout=2).status==200 else 1)" \
    >/dev/null 2>&1 && { ready=1; break; }
  sleep 3
done
compose ps "${services[@]}" --format '{{.Service}}\t{{.Image}}\t{{.Status}}'
[ "$ready" = 1 ] || die "l'API non è pronta dopo due minuti: deploy NON riuscito"
git -C "$repo" update-ref refs/deploy/ultimo "$sha"
say "$tag in produzione"
