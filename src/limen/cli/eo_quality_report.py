"""``limen eo-quality-report`` — le misure divise per qualità delle evidenze satellitari (#830).

Legge in sola lettura il catalogo degli eventi veri (#825) e le evidenze
satellitari dietro le sue righe (``eo_evidence_repo``), dà a ogni evento la
qualità di ``config/eo_quality.yaml`` e:

* sempre: quanti eventi per pericolo e periodo cadono in ogni classe di
  qualità, tipo di sensore, fonte, sensore e «disegnata sul Sentinel-1»;
* con le serie comune-giorno di un backtest (``LIMEN_EO_QUALITY_SERIE``): il
  protocollo del benchmark (#826) — soglia a carico fisso scelta sui soli
  giorni di calibrazione, letta invariata sui giorni di prova — e, per ogni
  strato, recall con l'intervallo bootstrap per episodio, recall con anticipo
  dimostrato, ROC-AUC e PR-AUC.

Lo strato non cambia la misura, la divide: la soglia è quella di tutto il
catalogo. Strati con pochi episodi hanno intervalli larghi, e il report li
mostra accanto alla stima.

Variabili:

* ``LIMEN_EO_QUALITY_PERICOLO`` — ``flood`` (default), ``wildfire``, ``landslide``;
* ``LIMEN_EO_QUALITY_SERIE``    — i file delle serie (virgole, glob), facoltativa;
* ``LIMEN_EO_QUALITY_MOTORE``   — l'etichetta del motore nelle serie (default ``V1``);
* ``LIMEN_TRUTH_INDEPENDENT_ONLY`` / ``LIMEN_TRUTH_MIN_QUALITY`` — la verità
  filtrata come in ``limen benchmark`` (#874); spente di default.

Scrive in ``LIMEN_REPORTS_DIR`` ``eo_quality_<pericolo>_<impronta>.json`` e il
report ``.md`` con la provenienza. Misura soltanto: niente punteggi, soglie o
allerte.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from limen.cli import provenienza
from limen.cli.benchmark import (
    eventi_veri,
    file_delle_serie,
    giorni_dei_periodi,
    soglia_pubblica,
    unisci_serie,
)
from limen.core import benchmark as bm
from limen.core import eo_quality as eoq
from limen.core.catalogo_verita import (
    Configurazione,
    Evento,
    configurazione,
    impronta,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import (
    TruthFilters,
    build_catalogue,
    independent_reports,
    truth_quality,
)
from limen.data.db import lifespan_pool
from limen.data.repos import catalogo_verita_repo, eo_evidence_repo

log = get_logger(__name__)

REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))

_NOMI = {
    "quality_class": "classe di qualità",
    "sensor_type": "tipo di sensore",
    "source": "fonte",
    "sensor": "sensore",
    "same_image_s1": "disegnata sul Sentinel-1",
}


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def _num(x: float | None) -> str:
    return "—" if x is None else f"{x:.3f}"


def _ci(d: Mapping[str, float | None]) -> str:
    if d.get("stima") is None:
        return "—"
    return f"{_pct(d['stima'])} [{_pct(d['basso'])}, {_pct(d['alto'])}]"


def corpo_report(risultato: Mapping[str, Any]) -> str:
    """Pure: il report Markdown dal JSON della misura."""
    hazard = risultato["hazard"]
    righe = [
        f"# Qualità delle evidenze satellitari — {hazard} (#830)",
        "",
        f"Catalogo `{risultato['catalogue_fingerprint'][:12]}`, regole `eo_quality.yaml` "
        f"v{risultato['eo_quality_version']} (sha `{risultato['eo_quality_sha256'][:12]}`).",
        "Metadato del metro, non del motore: nessun punteggio, soglia o allerta cambia.",
        f"Eventi del pericolo: {risultato.get('events', '—')}, con un'evidenza satellitare: "
        f"{risultato.get('events_with_eo', '—')}.",
        *(
            [f"Verità filtrata (#874): `{json.dumps(risultato['truth_filters'])}`."]
            if risultato.get("truth_filters")
            else []
        ),
        "",
        "## Eventi per strato",
        "",
    ]
    for dim, per in risultato["distribution"].items():
        righe += [
            f"### Per {_NOMI.get(dim, dim)}",
            "",
            "| pericolo:periodo | strati |",
            "|---|---|",
        ]
        for chiave, strati in per.items():
            if not chiave.startswith(f"{hazard}:"):
                continue
            righe.append(f"| {chiave} | " + ", ".join(f"{k} {v}" for k, v in strati.items()) + " |")
        righe.append("")
    misura = risultato.get("measurement")
    if misura is None:
        righe += [
            "## Misura stratificata",
            "",
            "Nessuna serie (`LIMEN_EO_QUALITY_SERIE`): solo la distribuzione.",
        ]
        return "\n".join(righe) + "\n"
    righe += [
        "## Misura stratificata",
        "",
        f"Motore `{misura['engine']}`, soglia a carico fisso "
        f"{_num(misura['calibrated_threshold'])} (scelta sui giorni di calibrazione), "
        f"soglia pubblica {_num(misura['public_threshold'])}.",
        "Recall con l'intervallo bootstrap per episodio; l'AUC di uno strato mette i",
        "comuni-giorno seguiti da un suo evento contro quelli seguiti da nessun evento.",
        "",
    ]
    for soglia in ("at_load", "public"):
        per_dim = misura.get(soglia)
        if per_dim is None:
            righe += [f"Alla soglia {soglia}: non calcolabile.", ""]
            continue
        etichetta = "a carico fisso" if soglia == "at_load" else "pubblica"
        for dim, strati in per_dim.items():
            righe += [
                f"### {_NOMI.get(dim, dim).capitalize()}, soglia {etichetta}",
                "",
                "| strato | eventi | episodi | colti | recall | con anticipo | ROC-AUC | PR-AUC |",
                "|---|---|---|---|---|---|---|---|",
            ]
            for nome, m in strati.items():
                righe.append(
                    f"| {nome} | {m['events']} | {m['episodes']} | {m['hits']} | "
                    f"{_ci(m['recall'])} | {_ci(m['recall_with_lead'])} | "
                    f"{_num(m['roc_auc'])} | {_num(m['pr_auc'])} |"
                )
            righe.append("")
    return "\n".join(righe) + "\n"


def _sha(dati: bytes) -> str:
    return hashlib.sha256(dati).hexdigest()


async def run() -> int:
    hazard = HazardType(os.getenv("LIMEN_EO_QUALITY_PERICOLO", "").strip() or "flood")
    motore = os.getenv("LIMEN_EO_QUALITY_MOTORE", "").strip() or "V1"
    spec = os.getenv("LIMEN_EO_QUALITY_SERIE", "").strip()
    cfg = configurazione()
    eo_cfg = eoq.eo_quality_config()
    async with lifespan_pool():
        lettura = await catalogo_verita_repo.leggi()
        osservazioni = await eo_evidence_repo.leggi()
    if not lettura.segnalazioni:
        log.warning("eo_quality.catalogo_vuoto")
        return 1
    filtri = TruthFilters.from_env()
    catalogo = build_catalogue(lettura.segnalazioni, cfg, filtri, corrections=lettura.corrections)
    firma_catalogo = impronta(catalogo, cfg)
    usate = (
        independent_reports(lettura.segnalazioni, cfg, truth_quality(), lettura.corrections)
        if filtri.independent_only
        else lettura.segnalazioni
    )
    evidenze = eoq.catalogue_evidence(usate, cfg, osservazioni, eo_cfg)
    mie = [e for e in catalogo if e.hazard is hazard]
    testo_yaml = eoq.config_text()
    risultato: dict[str, Any] = {
        "hazard": hazard.value,
        "catalogue_fingerprint": firma_catalogo,
        "eo_quality_version": eo_cfg.version,
        "eo_quality_sha256": _sha(testo_yaml.encode("utf-8")),
        "events": len(mie),
        "events_with_eo": sum(1 for e in mie if eoq.event_key(e) in evidenze),
        "distribution": eoq.distribution(mie, evidenze),
        "measurement": None,
    }
    if filtri.active:
        risultato["truth_filters"] = filtri.as_dict()
    impronte_serie: dict[str, str] = {}
    if spec:
        grezzi = {p: p.read_bytes() for p in file_delle_serie(spec)}
        impronte_serie = {p.name: _sha(b) for p, b in grezzi.items()}
        serie_tutte = unisci_serie([bm.leggi_serie_csv_gz(b) for b in grezzi.values()], hazard)
        if motore not in serie_tutte:
            log.error("eo_quality.senza_motore", motore=motore, motori=sorted(serie_tutte))
            return 2
        risultato["measurement"] = misura(
            serie_tutte[motore], catalogo, evidenze, hazard, motore, cfg_catalogo=cfg
        )
    risultato["series"] = impronte_serie
    firma = _sha(
        json.dumps(
            [firma_catalogo, risultato["eo_quality_sha256"], impronte_serie, motore], sort_keys=True
        ).encode()
    )[:12]
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    nome = f"eo_quality_{hazard.value}_{firma}"
    percorso = REPORTS_DIR / f"{nome}.json"
    percorso.write_text(
        json.dumps(
            {**risultato, "provenienza": provenienza.provenienza()},
            ensure_ascii=False,
            indent=2,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    report = provenienza.scrivi_report(REPORTS_DIR / f"{nome}.md", corpo_report(risultato))
    log.info(
        "eo_quality.done",
        hazard=hazard.value,
        eventi_con_eo=risultato["events_with_eo"],
        json=str(percorso),
        report=str(report),
    )
    return 0


def misura(
    serie: bm.Serie,
    catalogo: Sequence[Evento],
    evidenze: Mapping[tuple[str, str, str], eoq.EventEvidence],
    hazard: HazardType,
    motore: str,
    *,
    cfg_catalogo: Configurazione,
) -> dict[str, Any]:
    """Il protocollo del benchmark su un motore, poi gli esiti divisi per strato."""
    p = bm.protocollo()
    mie = [e for e in catalogo if e.hazard is hazard]
    tutti = eventi_veri(mie, hazard)
    in_prova = eventi_veri([e for e in mie if e.periodo == "prova"], hazard)
    calibrazione, prova = giorni_dei_periodi({motore: serie}, hazard, cfg_catalogo)
    lettura = bm.leggi(
        motore, serie, in_prova, calibrazione, prova, soglia_pubblica(hazard), p, tutti
    )
    per_giorno = eoq.evidence_by_day(mie, evidenze)

    def strati(v: bm.Valutazione | None) -> dict[str, Any] | None:
        if v is None:
            return None
        return {
            dim: eoq.stratified_metrics(v.esiti, serie, per_giorno, tutti, prova, p, dim)
            for dim in eoq.DIMENSIONS
        }

    return {
        "engine": motore,
        "calibrated_threshold": lettura.soglia_calibrata,
        "public_threshold": lettura.pubblica.soglia,
        "test_days": len(prova),
        "calibration_days": len(calibrazione),
        "notes": list(lettura.note),
        "at_load": strati(lettura.a_carico),
        "public": strati(lettura.pubblica),
    }


__all__ = ["corpo_report", "misura", "run"]
