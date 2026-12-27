#!/usr/bin/env bash
# L'aggiornamento quotidiano: backup, dati in pari, fotografia, sito online.
# Lo lancia la skill `limen-refresh`; rifarlo a mano non fa danni.
#
#   scripts/refresh.sh            quello che oggi non è ancora riuscito
#   scripts/refresh.sh --forza    tutto, anche se oggi è già riuscito
#   scripts/refresh.sh --prova    prepara e controlla, senza backup né pubblicazione
#   scripts/refresh.sh --dati     porta solo in pari punteggi e previsione
#   scripts/refresh.sh --pubblica pubblica l'ultima fotografia che ha superato i controlli
#
# Esce con 0 se è tutto a posto, 1 se il sito non è stato aggiornato, 2 se il
# sito è aggiornato ma il backup no. Se un passo fallisce il sito resta quello di prima.
# Nel container MCP (LIMEN_NEL_CONTAINER=1) ci sono solo --dati e --prova.
#
# Nel .env, facoltativa: LIMEN_BACKUP_COPIA, la cartella (fuori dal disco dei
# dati) dove copiare gli ultimi backup.
set -euo pipefail

cd "$(dirname "$0")/.."
# Il Mac non si addormenta a metà.
if [ -z "${LIMEN_SVEGLIO:-}" ] && command -v caffeinate >/dev/null; then
  LIMEN_SVEGLIO=1 exec caffeinate -i bash scripts/refresh.sh "$@"
fi
# Nel container non ci sono né .env né Docker: l'ambiente è già quello giusto.
if [ "${LIMEN_NEL_CONTAINER:-}" = 1 ]; then QUI=container; else
  QUI=host
  # shellcheck source=stack.sh
  . scripts/stack.sh
fi
# Ogni passo ha un tetto: uno appeso terrebbe il lucchetto anche domani.
# shellcheck source=entro.sh
. scripts/entro.sh

TIENI=3
FORZA=0
PROVA=0
DATI=0
PUBBLICA=0
for a in "$@"; do
  case "$a" in
    --forza) FORZA=1 ;;
    --prova) PROVA=1 ;;
    --dati) DATI=1 ;;
    --pubblica) PUBBLICA=1 ;;
    *) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 64 ;;
  esac
done

if [ "$DATI$PROVA" = 11 ]; then echo "[refresh] --dati e --prova insieme non hanno senso" >&2; exit 64; fi
if [ "$PUBBLICA" = 1 ] && [ "$DATI$PROVA" != 00 ]; then
  echo "[refresh] --pubblica va da solo" >&2
  exit 64
fi
if [ "$QUI" = container ] && [ "$DATI$PROVA" = 00 ]; then
  echo "[refresh] nel container ci sono solo --dati e --prova: backup e pubblicazione si fanno sull'host" >&2
  exit 64
fi

dico() { echo "[refresh] $(date +%H:%M:%S) $*"; }
fermo() { echo "[refresh] FERMO: $*" >&2; exit 1; }

if [ "$QUI" = host ]; then
  DISCO=$(env_value LIMEN_DISCO_DATI)
  # Le foto satellitari le scrive il container in $DATA_ROOT/oggetti: la
  # fotografia del sito, che qui gira fuori da Docker, le legge da lì.
  if [ -z "${OBJECT_STORE__ROOT:-$(env_value OBJECT_STORE__ROOT)}" ]; then
    dati=$(env_value DATA_ROOT)
    [ -z "$dati" ] || export OBJECT_STORE__ROOT="$dati/oggetti"
  fi
  [ -n "$DISCO" ] || fermo "nel .env manca LIMEN_DISCO_DATI: non so dove scrivere i dati"
  controlla_disco || fermo "$DISCO non è collegato"
  BASE="${DISCO%/}/limen"
  DEMO="$BASE/demo"
  LOG_DIR="$BASE/log"
  LIMEN="${LIMEN_COMANDO:-.venv/bin/limen}"
  [ -x "$LIMEN" ] || fermo "manca $LIMEN: lancia 'uv sync'"
  mkdir -p "$DEMO" "$LOG_DIR"
else
  DEMO="${LIMEN_DEMO_DIR:-/var/lib/limen/demo}"
  LOG_DIR="$DEMO/log"
  LIMEN="${LIMEN_COMANDO:-limen}"
  if ! mkdir -p "$LOG_DIR" 2>/dev/null || [ ! -w "$DEMO" ] || [ ! -w "$LOG_DIR" ]; then
    fermo "$DEMO non è scrivibile dal container"
  fi
fi
OGGI=$(date +%F)
SITO_FATTO="$DEMO/.ultima-pubblicazione"
BACKUP_FATTO="$DEMO/.ultimo-backup"

fatto_oggi() { [ "$FORZA$PROVA$DATI$PUBBLICA" = 0000 ] && [ "$(cat "$1" 2>/dev/null)" = "$OGGI" ]; }
if fatto_oggi "$SITO_FATTO" && fatto_oggi "$BACKUP_FATTO"; then
  dico "oggi sito e backup sono già a posto. Con --forza li rifaccio."
  exit 0
fi

