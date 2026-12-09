"""Il registro della ricerca nel libro, dai record del laboratorio (#881).

``limen lab book`` legge il registro ``esperimenti`` e scrive un'appendice
del libro: un indice delle misure (quali issue hanno una decisione GO/NO-GO,
quali sono ancora aperte) e una pagina per issue con ogni esperimento deciso —
ipotesi, comando e parametri, impronta, commit e istantanea dei dati, metriche
con frequenza di base e intervalli, decisione e nota, link al report
archiviato in ``docs/misure``.

Tutto qui è puro e deterministico: gli stessi record danno gli stessi byte,
perché la pagina è versionata e un diff deve dire che è cambiato il registro,
non l'ora in cui è stata rigenerata. Niente qui calcola una metrica: si
riportano i numeri che la misura ha scritto, e un dato che manca si dice.

La sintesi in prosa (opzionale, ``LAB__BOOK_SUMMARY``) arriva da fuori già
scritta; :func:`summary_is_grounded` la scarta se porta un numero che la
pagina non contiene.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from limen.core.lab import IssueLab

#: Il repository, per i link ai report e alle issue: ``docs/misure`` sta
#: fuori da ``docs_dir`` del libro, e un link relativo romperebbe la build.
REPO_URL = "https://github.com/agent-engineering-studio/limen"
MISURE_URL = f"{REPO_URL}/blob/main/docs/misure"

#: La cartella del registro dentro ``docs/book`` e il titolo nel nav.
CARTELLA = "registro"
TITOLO = "F. Registro della ricerca"
INIZIO_NAV = "# registro-della-ricerca: inizio (scritto da `limen lab book`, non a mano)"
FINE_NAV = "# registro-della-ricerca: fine"

#: Oltre queste righe la tabella delle metriche si tronca, e lo dice: un
#: failure-report porta centinaia di gruppi, e la pagina resta un registro.
MAX_RIGHE_METRICHE = 60

_BASE_RATE = ("base_rate", "frequenza_base", "tasso_base", "frequenza_di_base")
_INTERVALLO = frozenset({"stima", "basso", "alto"})
_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")


@dataclass(frozen=True, slots=True)
class Attempt:
    number: int
    state: str
    commit: str | None
    fingerprint: str | None


@dataclass(frozen=True, slots=True)
class Run:
    """Un esperimento del registro, nella forma che il libro legge."""

    id: int
    name: str
    command: str
    state: str
    description: str = ""
    issue: int | None = None
    hazard: str | None = None
    parameters: Mapping[str, str] = field(default_factory=dict)
    arguments: tuple[str, ...] = ()
    fingerprint: str | None = None
    fingerprint_inputs: Mapping[str, Any] | None = None
    provenance: Mapping[str, Any] | None = None
    metrics: Mapping[str, Any] | None = None
    decision: str | None = None
    decision_note: str | None = None
    decided_at: str | None = None
    attempts: tuple[Attempt, ...] = ()

    @classmethod
    def from_record(cls, r: Mapping[str, Any]) -> Run:
        """Da un record di :func:`limen.data.repos.esperimenti_repo.book_history`."""
        return cls(
            id=int(r["id"]),
            name=str(r["name"]),
            command=str(r["command"]),
            state=str(r["state"]),
            description=str(r.get("description") or ""),
            issue=r.get("issue"),
            hazard=r.get("hazard"),
            parameters=dict(r.get("parameters") or {}),
            arguments=tuple(r.get("arguments") or ()),
            fingerprint=r.get("fingerprint"),
            fingerprint_inputs=r.get("fingerprint_inputs"),
            provenance=r.get("provenance"),
            metrics=r.get("metrics"),
            decision=r.get("decision"),
            decision_note=r.get("decision_note"),
            decided_at=r.get("decided_at"),
            attempts=tuple(
                Attempt(
                    number=int(a["attempt"]),
                    state=str(a["state"]),
                    commit=a.get("commit"),
                    fingerprint=a.get("fingerprint"),
                )
                for a in r.get("attempts") or ()
            ),
        )

    def last_attempt(self) -> Attempt | None:
        return max(self.attempts, key=lambda a: a.number, default=None)


@dataclass(frozen=True, slots=True)
class ArchivedReport:
    """Un report in ``docs/misure`` con la sua provenienza (``limen archive-report``)."""

    name: str
    generated: str
    commit: str | None
    report: str | None = None


def match_report(run: Run, archive: Sequence[ArchivedReport]) -> ArchivedReport | None:
    """Il report archiviato che viene da questa corsa: stessa provenienza.

    La provenienza della corsa e quella del file archiviato sono lo stesso
    JSON scritto dal comando: coincidono istante e commit. Il nome del file
    non basta, perché le varianti si archiviano con un suffisso."""
    prov = run.provenance or {}
    generato, commit = prov.get("generato"), prov.get("commit")
    if not generato:
        return None
    trovati = [a for a in archive if a.generated == generato and a.commit == commit]
    return min(trovati, key=lambda a: a.name) if trovati else None


# --- formattazione -------------------------------------------------------------------------


def _cella(testo: str) -> str:
    return " ".join(testo.split()).replace("|", "\\|")


def _numero(x: Any) -> str:
    if isinstance(x, bool) or x is None:
        return {True: "sì", False: "no", None: "—"}[x]
    if isinstance(x, int):
        return str(x)
    if isinstance(x, float):
        return "—" if not math.isfinite(x) else f"{x:.4g}"
    return _cella(str(x))


def _intervallo(d: Mapping[str, Any]) -> str:
    stima, basso, alto = (_numero(d.get(k)) for k in ("stima", "basso", "alto"))
    return f"{stima} [{basso}; {alto}]"


def _foglie(x: Any, percorso: str) -> list[tuple[str, str, str]]:
    """(percorso, valore, tipo): tipo è ``intervallo``, ``base`` o ``""``."""
    if isinstance(x, Mapping):
        if set(x) == _INTERVALLO:
            return [(percorso, _intervallo(x), "intervallo")]
        out: list[tuple[str, str, str]] = []
        for k in sorted(x, key=str):
            out.extend(_foglie(x[k], f"{percorso}.{k}" if percorso else str(k)))
        return out
    if isinstance(x, (list, tuple)):
        if all(not isinstance(v, (Mapping, list, tuple)) for v in x):
            return [(percorso, ", ".join(_numero(v) for v in x) or "—", "")]
        out = []
        for i, v in enumerate(x):
            out.extend(_foglie(v, f"{percorso}[{i}]"))
        return out
    chiave = percorso.rsplit(".", 1)[-1].lower()
    tipo = "base" if any(b in chiave for b in _BASE_RATE) else ""
    return [(percorso, _numero(x), tipo)]


def metric_rows(metrics: Mapping[str, Any] | None) -> list[tuple[str, str, str]]:
    """Pure: le metriche in righe ordinate (percorso, valore, tipo)."""
    return _foglie(metrics, "") if metrics else []


def _commit(run: Run) -> str | None:
    codice = (run.fingerprint_inputs or {}).get("code") or {}
    if codice.get("commit"):
        return str(codice["commit"])
    ultimo = run.last_attempt()
    if ultimo is not None and ultimo.commit:
        return ultimo.commit
    commit = (run.provenance or {}).get("commit")
    return str(commit) if commit else None


def _impronta(run: Run) -> str | None:
    if run.fingerprint:
        return run.fingerprint
    ultimo = run.last_attempt()
    return ultimo.fingerprint if ultimo is not None else None


def _motori(run: Run) -> list[str]:
    motori = (run.fingerprint_inputs or {}).get("engine") or {}
    if motori:
        return [
            f"`{h}`: `{(m or {}).get('model_version') or 'ignota'}`"
            for h, m in sorted(motori.items())
        ]
    versioni = (run.provenance or {}).get("versioni") or {}
    return [f"`{h}`: `{v}`" for h, v in sorted(versioni.items())]


def _comando(run: Run) -> str:
    return " ".join(["limen", run.command, *run.arguments])


def _sezione_esperimento(run: Run, archive: Sequence[ArchivedReport]) -> list[str]:
    righe = [f"## Esperimento {run.id} · {_cella(run.name)}", ""]
    decisione = run.decision or "nessuna"
    data = f" il {run.decided_at[:10]}" if run.decided_at else ""
    righe += [f"**Decisione: {decisione}**{data}.", ""]
    if run.decision_note:
        righe += ["> " + line for line in run.decision_note.strip().splitlines()] + [""]
    else:
        righe += ["*Nessuna nota alla decisione.*", ""]

    righe += ["### Ipotesi", ""]
    righe.append(
        _cella(run.description) if run.description else "*Nessuna descrizione registrata.*"
    )
    righe += ["", "### Comando e parametri", "", "```text", _comando(run)]
    righe += [f"{k}={v}" for k, v in sorted(run.parameters.items())]
    righe += ["```", ""]
    if run.hazard:
        righe += [f"Pericolo: `{run.hazard}`.", ""]

    righe += ["### Provenienza", ""]
    impronta, commit = _impronta(run), _commit(run)
    righe.append(
        f"- Impronta: `{impronta}`"
        if impronta
        else "- Impronta: *non registrata (corsa precedente alla #871)*"
    )
    righe.append(f"- Commit: `{commit}`" if commit else "- Commit: *ignoto*")
    motori = _motori(run)
    righe.append("- Motori: " + ", ".join(motori) if motori else "- Motori: *non registrati*")
    dati = (run.fingerprint_inputs or {}).get("data")
    if dati is None:
        righe.append("- Istantanea dei dati: *non registrata*")
    else:
        catalogo = dati.get("catalogue")
        righe.append(
            f"- Catalogo della verità: `{catalogo}`"
            if catalogo
            else "- Catalogo della verità: *non letto*"
        )
        versioni = dati.get("dataset_versions")
        if versioni is None:
            righe.append("- Versioni dei dataset: *registro non letto*")
        else:
            righe.append(f"- Versioni dei dataset: {len(versioni)}")
        ingressi = dati.get("inputs") or []
        if ingressi:
            righe.append(f"- Ingressi dai prerequisiti (sha256): {len(ingressi)}")
        if versioni:
            righe += ["", '??? note "Versioni dei dataset"', ""]
            righe += [f"    - `{k}`: `{v}`" for k, v in sorted(versioni.items())]
        if ingressi:
            righe += ["", '??? note "Ingressi dai prerequisiti"', ""]
            righe += [f"    - `{s}`" for s in sorted(ingressi)]
    archiviato = match_report(run, archive)
    righe.append("")
    if archiviato is not None:
        righe.append(f"Report archiviato: [{archiviato.name}]({MISURE_URL}/{archiviato.name}).")
    else:
        righe.append("Report archiviato: *non in `docs/misure` (`limen archive-report`)*.")

    righe += ["", "### Metriche", ""]
    metriche = metric_rows(run.metrics)
    if not metriche:
        righe += ["*La corsa non ha scritto metriche: i numeri sono solo nel report.*", ""]
        return righe
    basi = [r for r in metriche if r[2] == "base"]
    intervalli = [r for r in metriche if r[2] == "intervallo"]
    righe.append(
        "Frequenza di base: " + "; ".join(f"`{p}` = {v}" for p, v, _ in basi) + "."
        if basi
        else "Frequenza di base: *non riportata dalla misura*."
    )
    righe.append(
        f"Intervalli: {len(intervalli)}, scritti come stima [basso; alto]."
        if intervalli
        else "Intervalli: *nessuno riportato dalla misura*."
    )
    righe += ["", "| metrica | valore |", "|---|---|"]
    for percorso, valore, _ in metriche[:MAX_RIGHE_METRICHE]:
        righe.append(f"| `{_cella(percorso)}` | {valore} |")
    if len(metriche) > MAX_RIGHE_METRICHE:
        resto = len(metriche) - MAX_RIGHE_METRICHE
        righe += ["", f"*Altre {resto} righe nelle metriche della corsa, non riportate qui.*"]
    righe.append("")
    return righe


# --- pagine --------------------------------------------------------------------------------


def page_name(issue: int | None) -> str:
    return f"issue-{issue}.md" if issue is not None else "senza-issue.md"


def _titoli(program: Sequence[IssueLab]) -> dict[int, str]:
    return {i.numero: i.titolo for i in program}


def _titolo_pagina(issue: int | None, titoli: Mapping[int, str]) -> str:
    if issue is None:
        return "Esperimenti senza issue"
    return f"#{issue} · {titoli[issue]}" if issue in titoli else f"#{issue}"


def _decisi(runs: Sequence[Run]) -> list[Run]:
    return sorted(
        (r for r in runs if r.decision),
        key=lambda r: (r.decided_at or "", r.id),
    )


def render_issue_page(
    issue: int | None,
    runs: Sequence[Run],
    *,
    program: Sequence[IssueLab] = (),
    archive: Sequence[ArchivedReport] = (),
    summary: str | None = None,
) -> str:
    """Pure: la pagina di un'issue, con gli esperimenti decisi in ordine di decisione."""
    titoli = _titoli(program)
    decisi = _decisi([r for r in runs if r.issue == issue])
    righe = [f"# {_titolo_pagina(issue, titoli)}", ""]
    righe += [
        "*Pagina generata da `limen lab book` dal registro `esperimenti`: non modificarla a mano.*",
        "",
    ]
    if issue is not None:
        righe += [f"Issue: [#{issue}]({REPO_URL}/issues/{issue}).", ""]
    if summary:
        righe += ['!!! note "Sintesi in prosa generata da un modello (non autorevole)"', ""]
        righe += ["    " + line if line else "" for line in summary.strip().splitlines()]
        righe += [""]
    go = sum(1 for r in decisi if r.decision == "GO")
    no_go = sum(1 for r in decisi if r.decision == "NO-GO")
    righe += [
        f"Esperimenti decisi: {len(decisi)} ({go} GO, {no_go} NO-GO, "
        f"{len(decisi) - go - no_go} INCONCLUSIVE).",
        "",
    ]
    for run in decisi:
        righe += _sezione_esperimento(run, archive)
    return "\n".join(righe).rstrip() + "\n"


