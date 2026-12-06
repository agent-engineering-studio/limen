#!/usr/bin/env bash
# Sul server di ORIGINE: un backup dello stato in una cartella locale, pronto
# per Azure. Non ferma niente e non tocca il bucket BACKUP__ del server.
#
#   ./scripts/01-esporta.sh
#
# È lo stesso `limen backup` del passo notturno (#304), lanciato nel worker
# che gira, con lo store su filesystem invece che sul bucket: stesso dump,
# stesso manifest con il conteggio delle righe, stessa forma di chiavi. Poi
# ruoli_azure.py adatta i ruoli a un amministratore che non è superuser.
. "$(dirname "$0")/_comune.sh"

# shellcheck disable=SC1090
[ -f "$CONFIG" ] && { set -a; . "$CONFIG"; set +a; }
EXPORT_DIR="${LIMEN_AZ_EXPORT_DIR:-/tmp/limen-azure-export}"
WORKER="${LIMEN_AZ_WORKER_CONTAINER:-limen-worker}"
DENTRO=/tmp/limen-azure-export

[ "$(docker inspect -f '{{.State.Running}}' "$WORKER" 2>/dev/null)" = true ] \
  || muori "il container ${WORKER} non gira: lancia lo script sul server di origine, con lo stack su"

if [ -d "$EXPORT_DIR/backup" ] && [ -n "$(ls -A "$EXPORT_DIR/backup" 2>/dev/null)" ]; then
  muori "${EXPORT_DIR}/backup non è vuota: spostala o cancellala, un export alla volta"
fi
mkdir -p "$EXPORT_DIR"

msg "backup dal worker ${WORKER} (store filesystem, ${DENTRO})"
docker exec "$WORKER" rm -rf "$DENTRO"
docker exec \
  -e BACKUP__BACKEND=filesystem \
  -e BACKUP__ROOT="$DENTRO" \
  -e BACKUP__BUCKET= \
  "$WORKER" limen backup
docker cp "${WORKER}:${DENTRO}/." "$EXPORT_DIR/"
docker exec "$WORKER" rm -rf "$DENTRO"

chiave="$(cd "$EXPORT_DIR" && ls -d backup/*/ | sort | tail -1)"
[ -f "$EXPORT_DIR/${chiave}manifest.json" ] || muori "backup incompleto: manca ${chiave}manifest.json"

python3 -I "$(dirname "$0")/ruoli_azure.py" "$EXPORT_DIR/$chiave" --admin limen

msg "export pronto: ${EXPORT_DIR}/${chiave}"
python3 -I - "$EXPORT_DIR/${chiave}manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
tot = sum(v["byte"] for v in m["file"].values())
print(f"[azure]   migrazione {m.get('migrazioni')}, {len(m.get('righe') or {})} tabelle, {tot / 1e6:.0f} MB")
for nome, v in sorted(m["file"].items()):
    print(f"[azure]   {nome:<16} {v['byte'] / 1e6:10.1f} MB")
PY
msg "prossimo passo: ./scripts/02-infrastruttura.sh (da una macchina con az)"
