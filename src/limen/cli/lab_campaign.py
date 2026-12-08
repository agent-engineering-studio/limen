"""``limen lab campaign`` — le campagne a più fedeltà del laboratorio (#876).

- ``start --hazard H [--strategy halving|random]``: costruisce candidati e
  scala da ``config/lab_campaigns.yaml`` e mette in coda il primo gradino.
  Dal worker: il ruolo ``limen_lab`` fa avanzare le campagne, non le crea.
  ``random`` è la ricerca standard allo stesso budget: candidati a caso,
  tutti sul gradino pieno. Il confronto fra le due è ``list``.
- ``list`` / ``show ID`` / ``cancel ID`` (le corse ancora in coda della
  campagna vengono annullate).

Il laboratorio fa avanzare le campagne a fine di ogni corsa
(:func:`advance_all`): legge le corse finite di un gradino, le riporta alla
politica con il loro costo vero e mette in coda il gradino dopo. Niente
LLM, niente soglie cambiate: una campagna misura e basta. A decidere resta
l'operatore (``lab decide``, ``lab params``).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any, cast

import asyncpg
from limen_ml import fidelity as fi

from limen.core import lab_broker
from limen.core import lab_campaign as lc
from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.data.repos import esperimenti_repo, lab_holdout_repo
from limen.data.repos import lab_campaigns_repo as repo

log = get_logger(__name__)

#: Gli stati di una corsa che chiudono una valutazione.
_TERMINAL = {"finito", "fallito", "annullato"}


async def _sealed_from(hazard: str) -> date | None:
    return next(
        (h.starts_on for h in await lab_holdout_repo.open_holdouts() if h.hazard_type == hazard),
        None,
    )


async def start(hazard: str, strategy: lc.Strategy, *, actor: str) -> int:
    """La campagna nuova, con il primo gradino in coda; solleva se non può partire."""
    c = lc.campaign_for(hazard)
    ladder = lc.ladder(
        c,
        calibration=lc.calibration_period(hazard),
        sealed_from=await _sealed_from(hazard),
        strategy=strategy,
    )
    cands = lc.candidates(c)
    sh = fi.SuccessiveHalving(
        ladder,
        tuple(cands),
        c.budget_hours,
        c.seed,
        c.eta,
        "maximize",
        c.aggregate,
    )
    campaign_id = await repo.create(
        hazard=hazard,
        command=c.command,
        knob=c.knob,
        strategy=strategy,
        config_sha256=lc.config_sha256(),
        ladder=lc.ladder_to_dict(ladder),
        candidates=cands,
        state=sh.state(),
        created_by=actor,
    )
    log.info(
        "lab.campaign.start",
        campaign=campaign_id,
        hazard=hazard,
        strategy=strategy,
        planned=sh.planned(),
        budget_hours=c.budget_hours,
    )
    await advance(campaign_id)
    return campaign_id


def _measurement(
    c: lc.Campaign, fidelity: fi.Fidelity, runs: Sequence[repo.CampaignRun]
) -> tuple[dict[str, float | None] | None, float, str | None] | None:
    """Valori, costo vero e motivo di una valutazione; ``None`` se manca ancora una corsa."""
    by_subset = {r.subset: r for r in runs}
    if set(by_subset) != set(fidelity.subsets):
        return None
    if any(r.stato not in _TERMINAL for r in runs):
        return None
    # Anche una corsa fallita ha consumato il suo tempo; una annullata in
    # coda non è mai partita e non costa niente.
    cost = sum(
        lc.run_hours(r.seconds, lc.subset_of(c, r.subset).cost_hours)
        if r.stato == "finito"
        else (r.seconds or 0.0) / 3600
        for r in runs
    )
    bad = [r for r in runs if r.stato != "finito"]
    if bad:
        return None, cost, "; ".join(f"corsa {r.experiment_id} {r.stato}" for r in bad)
    return {r.subset: lc.subset_value(r.metriche, c.metric) for r in runs}, cost, None


async def advance(campaign_id: int, *, today: date | None = None) -> None:
    """Riporta le valutazioni finite e mette in coda quelle dovute, in una transazione."""
    day = today or datetime.now(UTC).date()
    async with acquire() as conn, conn.transaction():
        row = await repo.get(campaign_id, conn, lock=True)
        if row is None or row.status != "running":
            return
        if row.config_sha256 != lc.config_sha256():
            # Metrica, costi o sottoinsiemi possono essere cambiati: la
            # campagna non mescola due configurazioni. L'operatore la ferma.
            log.error("lab.campaign.config_changed", campaign=campaign_id)
            return
        c = lc.campaign_for(row.hazard)
        ladder = lc.ladder_from_dict(row.ladder)
        sh = fi.SuccessiveHalving.resume(ladder, row.state)
        # Lo stesso lock del programma: fra il controllo dell'identità e
        # l'inserimento nessun altro mette in coda la stessa misura (#871).
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('limen-lab-programma'))")
        sealed = await _sealed_from(row.hazard)
        policy = lab_broker.policy()
        progressed = True
        while progressed and not sh.done:
            progressed = False
            runs = await repo.runs(campaign_id, conn)
            for req in sh.requests():
                fidelity = ladder.rungs[ladder.index(req.fidelity)]
                mine = [
                    r for r in runs if r.candidate == req.candidate and r.fidelity == req.fidelity
                ]
                if not mine:
                    refused = await _enqueue(
                        conn, row, c, req, fidelity, today=day, sealed=sealed, p=policy
                    )
                    if refused:
                        sh.report(req.candidate, req.fidelity, None, cost=0.0, reason=refused)
                    # Rilegge i legami: le corse riusate e già finite si
                    # riportano subito, senza aspettare un'altra corsa.
                    progressed = True
                    break
                got = _measurement(c, fidelity, mine)
                if got is None:
                    continue
                values, cost, reason = got
                sh.report(req.candidate, req.fidelity, values, cost=cost, reason=reason)
                progressed = True
                break
        selected = sh.selected()
        await repo.save(
            conn,
            campaign_id,
            state=sh.state(),
            status="done" if sh.done else "running",
            selected=None if selected is None else selected[0],
            selected_on=None if selected is None else selected[1].name,
            spent_hours=sh.spent,
        )
    if sh.done:
        log.info(
            "lab.campaign.done",
            campaign=campaign_id,
            selected=None if selected is None else selected[0],
            on=None if selected is None else selected[1].name,
            spent_hours=round(sh.spent, 2),
        )


async def _enqueue(
    conn: Any,
    row: repo.CampaignRow,
    c: lc.Campaign,
    req: fi.Request,
    fidelity: fi.Fidelity,
    *,
    today: date,
    sealed: date | None,
    p: lab_broker.PlannerPolicy,
) -> str | None:
    """Le corse di una valutazione, o il motivo per cui il broker le rifiuta tutte."""
    value = row.candidates[req.candidate]
    brokered: list[tuple[str, lab_broker.BrokeredRun]] = []
    for subset, er in lc.requests_for(c, row.hazard, value, fidelity, p).items():
        run, reasons = lab_broker.broker(er, today=today, sealed_from=sealed, p=p)
        if run is None:
            return f"{subset}: " + "; ".join(reasons)
        brokered.append((subset, run))
    for subset, run in brokered:
        await repo.enqueue(
            conn,
            row.id,
            candidate=req.candidate,
            fidelity=req.fidelity,
            subset=subset,
            identita=run.identita,
            nuova=esperimenti_repo.Nuova(
                nome=(
                    f"campagna {row.id} · {row.strategy} · {req.fidelity} · "
                    f"{c.knob.removeprefix('LIMEN_')}={req.candidate} · {subset}"
                ),
                hazard=run.hazard,
                comando=run.comando,
                parametri=run.parametri,
                descrizione=(
                    f"Campagna {row.id} ({row.strategy}, #876): candidato {req.candidate}, "
                    f"gradino {req.fidelity}, priorità {req.priority}."
                ),
                priorita=p.priority,
            ),
        )
    return None


async def advance_all() -> None:
    """Fa avanzare ogni campagna in corso. Non solleva: il runner continua."""
    try:
        ids = await repo.running_ids()
    except Exception:
        log.exception("lab.campaign.list_failed")
        return
    for campaign_id in ids:
        try:
            await advance(campaign_id)
        except Exception:
            log.exception("lab.campaign.advance_failed", campaign=campaign_id)


def _score(row: repo.CampaignRow) -> float | None:
    """Il punteggio del vincitore sul gradino dove ha vinto (recall, sul sottoinsieme peggiore)."""
    if row.selected is None or row.selected_on is None:
        return None
    sh = fi.SuccessiveHalving.resume(lc.ladder_from_dict(row.ladder), row.state)
    return sh.scores(row.selected_on).get(row.selected)


def _line(row: repo.CampaignRow) -> str:
    budget = row.state.get("budget")
    score = _score(row)
    won = "—" if row.selected is None else f"{row.selected} su {row.selected_on}"
    return (
        f"{row.id:>4}  {row.hazard:<9} {row.strategy:<8} {row.status:<9} "
        f"{row.spent_hours:6.1f}/{budget} h  vincitore {won}"
        f"{'' if score is None else f' (recall {score:.1%})'}\n"
    )


def _show(
    row: repo.CampaignRow, stops: Mapping[str, fi.Stop], runs: Sequence[repo.CampaignRun]
) -> str:
    # Il budget della politica paga anche le corse riusate (costo di misura);
    # le ore di laboratorio contano solo quelle che la campagna ha fatto girare.
    lab_hours = sum((r.seconds or 0.0) for r in runs if not r.reused) / 3600
    lines = [
        _line(row).rstrip(),
        f"manopola {row.knob}; corse {len(runs)} ({sum(r.reused for r in runs)} riusate), "
        f"{lab_hours:.1f} h di laboratorio",
        f"scala {json.dumps(row.ladder)}",
    ]
    for cand, stop in sorted(stops.items(), key=lambda kv: row.candidates[kv[0]]):
        detail = f" ({stop.detail})" if stop.detail else ""
        lines.append(f"  {cand:>6}  {stop.reason:<16} {stop.fidelity or '—'}{detail}")
    return "\n".join(lines) + "\n"


async def run(args: Any) -> int:
    from limen.data.db import close_pool, init_pool

    await init_pool()
    try:
        action = args.campaign_action
        if action == "start":
            try:
                cid = await start(
                    args.hazard, cast("lc.Strategy", args.strategy), actor=f"operatore: {args.note}"
                )
            except (ValueError, fi.HoldoutExposedError) as exc:
                log.error("lab.campaign.refused", reason=str(exc))
                return 1
            except asyncpg.UniqueViolationError:
                log.error("lab.campaign.refused", reason="già in corso per pericolo e strategia")
                return 1
            except asyncpg.InsufficientPrivilegeError:
                log.error("lab.campaign.refused", reason="si avvia dal worker, non da limen-lab")
                return 1
            row = await repo.get(cid)
            assert row is not None
            sys.stdout.write(_line(row))
            return 0
        if action == "list":
            rows = await repo.listing()
            sys.stdout.write("".join(_line(r) for r in rows) or "Nessuna campagna.\n")
            return 0
        if action == "show":
            row = await repo.get(args.id)
            if row is None:
                sys.stdout.write("Campagna inesistente.\n")
                return 1
            sh = fi.SuccessiveHalving.resume(lc.ladder_from_dict(row.ladder), row.state)
            async with acquire() as conn:
                runs = await repo.runs(row.id, conn)
            sys.stdout.write(_show(row, sh.stops(), runs))
            return 0
        if action == "cancel":
            cancelled = await repo.cancel(args.id)
            sys.stdout.write(f"Fermata; corse annullate in coda: {cancelled or 'nessuna'}.\n")
            return 0
        return 2
    finally:
        await close_pool()


def add_parser(lab_actions: Any) -> None:
    camp = lab_actions.add_parser(
        "campaign", help="campagne a più fedeltà su una manopola del planner (#876)"
    )
    actions = camp.add_subparsers(dest="campaign_action", required=True)
    st = actions.add_parser("start", help="crea la campagna e mette in coda il primo gradino")
    st.add_argument("--hazard", required=True, choices=["landslide", "flood", "wildfire"])
    st.add_argument("--strategy", choices=["halving", "random"], default="halving")
    st.add_argument("--note", required=True, help="chi la avvia e perché")
    actions.add_parser("list", help="le campagne, con spesa e vincitore: il confronto")
    sh = actions.add_parser("show", help="perché ogni candidato si è fermato")
    sh.add_argument("id", type=int)
    cn = actions.add_parser("cancel", help="ferma la campagna e annulla le sue corse in coda")
    cn.add_argument("id", type=int)


__all__ = ["add_parser", "advance", "advance_all", "run", "start"]
