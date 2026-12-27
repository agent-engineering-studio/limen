"""Lo stack in due file: backend (limen-core + limen-lab) e frontend (limen).

Il confine è quello che il piano chiede: chi raccoglie, calcola e prepara il
database sta nel backend; chi mostra sta nel frontend. L'API non migra: aspetta
`core`, quindi nessun servizio del backend può dipendere da lei.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DOCKER = Path(__file__).resolve().parents[2] / "infra" / "docker"


def _carica(nome: str) -> dict[str, Any]:
    return yaml.safe_load((DOCKER / nome).read_text(encoding="utf-8"))


BACKEND = _carica("docker-compose.backend.yml")
FRONTEND = _carica("docker-compose.frontend.yml")
DEMO = _carica("docker-compose.demo.yml")


def test_il_backend_ha_i_suoi_servizi() -> None:
    assert set(BACKEND["services"]) == {
        "postgres",
        "core",
        "lab",
        "lab-agents",
        "lab-api",
        "lab-updater",
        "mcp",
        "satellite",
        "mosquitto",
    }


def test_il_servizio_satellitare_e_spento_e_chiuso_di_base() -> None:
    """#1052: si accende solo con il suo profilo e risponde solo a questa macchina."""
    satellite = BACKEND["services"]["satellite"]
    assert satellite["profiles"] == ["satellite"]
    assert satellite["ports"] == ["${LIMEN_SATELLITE_BIND:-127.0.0.1}:8770:8770"]
    assert set(satellite["environment"]) == {"CDSE_CREDENTIALS_FILE"}
    assert "satellite" not in str([s.get("depends_on") for s in BACKEND["services"].values()])


def test_il_frontend_ha_i_suoi_servizi_e_la_config_del_proxy() -> None:
    assert set(FRONTEND["services"]) | set(FRONTEND["configs"]) == {
        "api",
        "pg_tileserv",
        "frontend",
        "frontend-static",
        "proxy",
        "caddyfile",
    }


def test_core_e_il_worker_con_un_altro_nome() -> None:
    core = BACKEND["services"]["core"]
    assert core["container_name"] == "limen-core"
    assert core["command"] == ["limen", "worker"]
    assert core["deploy"]["replicas"] == 1


def test_nessun_servizio_del_backend_dipende_dall_api() -> None:
    for nome, servizio in BACKEND["services"].items():
        dipende = servizio.get("depends_on") or {}
        assert "api" not in dipende, f"{nome} dipende dall'api: le migrazioni sono di core"


def test_chi_legge_il_database_aspetta_core() -> None:
    for nome in ("lab", "lab-api", "mcp"):
        assert BACKEND["services"][nome]["depends_on"]["core"] == {"condition": "service_healthy"}
    assert FRONTEND["services"]["api"]["depends_on"]["core"] == {"condition": "service_healthy"}
    assert "core" not in (BACKEND["services"]["core"].get("depends_on") or {})


def test_l_api_non_schedula() -> None:
    assert FRONTEND["services"]["api"]["environment"]["SCHEDULER__ENABLED"] == "false"
    assert BACKEND["services"]["core"]["environment"]["SCHEDULER__ENABLED"] == "true"


def test_l_ambiente_comune_non_diverge_fra_i_due_file() -> None:
    """Le ancore YAML non attraversano i file: il blocco è copiato, e va tenuto uguale."""
    assert BACKEND["x-api-env"] == FRONTEND["x-api-env"]


def test_il_demo_include_i_due_file_e_tiene_i_volumi_condivisi() -> None:
    assert DEMO["include"] == ["docker-compose.backend.yml", "docker-compose.frontend.yml"]
    assert {v["name"] for v in DEMO["volumes"].values()} >= {"limen-pgdata", "limen-objects"}
    assert "cdse" in DEMO["secrets"]


_CHIAVI_LLM = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "LLM__FEDELTA_ANTHROPIC_API_KEY",
    "LLM__LLAMACPP_API_KEY",
    "LLM__OLLAMA_API_KEY",
)


def test_lab_agents_e_il_solo_servizio_con_l_ai_a_una_replica() -> None:
    agenti = BACKEND["services"]["lab-agents"]
    assert agenti["container_name"] == "limen-lab-agents"
    assert agenti["command"] == ["limen", "lab", "agents"]
    assert agenti["deploy"]["replicas"] == 1
    assert agenti["environment"]["LAB__PLANNER_ALLOWED"] == "true"
    assert agenti["depends_on"]["core"] == {"condition": "service_healthy"}
    # Si collega come `limen_lab_agents` (migrazione 125), e le chiavi le eredita.
    stringa = agenti["environment"]["DB__CONNECTION_STRING"]
    assert "_lab_agents" in stringa and "DB__LAB_AGENTS_PASSWORD" in stringa
    assert agenti["environment"]["DB__LAB_AGENTS_PASSWORD"] == ""
    # L'AI sta qui: le chiavi non sono svuotate e il provider non è `none`.
    for chiave in _CHIAVI_LLM:
        assert agenti["environment"].get(chiave) != ""
    assert agenti["environment"].get("LLM__PROVIDER") != "none"


def test_core_api_e_mcp_non_raggiungono_nessun_modello() -> None:
    """Senza chiavi il resolver ripiegherebbe sul gateway locale: serve `none`."""
    for nome, servizio in {
        "core": BACKEND["services"]["core"],
        "mcp": BACKEND["services"]["mcp"],
        "api": FRONTEND["services"]["api"],
    }.items():
        env = servizio["environment"]
        assert env["LLM__PROVIDER"] == "none", nome
        assert env["LAB__PLANNER_ALLOWED"] == "false", nome
        for chiave in _CHIAVI_LLM:
            assert env[chiave] == "", f"{nome}: {chiave}"


def test_core_api_lab_e_lab_api_non_hanno_chiavi_llm() -> None:
    senza_chiavi = {
        "core": BACKEND["services"]["core"],
        "lab": BACKEND["services"]["lab"],
        "lab-api": BACKEND["services"]["lab-api"],
        "api": FRONTEND["services"]["api"],
    }
    for nome, servizio in senza_chiavi.items():
        for chiave in _CHIAVI_LLM:
            assert servizio["environment"].get(chiave) == "", f"{nome}: {chiave}"


def test_i_worker_lab_hanno_peso_cpu_relativo_ridotto() -> None:
    workers = {"lab", "lab-agents"}
    for nome, servizio in BACKEND["services"].items():
        if nome in workers:
            assert servizio["cpu_shares"] == "${LIMEN_LAB_CPU_SHARES:-256}"
            assert "cpus" not in servizio
        else:
            assert "cpu_shares" not in servizio
    assert "cpu_shares" not in FRONTEND["services"]["api"]
