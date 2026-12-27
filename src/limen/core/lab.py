"""Le regole del laboratorio (#834): quali misure corre e quale programma segue.

Il laboratorio esegue solo **comandi di misura** di ``limen``, ognuno con le
sue variabili ``LIMEN_*`` e, per chi le accetta, le sue opzioni. Nessuno di
questi comandi tocca il motore o le allerte: leggono, rigiocano, scrivono un
report. Un comando che non è qui non parte, e una variabile fuori dai prefissi
del suo comando nemmeno.

Il **programma** (``config/lab_programma.yaml``) è l'elenco delle issue che
misurano quanto Limen prevede, ciascuna con le sue corse o con il motivo per
cui oggi non ne ha. Il container lo mette in coda a ogni avvio; la pagina
``#/laboratorio`` lo mostra per issue.
"""

from __future__ import annotations

import glob
import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from importlib import resources
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.command_names import COMMANDS, OPTIONS, canonical_arguments, canonical_command
from limen.core.models.hazard import HazardType


@dataclass(frozen=True, slots=True)
class Comando:
    """Un comando di misura: le variabili che accetta, e se vuole una regione."""

    prefissi: tuple[str, ...]
    aoi: str | None = None
    vietate: frozenset[str] = field(default_factory=frozenset)
    #: Variabili con un valore imposto: senza, il comando non parte.
    obbligatorie: Mapping[str, str] = field(default_factory=dict)
    argomenti: bool = False
    #: Le variabili di inizio e fine della finestra che il comando rigioca
    #: (#873). ``None``: il comando legge tutto fino a oggi (report, catalogo).
    window: tuple[str, str] | None = None
    #: Il pericolo che il comando misura: vince sulla riga, che non può
    #: spostare un backtest frane sul periodo sigillato di un altro pericolo.
    hazard: str | None = None
    #: L'argomento che porta il pericolo, per i comandi che lo prendono da lì.
    hazard_argument: str | None = None
    #: L'argomento con gli anni della verifica (``2024-2026``), per i comandi
    #: che scelgono una feature su quegli anni: sono tentativi come i backtest.
    years_argument: str | None = None
    #: Gli anni della verifica quando l'argomento manca (il default del comando).
    default_years: str | None = None


