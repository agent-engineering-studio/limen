"""Le azioni dell'operatore sul laboratorio, le stesse da terminale e da MCP (#884).

``limen lab add|annulla|riprova|decidi|params approve|params rollback|
pause|resume|correct-event`` e gli strumenti ``lab_*`` di ``limen-lab`` chiamano queste
funzioni: la logica è una, e ogni azione, riuscita o no, lascia una riga in
``lab_actions`` con chi l'ha fatta (``cli:<utente>`` o ``mcp``). Il pool del
database è già aperto da chi chiama.
"""

from __future__ import annotations

import getpass
from typing import Any

from limen.cli import lab as cli_lab
from limen.core import lab_control
from limen.core.command_names import canonical_arguments, canonical_command
from limen.core.lab import COMANDI, ParametriNonValidiError, valida
from limen.core.lab_control import Esito
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.repos import esperimenti_repo as repo

log = get_logger(__name__)

MCP_ACTOR = "mcp"


def cli_actor() -> str:
    try:
        utente = getpass.getuser()
    except (KeyError, OSError):
        utente = ""
    return f"cli:{utente or 'operator'}"


async def _registra(actor: str, action: str, target: str, esito: Esito, **detail: Any) -> Esito:
    await lab_control.record_action(actor, action, target, {**detail, "code": esito.code})
    return esito


async def aggiungi(
    *,
    nome: str,
    comando: str = "backtest",
    aoi: str | None = None,
    pericolo: str | None = None,
    issue: int | None = None,
    parametri: list[str] | None = None,
    argomenti: list[str] | None = None,
    descrizione: str = "",
    priorita: int = 0,
    dopo: list[str] | None = None,
    force: bool = False,
    actor: str,
) -> Esito:
    """Mette una misura in coda; con la stessa impronta già nel registro avvisa e non la mette."""
    comando = canonical_command(comando)
    argomenti = canonical_arguments(comando, argomenti or [])
    detail = {"comando": comando, "aoi": aoi, "pericolo": pericolo, "issue": issue, "force": force}
    try:
        if comando not in COMANDI:
            raise ParametriNonValidiError(f"comando non noto: {comando}")
        valori = cli_lab.leggi_parametri(parametri or [])
        variabile_aoi = COMANDI[comando].aoi
        if aoi and variabile_aoi is None:
            raise ParametriNonValidiError(f"{comando} non prende una regione")
        if aoi and variabile_aoi is not None:
            valori[variabile_aoi] = aoi
        valori = valida(comando, valori, argomenti or [])
    except ParametriNonValidiError as exc:
        return await _registra(actor, "lab_add", nome, Esito(2, error=f"{exc}"), **detail)
    if dopo:
        noti = {n for n, _ in await repo.stati_dei_nomi(list(dopo))}
        ignoti = sorted(set(dopo) - noti)
        if ignoti:
            esito = Esito(2, error=f"--after: corse non nel registro: {', '.join(ignoti)}")
            return await _registra(actor, "lab_add", nome, esito, **detail)
    nuova = repo.Nuova(
        nome=nome,
        hazard=pericolo,
        comando=comando,
        parametri=valori,
        argomenti=argomenti or [],
        issue=issue,
        descrizione=descrizione,
        priorita=priorita,
        dipende_da=dopo or [],
    )
    nuovo, avviso = await cli_lab.aggiungi_se_nuova(nuova, force=force)
    if nuovo is None:
        esito = Esito(3, error=avviso or "")
    else:
        esito = Esito(0, f"In coda: esperimento {nuovo}.", avviso or "")
    return await _registra(actor, "lab_add", nome, esito, esperimento=nuovo, **detail)


async def annulla(esperimento_id: int, actor: str) -> Esito:
    fatto = await repo.annulla(esperimento_id)
    esito = Esito(0, "Annullato.") if fatto else Esito(1, "Non è in coda: niente da annullare.")
    return await _registra(actor, "lab_cancel", str(esperimento_id), esito)


async def riprova(esperimento_id: int, actor: str) -> Esito:
    fatto = await repo.riprova(esperimento_id)
    esito = Esito(0, "Di nuovo in coda.") if fatto else Esito(1, "Non è fallito né annullato.")
    return await _registra(actor, "lab_retry", str(esperimento_id), esito)


