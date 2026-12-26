"""``limen disagreements`` — perché Limen ha sbagliato, caso per caso (#1055, #1056).

Sola lettura. Parte dagli stessi eventi e dalle stesse zone-giorno di
``limen forecast-vs-bulletin`` e dà a ogni errore di Limen una causa con le regole di
``core/cause_disaccordi.py``. Scrive un riassunto e un CSV in ``LIMEN_REPORTS_DIR``.
"""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from limen.cli import forecast_vs_bulletin as confronto
from limen.cli import provenienza
from limen.core import cause_disaccordi as cd
from limen.core.logging import get_logger

log = get_logger(__name__)

_TIPI = ("evento mancato", "avviso senza evento", "evento non confrontabile")


def testo(errori: Sequence[cd.Errore], r: confronto.Raccolta) -> str:
    conta = Counter((e.causa, e.tipo) for e in errori)
    ignoti = sum(e.tipo == _TIPI[2] for e in errori)
    misurate = sum(z.limen is not None for z in r.zone)
    return "\n".join(
        [
            "# Perché Limen ha sbagliato",
            "",
            f"Giorni: **{r.dal} → {r.al}**. Errori: {len(errori) - ignoti}. "
            f"Eventi non confrontabili, a parte: {ignoti}.",
            "",
            f"Che cosa si è potuto guardare: {misurate} zone-giorno misurate su {len(r.zone)}; "
            f"giorni senza bollettino: {len(r.senza_bollettino)}, non letti per un guasto: "
            f"{len(r.non_letti)}. In quei giorni gli avvisi senza evento non si vedono, "
            "neanche per gli incendi.",
            "",
            "Le regole sono fissate prima di vedere i casi. Questa è una misura: niente cambia "
            "e niente parte da solo.",
            "",
            "| Causa | Eventi mancati | Avvisi senza evento | Eventi non confrontabili | Seguito |",
            "|---|---|---|---|---|",
            *(
                f"| {c} | {' | '.join(str(conta[c, t]) for t in _TIPI)} | {cd.SEGUITO[c]} |"
                for c in cd.Causa
            ),
            "",
            "## Limiti",
            "",
            "- La pioggia prevista e quella misurata non sono ancora raccolte per questo confronto:"
            " «meteo previsto sbagliato», «soglia o formula» ed «evento non registrato» restano a "
            "zero, e quei casi sono in «non si può dire».",
            "- Un avviso senza evento è una zona di allerta in un giorno, non un comune.",
            "- Più spesso una zona è in avviso, più «luogo o giorno sbagliato» può uscire a caso.",
            "- Il primo e l'ultimo giorno del periodo non vedono quello accanto, fuori periodo.",
            "- Una zona senza una misura completa non conta fra gli avvisi. Accanto a un evento "
            "mancato impedisce di escludere il luogo sbagliato: il caso è «non si può dire».",
            "- «Luogo sbagliato»: Limen avvisava un altro comune della stessa zona, o una zona "
            "confinante. Una zona ha decine di comuni: può voler dire anche molti chilometri.",
            "- Uno sbaglio di luogo o di giorno può contare due volte: come evento mancato e "
            "come avviso senza evento.",
            f"- Un evento può entrare nel registro fino a {confronto.GIORNI_DI_RACCOLTA} giorni "
            "dopo: più vicino a oggi, gli avvisi senza evento sono provvisori.",
        ]
    )


def scrivi(errori: Sequence[cd.Errore], r: confronto.Raccolta) -> tuple[Path, Path]:
    confronto.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    md = confronto.REPORTS_DIR / f"cause_disaccordi_{r.dal}_{r.al}.md"
    tabella = md.with_suffix(".csv")
    with tabella.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(("pericolo", "tipo", "giorno", "luogo", "slug", "causa", "seguito"))
        w.writerows(
            (e.hazard.value, e.tipo, e.giorno, e.luogo, e.slug, e.causa, e.seguito) for e in errori
        )
    return provenienza.scrivi_report(md, testo(errori, r)), tabella


async def run(dal: date | None, al: date | None) -> int:
    r = await confronto.raccogli(dal, al)
    if r is None:
        return 1
    errori = cd.errori(r.eventi, r.zone, cd.regole())
    md, tabella = scrivi(errori, r)
    log.info(
        "disagreements.done",
        report=str(md),
        casi=str(tabella),
        cause=dict(Counter(str(e.causa) for e in errori)),
    )
    return 0
