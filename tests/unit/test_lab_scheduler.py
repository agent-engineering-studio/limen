"""La scelta della prossima corsa del laboratorio (#876)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.core import lab_scheduler as ls
from limen.core.lab import leggi_programma

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
P = ls.policy()


def _c(
    id_: int,
    prio: int = 0,
    hazard: str | None = "landslide",
    age_days: float = 0.0,
    requires: tuple[str, ...] = (),
) -> ls.Candidate:
    return ls.Candidate(id_, f"c{id_}", hazard, prio, NOW - timedelta(days=age_days), requires)


def _choose(cands: list[ls.Candidate], **kw: object) -> ls.Choice:
    args: dict[str, object] = {"states": {}, "recent_seconds": {}, "now": NOW, "p": P}
    args.update(kw)
    return ls.choose(cands, **args)  # type: ignore[arg-type]  # argomenti di prova


def test_la_policy_si_legge() -> None:
    assert P.max_interrupted_retries == 2


def test_priorita_poi_eta_poi_id_riproducibile() -> None:
    cands = [_c(3), _c(2, age_days=1), _c(1, prio=5), _c(4)]
    assert _choose(cands).chosen.id == 1  # type: ignore[union-attr]
    assert _choose(cands[::-1]).chosen.id == 1  # type: ignore[union-attr]
    assert [c.id for c in _choose(cands).ranked] == [1, 2, 3, 4]
    assert _choose([_c(4), _c(3)]).chosen.id == 3  # type: ignore[union-attr]


def test_l_attesa_evita_la_starvation() -> None:
    vecchia = _c(1, prio=-3, age_days=4)
    nuova = _c(2, prio=0)
    assert _choose([nuova, vecchia]).chosen.id == 1  # type: ignore[union-attr]
    assert _choose([nuova, _c(1, prio=-3, age_days=2)]).chosen.id == 2  # type: ignore[union-attr]


def test_a_pari_priorita_cede_il_pericolo_che_ha_appena_occupato_il_laboratorio() -> None:
    frana, incendio = _c(1, hazard="landslide"), _c(2, hazard="wildfire")
    scelta = _choose([frana, incendio], recent_seconds={"landslide": 9000.0, "wildfire": 1000.0})
    assert scelta.chosen.id == 2  # type: ignore[union-attr]
    # L'alternanza non scavalca una priorità più alta di più del suo peso.
    alta = _c(1, prio=3, hazard="landslide")
    assert _choose([alta, incendio], recent_seconds={"landslide": 1.0}).chosen.id == 1  # type: ignore[union-attr]


def test_i_prerequisiti_bloccano_con_il_motivo() -> None:
    dip = _c(1, prio=10, requires=("a", "b"))
    libera = _c(2)
    scelta = _choose([dip, libera], states={"a": "finished", "b": "pending"})
    assert scelta.chosen.id == 2  # type: ignore[union-attr]
    assert scelta.blocked == {1: "attende «b»"}
    assert ls.blocked_reason(dip, {"a": "finished", "b": "dead"}) == "«b» è fallita o annullata"
    assert ls.blocked_reason(dip, {"a": "finished"}) == "«b» non è nel registro"
    assert ls.blocked_reason(dip, {"a": "finished", "b": "finished"}) is None
    assert _choose([dip], states={}).chosen is None


def test_lo_stato_di_un_nome() -> None:
    s = ls.name_states(
        [("a", "fallito"), ("a", "finito"), ("b", "fallito"), ("b", "in_coda"), ("c", "annullato")]
    )
    assert s == {"a": "finished", "b": "pending", "c": "dead"}
    # Una corsa con lo stesso nome che sta girando di nuovo vince sulla finita.
    assert ls.name_states([("a", "finito"), ("a", "in_coda")]) == {"a": "pending"}


def test_memoria_dal_picco_piu_alto_o_dal_default() -> None:
    assert ls.memory_need_gb([0.8, None, 1.4], P) == 1.4
    assert ls.memory_need_gb([], P) == P.memory.default_need_gb
    # Mai oltre il tetto meno il margine: se no non partirebbe mai.
    assert ls.memory_need_gb([2.9], P, container_limit_gb=3.0) == 2.5


def test_backpressure_e_fallback() -> None:
    ok, motivo = ls.admit(1.0, vm_available_gb=1.2, container_free_gb=3.0, p=P)
    assert not ok and motivo is not None and "VM" in motivo
    ok, motivo = ls.admit(1.0, vm_available_gb=4.0, container_free_gb=1.0, p=P)
    assert not ok and motivo is not None and "container" in motivo
    assert ls.admit(1.0, vm_available_gb=4.0, container_free_gb=3.0, p=P) == (True, None)
    assert ls.admit(9.0, vm_available_gb=None, container_free_gb=None, p=P) == (True, None)


def test_letture_della_memoria() -> None:
    assert ls.vm_available_gb("MemTotal: 8000000 kB\nMemAvailable: 3145728 kB\n") == 3.0
    assert ls.vm_available_gb("MemTotal: 1 kB\n") is None
    assert ls.container_free_gb("max\n", "1") is None
    assert ls.container_free_gb(str(3 * 1024**3), str(1024**3)) == 2.0
    assert ls.container_free_gb("x", "1") is None
    stat = f"anon 1\ninactive_file {1024**3}\n"
    assert ls.container_free_gb(str(3 * 1024**3), str(3 * 1024**3), stat) == 1.0
    assert ls.vm_available_gb("MemAvailable: x kB\n") is None
    assert ls.container_limit_gb("max") is None


def test_riprova_limitata_delle_interrotte() -> None:
    assert ls.retry_interrupted(0, P) and ls.retry_interrupted(1, P)
    assert not ls.retry_interrupted(2, P)


_PROG = """
issue:
  - numero: 1
    titolo: t
    corse:
      - {nome: a, comando: catalogo-verita, dopo: [b]}
      - {nome: b, comando: catalogo-verita, dopo: %s}
"""


def test_il_programma_rifiuta_prerequisiti_ignoti_e_cicli() -> None:
    leggi_programma(_PROG % "[]")
    with pytest.raises(ValueError, match="ciclo"):
        leggi_programma(_PROG % "[a]")
    with pytest.raises(ValueError, match="non nel programma"):
        leggi_programma(_PROG % "[z]")
