"""I nomi inglesi dei comandi di ``limen`` e i vecchi nomi italiani che restano alias.

I comandi, i sottocomandi, le opzioni e le variabili d'ambiente della CLI sono
in inglese. I vecchi nomi italiani restano accettati, nascosti dall'``--help``:
la coda del laboratorio, i cron e gli script di chi gestisce un server li
nominano ancora. :func:`translate_argv` li riscrive prima di argparse, e
:func:`translate_env` copia una vecchia variabile nella nuova, se questa manca;
chi chiama registra ``cli.deprecated_alias`` per ogni nome riscritto.

Sta in ``core`` e non in ``cli`` perché anche le regole del laboratorio
(:mod:`limen.core.lab`) devono riconoscere i vecchi nomi nelle righe salvate.
"""

from __future__ import annotations

from collections.abc import Mapping, MutableMapping, Sequence

#: Comandi di primo livello: vecchio → nuovo.
COMMANDS: dict[str, str] = {
    "anticipo": "lead-time",
    "archivia-report": "archive-report",
    "backtest-cosismico": "backtest-coseismic",
    "carica-vettori": "load-vectors",
    "catalogo-verita": "truth-catalog",
    "catasti-incendi": "fire-registries",
    "clima-pioggia": "rain-accumulation-climatology",
    "dati": "data",
    "dpc-bollettini": "dpc-bulletins",
    "ems-confronto-pai": "ems-pai-compare",
    "ems-verdetti": "ems-verdicts",
    "esposizione-sync": "exposure-sync",
    "fedelta-racconti": "faithfulness-review",
    "fwi-confronto": "fwi-compare",
    "fwi-pioggia": "fwi-rain",
    "geodati-sync": "geodata-sync",
    "glofas-riferimenti": "glofas-references",
    "glofas-soglie": "glofas-thresholds",
    "idrometri-misura": "measure-river-gauges",
    "importa-eventi": "import-events",
    "llm-spesa": "llm-spend",
    "misura": "measure",
    "misura-coltivi": "measure-crop-burning",
    "misura-innesco": "measure-trigger",
    "misura-radar": "measure-radar",
    "misura-soglia-radar": "measure-radar-threshold",
    "misura-swi": "measure-swi",
    "pluviometri-sync": "rain-gauges-sync",
    "qualita-dati": "data-quality",
    "raccolta-eventi": "collect-events",
    "radar-archivio": "radar-archive",
    "registra-verifica": "record-verification",
    "resoconto-radar": "radar-event-report",
    "seed-comuni": "seed-municipalities",
    "sensore": "sensor",
    "verifiche-report": "verifications-report",
}

#: Il primo argomento posizionale dopo il comando (sottocomando o azione).
SUBCOMMANDS: dict[str, dict[str, str]] = {
    "lab": {
        "aggiungi": "add",
        "storia": "history",
        "programma": "program",
        "lista": "list",
        "annulla": "cancel",
        "riprova": "retry",
        "decidi": "decide",
        "esegui": "run",
        "rivedi": "review",
        "libro": "book",
        "proponi-da-errori": "propose-from-failures",
    },
    "data": {"stato": "status", "scarica": "download", "elabora": "process"},
    "sensor": {
        "richieste": "requests",
        "approva": "approve",
        "respingi": "reject",
        "revoca": "revoke",
        "quarantena": "quarantine",
        "cancella-registrante": "delete-registrant",
        "ttn-segreto": "ttn-secret",
        "ripristina-ca": "restore-ca",
    },
    "backup": {"fai": "create", "elenco": "list"},
    "static-snapshot": {"elenco": "list", "pacchetto": "package"},
}

_NOTE = {"--nota": "--note"}

