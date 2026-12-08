"""``limen benchmark`` — champion e sfidanti sullo stesso protocollo (#826).

Legge le serie comune-giorno scritte dai backtest (``LIMEN_BACKTEST_SERIE``)
e il catalogo degli eventi veri (#825, in sola lettura), e applica il
protocollo di ``config/benchmark.yaml``: soglia a carico fisso scelta sui soli
giorni di calibrazione, misura sui giorni di prova, intervalli bootstrap per
episodio, confronto appaiato di ogni sfidante col champion.

Variabili:

* ``LIMEN_BENCHMARK_PERICOLO`` — ``landslide`` (default), ``flood``, ``wildfire``;
* ``LIMEN_BENCHMARK_SERIE``    — i file delle serie, separati da virgole (glob
  ammessi, ``**`` scende in ogni cartella: le corse del laboratorio scrivono
  in ``<id>/<tentativo>`` dalla migrazione 108); obbligatoria;
* ``LIMEN_BENCHMARK_CHAMPION`` — l'etichetta del champion (default ``V1``);
* ``LIMEN_TRUTH_INDEPENDENT_ONLY`` / ``LIMEN_TRUTH_MIN_QUALITY`` — la verità
  senza le fonti tarate, o sopra una qualità (#874); spente di default.

Scrive in ``LIMEN_REPORTS_DIR`` il report (con la provenienza),
``benchmark_<pericolo>_<impronta>.metriche.json`` e ``.manifest.json``: le
impronte delle serie, del catalogo, del protocollo e dello YAML del pericolo.
Misura soltanto: non promuove nulla e non tocca le soglie.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from limen.cli import provenienza
from limen.core import benchmark as bm
from limen.core.catalogo_verita import (
    Configurazione,
    Evento,
    Periodo,
    configurazione,
    impronta,
    stagione,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import TruthFilters, build_catalogue_report
from limen.data.db import lifespan_pool
from limen.data.repos import catalogo_verita_repo

log = get_logger(__name__)

REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))


def _testo_config(nome: str) -> str:
    return resources.files("limen.config").joinpath(nome).read_text("utf-8")


def soglia_pubblica(hazard: HazardType) -> float:
    """Il limite basso di «Moderato» nello YAML del pericolo: la soglia che vede il pubblico."""
    dati = yaml.safe_load(_testo_config(f"hazards/{hazard.value}.yaml"))
    return float(dati["classes"]["moderate"][0])


def eventi_veri(eventi: Sequence[Evento], hazard: HazardType) -> list[bm.EventoVero]:
    return [
        bm.EventoVero(
            istat=e.istat,
            giorno=bm.giorno_italiano(e.quando),
            episodio=e.episodio,
            regione=e.regione,
            stagione=stagione(e.quando),
        )
        for e in eventi
        if e.hazard is hazard
    ]


def giorni_dei_periodi(
    serie: Mapping[str, bm.Serie], hazard: HazardType, cfg: Configurazione
) -> tuple[list[date], list[date]]:
    """I giorni delle serie che cadono in calibrazione e in prova."""
    tutti = {g for s in serie.values() for pg in s.values() for g in pg}
    periodi = cfg.periodi[hazard]

    def dentro(nome: Periodo) -> list[date]:
        inizio, fine = periodi[nome]
        return sorted(g for g in tutti if inizio <= g <= fine)

    return dentro("calibrazione"), dentro("prova")


def file_delle_serie(spec: str) -> list[Path]:
    percorsi: set[Path] = set()
    for parte in (p.strip() for p in spec.split(",")):
        if parte:
            # Il glob arriva assoluto dall'env.
            trovati = glob.glob(parte, recursive=True)  # noqa: PTH207
            if not trovati:
                raise FileNotFoundError(f"nessuna serie per {parte!r}")
            percorsi.update(Path(t) for t in trovati)
    return sorted(percorsi)


def unisci_serie(
    letti: Sequence[Mapping[tuple[str, str], Mapping[str, Mapping[date, float | None]]]],
    hazard: HazardType,
) -> dict[str, dict[str, dict[date, float | None]]]:
    """Le serie per motore, unendo le AOI; un comune-giorno in due file deve coincidere."""
    out: dict[str, dict[str, dict[date, float | None]]] = {}
    for file in letti:
        for (h, motore), per_comune in file.items():
            if h != hazard.value:
                raise ValueError(f"serie di {h} in un benchmark di {hazard.value}")
            dest = out.setdefault(motore, {})
            for c, pg in per_comune.items():
                d = dest.setdefault(c, {})
                for g, v in pg.items():
                    if g in d and d[g] != v:
                        raise ValueError(f"{motore} {c} {g}: due valori ({d[g]} e {v})")
                    d[g] = v
    return out


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def _int(i: bm.Intervallo) -> str:
    if i.stima is None:
        return "—"
    if i.basso is None or i.alto is None:
        return _pct(i.stima)
    return f"{i.stima:.1%} [{i.basso:.1%} - {i.alto:.1%}]"


def _righe_valutazione(
    titolo: str, v: bm.Valutazione, r: bm.Intervallo, rc: bm.Intervallo, p: bm.Protocollo
) -> list[str]:
    """``r`` è la recall con il giorno D, ``rc`` quella con anticipo dimostrato:
    l'obiettivo si legge su ``rc`` (limen-core#63)."""
    anticipi = ", ".join(f"≥ {k} g {v.colti_con_anticipo(k)}" for k in p.anticipi_giorni)
    non_ver = len(v.esiti) - v.verificabili
    traguardo = (
        "—"
        if rc.stima is None
        else ("raggiunto" if rc.stima >= p.obiettivo else f"non raggiunto ({p.obiettivo:.0%})")
    )
    return [
        f"- **{titolo}** (soglia {v.soglia:.4f}): recall con anticipo dimostrato {_int(rc)}"
        f" su {v.verificabili_certi} eventi con un giorno misurato prima di D"
        f" ({v.verificabili} verificabili, {non_ver} non verificabili,"
        f" {v.fuori_serie} fuori dalle serie), obiettivo {traguardo}; con il giorno D"
        f" {_int(r)}, limite alto: {v.colti_incerti} colti solo il giorno stesso, forse dopo"
        f" l'evento, che ha il giorno e non l'ora; carico {_pct(v.carico)} di"
        f" {v.comuni_giorno} comuni-giorno; falsi allarmi {_pct(v.far)}; PR-AUC"
        f" {'—' if v.pr_auc is None else f'{v.pr_auc:.3f}'}; colti con anticipo: {anticipi}.",
    ]