async def decidi(
    esperimento_id: int,
    decisione: str,
    nota: str,
    *,
    force: bool = False,
    actor: str,
    only_if_undecided: bool = False,
) -> Esito:
    from limen.cli import lab_review

    if decisione not in repo.DECISIONI:
        esito = Esito(2, error=f"decisione non nota: {decisione}")
        return await _registra(actor, "lab_decide", str(esperimento_id), esito)
    esito = await lab_review.decide_esito(
        esperimento_id, decisione, nota, force=force, only_if_undecided=only_if_undecided
    )
    return await _registra(
        actor, "lab_decide", str(esperimento_id), esito, decisione=decisione, nota=nota, force=force
    )


async def params_approve(version_id: int, note: str, actor: str) -> Esito:
    from limen.cli import lab_params

    esito = await lab_params.approve(version_id, note, actor)
    return await _registra(actor, "lab_params_approve", str(version_id), esito, nota=note)


async def params_rollback(hazard: str, reason: str, actor: str) -> Esito:
    from limen.cli import lab_params

    if hazard not in {h.value for h in HazardType}:
        esito = Esito(2, error=f"pericolo non noto: {hazard}")
        return await _registra(actor, "lab_params_rollback", hazard, esito, motivo=reason)
    esito = await lab_params.rollback(hazard, reason, actor)
    return await _registra(actor, "lab_params_rollback", hazard, esito, motivo=reason)


#: Le misure che leggono il catalogo della verità, e quindi le correzioni.
CATALOGUE_MEASURES = (
    "truth-catalog, benchmark, tune-alert-rule, prospective-shadow, active-health, "
    "eo-quality-report, truth-audit, analogs, verifications-report, failure-report, "
    "measure-radar"
)


async def correct_event(
    event_id: str,
    field: str,
    value: Any,
    reason: str,
    actor: str,
    *,
    hazard: str | None = None,
) -> Esito:
    """Corregge un fatto del catalogo della verità (#884): registro in ``event_corrections``.

    Le fonti restano intatte. Vedono la correzione le misure sul catalogo
    (:data:`CATALOGUE_MEASURES`) e i backtest: frane con data, comune e
    doppione; alluvione e incendio con la sola data, sui poligoni EMS e dei
    catasti regionali (un poligono è una misura, resta dov'è). I perimetri EFFIS
    del backtest incendio sono un altro strato e non la vedono.
    Un rifiuto della validazione (campo, valore, evento, pericolo) è ``Esito(2)``."""
    from limen.core.event_corrections import CorrectionRejectedError, as_field
    from limen.data.repos import event_corrections_repo

    detail = {"field": field, "value": value, "reason": reason, "hazard": hazard}
    try:
        if hazard is not None and hazard not in {h.value for h in HazardType}:
            raise CorrectionRejectedError(f"pericolo non noto: {hazard}")
        await event_corrections_repo.correct_event(
            event_id,
            as_field(field),
            value,
            reason,
            actor,
            hazard=HazardType(hazard) if hazard is not None else None,
        )
    except CorrectionRejectedError as exc:
        return await _registra(
            actor, "lab_correct_event", event_id, Esito(2, error=f"{exc}"), **detail
        )
    esito = Esito(
        0,
        f"Corretto {field} di {event_id}. La vedono le misure sul catalogo"
        f" ({CATALOGUE_MEASURES}) e i backtest; sui poligoni solo la data: EMS in"
        " backtest-flood, catasti in backtest-wildfire (verità catasti o tutte), EFFIS no.",
    )
    return await _registra(actor, "lab_correct_event", event_id, esito, **detail)


async def pausa(actor: str, nota: str = "") -> Esito:
    esito = Esito(0, "In pausa: nessuna corsa nuova, né il planner. Quella in corso finisce.")
    await lab_control.set_paused(
        True, actor, action=("lab_pause", "lab", {"code": 0, "nota": nota})
    )
    return esito


async def riprendi(actor: str, nota: str = "") -> Esito:
    await lab_control.set_paused(
        False, actor, action=("lab_resume", "lab", {"code": 0, "nota": nota})
    )
    return Esito(0, "Ripreso.")


__all__ = [
    "CATALOGUE_MEASURES",
    "MCP_ACTOR",
    "aggiungi",
    "annulla",
    "cli_actor",
    "correct_event",
    "decidi",
    "params_approve",
    "params_rollback",
    "pausa",
    "riprendi",
    "riprova",
]