#: Opzioni per comando, o per «comando sottocomando»: vecchia → nuova.
OPTIONS: dict[str, dict[str, str]] = {
    "llm-check": {"--capacita": "--capabilities"},
    "load-vectors": {"--forza": "--force"},
    "geoserver-sync": {"--rigoroso": "--strict"},
    "ems-sentinel1": {"--codici": "--codes"},
    "ems-pai-compare": {
        "--attivazioni": "--activations",
        "--tolleranza-m": "--tolerance-m",
        "--patch-minima-ha": "--min-patch-ha",
    },
    "import-events": {"--ente": "--authority", "--licenza": "--license"},
    "lead-time": {"--tolleranza": "--tolerance"},
    "measure": {
        "--pericolo": "--hazard",
        "--stima": "--estimate",
        "--verifica": "--verify",
        "--copertura": "--coverage",
        "--classi": "--classes",
    },
    "measure-crop-burning": {
        "--regioni": "--regions",
        "--stima-fino": "--estimate-until",
        "--verifica": "--verify",
        "--copertura": "--coverage",
    },
    "archive-report": {"--cartella": "--dir"},
    "data download": {"--essenziali": "--essential", "--tutte": "--all"},
    "restore": {"--chiave": "--key", "--conferma": "--confirm", "--forza": "--force"},
    "static-snapshot": {
        "--chiave": "--key",
        "--forza": "--force",
        "--uscita": "--output",
        "--url-base": "--base-url",
        "--da-url": "--from-url",
        "--da-cartella": "--from-dir",
    },
    "sensor quarantine": {"--registrante": "--registrant"},
    "sensor restore-ca": {"--dove": "--dir", "--chiave": "--key"},
    "lab add": {
        "--comando": "--command",
        "--pericolo": "--hazard",
        "--parametro": "--param",
        "--argomento": "--arg",
        "--descrizione": "--description",
        "--priorita": "--priority",
        "--dopo": "--after",
    },
    "lab serve": {"--porta": "--port"},
    "lab decide": _NOTE,
    "lab pause": _NOTE,
    "lab resume": _NOTE,
    "lab book": {"--cartella": "--dir", "--misure": "--measures", "--controlla": "--check"},
    "lab propose-from-failures": {"--esperimento": "--experiment", "--accoda": "--enqueue"},
}

#: Le opzioni il cui valore è un nome di comando.
COMMAND_VALUED: dict[str, frozenset[str]] = {"lab add": frozenset({"--command"})}

#: Variabili d'ambiente lette solo dalla CLI: vecchia → nuova. Le variabili
#: dei parametri del laboratorio (``LIMEN_BACKTEST_PIOGGIA``, …) restano
#: com'erano: sono chiavi delle righe salvate e dell'identità di una misura.
ENV: dict[str, str] = {
    "LIMEN_BACKTEST_SFIDANTE": "LIMEN_BACKTEST_CHALLENGER",
    "LIMEN_BACKTEST_COSISMICO": "LIMEN_BACKTEST_COSEISMIC",
    "LIMEN_BACKTEST_COSISMICO_CACHE": "LIMEN_BACKTEST_COSEISMIC_CACHE",
    "LIMEN_CLIMA_AOI": "LIMEN_RAIN_ACC_AOI",
    "LIMEN_CLIMA_PIOGGIA": "LIMEN_RAIN_ACC_FILE",
    "LIMEN_CLIMA_DA": "LIMEN_RAIN_ACC_FROM",
    "LIMEN_CLIMA_A": "LIMEN_RAIN_ACC_TO",
    "LIMEN_CLIMA_ORE": "LIMEN_RAIN_ACC_HOURS",
    "LIMEN_CLIMA_QUANTILE": "LIMEN_RAIN_ACC_QUANTILE",
    "LIMEN_CLIMA_DURATE": "LIMEN_RAIN_ACC_DURATIONS",
    "LIMEN_DEM_ATTRIBUZIONE": "LIMEN_DEM_ATTRIBUTION",
    "LIMEN_EFFIS_GIORNI": "LIMEN_EFFIS_DAYS",
    "LIMEN_EMS_PAI_ATTIVAZIONI": "LIMEN_EMS_PAI_ACTIVATIONS",
    "LIMEN_EMS_S1_CODICI": "LIMEN_EMS_S1_CODES",
    "LIMEN_EMS_VERDETTI_FORZA": "LIMEN_EMS_VERDICTS_FORCE",
    "LIMEN_FWI_CLIM_FINO": "LIMEN_FWI_CLIM_UNTIL",
    "LIMEN_FWI_CONFRONTO_INIZIO": "LIMEN_FWI_COMPARE_START",
    "LIMEN_FWI_CONFRONTO_FINE": "LIMEN_FWI_COMPARE_END",
    "LIMEN_FWI_CONFRONTO_FONTE": "LIMEN_FWI_COMPARE_SOURCE",
    "LIMEN_FWI_PIOGGIA_DAL": "LIMEN_FWI_RAIN_FROM",
    "LIMEN_FWI_PIOGGIA_AL": "LIMEN_FWI_RAIN_TO",
    "LIMEN_FWI_PIOGGIA_FONTE": "LIMEN_FWI_RAIN_SOURCE",
    "LIMEN_GEOSERVER_SYNC_RIGOROSO": "LIMEN_GEOSERVER_SYNC_STRICT",
    "LIMEN_GLOFAS_CHIAMATE": "LIMEN_GLOFAS_CALLS",
    "LIMEN_IDROMETRI_INIZIO": "LIMEN_RIVER_GAUGES_START",
    "LIMEN_IDROMETRI_FINE": "LIMEN_RIVER_GAUGES_END",
    "LIMEN_IDROMETRI_RAGGIO_KM": "LIMEN_RIVER_GAUGES_RADIUS_KM",
    "LIMEN_INGV_FORZA": "LIMEN_INGV_FORCE",
    "LIMEN_INGV_GIORNI": "LIMEN_INGV_DAYS",
    "LIMEN_INGV_MAGNITUDO": "LIMEN_INGV_MAGNITUDE",
    "LIMEN_INNESCO_FINESTRE": "LIMEN_TRIGGER_WINDOWS",
    "LIMEN_LAB_MEMORIA": "LIMEN_LAB_MEMORY",
    "LIMEN_PLUVIOMETRI_TUTTI": "LIMEN_RAIN_GAUGES_ALL",
    "LIMEN_RADAR_DAL": "LIMEN_RADAR_FROM",
    "LIMEN_RADAR_AL": "LIMEN_RADAR_TO",
    "LIMEN_RADAR_MISURE": "LIMEN_RADAR_MEASURES",
    "LIMEN_RADAR_AREE": "LIMEN_RADAR_AREAS",
    "LIMEN_RADAR_MASSIMO": "LIMEN_RADAR_MAX",
    "LIMEN_SOGLIA_RADAR_CACHE": "LIMEN_RADAR_THRESHOLD_CACHE",
    "LIMEN_SWI_EVENTI": "LIMEN_SWI_EVENTS",
    "LIMEN_SWI_ARCHIVIO_URL": "LIMEN_SWI_ARCHIVE_URL",
    "LIMEN_VETTORI_FORZA": "LIMEN_VECTORS_FORCE",
}

