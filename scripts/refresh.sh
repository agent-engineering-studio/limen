#!/usr/bin/env bash
# L'aggiornamento quotidiano: backup, dati in pari, fotografia, sito online.
# Lo lancia la skill `limen-refresh`; rifarlo a mano non fa danni.
#
#   scripts/refresh.sh            quello che oggi non è ancora riuscito
#   scripts/refresh.sh --forza    tutto, anche se oggi è già riuscito
#   scripts/refresh.sh --prova    prepara e controlla, senza backup né pubblicazione
#   scripts/refresh.sh --dati     porta solo in pari punteggi e previsione
#
# Esce con 0 se è tutto a posto, 1 se il sito non è stato aggiornato, 2 se il
# sito è aggiornato ma il backup no. Se un passo fallisce il sito resta quello di prima.
#
# Nel .env, facoltativa: LIMEN_BACKUP_COPIA, la cartella (fuori dal disco dei
# dati) dove copiare gli ultimi backup.
set -euo pipefail

cd "$(dirname "$0")/.."
# Il Mac non si addormenta a metà.
if [ -z "${LIMEN_SVEGLIO:-}" ] && command -v caffeinate >/dev/null; then
  LIMEN_SVEGLIO=1 exec caffeinate -i bash scripts/refresh.sh "$@"
fi
# shellcheck source=stack.sh
. scripts/stack.sh
# Ogni passo ha un tetto: uno appeso terrebbe il lucchetto anche domani.
# shellcheck source=entro.sh
. scripts/entro.sh

TIENI=3
FORZA=0
PROVA=0
DATI=0
for a in "$@"; do
  case "$a" in
    --forza) FORZA=1 ;;
    --prova) PROVA=1 ;;
    --dati) DATI=1 ;;
    *) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 64 ;;
  esac
done

if [ "$DATI$PROVA" = 11 ]; then echo "[refresh] --dati e --prova insieme non hanno senso" >&2; exit 64; fi

dico() { echo "[refresh] $(date +%H:%M:%S) $*"; }
fermo() { echo "[refresh] FERMO: $*" >&2; exit 1; }

DISCO=$(env_value LIMEN_DISCO_DATI)
[ -n "$DISCO" ] || fermo "nel .env manca LIMEN_DISCO_DATI: non so dove scrivere i dati"
controlla_disco || fermo "$DISCO non è collegato"
BASE="${DISCO%/}/limen"
DEMO="$BASE/demo"
OGGI=$(date +%F)
SITO_FATTO="$DEMO/.ultima-pubblicazione"
BACKUP_FATTO="$DEMO/.ultimo-backup"
LIMEN="${LIMEN_COMANDO:-.venv/bin/limen}"
[ -x "$LIMEN" ] || fermo "manca $LIMEN: lancia 'uv sync'"
mkdir -p "$DEMO" "$BASE/log"

fatto_oggi() { [ "$FORZA$PROVA$DATI" = 000 ] && [ "$(cat "$1" 2>/dev/null)" = "$OGGI" ]; }
if fatto_oggi "$SITO_FATTO" && fatto_oggi "$BACKUP_FATTO"; then
  dico "oggi sito e backup sono già a posto. Con --forza li rifaccio."
  exit 0
fi

# Una corsa per volta. Il lucchetto di un processo morto non conta, e nemmeno
# quello di un processo che dopo un riavvio ha preso lo stesso numero.
LUCCHETTO="$DEMO/.refresh.lock"
if ! mkdir "$LUCCHETTO" 2>/dev/null; then
  [ -s "$LUCCHETTO/pid" ] || sleep 2
  altro=$(cat "$LUCCHETTO/pid" 2>/dev/null || true)
  if [ -n "$altro" ] && ps -o command= -p "$altro" 2>/dev/null | grep -q refresh.sh; then
    fermo "un'altra corsa è in atto (processo $altro)"
  fi
  dico "tolgo il lucchetto di una corsa interrotta"
fi
echo $$ >"$LUCCHETTO/pid"
FOTO=""
fatta=1
esci() {
  # Una fotografia a metà non deve contare fra quelle da tenere.
  [ "$fatta" = 1 ] || rm -rf "$FOTO"
  rm -f "$LUCCHETTO/pid"
  rmdir "$LUCCHETTO" 2>/dev/null || true
}
trap esci EXIT

LOG="$BASE/log/refresh-$OGGI.log"
dico "registro completo: $LOG"

acceso=$(entro 60 docker inspect -f '{{.State.Running}}' limen-core 2>/dev/null || true)
if [ "$acceso" != true ]; then
  dico "accendo i servizi"
  entro 1200 scripts/mac.sh avvia >>"$LOG" 2>&1 || fermo "i servizi non partono"
fi

# Come il worker: a 30 secondi le regioni più grandi si perdono.
export DB__COMMAND_TIMEOUT_SECONDS=120
# Dall'host l'istanza meteo è sulla porta pubblicata, non su http://openmeteo:8080.
meteo=$(env_value LIMEN_OPENMETEO_BIND)
export OPENMETEO__INSTANCE_URL="http://${meteo:-127.0.0.1}:8085"