@dataclass(frozen=True, slots=True)
class IssueStatus:
    issue: int | None
    title: str
    go: int
    no_go: int
    undecided: int
    pending: int
    failed: int
    blocked: str | None
    #: Corse chiuse per evidenza insufficiente: chiudono la corsa, non il caso (#978).
    inconclusive: int = 0

    @property
    def state(self) -> str:
        if self.blocked and not (
            self.go or self.no_go or self.inconclusive or self.undecided or self.pending
        ):
            return "bloccata"
        if self.go or self.no_go:
            return "decisa" if not (self.undecided or self.pending) else "decisa, misure aperte"
        if self.inconclusive:
            return (
                "inconcludente"
                if not (self.undecided or self.pending)
                else ("inconcludente, misure aperte")
            )
        return "aperta"


def issue_statuses(runs: Sequence[Run], program: Sequence[IssueLab] = ()) -> list[IssueStatus]:
    """Pure: per ogni issue del programma o del registro, i conteggi delle decisioni."""
    titoli = _titoli(program)
    bloccate = {i.numero: i.bloccata for i in program if i.bloccata}
    chiavi: set[int | None] = {r.issue for r in runs} | set(titoli)
    out = []
    for issue in sorted(chiavi, key=lambda i: (i is None, i or 0)):
        sue = [r for r in runs if r.issue == issue]
        out.append(
            IssueStatus(
                issue=issue,
                title=titoli.get(issue, "") if issue is not None else "senza issue",
                go=sum(1 for r in sue if r.decision == "GO"),
                no_go=sum(1 for r in sue if r.decision == "NO-GO"),
                inconclusive=sum(1 for r in sue if r.decision == "INCONCLUSIVE"),
                undecided=sum(1 for r in sue if r.state == "finito" and not r.decision),
                pending=sum(1 for r in sue if r.state in ("in_coda", "in_corso")),
                failed=sum(1 for r in sue if r.state == "fallito"),
                blocked=bloccate.get(issue) if issue is not None else None,
            )
        )
    return out