#: Un nome riscritto: (vecchio, nuovo).
Renamed = tuple[str, str]


def canonical_command(name: str) -> str:
    """Pure: il nome inglese di un comando, vecchio o nuovo che sia."""
    return COMMANDS.get(name, name)


def canonical_arguments(command: str, arguments: Sequence[str]) -> list[str]:
    """Pure: le opzioni di un comando con i nomi inglesi (``--x`` e ``--x=v``)."""
    return translate_options(OPTIONS.get(canonical_command(command), {}), arguments)[0]


def translate_options(
    options: Mapping[str, str],
    tokens: Sequence[str],
    command_valued: frozenset[str] = frozenset(),
) -> tuple[list[str], list[Renamed]]:
    """Pure: riscrive le opzioni vecchie, e i nomi di comando nei loro valori."""
    out = list(tokens)
    renamed: list[Renamed] = []
    for k, token in enumerate(out):
        if token == "--":
            break
        if not token.startswith("--"):
            continue
        name, eq, value = token.partition("=")
        if name in options:
            renamed.append((name, options[name]))
            name = options[name]
        if name in command_valued:
            if eq and value in COMMANDS:
                renamed.append((value, COMMANDS[value]))
                value = COMMANDS[value]
            elif not eq and k + 1 < len(out) and out[k + 1] in COMMANDS:
                renamed.append((out[k + 1], COMMANDS[out[k + 1]]))
                out[k + 1] = COMMANDS[out[k + 1]]
        out[k] = name + eq + value
    return out, renamed


def translate_argv(argv: Sequence[str]) -> tuple[list[str], list[Renamed]]:
    """Pure: la riga di comando con i nomi inglesi, e i nomi vecchi riscritti.

    Il comando è il primo argomento che non comincia con ``-``; il
    sottocomando (o l'azione posizionale) è l'argomento che lo segue subito.
    """
    out = list(argv)
    renamed: list[Renamed] = []
    i = next((n for n, t in enumerate(out) if not t.startswith("-")), None)
    if i is None:
        return out, renamed
    command = out[i]
    if command in COMMANDS:
        renamed.append((command, COMMANDS[command]))
        command = out[i] = COMMANDS[command]
    path = command
    rest = i + 1
    subs = SUBCOMMANDS.get(command)
    if subs is not None and rest < len(out) and not out[rest].startswith("-"):
        sub = out[rest]
        if sub in subs:
            renamed.append((sub, subs[sub]))
            sub = out[rest] = subs[sub]
        path = f"{command} {sub}"
        rest += 1
    options = {**OPTIONS.get(command, {}), **OPTIONS.get(path, {})}
    tail, more = translate_options(options, out[rest:], COMMAND_VALUED.get(path, frozenset()))
    return out[:rest] + tail, renamed + more


def translate_env(environ: MutableMapping[str, str]) -> list[Renamed]:
    """Copia ogni vecchia variabile nella nuova, se la nuova manca: vince la nuova."""
    renamed: list[Renamed] = []
    for old, new in ENV.items():
        if old in environ:
            renamed.append((old, new))
            environ.setdefault(new, environ[old])
    return renamed


__all__ = [
    "COMMANDS",
    "COMMAND_VALUED",
    "ENV",
    "OPTIONS",
    "SUBCOMMANDS",
    "Renamed",
    "canonical_arguments",
    "canonical_command",
    "translate_argv",
    "translate_env",
]