def corpo_report(
    hazard: HazardType,
    letture: Sequence[bm.Lettura],
    confronti: Mapping[str, tuple[bm.Intervallo, bool | None]],
    p: bm.Protocollo,
    gates: Mapping[str, bm.GateVerdict] | None = None,
    *,
    champion: str,
    catalogo: str,
    calibrazione: Sequence[date],
    prova: Sequence[date],
) -> str:
    def arco(gg: Sequence[date]) -> str:
        return f"{gg[0]} → {gg[-1]} ({len(gg)} giorni)" if gg else "nessun giorno"

    righe = [
        f"# Benchmark {hazard.value} (#826)",
        "",
        f"Catalogo della verità: `{catalogo}`. Unità: il comune-giorno, giorno italiano.",
        f"Un evento del giorno D è colto se il suo comune è in allerta in uno dei giorni"
        f" D-{p.finestra_giorni} … D. Soglia a carico fisso ≤ {p.carico_massimo:.0%}"
        f" scelta sui soli giorni di calibrazione; intervalli bootstrap per episodio,"
        f" {p.repliche} repliche, livello {p.livello:.0%}, seme {p.seme}.",
        "",
        f"- Calibrazione nelle serie: {arco(calibrazione)}",
        f"- Prova nelle serie: {arco(prova)}",
        "",
    ]
    for lettura in letture:
        ruolo = "champion" if lettura.motore == champion else "sfidante"
        righe += [f"## {lettura.motore} ({ruolo})", ""]
        if lettura.a_carico is not None:
            righe += _righe_valutazione(
                f"A carico fisso, carico in calibrazione {_pct(lettura.carico_in_calibrazione)}"
                + (
                    ""
                    if lettura.budget is None
                    else f" ({lettura.budget.fired} su {lettura.budget.n} comuni-giorno "
                    f"misurati, budget {lettura.budget.budget}; "
                    f"{lettura.budget.excluded} senza punteggio fuori dal conto; "
                    "le serie di prima della #894 non segnano i non misurati)"
                ),
                lettura.a_carico,
                lettura.recall_a_carico,
                lettura.recall_certa_a_carico,
                p,
            )
        righe += _righe_valutazione(
            "Alla soglia pubblica (Moderato)",
            lettura.pubblica,
            lettura.recall_pubblica,
            lettura.recall_certa_pubblica,
            p,
        )
        righe += [f"- Nota: {n}" for n in lettura.note]
        base = lettura.a_carico or lettura.pubblica
        regioni = bm.per_gruppo(base.esiti, "regione")
        stagioni = bm.per_gruppo(base.esiti, "stagione")
        righe += [
            "",
            "Per regione: " + ", ".join(f"{k} {c}/{n}" for k, (c, n) in regioni.items()) + ".",
            "",
            "Per stagione: " + ", ".join(f"{k} {c}/{n}" for k, (c, n) in stagioni.items()) + ".",
            "",
        ]
    if confronti:
        righe += [
            "## Confronto appaiato con il champion",
            "",
            f"Differenza di recall sfidante - champion sugli stessi eventi, a carico fisso."
            f" Non regredisce se il limite basso è ≥ -{p.margine_non_regressione:.0%} e il"
            f" carico in prova ≤ {p.carico_massimo:.0%} (margini fissati prima del test).",
            "",
            "| sfidante | differenza [intervallo] | non regredisce |",
            "|---|---|---|",
        ]
        for nome, (diff, ok) in confronti.items():
            esito = "—" if ok is None else ("sì" if ok else "no")
            righe.append(f"| {nome} | {_int(diff)} | {esito} |")
        righe.append("")
    if gates:
        righe += [
            "## Gate dello sfidante (#873)",
            "",
            f"GO solo se tutti i controlli passano; un controllo non misurabile è"
            f" INDETERMINATE. Campione ≥ {p.min_events} eventi da ≥ {p.min_episodes}"
            f" episodi, guadagno ≥ {p.min_improvement:.0%}, nessuna regione con"
            f" ≥ {p.min_subgroup_events} eventi che perde più di {p.subgroup_margin:.0%}.",
            "",
            "| sfidante | esito | controlli non superati |",
            "|---|---|---|",
        ]
        for nome, g in gates.items():
            righe.append(f"| {nome} | {g.outcome} | {', '.join(g.reasons) or '—'} |")
        righe.append("")
    righe += [
        "Il benchmark misura: non promuove nessun motore e non cambia le soglie pubbliche.",
        "",
    ]
    return "\n".join(righe)