_COMANDI: dict[str, Comando] = {
    # LIMEN_BACKTEST_CHALLENGER scrive il tag `promoted` di MLflow: la promozione
    # è una decisione umana, mai una corsa del laboratorio.
    "backtest": Comando(
        ("LIMEN_BACKTEST_",),
        aoi="LIMEN_BACKTEST_AOI",
        vietate=frozenset({"LIMEN_BACKTEST_CHALLENGER", "LIMEN_BACKTEST_SFIDANTE"}),
        window=("LIMEN_BACKTEST_START", "LIMEN_BACKTEST_END"),
        hazard="landslide",
    ),
    # Le portate dall'EWDS, mai dall'API pubblica di GloFAS: un backtest di
    # due anni su una regione sono decine di migliaia di chiamate, e un 429 su
    # quell'API spegne il ramo fluviale della produzione fino a mezzanotte.
    # E la pioggia osservata (dall'istanza Open-Meteo propria), mai la
    # modalità `issued`/`both`: l'archivio delle previsioni emesse è
    # sull'API pubblica, e il 5/12/2026 la prima corsa del laboratorio
    # (Emilia-Romagna, 18 mesi) ha preso un 429 dopo un minuto.
    "backtest-flood": Comando(
        ("LIMEN_BACKTEST_FLOOD_",),
        aoi="LIMEN_BACKTEST_FLOOD_AOI",
        obbligatorie={
            "LIMEN_BACKTEST_FLOOD_PORTATE": "ewds",
            "LIMEN_BACKTEST_FLOOD_MODE": "observed",
        },
        window=("LIMEN_BACKTEST_FLOOD_START", "LIMEN_BACKTEST_FLOOD_END"),
        hazard="flood",
    ),
    "backtest-wildfire": Comando(
        ("LIMEN_BACKTEST_WILDFIRE_",),
        aoi="LIMEN_BACKTEST_WILDFIRE_AOI",
        window=("LIMEN_BACKTEST_WILDFIRE_START", "LIMEN_BACKTEST_WILDFIRE_END"),
        hazard="wildfire",
    ),
    "verifications-report": Comando(("LIMEN_VERIFICHE_",)),
    "shadow-report": Comando(("LIMEN_SHADOW_",)),
    "measure": Comando((), argomenti=True, hazard_argument="--hazard", years_argument="--verify"),
    "measure-crop-burning": Comando(
        (),
        argomenti=True,
        hazard="wildfire",
        years_argument="--verify",
        default_years="2024-2026",
    ),
    # LIMEN_TRUTH_*: la verità senza le fonti tarate o sopra una qualità (#874).
    "truth-catalog": Comando(("LIMEN_TRUTH_",)),
    "truth-audit": Comando(("LIMEN_TRUTH_",)),
    # La diagnosi degli errori (#832, #875): legge il registro delle verifiche
    # e le allerte fino a oggi, non sceglie niente; le metriche portano i
    # gruppi da cui `lab propose-from-failures` ricava le ipotesi.
    "failure-report": Comando(("LIMEN_FAILURE_",)),
    # Metadati di Copernicus GFM congelati nel pacchetto (#1071): né database né rete.
    "gfm-coverage": Comando(()),
    # Un caso di piena congelato nel pacchetto (#1075): niente database né rete.
    "case-report": Comando(()),
    "benchmark": Comando(("LIMEN_BENCHMARK_", "LIMEN_TRUTH_")),
    # La qualità delle evidenze satellitari (#830): legge il catalogo e, se le
    # ha, le serie di un backtest con la soglia del benchmark; divide la misura
    # per strato, non sceglie niente.
    "eo-quality-report": Comando(("LIMEN_EO_QUALITY_", "LIMEN_TRUTH_")),
    # S contro frequency ratio (#824): fattori statici e inventario IFFI, nessun
    # periodo; misura e basta, niente entra nel motore.
    "susceptibility-lab": Comando(
        ("LIMEN_SUSCEPTIBILITY_LAB_",), aoi="LIMEN_SUSCEPTIBILITY_LAB_AOI", hazard="landslide"
    ),
    # Cerca solo sulla calibrazione, legge la prova solo per il gate della
    # regola migliore, taglia i giorni del periodo sigillato: non spende
    # tentativi finali (#872, #873, #880).
    "tune-alert-rule": Comando(("LIMEN_TUNE_", "LIMEN_TRUTH_")),
    # La prova prospettica delle proposte (#876): legge il periodo sigillato
    # senza tarare niente (nessun tentativo finale) e scrive solo
    # `lab_prospective_evidence`; decide poi il runner, con la policy.
    "prospective-shadow": Comando(("LIMEN_PROSPECTIVE_", "LIMEN_TRUTH_")),
    # La conferma della versione attiva dopo l'attivazione (#884): legge
    # `comune_alerts` e il catalogo, e se la versione è peggiore della
    # precedente la toglie da sola (anche con `LAB__APPLY=false`, perché il
    # rollback è la direzione prudente). Nessun modello.
    "active-health": Comando(("LIMEN_ACTIVE_HEALTH_", "LIMEN_TRUTH_")),
    # La skill della pioggia (#827): nessun pericolo né periodo sigillato,
    # non legge gli eventi veri. Il protocollo resta quello del pacchetto:
    # uno YAML diverso è una scelta dell'operatore, non di una corsa.
    # La suscettibilità senza IFFI contro S (#815): legge le celle e scrive un
    # report. Il salvataggio del modello per l'anteprima resta dell'operatore.
    "susceptibility-validate": Comando(
        ("LIMEN_SUSCEPTIBILITY_",),
        aoi="LIMEN_SUSCEPTIBILITY_AOI",
        vietate=frozenset({"LIMEN_SUSCEPTIBILITY_SAVE"}),
        hazard="landslide",
    ),
    "weather-skill": Comando(
        ("LIMEN_WEATHER_SKILL_",),
        vietate=frozenset({"LIMEN_WEATHER_SKILL_CONFIG"}),
    ),
    # La skill delle previsioni GloFAS per anticipo (#808): ri-previsioni
    # 2003-2023 e rianalisi dall'EWDS, un frammento mensile per volta, sul
    # conto condiviso con la previsione di produzione. Non legge gli eventi
    # veri né il periodo sigillato: le piene sono quelle del benchmark della
    # libreria, e la «verità» è la rianalisi.
    "glofas-skill": Comando(("LIMEN_GLOFAS_SKILL_",)),
    # Il controllo quotidiano della forma delle richieste EWDS (#808): una
    # richiesta minima come quella della produzione, GO o NO-GO.
    "glofas-canary": Comando(("LIMEN_GLOFAS_CANARY_",)),
    # Le fonti che tengono ferme delle issue (EEA, CLMS): una richiesta per
    # sonda, GO quando la fonte è tornata. Nessuna credenziale, nessun dato.
    "source-canary": Comando(("LIMEN_SOURCE_CANARY_",)),
    # I controlli programmati (#891, #870, #876): leggono la produzione e il
    # registro del laboratorio fino a oggi, non scelgono niente e non cambiano
    # soglie né impostazioni. Nessuna `window`: non sono tentativi su un
    # periodo, e il periodo sigillato è proprio quello che la produzione vive.
    "production-check": Comando(("LIMEN_PRODUCTION_CHECK_",)),
    # L'equivalenza meteo (#860, obiettivo #850): due fonti sugli stessi nodi,
    # nessuna scrittura oltre al report. Nel laboratorio il verdetto va nelle
    # metriche e la corsa finisce: un NO-GO non è un guasto.
    "weather-equivalence": Comando(
        ("LIMEN_WEATHER_EQUIVALENCE_",),
        obbligatorie={"LIMEN_WEATHER_EQUIVALENCE_EXIT": "report"},
    ),
    # I controlli sulle previsioni (#1048, `config/forecast_checks.yaml`): sola
    # lettura, nessuna scelta su un periodo.
    "forecast-vs-bulletin": Comando(()),
    "disagreements": Comando(()),
    "quality-check": Comando(("LIMEN_QUALITY_CHECK_",)),
    "forecast-acceptance": Comando(("LIMEN_ACCEPTANCE_",)),
    "planner-report": Comando(("LIMEN_PLANNER_REPORT_",)),
    "campaign-report": Comando(()),
}


