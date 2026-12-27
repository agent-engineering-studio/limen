"""``limen checks`` — i controlli sulle previsioni: che cosa aspettano, a che punto sono (#1048).

``limen fact-check-done`` e ``limen event-review`` lasciano le due tracce che i
controlli leggono: la verifica delle notizie di un giorno, anche senza eventi, e la
rilettura delle fonti di un evento per il collaudo.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from limen.data.db import lifespan_pool
from limen.data.repos import comune_alerts_repo, forecast_checks_repo, verifiche_eventi_repo

STATES = {
    "waiting": "in attesa",
    "mature": "maturo",
    "running": "in corso",
    "passed": "superato",
    "failed": "non superato",
    "inconclusive": "casi insufficienti",
    "unknown": "non so",
}


def line(c: dict[str, Any]) -> str:
    counts = ", ".join(
        f"{p['fact']} {'?' if p['value'] is None else p['value']}/{p['needed']}"
        for p in c["progress"]
        if p["fact"] != "always"
    )
    ask = " · serve una decisione" if c["needs_decision"] else ""
    if c["reason"]:
        ask += f" · {c['reason']['it']}"
    if (last := c["last_run"]) is not None:
        ask += f" · ultimo rapporto: corsa {last['id']}"
        ask += f" del {last['finished_at'][:10]}" if last["finished_at"] else ""
        ask += f", {last['outcome']}" if last["outcome"] else ""
    if c["next_due"]:
        ask += f" · prossima corsa: {c['next_due'][:10]}"
    return f"{STATES[c['state']]:<20} {c['title']['it']}{f' ({counts})' if counts else ''}{ask}"


def changes(before: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """Pure: i controlli il cui stato è cambiato rispetto alla lettura salvata."""
    old = {c["id"]: c for c in before.get("checks", [])}
    out = []
    for c in now["checks"]:
        was = old.get(c["id"])
        if was is None:
            out.append(f"nuovo: {line(c)}")
        elif (was["state"], was["needs_decision"]) != (c["state"], c["needs_decision"]):
            out.append(f"da «{STATES[was['state']]}» a {line(c)}")
    return out


def baseline(before: dict[str, Any], now: dict[str, Any]) -> dict[str, Any]:
    """Pure: che cosa salvare. Di un controllo illeggibile resta la lettura di prima, o
    domani sembrerebbe un cambiamento."""
    old = {c["id"]: c for c in before.get("checks", [])}
    kept = (old.get(c["id"]) if c["state"] == "unknown" else c for c in now["checks"])
    return {**now, "checks": [c for c in kept if c is not None]}


def still_waiting(now: dict[str, Any]) -> list[str]:
    """Pure: i controlli maturi che il laboratorio non ha ancora fatto (fermo, in pausa o rotto)."""
    return [
        f"maturo, aspetta il laboratorio: {line(c)}"
        for c in now["checks"]
        if c["every"]
        and c["state"] in ("mature", "inconclusive")
        # Fermo anche dopo una corsa riuscita: il periodo è già cominciato e non è in coda.
        and (
            c["newest_run_state"] != "finito"
            or (c["next_due"] is not None and c["next_due"] <= now["generated_at"])
        )
    ]


async def run(*, as_json: bool, changes_since: Path | None) -> int:
    async with lifespan_pool():
        now = await forecast_checks_repo.statuses()
    if changes_since is not None:
        try:
            before = json.loads(changes_since.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            before = {}
        changes_since.write_text(
            json.dumps(baseline(before, now), ensure_ascii=False), encoding="utf-8"
        )
        rows = changes(before, now) or ["nessun controllo ha cambiato stato"]
        rows += still_waiting(now)
    elif as_json:
        rows = [json.dumps(now, ensure_ascii=False, indent=2)]
    else:
        rows = [line(c) for c in now["checks"]]
    sys.stdout.write("\n".join(rows) + "\n")
    return 0


async def fact_check_done(*, unattended: bool, events: int, searches: int) -> int:
    if searches < 1:
        # Senza ricerche riuscite il giorno non è verificato.
        sys.stderr.write("nessuna ricerca riuscita: il giorno non si segna\n")
        return 2
    day = comune_alerts_repo.rome_today()
    async with lifespan_pool():
        alone = await forecast_checks_repo.record_fact_check(
            day, unattended=unattended, events=events, searches=searches
        )
    sys.stdout.write(f"{day}: segnato, {'da solo' if alone else 'con interventi'}\n")
    return 0


async def event_review(slug: str, *, ok: bool, note: str) -> int:
    async with lifespan_pool():
        if not await verifiche_eventi_repo.esiste(slug):
            sys.stderr.write(f"evento non nel registro: {slug}\n")
            return 2
        await forecast_checks_repo.record_review(
            slug, comune_alerts_repo.rome_today(), ok=ok, note=note
        )
    return 0


__all__ = ["baseline", "changes", "event_review", "fact_check_done", "line", "run", "still_waiting"]
