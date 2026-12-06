#!/usr/bin/env bash
# Sul server di ORIGINE: copia su Azure Files TUTTI i dati dei container,
# così come sono, e il dump di 01-esporta.sh sulla share `backup`.
#
#   ./scripts/03-copia-dati.sh
#
#   volume limen-objects            → share oggetti
#   DATA_ROOT (dataset, report, geodati e raster, archivio radar, egms,
#              firms, copernicus-ems, osm, modelli, mlruns, tile…) → share dati
#   le cartelle che il .env sposta fuori da DATA_ROOT (LIMEN_DATASETS_DIR,
#              LIMEN_REPORTS_HOST_DIR, LIMEN_MLRUNS_DIR, GEOSERVER_SHAPEFILE_DIR,
#              LIMEN_DEM_TILES_DIR) → la loro sottocartella di `dati`
#   $DATA_ROOT/.limen-azure/export  → share backup, sotto migrazione/
#
# `azcopy sync` gira in un container con i volumi del worker (e del
# frontend, per il rilievo): legge volumi Docker e bind mount negli stessi
# percorsi che vede l'app. Rieseguibile e incrementale: la seconda volta
# copia solo ciò che è cambiato, ed è il passo da ripetere al passaggio.
# Non cancella niente su Azure.
. "$(dirname "$0")/_comune.sh"

carica_config
QUI="${LIMEN_AZ_DATA_ROOT}/.limen-azure"
WEB="${LIMEN_AZ_WEB_CONTAINER:-limen-frontend-static}"

docker inspect "$WORKER" >/dev/null 2>&1 || muori "manca il container ${WORKER}: lancia lo script sul server di origine"
chiave="$(docker run --rm --volumes-from "${WORKER}:ro" alpine:3.20 cat "${QUI}/ULTIMO" 2>/dev/null || true)"
[ -n "$chiave" ] || muori "manca l'export in ${QUI}: prima ./scripts/01-esporta.sh"

st="$(output storageAccount)"
bk="$(output backupStorageAccount)"
[ -n "$st" ] && [ -n "$bk" ] || muori "storage account non trovati: prima ./scripts/02-infrastruttura.sh"
sas="$(sas_file "$st" 24)"
sas_bk="$(sas_file "$bk" 24)"
url() { printf 'https://%s.file.core.windows.net/%s?%s' "$1" "$2" "$3"; }

# Cosa copiare: <container> <percorso nel container> <share> <sottocartella>.
# Un mount che sta già dentro DATA_ROOT, nella sottocartella giusta, viaggia
# con DATA_ROOT e si salta; uno altrove va nella sottocartella che Azure
# monta allo stesso percorso.
copie="$( { docker inspect "$WORKER"; docker inspect "$WEB" 2>/dev/null || echo '[]'; } \
  | python3 -I -c '
import json, sys
dec, testo, oggetti = json.JSONDecoder(), sys.stdin.read(), []
i = 0
while i < len(testo):
    if testo[i].isspace():
        i += 1
        continue
    o, i = dec.raw_decode(testo, i)
    oggetti += o
worker, *web = oggetti
def norm(p):
    # Docker Desktop scrive le cartelle dell host con /host_mnt davanti.
    return p.removeprefix("/host_mnt")
def montati(c):
    return {m["Destination"]: norm(m.get("Source", "")) for m in c["Mounts"]}
data_root = sys.argv[1]
m = montati(worker)
radice = m.get(data_root) or sys.exit(f"DATA_ROOT {data_root} non è montata nel worker")
print(worker["Name"].lstrip("/"), "/var/lib/limen/objects", "oggetti", "-")
print(worker["Name"].lstrip("/"), data_root, "dati", "-")
fuori = [(worker, "/var/lib/limen/datasets", "datasets"), (worker, "/var/lib/limen/reports", "reports"),
         (worker, "/var/lib/limen/egms", "egms-client"), (worker, "/data", "geoserver"),
         (worker, "/var/lib/limen/mlruns", "mlruns")]
fuori += [(w, "/usr/share/nginx/html/rilievo", "tiles") for w in web]
for c, dest, sotto in fuori:
    sorgente = montati(c).get(dest)
    if sorgente and sorgente != f"{radice}/{sotto}":
        print(c["Name"].lstrip("/"), dest, "dati", sotto)
' "$LIMEN_AZ_DATA_ROOT")"

msg "copia su ${st} (rieseguibile: copia solo ciò che manca o è cambiato)"
while read -r da sorgente share sotto; do
  [ "$sotto" = - ] && sotto=""
  msg "  ${da}:${sorgente} → ${share}/${sotto}"
  azcopy_da "$da" sync "$sorgente" "$(url "$st" "${share}/${sotto}" "$sas")" \
    --recursive --exclude-path .limen-azure --output-level essential --log-level WARNING
done <<< "$copie"

msg "dump ${chiave} → ${bk}/backup/migrazione/"
# Sotto migrazione/ e non backup/: il backup notturno di Azure confronta le
# sue righe con l'ultimo backup sano, e uno completo lo farebbe sembrare
# crollato per sempre (`soglia_crollo`).
azcopy_da "$WORKER" copy "${QUI}/export/backup" "$(url "$bk" backup/migrazione/ "$sas_bk")" \
  --recursive --overwrite ifSourceNewer --output-level essential --log-level WARNING

msg "dati copiati"
msg "prossimo passo: ./scripts/04-ripristina.sh"