class _Comandi(Mapping[str, Comando]):
    """I comandi per nome inglese; un vecchio nome italiano trova lo stesso comando.

    Le righe salvate prima della migrazione 132, e quelle scritte da un
    container non ancora aggiornato, nominano ancora ``misura`` o
    ``verifiche-report``: la lettura le riconosce, l'elenco mostra solo i nomi
    inglesi.
    """

    def __init__(self, comandi: dict[str, Comando]) -> None:
        self._comandi = comandi

    def __getitem__(self, nome: str) -> Comando:
        return self._comandi[canonical_command(nome)]

    def __iter__(self) -> Iterator[str]:
        return iter(self._comandi)

    def __len__(self) -> int:
        return len(self._comandi)


COMANDI: Mapping[str, Comando] = _Comandi(_COMANDI)

#: Le variabili che nessun figlio eredita dalla shell del runner: le sole sono
#: quelle della riga, perché si vedono fra i parametri mostrati.
PREFISSI_DI_MISURA: tuple[str, ...] = tuple(
    sorted({p for c in COMANDI.values() for p in c.prefissi})
)


#: Un nome di variabile che porta una credenziale (#873).
_CREDENZIALE = ("KEY", "TOKEN", "PASSWORD", "SECRET", "DSN")

#: Le sole credenziali che una misura usa: il database delle misure e le fonti
#: dei dati (EWDS, EGMS, FIRMS, Open-Meteo, archivio oggetti, MLflow). Le altre
#: (chiavi dei modelli, token d'installazione e di MCP, posta, sensori dei
#: cittadini, tile, backup, KG) non entrano in una corsa: un planner o un
#: report non deve poterle leggere. Una credenziale nuova resta fuori finché
#: non si aggiunge qui.
CREDENZIALI_DI_MISURA: tuple[str, ...] = (
    "DB__CONNECTION_STRING",
    "COPERNICUS__",
    "EGMS",
    "FIRMS",
    "OBJECT_STORE__",
    "OPENMETEO__",
    "MLFLOW_",
)