def _sha(dati: bytes) -> str:
    return hashlib.sha256(dati).hexdigest()


async def run() -> int:
    hazard = HazardType(os.getenv("LIMEN_BENCHMARK_PERICOLO", "landslide").strip())
    champion = os.getenv("LIMEN_BENCHMARK_CHAMPION", "V1").strip()
    spec = os.getenv("LIMEN_BENCHMARK_SERIE", "").strip()
    if not spec:
        log.error("benchmark.senza_serie", variabile="LIMEN_BENCHMARK_SERIE")
        return 2
    p = bm.protocollo()
    cfg = configurazione()
    percorsi = file_delle_serie(spec)
    grezzi = {pp: pp.read_bytes() for pp in percorsi}
    serie = unisci_serie([bm.leggi_serie_csv_gz(b) for b in grezzi.values()], hazard)
    if champion not in serie:
        log.error("benchmark.senza_champion", champion=champion, motori=sorted(serie))
        return 2

    async with lifespan_pool():
        lettura = await catalogo_verita_repo.leggi()
    filtri = TruthFilters.from_env()
    corretto = build_catalogue_report(
        lettura.segnalazioni, cfg, filtri, corrections=lettura.corrections
    )
    catalogo = corretto.events
    firma_catalogo = impronta(catalogo, cfg)
    tutti = eventi_veri(catalogo, hazard)
    in_prova = eventi_veri([e for e in catalogo if e.periodo == "prova"], hazard)

    calibrazione, prova = giorni_dei_periodi(serie, hazard, cfg)
    soglia = soglia_pubblica(hazard)
    motori = [champion, *sorted(m for m in serie if m != champion)]
    letture = [
        bm.leggi(m, serie[m], in_prova, calibrazione, prova, soglia, p, tutti) for m in motori
    ]
    base = letture[0]
    confronti: dict[str, tuple[bm.Intervallo, bool | None]] = {}
    for sf in letture[1:]:
        if base.a_carico is None or sf.a_carico is None:
            confronti[sf.motore] = (bm.Intervallo(None, None, None), None)
            continue
        diff = bm.differenza_appaiata(base.a_carico.esiti, sf.a_carico.esiti, p)
        confronti[sf.motore] = (diff, bm.non_regredisce(diff, sf.a_carico.carico, p))
    gates = {sf.motore: bm.gate(base, sf, confronti[sf.motore][0], p) for sf in letture[1:]}

    impronta_serie = {str(pp.name): _sha(b) for pp, b in grezzi.items()}
    protocollo_testo = _testo_config("benchmark.yaml")
    manifest: dict[str, Any] = {
        "pericolo": hazard.value,
        "champion": champion,
        "motori": motori,
        "serie": impronta_serie,
        "catalogo_verita": firma_catalogo,
        "sha256_protocollo": _sha(protocollo_testo.encode("utf-8")),
        "sha256_yaml_pericolo": _sha(_testo_config(f"hazards/{hazard.value}.yaml").encode()),
        "protocollo": p.model_dump(mode="json"),
        "giorni_calibrazione": [str(calibrazione[0]), str(calibrazione[-1]), len(calibrazione)]
        if calibrazione
        else None,
        "giorni_prova": [str(prova[0]), str(prova[-1]), len(prova)] if prova else None,
        "provenienza": provenienza.provenienza(),
    }
    if filtri.active:
        manifest["filtri_verita"] = filtri.as_dict()
    correzioni = corretto.summary(lettura.invalid_corrections)
    if correzioni is not None:
        manifest["corrections"] = correzioni
    firma = _sha(
        json.dumps(
            {
                k: manifest[k]
                for k in ("serie", "catalogo_verita", "sha256_protocollo", "sha256_yaml_pericolo")
            },
            sort_keys=True,
        ).encode()
    )[:12]
    metr = {
        "pericolo": hazard.value,
        "manifest": f"benchmark_{hazard.value}_{firma}.manifest.json",
        # Gli stessi del manifest: l'Osservatorio (#834) li legge senza il file.
        "champion": champion,
        "giorni_calibrazione": manifest["giorni_calibrazione"],
        "giorni_prova": manifest["giorni_prova"],
        "motori": {
            lt.motore: {
                "soglia_calibrata": lt.soglia_calibrata,
                "carico_in_calibrazione": lt.carico_in_calibrazione,
                "budget_calibrazione": (
                    None
                    if lt.budget is None
                    else {
                        "comuni_giorno_misurati": lt.budget.n,
                        "budget": lt.budget.budget,
                        "accesi": lt.budget.fired,
                        "non_misurati": lt.budget.excluded,
                    }
                ),
                "a_carico": bm.metriche(lt.a_carico, p),
                "recall_a_carico": bm.intervallo(lt.recall_a_carico),
                "recall_certa_a_carico": bm.intervallo(lt.recall_certa_a_carico),
                "pubblica": bm.metriche(lt.pubblica, p),
                "recall_pubblica": bm.intervallo(lt.recall_pubblica),
                "recall_certa_pubblica": bm.intervallo(lt.recall_certa_pubblica),
                "note": list(lt.note),
            }
            for lt in letture
        },
        "confronti": {
            k: {"differenza": bm.intervallo(d), "non_regredisce": ok}
            for k, (d, ok) in confronti.items()
        },
        "gate": {
            k: {"outcome": g.outcome, "checks": dict(g.checks), "reasons": list(g.reasons)}
            for k, g in gates.items()
        },
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    nome = f"benchmark_{hazard.value}_{firma}"
    (REPORTS_DIR / f"{nome}.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    (REPORTS_DIR / f"{nome}.metriche.json").write_text(
        json.dumps(metr, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(
        REPORTS_DIR / f"{nome}.md",
        corpo_report(
            hazard,
            letture,
            confronti,
            p,
            gates,
            champion=champion,
            catalogo=firma_catalogo[:12],
            calibrazione=calibrazione,
            prova=prova,
        ),
    )
    log.info(
        "benchmark.done",
        report=str(report),
        motori=motori,
        eventi_in_prova=len(in_prova),
        giorni_prova=len(prova),
        generato=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    return 0


__all__ = [
    "corpo_report",
    "eventi_veri",
    "file_delle_serie",
    "giorni_dei_periodi",
    "run",
    "soglia_pubblica",
    "unisci_serie",
]
