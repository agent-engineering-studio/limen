"""``limen catalogo-verita`` — il catalogo degli eventi veri, versionato (#825).

Legge in sola lettura le frane (FraneItalia, e-ITALICA, i rilievi del 2022 e
del 2023, la cronaca), le aree allagate di Copernicus EMS, i catasti degli
incendi e la cronaca verificata di alluvioni e incendi; le colloca nel comune
ISTAT dalla geometria, toglie i doppioni fra fonti, raggruppa gli episodi e
assegna a ciascuno il periodo di calibrazione, prova o esercizio
(``config/catalogo_verita.yaml``). ``LIMEN_TRUTH_INDEPENDENT_ONLY=1`` e
``LIMEN_TRUTH_MIN_QUALITY=N`` (#874, spenti di default) tolgono le fonti su cui
il motore è stato tarato e gli eventi sotto la qualità N. Scrive in ``LIMEN_REPORTS_DIR``:

* ``catalogo_verita_<impronta>.csv.gz`` — il catalogo, una riga per evento;
* ``catalogo_verita_<impronta>.manifest.json`` — impronta, configurazione,
  conteggi e SHA-256 del CSV: ciò che un benchmark (#826) cita per dire su
  quale verità ha misurato;
* ``catalogo_verita_<data>.md`` — il report, con la provenienza.

Con ``LIMEN_TRUTH_EO_QUALITY=1`` (#830, spento di default) scrive anche
``catalogo_verita_<impronta>.eo_quality.csv.gz`` e il suo ``.json``: la qualità
delle evidenze satellitari di ogni evento che ne ha (``config/eo_quality.yaml``),
una riga per riga del catalogo, con la stessa chiave. Il catalogo, il suo
manifest e l'impronta non cambiano di un byte.

Non scrive nel database e non tocca il punteggio.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from limen.cli import provenienza
from limen.core import eo_quality as eoq
from limen.core.catalogo_verita import (
    Configurazione,
    Conteggi,
    Evento,
    Periodo,
    Segnalazione,
    configurazione,
    conteggi,
    impronta,
    riga,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import (
    TruthFilters,
    build_catalogue_report,
    independent_reports,
    truth_quality,
)
from limen.data.db import lifespan_pool
from limen.data.repos import catalogo_verita_repo, eo_evidence_repo

log = get_logger(__name__)

REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
_COLONNE = (
    "hazard",
    "quando",
    "istat",
    "regione",
    "precisione_ora",
    "precisione_luogo",
    "fonte",
    "chiave",
    "fonti",
    "segnalazioni",
    "episodio",
    "periodo",
)
_NOMI = {
    HazardType.LANDSLIDE: "Frane",
    HazardType.FLOOD: "Alluvioni",
    HazardType.WILDFIRE: "Incendi",
}


def csv_gz(eventi: Sequence[Evento]) -> bytes:
    """Pure: il catalogo in CSV compresso, byte per byte uguale a parità di eventi."""
    testo = io.StringIO()
    w = csv.DictWriter(testo, fieldnames=_COLONNE, lineterminator="\n")
    w.writeheader()
    for e in eventi:
        w.writerow(riga(e))
    # mtime=0: lo stesso catalogo dà lo stesso file, e lo stesso SHA-256.
    return gzip.compress(testo.getvalue().encode("utf-8"), mtime=0)


def leggi_csv_gz(dati: bytes) -> list[Evento]:
    """Pure: l'inverso di :func:`csv_gz`, per misurare su un catalogo congelato."""
    testo = gzip.decompress(dati).decode("utf-8")
    return [
        Evento(
            hazard=HazardType(r["hazard"]),
            quando=datetime.fromisoformat(r["quando"]),
            istat=r["istat"],
            regione=r["regione"],
            precisione_ora=r["precisione_ora"] or None,
            precisione_luogo=r["precisione_luogo"] or None,
            fonte=r["fonte"],
            chiave=r["chiave"],
            fonti=tuple(r["fonti"].split("|")) if r["fonti"] else (),
            segnalazioni=int(r["segnalazioni"]),
            episodio=r["episodio"],
            periodo=cast(Periodo, r["periodo"]),
        )
        for r in csv.DictReader(io.StringIO(testo))
    ]


def _pct(x: float | None) -> str:
    return "—" if x is None else f"±{x * 100:.1f} punti"


