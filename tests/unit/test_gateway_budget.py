"""Ogni nome del gateway che va a Claude è contato nel tetto, in ogni profilo.

`litellm.yaml` (GPU) e `litellm.cpu.yaml` (senza GPU) instradano ruoli
diversi verso Claude: il valore di LLM__ANTHROPIC_MODELLI_GATEWAY documentato
per ciascun profilo deve coprirli tutti, o quei ruoli sfuggono al controllo
prima della chiamata.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from limen.config.settings import LLMSettings

_RADICE = Path(__file__).resolve().parents[2]
_INFERENZA = _RADICE / "infra" / "inference"
_RIGA = re.compile(r"^#\s*LLM__ANTHROPIC_MODELLI_GATEWAY='(?P<valore>\[.*\])'\s*$", re.M)


def _nomi_verso_claude(config: Path) -> frozenset[str]:
    dati = yaml.safe_load(config.read_text(encoding="utf-8"))
    return frozenset(
        voce["model_name"]
        for voce in dati["model_list"]
        if re.search(r"anthropic/|claude", str(voce["litellm_params"]["model"]))
    )


def _valore_documentato(testo: str) -> frozenset[str]:
    valori = [frozenset(json.loads(m["valore"])) for m in _RIGA.finditer(testo)]
    assert valori, "nessun valore di LLM__ANTHROPIC_MODELLI_GATEWAY"
    # In `env/ai.env.example` l'ultimo è quello del profilo CPU.
    return valori[-1]


def test_ci_sono_i_due_profili() -> None:
    assert {p.name for p in _INFERENZA.glob("litellm*.yaml")} == {
        "litellm.yaml",
        "litellm.cpu.yaml",
    }


def test_profilo_gpu_coperto_dal_default() -> None:
    claude = _nomi_verso_claude(_INFERENZA / "litellm.yaml")
    assert claude, "il profilo GPU ha almeno un ruolo su Claude"
    assert claude <= LLMSettings().anthropic_modelli_gateway


@pytest.mark.parametrize(
    "fonte",
    [_INFERENZA / "litellm.cpu.yaml", _RADICE / "env" / "ai.env.example"],
    ids=["intestazione", "env-example"],
)
def test_profilo_cpu_coperto_dal_valore_documentato(fonte: Path) -> None:
    claude = _nomi_verso_claude(_INFERENZA / "litellm.cpu.yaml")
    assert {"fast", "chat", "extract"} <= claude
    documentato = _valore_documentato(fonte.read_text(encoding="utf-8"))
    assert claude <= documentato
    impostato = LLMSettings(anthropic_modelli_gateway=documentato).anthropic_modelli_gateway
    assert claude <= impostato