def render_index(runs: Sequence[Run], program: Sequence[IssueLab] = ()) -> str:
    """Pure: l'indice delle misure, decise e aperte."""
    stati = issue_statuses(runs, program)
    decisi = _decisi(runs)
    righe = [
        f"# {TITOLO}",
        "",
        "*Pagina generata da `limen lab book` dal registro `esperimenti` e dal programma"
        " del laboratorio (`config/lab_programma.yaml`): non modificarla a mano.*",
        "",
        "Ogni misura del laboratorio, con la decisione umana che l'ha chiusa: GO o NO-GO,"
        " anche quando il risultato è negativo. Il metodo è nel"
        " [capitolo 23](../23-laboratorio-ricerca-ai.md); qui ci sono solo i numeri che le"
        " misure hanno scritto, con la provenienza per rifarle.",
        "",
        f"Esperimenti nel registro letto: {len(runs)}; decisi: {len(decisi)}.",
    ]
    if decisi and decisi[-1].decided_at:
        righe.append(f"Ultima decisione registrata: {decisi[-1].decided_at[:10]}.")
    if not runs:
        righe += [
            "",
            '!!! warning "Registro vuoto"',
            "    Questa versione è stata generata senza record del laboratorio: mostra solo il"
            " programma. Si aggiorna con `limen lab book` dove il database del laboratorio"
            " risponde.",
        ]
    righe += [
        "",
        "| issue | titolo | stato | GO | NO-GO | INCONCLUSIVE | finite senza decisione"
        " | in coda o in corso | fallite |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for s in stati:
        if s.go or s.no_go or s.inconclusive:
            nome = "#" + str(s.issue) if s.issue is not None else "—"
            etichetta = f"[{nome}]({page_name(s.issue)})"
        elif s.issue is not None:
            etichetta = f"[#{s.issue}]({REPO_URL}/issues/{s.issue})"
        else:
            etichetta = "—"
        stato = s.state if s.state != "bloccata" else f"bloccata: {_cella(s.blocked or '')}"
        righe.append(
            f"| {etichetta} | {_cella(s.title)} | {stato} | {s.go} | {s.no_go}"
            f" | {s.inconclusive} | {s.undecided} | {s.pending} | {s.failed} |"
        )
    return "\n".join(righe).rstrip() + "\n"


def render_book(
    runs: Sequence[Run],
    *,
    program: Sequence[IssueLab] = (),
    archive: Sequence[ArchivedReport] = (),
    summaries: Mapping[int | None, str] | None = None,
) -> dict[str, str]:
    """Pure: ``nome del file -> testo`` di tutte le pagine del registro."""
    pagine = {"index.md": render_index(runs, program)}
    for issue in sorted({r.issue for r in runs if r.decision}, key=lambda i: (i is None, i or 0)):
        pagine[page_name(issue)] = render_issue_page(
            issue,
            runs,
            program=program,
            archive=archive,
            summary=(summaries or {}).get(issue),
        )
    return pagine


def _toml(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def nav_block(pages: Mapping[str, str], program: Sequence[IssueLab] = ()) -> str:
    """Pure: il blocco del nav di ``zensical.toml``, fra i due marcatori."""
    titoli = _titoli(program)
    voci = [f'      {{ "Indice delle misure" = "{CARTELLA}/index.md" }},']
    for nome in sorted(p for p in pages if p != "index.md"):
        issue = None if nome == "senza-issue.md" else int(nome.removeprefix("issue-")[:-3])
        voci.append(
            f"      {{ {_toml(_titolo_pagina(issue, titoli))} = {_toml(CARTELLA + '/' + nome)} }},"
        )
    return "\n".join(
        [
            f"    {INIZIO_NAV}",
            f"    {{ {_toml(TITOLO)} = [",
            *voci,
            "    ] },",
            f"    {FINE_NAV}",
        ]
    )


def replace_nav(config: str, block: str) -> str:
    """Pure: ``zensical.toml`` con il blocco del registro al posto di quello di prima.

    Solleva ``ValueError`` se i marcatori mancano: il nav è scritto a mano, e
    dove mettere l'appendice lo decide chi lo scrive, una volta."""
    righe = config.splitlines(keepends=True)
    inizio = [i for i, r in enumerate(righe) if r.strip() == INIZIO_NAV]
    fine = [i for i, r in enumerate(righe) if r.strip() == FINE_NAV]
    if len(inizio) != 1 or len(fine) != 1 or fine[0] < inizio[0]:
        raise ValueError("zensical.toml: marcatori del registro della ricerca mancanti o doppi")
    return "".join([*righe[: inizio[0]], block + "\n", *righe[fine[0] + 1 :]])


def summary_is_grounded(summary: str, page: str) -> bool:
    """Pure: la sintesi non porta numeri che la pagina non contiene.

    Un modello che riassume può sbagliare una cifra; qui la sintesi è prosa
    in più, mai una fonte di numeri, e una cifra nuova la scarta intera."""
    nella_pagina = {n.replace(",", ".") for n in _NUMERO.findall(page)}
    return all(n.replace(",", ".") in nella_pagina for n in _NUMERO.findall(summary))


__all__ = [
    "CARTELLA",
    "FINE_NAV",
    "INIZIO_NAV",
    "MAX_RIGHE_METRICHE",
    "MISURE_URL",
    "REPO_URL",
    "TITOLO",
    "ArchivedReport",
    "Attempt",
    "IssueStatus",
    "Run",
    "issue_statuses",
    "match_report",
    "metric_rows",
    "nav_block",
    "page_name",
    "render_book",
    "render_index",
    "render_issue_page",
    "replace_nav",
    "summary_is_grounded",
]