# Una corsa per volta, dall'host o dal container. Il lucchetto di un processo
# morto non conta, e nemmeno quello di un processo che dopo un riavvio ha preso
# lo stesso numero. L'altro lato non vede i processi: lì conta il battito.
LUCCHETTO="$DEMO/.refresh.lock"
in_corsa() { # in_corsa PID: una corsa di questo lato?
  if [ "$QUI" = host ]; then
    ps -o command= -p "$1" 2>/dev/null | grep -q refresh.sh
    return
  fi
  # Nell'immagine `ps` non c'è. Il nostro stesso numero è di una corsa di prima.
  [ "$1" != $$ ] && kill -0 "$1" 2>/dev/null || return 1
  [ ! -r "/proc/$1/cmdline" ] || grep -q refresh.sh "/proc/$1/cmdline"
}
if ! mkdir "$LUCCHETTO" 2>/dev/null; then
  [ -s "$LUCCHETTO/pid" ] || sleep 2
  altro=$(cat "$LUCCHETTO/pid" 2>/dev/null || true)
  dove=$(cat "$LUCCHETTO/dove" 2>/dev/null || true)
  dove=${dove:-host}
  if [ "$dove" = "$QUI" ]; then
    if [ -n "$altro" ] && in_corsa "$altro"; then
      fermo "un'altra corsa è in atto (processo $altro)"
    fi
  else
    segno="$LUCCHETTO/battito"
    [ -e "$segno" ] || segno="$LUCCHETTO"
    if [ -n "$(find "$segno" -maxdepth 0 -mmin -5 2>/dev/null)" ]; then
      fermo "un'altra corsa è in atto ($dove)"
    fi
  fi
  dico "tolgo il lucchetto di una corsa interrotta"
  rm -f "$LUCCHETTO/pid" "$LUCCHETTO/dove" "$LUCCHETTO/battito"
fi
echo "$QUI" >"$LUCCHETTO/dove"
touch "$LUCCHETTO/battito"
echo $$ >"$LUCCHETTO/pid"
# Si ferma anche se la corsa muore senza passare da esci(). Senza l'uscita dello
# script: chi la legge aspetterebbe anche lui.
(
  trap 'kill "${attesa:-}" 2>/dev/null; exit 0' TERM
  while kill -0 $$ 2>/dev/null; do
    sleep 60 &
    attesa=$!
    wait "$attesa"
    touch "$LUCCHETTO/battito" 2>/dev/null || break
  done
) </dev/null >/dev/null 2>&1 &
BATTITO=$!
FOTO=""
fatta=1
esci() {
  kill "$BATTITO" 2>/dev/null || true
  wait "$BATTITO" 2>/dev/null || true
  # Una fotografia a metà non deve contare fra quelle da tenere.
  [ "$fatta" = 1 ] || rm -rf "$FOTO"
  rm -f "$LUCCHETTO/pid" "$LUCCHETTO/dove" "$LUCCHETTO/battito"
  rmdir "$LUCCHETTO" 2>/dev/null || true
}
trap esci EXIT

LOG="$LOG_DIR/refresh-$OGGI.log"
dico "registro completo: $LOG"

pubblica() { # pubblica CARTELLA
  dico "pubblico"
  scripts/pubblica_demo.sh --si "$1" 2>&1 | tee -a "$LOG" || fermo "pubblicazione non riuscita: vedi $LOG"
  touch "$1/.pronta"
  # Una fotografia di ieri non toglie quella di oggi alla corsa quotidiana.
  [ "$(date -r "$1/.limen-refresh" +%F 2>/dev/null)" != "$OGGI" ] || echo "$OGGI" >"$SITO_FATTO"
}
if [ "$PUBBLICA" = 1 ]; then
  pronta=$(find "$DEMO" -mindepth 2 -maxdepth 2 -name .pronta | sort -r | head -n 1)
  [ -n "$pronta" ] || fermo "nessuna fotografia ha superato i controlli: prima scripts/refresh.sh --prova"
  pubblica "$(dirname "$pronta")"
  exit 0
fi

# Come il worker: a 30 secondi le regioni più grandi si perdono.
export DB__COMMAND_TIMEOUT_SECONDS=120
if [ "$QUI" = host ]; then
  acceso=$(entro 60 docker inspect -f '{{.State.Running}}' limen-core 2>/dev/null || true)
  if [ "$acceso" != true ]; then
    dico "accendo i servizi"
    entro 1200 scripts/mac.sh avvia >>"$LOG" 2>&1 || fermo "i servizi non partono"
  fi
  # Dall'host l'istanza meteo è sulla porta pubblicata, non su http://openmeteo:8080.
  meteo=$(env_value LIMEN_OPENMETEO_BIND)
  export OPENMETEO__INSTANCE_URL="http://${meteo:-127.0.0.1}:8085"
fi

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

# In UTC: host e container hanno fusi diversi, e il nome dà l'ordine.
FOTO=$(mktemp -d "$DEMO/$(date -u +%F-%H%M%S)-XXXX")
fatta=0
touch "$FOTO/.limen-refresh"
# `mktemp` la fa privata, ma chi la scrive e chi la pubblica possono essere utenti diversi.
chmod 755 "$FOTO"
# Solo le cartelle nate qui, riconoscibili dal segno: il resto non si tocca.
find "$DEMO" -mindepth 2 -maxdepth 2 -name .limen-refresh | sort -r | tail -n +$((TIENI + 1)) |
  while IFS= read -r segno; do
    rm -rf "$(dirname "$segno")" || dico "non riesco a togliere $(dirname "$segno")"
  done

dico "preparo la fotografia dei dati"
# Il nowcast ricalcola ogni quarto d'ora dove piove e lo sweep ogni ora: può
# servire più di un tentativo.
for tentativo in 1 2 3 4 5 6; do
  giro="$LOG_DIR/export-$OGGI.log"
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
  touch "$FOTO/.pronta"
  dico "prova finita: niente pubblicato"
  exit 0
fi

pubblica "$FOTO"
fine