copia_backup() { # l'ultimo backup nella cartella LIMEN_BACKUP_COPIA
  local dove ultimo nome vecchia
  dove=$(env_value LIMEN_BACKUP_COPIA)
  [ -n "$dove" ] || return 0
  [ -d "$dove" ] || return 1
  ultimo=$(find "$BASE/backup/backup" -mindepth 2 -maxdepth 2 -name manifest.json | sort | tail -n 1)
  [ -n "$ultimo" ] || return 1
  ultimo=$(dirname "$ultimo")
  nome=$(basename "$ultimo")
  if [ ! -d "$dove/$nome" ]; then
    # Prima un nome provvisorio: una copia a metà non deve sembrare un backup.
    rm -rf "$dove/.in-copia" || return 1
    entro 3600 cp -R "$ultimo" "$dove/.in-copia" || return 1
    entro 3600 diff -rq "$ultimo" "$dove/.in-copia" >/dev/null || return 1
    mv "$dove/.in-copia" "$dove/$nome" || return 1
  fi
  find "$dove" -mindepth 1 -maxdepth 1 -type d -name '20??-??-??T??-??-??Z' | sort -r |
    tail -n +$((TIENI + 1)) | while IFS= read -r vecchia; do
      rm -rf "$vecchia" || dico "non riesco a togliere $vecchia"
    done
}

# Il backup viene prima: c'è anche nei giorni in cui il sito non si aggiorna.
BACKUP_KO=0
if [ "$PROVA$DATI" = 00 ] && ! fatto_oggi "$BACKUP_FATTO"; then
  dico "backup"
  export BACKUP__BACKEND=filesystem BACKUP__ROOT="$BASE/backup"
  export BACKUP__COMANDO_PG="${BACKUP__COMANDO_PG:-docker exec -i limen-postgres}"
  # Più del tetto interno di `limen backup` (un'ora), che così pulisce da sé.
  if ! entro 4500 "$LIMEN" backup >>"$LOG" 2>&1; then
    BACKUP_KO=1
    dico "ATTENZIONE: il backup non è riuscito, vedi $LOG"
  elif ! copia_backup; then
    BACKUP_KO=1
    dico "ATTENZIONE: la copia del backup fuori dal disco non è riuscita"
  else
    echo "$OGGI" >"$BACKUP_FATTO"
  fi
fi

fine() {
  if [ "$BACKUP_KO" = 1 ]; then
    dico "ATTENZIONE: sito aggiornato, backup no"
    exit 2
  fi
  dico "finito: sito aggiornato e backup fatto"
  exit 0
}
if fatto_oggi "$SITO_FATTO"; then fine; fi

in_pari() {
  local stato
  if ! stato=$(entro 9000 "$LIMEN" cycle 2>>"$LOG"); then fermo "dati non pronti: ${stato:-vedi $LOG}"; fi
}
dico "porto in pari punteggi e previsione"
in_pari
if [ "$DATI" = 1 ]; then
  dico "dati in pari: niente fotografia e niente pubblicato"
  exit 0
fi

FOTO=$(mktemp -d "$DEMO/$OGGI-$(date +%H%M%S)-XXXX")
fatta=0
touch "$FOTO/.limen-refresh"
# Solo le cartelle nate qui, riconoscibili dal segno: il resto non si tocca.
find "$DEMO" -mindepth 2 -maxdepth 2 -name .limen-refresh | sort -r | tail -n +$((TIENI + 1)) |
  while IFS= read -r segno; do
    rm -rf "$(dirname "$segno")" || dico "non riesco a togliere $(dirname "$segno")"
  done

dico "preparo la fotografia dei dati"
# Il nowcast ricalcola ogni quarto d'ora dove piove e lo sweep ogni ora: può
# servire più di un tentativo.
for tentativo in 1 2 3 4 5 6; do
  giro="$BASE/log/export-$OGGI.log"
  if entro 1200 "$LIMEN" export-demo --output "$FOTO" >"$giro" 2>&1; then
    fatta=1
    cat "$giro" >>"$LOG"
    break
  fi
  cat "$giro" >>"$LOG"
  # Solo questo errore passa da sé: un ricalcolo è partito a metà esportazione.
  grep -q FotografiaMossaError "$giro" || break
  dico "i dati sono cambiati durante la fotografia (tentativo $tentativo di 6)"
  # Il ricalcolo è appena cominciato: lascialo finire, poi ricontrolla i dati
  # nuovi come si è fatto con i primi.
  # Dopo quattro ore si lascia perdere: domani la corsa deve trovare libero.
  if [ "$tentativo" -lt 6 ] && [ "$SECONDS" -lt 14400 ]; then
    sleep "${LIMEN_FOTO_PAUSA:-120}"
    in_pari
  else
    break
  fi
done
[ "$fatta" = 1 ] || fermo "la fotografia non è riuscita: vedi $LOG"

if [ "$PROVA" = 1 ]; then
  scripts/pubblica_demo.sh --prova "$FOTO" 2>&1 | tee -a "$LOG" || fermo "la fotografia non supera i controlli"
  dico "prova finita: niente pubblicato"
  exit 0
fi

dico "pubblico"
scripts/pubblica_demo.sh --si "$FOTO" 2>&1 | tee -a "$LOG" || fermo "pubblicazione non riuscita: vedi $LOG"
echo "$OGGI" >"$SITO_FATTO"
fine