def corpo_report(
    tutti: Sequence[Conteggi],
    cfg: Configurazione,
    *,
    firma: str,
    fuori: Mapping[str, int],
) -> str:
    righe = [
        "# Catalogo degli eventi veri (#825)",
        "",
        f"Impronta del catalogo: `{firma}`. Un evento è un pericolo in un comune in un",
        "momento; segnalazioni dello stesso pericolo nello stesso comune entro",
        f"{cfg.doppione_ore:g} h sono un evento solo. Un episodio raccoglie gli eventi di",
        f"una regione separati da meno di {cfg.episodio_ore:g} h, ed è l'unità degli",
        "intervalli di confidenza.",
        "",
        "## Per pericolo",
        "",
        "| | " + " | ".join(_NOMI[c.hazard] for c in tutti) + " |",
        "|---|" + "---|" * len(tutti),
        "| segnalazioni | " + " | ".join(str(c.segnalazioni) for c in tutti) + " |",
        "| eventi (comune-evento) | " + " | ".join(str(c.eventi) for c in tutti) + " |",
        "| doppioni tolti | " + " | ".join(str(c.doppioni_tolti) for c in tutti) + " |",
        "| eventi confermati da più fonti | "
        + " | ".join(str(c.confermati_da_piu_fonti) for c in tutti)
        + " |",
    ]
    for periodo in ("calibrazione", "prova", "esercizio", "escluso"):
        righe.append(
            f"| episodi in {periodo} | "
            + " | ".join(str(c.episodi.get(periodo, 0)) for c in tutti)
            + " |"
        )
    righe += [
        "| precisione su un 90 % colto, in prova | "
        + " | ".join(_pct(c.precisione_al_90_in_prova) for c in tutti)
        + " |",
        f"| episodi in prova contro l'obiettivo di {cfg.episodi_obiettivo} | "
        + " | ".join(
            "raggiunto"
            if c.episodi.get("prova", 0) >= cfg.episodi_obiettivo
            else f"mancano {cfg.episodi_obiettivo - c.episodi.get('prova', 0)}"
            for c in tutti
        )
        + " |",
        "| regioni con almeno un evento | "
        + " | ".join(str(len(c.per_regione)) for c in tutti)
        + " |",
        "",
        "La precisione è la mezza ampiezza dell'intervallo di Wilson al 95 % su una quota",
        "colta del 90 %, contando gli episodi e non gli eventi: dice quanto finemente il",
        "periodo di prova può distinguere «90 %» da quello che gli sta vicino.",
        "",
        "## Periodi",
        "",
        "| pericolo | calibrazione | prova | esercizio |",
        "|---|---|---|---|",
    ]
    for c in tutti:
        p = cfg.periodi[c.hazard]
        righe.append(
            f"| {_NOMI[c.hazard]} | "
            + " | ".join(f"{p[n][0]} → {p[n][1]}" for n in ("calibrazione", "prova", "esercizio"))
            + " |"
        )
    righe += [
        "",
        "Un episodio a cavallo di due periodi, o nel vuoto fra l'uno e l'altro, è",
        "«escluso»: non sta né in calibrazione né in prova.",
        "",
    ]
    for c in tutti:
        righe += [
            f"## {_NOMI[c.hazard]}: copertura",
            "",
            "Per fonte (un evento confermato conta per ogni sua fonte): "
            + ", ".join(f"{k} {v}" for k, v in c.per_fonte.items())
            + ".",
            "",
            "Per stagione: " + ", ".join(f"{k} {v}" for k, v in c.per_stagione.items()) + ".",
            "",
            "Per regione: " + ", ".join(f"{k} {v}" for k, v in c.per_regione.items()) + ".",
            "",
            "Per anno: " + ", ".join(f"{k} {v}" for k, v in c.per_anno.items()) + ".",
            "",
        ]
    righe += [
        "## Fonti",
        "",
        "| fonte | pericolo | raccolta | licenza | indipendente da Limen | usata per tarare |",
        "|---|---|---|---|---|---|",
    ]
    for nome, f in cfg.fonti.items():
        righe.append(
            f"| {nome} | {f.pericolo.value if f.pericolo else 'alluvione, incendio'} | "
            f"{f.raccolta} | {f.licenza} | {'sì' if f.indipendente_da_limen else 'no'} | "
            f"{f.usata_per_tarare or '—'} |"
        )
    righe += ["", "## Fuori dai comuni", ""]
    if fuori:
        righe += [
            "Righe che non cadono in nessun comune (mare, estero, coordinate sbagliate),",
            "lasciate fuori dal catalogo: "
            + ", ".join(f"{k} {v}" for k, v in sorted(fuori.items()))
            + ".",
        ]
    else:
        righe.append("Nessuna.")
    return "\n".join(righe) + "\n"