def credenziale_esclusa(nome: str) -> bool:
    """Vero per una variabile con una credenziale che una corsa non usa."""
    maiuscolo = nome.upper()
    return any(c in maiuscolo for c in _CREDENZIALE) and not maiuscolo.startswith(
        CREDENZIALI_DI_MISURA
    )


class ParametriNonValidiError(ValueError):
    """Un comando, un parametro o un'opzione che il laboratorio non esegue."""


def valida(comando: str, parametri: Mapping[str, str], argomenti: list[str]) -> dict[str, str]:
    """Pure: il comando è di misura, le variabili sono sue, la regione è una sola.

    Una regione per esperimento: le metriche di una riga sono quelle di un
    report. Un confronto fra regioni sono più righe.
    """
    regola = COMANDI.get(comando)
    if regola is None:
        raise ParametriNonValidiError(
            f"comando non ammesso nel laboratorio: {comando} (ammessi: {', '.join(COMANDI)})"
        )
    fuori = sorted(k for k in parametri if not k.startswith(regola.prefissi) or k in regola.vietate)
    if fuori:
        raise ParametriNonValidiError(f"parametri non ammessi per {comando}: {', '.join(fuori)}")
    for chiave, valore in regola.obbligatorie.items():
        if parametri.get(chiave, "").strip() != valore:
            raise ParametriNonValidiError(f"{comando} vuole {chiave}={valore}")
    if argomenti and not regola.argomenti:
        raise ParametriNonValidiError(f"{comando} non prende opzioni: usa i parametri LIMEN_*")
    if regola.aoi is not None:
        aoi = parametri.get(regola.aoi, "").strip()
        if not aoi or "," in aoi:
            raise ParametriNonValidiError(f"serve {regola.aoi} con una sola regione")
    # Oltre ai prefissi: tipo, intervallo e combinazioni di ogni variabile (#870).
    from limen.core.lab_spazio import controlla

    errori = controlla(comando, parametri)
    if errori:
        raise ParametriNonValidiError(f"{comando}: " + "; ".join(errori))
    return dict(parametri)


