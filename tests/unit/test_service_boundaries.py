"""I confini fra i tre ruoli (#884), letti dal sorgente con ``ast``.

- **limen-core** (`limen worker`): dati, motori, previsioni, allerte. Niente AI.
- **limen-lab** (`lab`, `lab-api`, `lab-agents`): AI, misure, decisioni. Non
  persiste valutazioni e non manda allerte.
- **limen** (`api`): la SPA e un'API in sola lettura, salvo gli ingressi già
  dell'utente esterno.

I moduli scansionati non si importano: si leggono i loro ``import``, anche
quelli dentro le funzioni (un import tardivo gira lo stesso, quando la
funzione gira); non quelli sotto ``TYPE_CHECKING``, che a runtime non
caricano niente. Il controllo è sugli import **diretti**, ma il perimetro di
`limen-core` comprende tutto ciò che il suo processo carica: worker, job,
workflow, executor, `core` (fuori dal lab) e `ml`.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from pathlib import Path

from fastapi.routing import APIRoute

SRC = Path(__file__).resolve().parents[2] / "src"

#: Le letture dal vivo dell'API pubblica verso fonti esterne (spec, non
#: obiettivi). La lista può solo accorciarsi: un modulo che smette di leggere
#: dal vivo va tolto, e il test lo chiede.
ALLOWED_LIVE_READS = {
    "limen.api.endpoints.radar",
    "limen.api.endpoints.weather",
    "limen.api.endpoints.tiles",
    "limen.api.endpoints.alerts",
    "limen.api.endpoints.installazione",
    "limen.api.endpoints.risk",
}

#: Raccolta e workflow: ciò che un endpoint in sola lettura non chiama.
COLLECTOR_MODULES = (
    "limen.integrations",
    "limen.agents.workflows",
    "limen.agents.executors",
)

AI_MODULES = (
    "limen.agents.chat_agents",
    "limen.agents.llm_factory",
    "limen.agents.grounding",
    "limen.agents.workflows.narrative_nodes",
    "limen_agents.chat",
    "limen_agents.llm",
    "anthropic",
    "openai",
)

#: Il testo deterministico di ripiego e il suo cancello («nessun prompt,
#: nessun racconto»): funzioni pure, nessun modello.
ALLOWED_AI_IMPORTS = {
    ("limen.agents.chat_agents.briefing", "deterministic_briefing"),
    ("limen.agents.chat_agents.prompts_registry", "has_narrative"),
}

#: Il ramo narrativo del workflow: lo prende solo chi passa una fabbrica LLM,
#: e `limen-core` non ne ha (`AppDependencies.build_workflow` passa ``None``).
#: Vale solo per un import dentro una funzione: in cima al modulo girerebbe a
#: ogni import, fabbrica o no.
GUARDED_AI_IMPORTS = {
    ("limen.agents.workflows.main_workflow", "limen.agents.workflows.narrative_nodes"),
}

#: I job con un modello: stanno in `limen.api.jobs` per la storia di
#: `job_runs`, ma li registra solo `lab-agents`.
LAB_AGENTS_JOBS = (
    "limen.api.jobs.briefing_enrichment",
    "limen.api.jobs.fedelta_racconti",
    "limen.api.jobs.raccolta_eventi",
)

PERSIST_OR_DISPATCH = (
    "limen.agents.executors.persist_result",
    "limen.agents.executors.alert_dispatch",
    "limen.agents.workflows",
    "limen.notifications",
)
PERSIST_OR_DISPATCH_NAMES = {
    ("limen.agents.executors", "PersistResultExecutor"),
    ("limen.agents.executors", "AlertDispatchExecutor"),
}

#: Gli ingressi che scrivono: moduli pubblici con i loro limiti, le azioni
#: d'installazione dietro `INSTALLAZIONE__TOKEN`, e A2A, un'interrogazione.
ALLOWED_WRITE_ROUTES = {
    ("POST", "/api/contributi"),
    ("POST", "/api/sensori/registrazione"),
    ("POST", "/a2a"),
}
INSTALLATION_PREFIX = "/api/installazione/"
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _module_name(path: Path) -> str:
    rel = path.relative_to(SRC).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _files(pattern: str) -> list[Path]:
    found = sorted(SRC.glob(pattern))
    assert found, f"nessun file per {pattern}: il test non controllerebbe niente"
    return found


def _is_type_checking(node: ast.If) -> bool:
    test = node.test
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _runtime_nodes(tree: ast.AST) -> Iterator[tuple[ast.AST, bool]]:
    """Tutti i nodi, salvo il corpo degli ``if TYPE_CHECKING:``, e se stanno in una funzione."""
    stack: list[tuple[ast.AST, bool]] = [(tree, False)]
    while stack:
        node, nested = stack.pop()
        yield node, nested
        inner = nested or isinstance(node, _FUNCTIONS)
        if isinstance(node, ast.If) and _is_type_checking(node):
            stack.extend((n, inner) for n in node.orelse)
            continue
        stack.extend((n, inner) for n in ast.iter_child_nodes(node))


def _imports(path: Path) -> Iterator[tuple[str, str | None]]:
    """``(modulo, nome)`` per ogni import a runtime; ``nome`` è ``None`` per ``import x.y``."""
    for module, name, _ in _scoped_imports(path):
        yield module, name


def _scoped_imports(path: Path) -> Iterator[tuple[str, str | None, bool]]:
    """Come `_imports`, con un terzo campo: vero se l'import sta dentro una funzione."""
    module = _module_name(path)
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    for node, nested in _runtime_nodes(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, None, nested
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                target = ".".join([*base, *([node.module] if node.module else [])])
            else:
                target = node.module or ""
            for alias in node.names:
                yield target, alias.name, nested


def _under(name: str, prefixes: Iterable[str]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


def _touches(module: str, name: str | None, prefixes: Iterable[str]) -> bool:
    """Vero se l'import raggiunge uno dei prefissi, anche come ``from pkg import sub``."""
    prefixes = tuple(prefixes)
    return _under(module, prefixes) or (name is not None and _under(f"{module}.{name}", prefixes))


def test_api_endpoints_do_not_import_collectors() -> None:
    reading_live: set[str] = set()
    offenders: list[str] = []
    for path in _files("limen/api/endpoints/**/*.py"):
        module = _module_name(path)
        hits = sorted({m for m, n in _imports(path) if _touches(m, n, COLLECTOR_MODULES)})
        if not hits:
            continue
        reading_live.add(module)
        if module not in ALLOWED_LIVE_READS:
            offenders.append(f"{module} -> {', '.join(hits)}")
    assert offenders == [], "un endpoint raccoglie o lancia un workflow"
    assert ALLOWED_LIVE_READS - reading_live == set(), (
        "questi moduli non leggono più dal vivo: toglili da ALLOWED_LIVE_READS"
    )


def _core_and_api_files() -> list[Path]:
    files = [
        *_files("limen/cli/worker.py"),
        *_files("limen/api/**/*.py"),
        *_files("limen/agents/workflows/**/*.py"),
        *_files("limen/agents/executors/**/*.py"),
        *_files("limen/agents/workflow_runtime/**/*.py"),
        *_files("limen/core/**/*.py"),
        *_files("limen/ml/**/*.py"),
    ]
    return [
        p
        for p in files
        if _module_name(p) not in LAB_AGENTS_JOBS
        and not _under(_module_name(p), AI_MODULES)
        and not _module_name(p).startswith("limen.core.lab")
    ]


def test_core_and_api_do_not_import_ai() -> None:
    offenders = [
        f"{_module_name(path)} -> {m}{'.' + n if n else ''}"
        for path in _core_and_api_files()
        for m, n, nested in _scoped_imports(path)
        if _touches(m, n, AI_MODULES)
        and (m, n) not in ALLOWED_AI_IMPORTS
        and not (nested and (_module_name(path), m) in GUARDED_AI_IMPORTS)
    ]
    assert offenders == [], "core o API importano l'AI"

    # I job con un modello sono esclusi dalla scansione: allora il core non
    # deve nemmeno registrarli.
    registration = SRC / "limen/api/jobs/registration.py"
    registered = [m for m, n in _imports(registration) if _touches(m, n, LAB_AGENTS_JOBS)]
    assert registered == [], "limen-core registra un job con un modello"


def test_lab_does_not_import_persist_or_dispatch() -> None:
    files = [
        *_files("limen/cli/lab*.py"),
        *_files("limen/core/lab*.py"),
        *_files("limen/lab_api/**/*.py"),
        *_files("limen/lab_agents/**/*.py"),
        *(SRC / (m.replace(".", "/") + ".py") for m in LAB_AGENTS_JOBS),
    ]
    offenders = [
        f"{_module_name(path)} -> {m}{'.' + n if n else ''}"
        for path in files
        for m, n in _imports(path)
        if _touches(m, n, PERSIST_OR_DISPATCH) or (m, n) in PERSIST_OR_DISPATCH_NAMES
    ]
    assert offenders == [], "il lab persiste valutazioni o manda allerte"


def test_api_writes_only_allowed_routes() -> None:
    from limen.api.endpoints import all_routers

    writes = {
        (method, route.path)
        for router in all_routers()
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in (route.methods or set()) & WRITE_METHODS
    }
    installation = {(m, p) for m, p in writes if p.startswith(INSTALLATION_PREFIX)}
    assert installation, "le azioni d'installazione sono sparite: aggiorna il test"
    assert {m for m, _ in installation} == {"POST"}
    assert writes - installation == ALLOWED_WRITE_ROUTES


def test_guarded_import_counts_only_inside_a_function(tmp_path: Path) -> None:
    """Il permesso di GUARDED_AI_IMPORTS vale solo per l'import tardivo."""
    top = tmp_path / "top.py"
    top.write_text("from limen.agents.workflows import narrative_nodes\n", encoding="utf-8")
    late = tmp_path / "late.py"
    late.write_text(
        "def f():\n    from limen.agents.workflows import narrative_nodes\n", encoding="utf-8"
    )

    def scan(p: Path) -> list[tuple[str, str | None, bool]]:
        tree = ast.parse(p.read_text(encoding="utf-8"))
        out: list[tuple[str, str | None, bool]] = []
        for node, nested in _runtime_nodes(tree):
            if isinstance(node, ast.ImportFrom):
                out.extend((node.module or "", a.name, nested) for a in node.names)
        return out

    assert scan(top) == [("limen.agents.workflows", "narrative_nodes", False)]
    assert scan(late) == [("limen.agents.workflows", "narrative_nodes", True)]