def scrivi_qualita_eo(
    segnalazioni: Sequence[Segnalazione],
    eventi: Sequence[Evento],
    cfg: Configurazione,
    osservazioni: Mapping[tuple[str, str], eoq.EoObservation],
    *,
    base: str,
    firma: str,
) -> Path:
    """Il file di qualità EO accanto al catalogo (#830), e il suo manifest."""
    eo_cfg = eoq.eo_quality_config()
    evidenze = eoq.catalogue_evidence(segnalazioni, cfg, osservazioni, eo_cfg)
    righe = eoq.sidecar_rows(eventi, evidenze)
    dati = eoq.sidecar_csv_gz(righe)
    percorso = REPORTS_DIR / f"{base}.eo_quality.csv.gz"
    percorso.write_bytes(dati)
    manifest = {
        "impronta_catalogo": firma,
        "file": percorso.name,
        "sha256_csv_gz": hashlib.sha256(dati).hexdigest(),
        "righe": len(righe),
        "sha256_yaml": hashlib.sha256(eoq.config_text().encode("utf-8")).hexdigest(),
        "versione_yaml": eo_cfg.version,
        "distribuzione": eoq.distribution(eventi, evidenze),
    }
    (REPORTS_DIR / f"{base}.eo_quality.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    log.info("catalogo_verita.eo_quality", righe=len(righe), file=percorso.name)
    return percorso


async def run() -> int:
    cfg = configurazione()
    async with lifespan_pool():
        lettura = await catalogo_verita_repo.leggi()
        osservazioni = await eo_evidence_repo.leggi() if eoq.catalogue_flag() else None
    if not lettura.segnalazioni:
        log.warning("catalogo_verita.vuoto")
        return 1
    filtri = TruthFilters.from_env()
    corretto = build_catalogue_report(
        lettura.segnalazioni, cfg, filtri, corrections=lettura.corrections
    )
    eventi = corretto.events
    firma = impronta(eventi, cfg)
    tutti = [conteggi(lettura.segnalazioni, eventi, h) for h in HazardType]
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    base = f"catalogo_verita_{firma[:12]}"
    dati = csv_gz(eventi)
    (REPORTS_DIR / f"{base}.csv.gz").write_bytes(dati)
    manifest = {
        "impronta": firma,
        "catalogo": f"{base}.csv.gz",
        "sha256_csv_gz": hashlib.sha256(dati).hexdigest(),
        "eventi": len(eventi),
        "configurazione": cfg.model_dump(mode="json"),
        "conteggi": [asdict(c) for c in tutti],
        "fuori_dai_comuni": lettura.fuori_dai_comuni,
        "provenienza": provenienza.provenienza(),
    }
    if filtri.active:
        # Solo con un filtro acceso: spenti, il manifest resta quello di prima.
        manifest["filtri_verita"] = filtri.as_dict()
    correzioni = corretto.summary(lettura.invalid_corrections)
    if correzioni is not None:
        # Solo con il registro delle correzioni (#884) non vuoto, come i filtri.
        manifest["corrections"] = correzioni
        if correzioni["corrections_orphaned"] or correzioni["corrections_invalid"]:
            manifest["da_rivedere"] = (
                "correzioni del catalogo orfane o illeggibili: vedi `corrections`"
            )
            log.warning(
                "catalogo_verita.correzioni_da_rivedere",
                orfane=correzioni["corrections_orphaned"],
                illeggibili=correzioni["corrections_invalid"],
            )
    (REPORTS_DIR / f"{base}.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    if osservazioni is not None:
        # Le stesse segnalazioni da cui è uscito il catalogo: con il filtro
        # d'indipendenza le righe tenute possono essere altre.
        usate = (
            independent_reports(lettura.segnalazioni, cfg, truth_quality(), lettura.corrections)
            if filtri.independent_only
            else lettura.segnalazioni
        )
        scrivi_qualita_eo(usate, eventi, cfg, osservazioni, base=base, firma=firma)
    report = provenienza.scrivi_report(
        REPORTS_DIR / f"catalogo_verita_{datetime.now(UTC).date()}.md",
        corpo_report(tutti, cfg, firma=firma, fuori=lettura.fuori_dai_comuni),
    )
    for c in tutti:
        log.info(
            "catalogo_verita.pericolo",
            hazard=c.hazard.value,
            eventi=c.eventi,
            doppioni=c.doppioni_tolti,
            episodi=c.episodi,
        )
    log.info("catalogo_verita.done", report=str(report), impronta=firma, eventi=len(eventi))
    return 0


__all__ = ["corpo_report", "csv_gz", "leggi_csv_gz", "run"]