def identita(
    comando: str,
    hazard: str | None,
    parametri: Mapping[str, str],
    argomenti: Sequence[str],
) -> str:
    """Pure: lo sha256 del JSON canonico di ciò che la misura esegue (#871).

    Il nome e la descrizione non contano: la stessa misura con un nome nuovo è
    la stessa misura. Il commit non conta neppure, perché lo dice il tentativo:
    rifare la stessa misura su un codice nuovo è un tentativo nuovo, non un
    esperimento nuovo.

    I comandi e le opzioni rinominati in inglese entrano con il nome che
    avevano quando le identità già salvate sono state scritte: un tentativo
    resta lo stesso tentativo dopo il cambio di nome.
    """
    comando, argomenti = _forma_storica(comando, argomenti)
    canonico = json.dumps(
        {
            "argomenti": list(argomenti),
            "comando": comando,
            "hazard": hazard,
            "parametri": {k: parametri[k] for k in sorted(parametri)},
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def _forma_storica(comando: str, argomenti: Sequence[str]) -> tuple[str, list[str]]:
    """Pure: comando e opzioni con i nomi italiani di prima, per l'identità."""
    nuovo = canonical_command(comando)
    vecchio = next((v for v, n in COMMANDS.items() if n == nuovo), nuovo)
    indietro = {n: v for v, n in OPTIONS.get(nuovo, {}).items()}
    fuori: list[str] = []
    for a in canonical_arguments(nuovo, argomenti):
        nome, uguale, valore = a.partition("=")
        fuori.append(indietro.get(nome, nome) + uguale + valore if a.startswith("--") else a)
    return vecchio, fuori


def prerequisite_inputs(parametri: Mapping[str, str]) -> dict[str, str]:
    """``{variabile: glob}`` per i parametri che leggono dai prerequisiti (#871)."""
    from limen.core.lab_spazio import PREREQUISITE_INPUT

    return {
        k: v.strip().removeprefix(PREREQUISITE_INPUT)
        for k, v in parametri.items()
        if v.strip().startswith(PREREQUISITE_INPUT)
    }


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Corsa(_Rigido):
    """Una misura del programma: diventa una riga di ``esperimenti``."""

    nome: str = Field(min_length=1)
    comando: str
    parametri: dict[str, str] = Field(default_factory=dict)
    argomenti: list[str] = Field(default_factory=list)
    pericolo: HazardType | None = None
    priorita: int = 0
    descrizione: str = ""
    #: I nomi delle corse del programma che devono essere finite prima (#876):
    #: per esempio una misura che legge le serie scritte da altre corse.
    dopo: list[str] = Field(default_factory=list)
    #: Una misura che si ripete: il nome della corsa porta il giorno o la
    #: settimana ISO (`periodic_name`), così il registro ne accoda una per periodo.
    every: Literal["day", "week", "month"] | None = None
    #: Prima di questo istante la corsa non va in coda: un controllo che ha
    #: senso solo a dati raccolti (il checkpoint di una settimana di produzione).
    not_before: datetime | None = None

    @model_validator(mode="after")
    def _eseguibile(self) -> Self:
        if self.not_before is not None and self.not_before.utcoffset() is None:
            raise ValueError(f"«{self.nome}»: `not_before` vuole il fuso (…Z o +01:00)")
        valida(self.comando, self.parametri, self.argomenti)
        if not self.dopo and any(prerequisite_inputs(self.parametri)):
            raise ValueError(f"«{self.nome}»: `dopo:` nei parametri senza corse in `dopo`")
        return self


class IssueLab(_Rigido):
    """Un'issue che misura quanto Limen prevede: le sue corse, o perché non ne ha."""

    numero: int = Field(gt=0)
    titolo: str
    pericolo: HazardType | None = None
    bloccata: str | None = None
    corse: list[Corsa] = Field(default_factory=list)

    @model_validator(mode="after")
    def _corse_o_motivo(self) -> Self:
        if bool(self.corse) == bool(self.bloccata):
            raise ValueError(f"#{self.numero}: o le corse o il motivo del blocco, uno dei due")
        return self


class Programma(_Rigido):
    issue: list[IssueLab]

    @model_validator(mode="after")
    def _nomi_unici(self) -> Self:
        nomi = [c.nome for i in self.issue for c in i.corse]
        doppi = sorted({n for n in nomi if nomi.count(n) > 1})
        if doppi:
            raise ValueError(f"nomi ripetuti nel programma: {', '.join(doppi)}")
        corse = {c.nome: c for i in self.issue for c in i.corse}
        for c in corse.values():
            ignoti = [d for d in c.dopo if d not in corse]
            if ignoti:
                raise ValueError(f"«{c.nome}» dipende da corse non nel programma: {ignoti}")
        # Un ciclo non partirebbe mai: si rifiuta al caricamento.
        stato: dict[str, int] = {}

        def visita(nome: str, cammino: tuple[str, ...]) -> None:
            if stato.get(nome) == 2:
                return
            if stato.get(nome) == 1:
                raise ValueError(f"prerequisiti in ciclo: {' → '.join((*cammino, nome))}")
            stato[nome] = 1
            for d in corse[nome].dopo:
                visita(d, (*cammino, nome))
            stato[nome] = 2

        for nome in corse:
            visita(nome, ())
        return self


def periodic_name(nome: str, every: str, today: date) -> str:
    """Pure: il nome di una corsa periodica nel suo periodo; il registro dedupa per nome."""
    if every == "day":
        return f"{nome} · {today.isoformat()}"
    if every == "week":
        iso = today.isocalendar()
        return f"{nome} · {iso.year}-W{iso.week:02d}"
    if every == "month":
        return f"{nome} · {today:%Y-%m}"
    raise ValueError(f"every non ammesso: {every}")


def due_now(corsa: Corsa, adesso: datetime) -> bool:
    """Pure: la corsa può andare in coda adesso (nessun `not_before` nel futuro)."""
    return corsa.not_before is None or corsa.not_before <= adesso


def next_not_before(prog: Programma, adesso: datetime) -> datetime | None:
    """Pure: il primo `not_before` ancora nel futuro; il runner rilegge il programma lì."""
    futuri = [
        c.not_before
        for i in prog.issue
        for c in i.corse
        if c.not_before is not None and c.not_before > adesso
    ]
    return min(futuri, default=None)


Cadence = Literal["day", "week", "month", "once"]


def cadence(corsa: Corsa) -> Cadence:
    return corsa.every or "once"


def _period_start(every: str, giorno: date) -> datetime:
    if every == "week":
        giorno = giorno - timedelta(days=giorno.weekday())
    if every == "month":
        giorno = giorno.replace(day=1)
    return datetime.combine(giorno, time.min, tzinfo=UTC)


def next_due(corsa: Corsa, last_name: str | None, adesso: datetime) -> datetime | None:
    """Pure: quando la corsa va in coda la prossima volta (#891).

    Periodica: l'inizio del periodo UTC in corso se il suo nome di periodo non
    è ancora nel registro, se no quello del periodo dopo. Una volta sola:
    ``not_before`` finché non ha corso, poi ``None``; senza ``not_before`` il
    primo giro del runner (``None``: dipende solo dai prerequisiti). Mai prima
    di ``not_before``. ``last_name`` è il nome dell'ultima corsa registrata.
    """
    if corsa.every is None:
        if last_name is not None:
            return None
        return corsa.not_before
    oggi = adesso.astimezone(UTC).date()
    inizio = _period_start(corsa.every, oggi)
    if last_name == periodic_name(corsa.nome, corsa.every, oggi):
        # Dal primo del mese, 32 giorni dopo si è sempre nel mese seguente.
        passo = {"day": 1, "week": 7, "month": 32}[corsa.every]
        inizio = _period_start(corsa.every, inizio.date() + timedelta(days=passo))
    if corsa.not_before is not None and corsa.not_before > inizio:
        return corsa.not_before
    return inizio


def series_missing(comando: str, parametri: Mapping[str, str]) -> str | None:
    """Il primo glob di `LIMEN_BENCHMARK_SERIE` senza file, o None.

    Solo per i percorsi scritti nel parametro: `dopo:<glob>` lo risolvono i
    prerequisiti. Un benchmark senza serie non è fallito: non ha cosa misurare.
    """
    from limen.core.lab_spazio import PREREQUISITE_INPUT

    if canonical_command(comando) != "benchmark":
        return None
    spec = parametri.get("LIMEN_BENCHMARK_SERIE", "").strip()
    if not spec or spec.startswith(PREREQUISITE_INPUT):
        return None
    for parte in (p.strip() for p in spec.split(",")):
        if parte and not glob.glob(parte, recursive=True):  # noqa: PTH207
            return parte
    return None


def leggi_programma(testo: str) -> Programma:
    return Programma.model_validate(yaml.safe_load(testo))


@cache
def programma() -> Programma:
    """Il programma versionato nel pacchetto."""
    testo = resources.files("limen.config").joinpath("lab_programma.yaml").read_text("utf-8")
    return leggi_programma(testo)


@dataclass(frozen=True, slots=True)
class ExposureWindow:
    """Le date che una corsa legge (#873). ``starts_on`` ``None``: dall'inizio."""

    starts_on: date | None
    ends_on: date
    #: Vero se il comando sceglie su queste date (un backtest); falso per i
    #: report di monitoraggio, che le leggono senza tararci niente.
    tuning: bool


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).date()
    except ValueError:
        return date.fromisoformat(value.strip()[:10])


def _argument(arguments: Sequence[str], name: str) -> str | None:
    """Il valore di ``--nome X`` o ``--nome=X``; l'ultimo se ripetuto, come argparse."""
    found: str | None = None
    for i, a in enumerate(arguments):
        if a == name and i + 1 < len(arguments):
            found = arguments[i + 1]
        elif a.startswith(name + "="):
            found = a.split("=", 1)[1]
    return found


def command_hazard(comando: str, hazard: str | None, arguments: Sequence[str]) -> str | None:
    """Il pericolo di una corsa: quello del comando, poi dei suoi argomenti, poi della riga."""
    rule = COMANDI[comando]
    if rule.hazard:
        return rule.hazard
    arguments = canonical_arguments(comando, arguments)
    if rule.hazard_argument and (value := _argument(arguments, rule.hazard_argument)):
        return value
    return hazard


def exposure_window(
    comando: str, parametri: Mapping[str, str], arguments: Sequence[str], today: date
) -> ExposureWindow:
    """La finestra di una corsa dai suoi parametri o argomenti.

    Un comando senza finestra (report, catalogo) legge fino a oggi. Una
    finestra senza fine leggibile conta fino a oggi: nel dubbio una corsa ha
    visto i dati recenti, mai il contrario."""
    rule = COMANDI[comando]
    if rule.window is not None:
        start, end = (_parse_date(parametri.get(v)) for v in rule.window)
        return ExposureWindow(start, min(end or today, today), tuning=True)
    if rule.years_argument is not None:
        years = (
            _argument(canonical_arguments(comando, arguments), rule.years_argument)
            or rule.default_years
            or ""
        )
        first, _, last = years.partition("-")
        try:
            start_y, end_y = int(first), int(last or first)
        except ValueError:
            return ExposureWindow(None, today, tuning=True)
        return ExposureWindow(date(start_y, 1, 1), min(date(end_y, 12, 31), today), tuning=True)
    return ExposureWindow(None, today, tuning=False)


def overlaps(window: ExposureWindow, starts_on: date, ends_on: date | None) -> bool:
    """Se la finestra tocca il periodo ``[starts_on, ends_on]`` (``None``: aperto)."""
    if window.ends_on < starts_on:
        return False
    return not (ends_on is not None and window.starts_on is not None and window.starts_on > ends_on)


__all__ = [
    "COMANDI",
    "CREDENZIALI_DI_MISURA",
    "PREFISSI_DI_MISURA",
    "Cadence",
    "Comando",
    "Corsa",
    "ExposureWindow",
    "IssueLab",
    "ParametriNonValidiError",
    "Programma",
    "cadence",
    "command_hazard",
    "credenziale_esclusa",
    "due_now",
    "exposure_window",
    "identita",
    "leggi_programma",
    "next_due",
    "next_not_before",
    "overlaps",
    "periodic_name",
    "programma",
    "series_missing",
    "valida",
]
