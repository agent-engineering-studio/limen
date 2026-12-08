"""``limen lab rivedi`` — la revisione scientifica di una misura finita (#877).

    limen lab rivedi 42                 # la revisione in Markdown, salvata sull'esperimento
    limen lab rivedi 3fa9c0d1 --json    # per impronta (≥ 8 cifre esadecimali), in JSON
    limen lab rivedi 42 --out reports/lab/revisioni   # anche i due file

La checklist è deterministica (``config/lab_review.yaml``, :mod:`limen.core.
lab_review`): ogni voce è ``pass``, ``fail`` o ``not_applicable`` con i
puntatori alle prove. La revisione si scrive in ``esperimenti.review`` e
``limen lab storia`` la mostra. ``limen lab decidi`` la rifà con la decisione
proposta e non registra una decisione con voci bloccanti fallite, salvo
``--force``.

Con ``LAB__REVIEW_LLM=true`` (spento di default) un LLM aggiunge un commento
in prosa: dal gateway, con il tetto mensile, sul ruolo ``Planner``; riceve la
sola revisione strutturata e non cambia nessuna voce né il verdetto. Se non
risponde, la revisione esce senza commento.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from limen.core import lab_review
from limen.core.lab_control import Esito
from limen.core.logging import get_logger

log = get_logger(__name__)

_HEX = frozenset("0123456789abcdef")


def parse_key(key: str) -> tuple[str, int | str]:
    """Pure: ``42`` è un id; un prefisso esadecimale di almeno 8 cifre un'impronta."""
    text = key.strip().lower().removeprefix("#")
    if text.isdigit() and len(text) < 8:
        return "id", int(text)
    if len(text) >= 8 and set(text) <= _HEX:
        return "fingerprint", text
    raise ValueError(f"né un id né un'impronta (almeno 8 cifre esadecimali): {key}")


async def critique(doc: dict[str, Any], client: Any) -> dict[str, Any]:
    """Il commento dell'LLM sulla revisione; a ogni guasto, la revisione com'era."""
    from limen_agents.llm.base import ChatMessage

    cl = lab_review.checklist()
    try:
        text = await client.chat(
            [
                ChatMessage(role="system", content=cl.llm.system),
                ChatMessage(role="user", content=lab_review.critique_payload(doc)),
            ],
            temperature=0.0,
            max_tokens=cl.llm.max_tokens,
        )
    except Exception as exc:  # fornitore, budget, rete: la revisione resta deterministica
        log.warning("lab.review.critique_error", error=f"{type(exc).__name__}: {exc}")
        return doc
    if not str(text).strip():
        return doc
    model = str(getattr(client, "effective_model", None) or getattr(client, "model", "") or "")
    return lab_review.with_critique(doc, str(text), model or None)


async def _maybe_critique(doc: dict[str, Any]) -> dict[str, Any]:
    from limen.config.settings import get_settings

    if not get_settings().lab.review_llm:
        return doc
    from limen.cli.lab_plan import refusal

    if motivo := await refusal():
        log.warning("lab.review.critique_refused", reason=motivo)
        return doc
    from limen.agents.llm_factory.resolver import resolve_llm_factory

    try:
        client = resolve_llm_factory().create("Planner")
    except Exception as exc:
        log.warning("lab.review.critique_error", error=f"{type(exc).__name__}: {exc}")
        return doc
    return await critique(doc, client)


async def build(experiment_id: int, *, decision: str | None = None) -> dict[str, Any] | None:
    """La revisione dell'esperimento, salvata; ``None`` se l'id non c'è.

    Solleva :class:`lab_review.NotReviewableError` se non è finito."""
    from limen.data.repos import esperimenti_repo as repo

    material = await repo.review_material(experiment_id)
    if material is None:
        return None
    doc = lab_review.review(material, decision=decision, now=datetime.now(UTC))
    await repo.save_review(experiment_id, doc)
    return doc


async def decide_esito(experiment_id: int, decision: str, note: str, *, force: bool) -> Esito:
    """La decisione umana: rivede con la decisione proposta, poi la registra o si ferma."""
    from limen.data.repos import esperimenti_repo as repo

    try:
        doc = await build(experiment_id, decision=decision)
    except lab_review.NotReviewableError:
        doc = None
    if doc is None:
        return Esito(1, "Non è un esperimento finito.")
    failing = [i for i in doc["items"] if i["status"] == "fail" and i["blocking"]]
    avviso = ""
    if failing:
        lines = "".join(f"  - {i['id']}: {i['note']}\n" for i in failing)
        avviso = f"La revisione ha voci bloccanti fallite:\n{lines}"
        if not force:
            return Esito(
                4, error=avviso + "Decisione non registrata: correggi la misura o usa --force.\n"
            )
        log.warning(
            "lab.decision.forced",
            esperimento=experiment_id,
            decisione=decision,
            bloccanti=[i["id"] for i in failing],
        )
    done = await repo.decidi(experiment_id, decision, note)
    if not done:
        return Esito(1, "Non è un esperimento finito.", avviso)
    return Esito(0, "Decisione registrata.", avviso)


async def decide(experiment_id: int, decision: str, note: str, *, force: bool) -> int:
    """``lab decidi``: come :func:`decide_esito`, scritto su stdout e stderr."""
    esito = await decide_esito(experiment_id, decision, note, force=force)
    if esito.error:
        sys.stderr.write(esito.error)
    if esito.message:
        sys.stdout.write(esito.message + "\n")
    return esito.code


async def run(args: Any) -> int:
    from limen.data.db import close_pool, init_pool
    from limen.data.repos import esperimenti_repo as repo

    try:
        kind, value = parse_key(args.chiave)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    await init_pool()
    try:
        experiment_id = (
            int(value) if kind == "id" else await repo.experiment_by_fingerprint(str(value))
        )
        if experiment_id is None:
            sys.stderr.write(f"nessun esperimento finito con l'impronta {value}\n")
            return 1
        try:
            doc = await build(experiment_id)
        except lab_review.NotReviewableError as exc:
            sys.stderr.write(f"{exc}\n")
            return 1
        if doc is None:
            sys.stderr.write(f"nessun esperimento {experiment_id}\n")
            return 1
        reviewed = await _maybe_critique(doc)
        if reviewed is not doc:
            await repo.save_review(experiment_id, reviewed)
    finally:
        await close_pool()
    text_json = json.dumps(reviewed, ensure_ascii=False, indent=2) + "\n"
    text_md = lab_review.to_markdown(reviewed)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / f"lab_review_{experiment_id}.json").write_text(text_json, encoding="utf-8")
        (out / f"lab_review_{experiment_id}.md").write_text(text_md, encoding="utf-8")
    sys.stdout.write(text_json if args.json else text_md)
    return 3 if reviewed["verdict"] == "blocking_failures" else 0


def add_parser(lab_actions: Any) -> None:
    rv = lab_actions.add_parser(
        "rivedi",
        help="revisione scientifica di una misura finita, con la checklist deterministica (#877)",
    )
    rv.add_argument("chiave", help="id dell'esperimento, o prefisso dell'impronta (≥ 8 cifre)")
    rv.add_argument("--json", action="store_true", help="la revisione in JSON, non in Markdown")
    rv.add_argument("--out", help="cartella dove scrivere anche il .json e il .md")


__all__ = ["add_parser", "build", "critique", "decide", "parse_key", "run"]
