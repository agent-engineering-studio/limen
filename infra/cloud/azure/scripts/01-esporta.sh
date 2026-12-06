#!/usr/bin/env bash
# Sul server di ORIGINE: un dump COMPLETO del database, pronto per Azure.
# Non ferma niente e non tocca il bucket BACKUP__ del server.
#
#   ./scripts/01-esporta.sh
#
# È lo stesso `limen backup` del passo notturno (#304), con l'ambiente e i
# volumi del worker (che giri o sia fermo, come al passaggio), ma senza
# esclusioni: anche le tabelle che il backup notturno
# salva solo come schema (partizioni di risk_assessments, PAI, IFFI, OSM…) e
# lo schema `sorgenti`. Su Azure non si ricalcola niente.
#
# Lo scrive in $DATA_ROOT/.limen-azure/ (un bind mount, non il disco del
# container): 03-copia-dati.sh lo carica sulla share `backup`, fuori dalla
# copia della DATA_ROOT. Poi ruoli_azure.py adatta i ruoli a un
# amministratore che non è superuser.
. "$(dirname "$0")/_comune.sh"

carica_config
QUI="${LIMEN_AZ_DATA_ROOT}/.limen-azure"

docker inspect "$WORKER" >/dev/null 2>&1 \
  || muori "manca il container ${WORKER}: lancia lo script sul server di origine"

nel_worker -- sh -c "rm -rf '${QUI}/export' '${QUI}/tmp' && mkdir -p '${QUI}/export' '${QUI}/tmp'"
msg "dump completo dal worker ${WORKER} in ${QUI}/export (decine di minuti; serve spazio pari a circa un terzo del database)"
# BACKUP__CARTELLE vuota: mlruns e il resto della DATA_ROOT li copia
# 03-copia-dati.sh così come sono, non dentro un tar.
nel_worker \
  -e BACKUP__BACKEND=filesystem \
  -e BACKUP__ROOT="${QUI}/export" \
  -e BACKUP__BUCKET= \
  -e BACKUP__CARTELLE= \
  -e BACKUP__SOLO_SCHEMA='[]' \
  -e BACKUP__ESCLUSE='["public.tmp_*"]' \
  -e TMPDIR="${QUI}/tmp" \
  -- limen backup
nel_worker -- rm -rf "${QUI}/tmp"

chiave="$(nel_worker -- sh -c "cd '${QUI}/export' && ls -d backup/*/ | sort | tail -1")"
[ -n "$chiave" ] || muori "backup non trovato in ${QUI}/export"

nel_worker -i -- python -I - "${QUI}/export/${chiave}" --admin limen \
  < "$(dirname "$0")/ruoli_azure.py"

msg "export pronto: ${QUI}/export/${chiave}"
nel_worker -i -- python -I - "${QUI}/export/${chiave}manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
tot = sum(v["byte"] for v in m["file"].values())
righe = m.get("righe") or {}
print(f"[azure]   migrazione {m.get('migrazioni')}, {len(righe)} tabelle, {sum(righe.values()):,} righe, {tot / 1e9:.1f} GB")
for nome, v in sorted(m["file"].items()):
    print(f"[azure]   {nome:<18} {v['byte'] / 1e6:12.1f} MB")
PY
printf '%s\n' "$chiave" | nel_worker -i -- sh -c "cat > '${QUI}/ULTIMO'"
msg "prossimo passo: ./scripts/02-infrastruttura.sh"
