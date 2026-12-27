"""Chi calcola, e quando: `limen cycle` non deve mai doppiare il worker."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from limen.cli import cycle
from limen.config.settings import get_settings
from limen.core.ciclo import StatoCiclo

_VUOTO: dict[str, Any] = {
    "worker_vivo": True,
    "punteggi_vecchi": (),
    "non_misurati": (),
    "comuni_indietro": (),
    "allerte_vecchie": (),
    "previsioni_vecchie": (),
    "fwi_fermo_giorni": 0,
}


def _stato(**cambi: Any) -> StatoCiclo:
    return StatoCiclo(**{**_VUOTO, **cambi})


PRONTO = _stato()
SWEEP_VECCHIO = _stato(punteggi_vecchi=(("it-puglia", "flood"),))
ADDORMENTATO = _stato(worker_vivo=False, punteggi_vecchi=(("it-puglia", "flood"),))
COMUNI_INDIETRO = _stato(comuni_indietro=(("it-puglia", "flood"),))
SENZA_PREVISIONE = _stato(previsioni_vecchie=("flood",))


class Prova:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calcoli: list[str] = []
        self.livelli: list[str] = []
        self.ora = 0.0
        self.stati: Iterator[StatoCiclo | Exception] = iter(())
        self.in_corso = False
        self.meteo_ignoto: str | None = None

        @asynccontextmanager
        async def pool() -> Any:
            yield

        async def leggi(*_: Any) -> StatoCiclo:
            self.ultimo = next(self.stati, None) or self.ultimo
            if isinstance(self.ultimo, Exception):
                raise self.ultimo
            return self.ultimo

        async def dorme(secondi: float) -> None:
            self.ora += secondi

        async def previsione(deps: Any) -> int:
            self.calcoli.append("previsione")
            self.livelli.append(deps.alert.level)
            return 0

        async def tutto(*_: Any) -> None:
            self.calcoli.append("tutto")

        async def in_corso(_: Any) -> bool:
            return self.in_corso

        async def dipendenze(settings: Any) -> Any:
            return settings

        async def senza_indirizzo() -> str | None:
            return self.meteo_ignoto

        monkeypatch.setattr(cycle, "istanza_senza_indirizzo", senza_indirizzo)
        monkeypatch.setattr(cycle, "lifespan_pool", pool)
        monkeypatch.setattr(cycle, "leggi_stato", leggi)
        monkeypatch.setattr(cycle.asyncio, "sleep", dorme)
        monkeypatch.setattr(cycle.time, "monotonic", lambda: self.ora)
        monkeypatch.setattr(cycle, "run_forecast_history_job", previsione)

        async def rollup() -> None:
            self.calcoli.append("comuni")

        monkeypatch.setattr(cycle.map_views_repo, "refresh_after_run", rollup)
        monkeypatch.setattr(cycle, "_calcola_tutto", tutto)
        monkeypatch.setattr(cycle, "_previsione_in_corso", in_corso)
        monkeypatch.setattr(cycle, "_dipendenze", dipendenze)
        base = get_settings()
        comune = base.model_copy(
            update={"alert": base.alert.model_copy(update={"level": "comune"})}
        )
        monkeypatch.setattr(cycle, "get_settings", lambda: comune)

    async def lancia(self, *stati: StatoCiclo | Exception, **opzioni: Any) -> int:
        self.stati = iter(stati)
        return await cycle.run(**{"solo_stato": False, "attesa_minuti": 75, **opzioni})


@pytest.fixture
def prova(monkeypatch: pytest.MonkeyPatch) -> Prova:
    return Prova(monkeypatch)


async def test_al_risveglio_del_mac_aspetta_il_worker(prova: Prova) -> None:
    assert await prova.lancia(ADDORMENTATO, ADDORMENTATO, SWEEP_VECCHIO, PRONTO) == 0
    assert prova.calcoli == []


async def test_un_worker_che_non_torna_non_si_sostituisce(prova: Prova) -> None:
    assert await prova.lancia(ADDORMENTATO) == 1
    assert prova.calcoli == []
    assert 300 < prova.ora < 600


async def test_un_database_freddo_si_ritenta_senza_calcolare(prova: Prova) -> None:
    errori = [TimeoutError("freddo")] * 15
    assert await prova.lancia(*errori, ADDORMENTATO, PRONTO) == 0
    assert prova.calcoli == []


async def test_un_database_che_non_risponde_mai_e_un_errore(prova: Prova) -> None:
    with pytest.raises(TimeoutError):
        await prova.lancia(TimeoutError("giù"))
    assert prova.ora == pytest.approx(75 * 60, abs=60)


async def test_l_attesa_dello_sweep_finisce(prova: Prova) -> None:
    assert await prova.lancia(SWEEP_VECCHIO) == 1
    assert prova.ora == pytest.approx(75 * 60, abs=60)


async def test_i_comuni_si_aspettano_e_poi_si_allineano_una_volta(prova: Prova) -> None:
    assert await prova.lancia(*[COMUNI_INDIETRO] * 5, PRONTO) == 0
    assert prova.calcoli == []
    assert await prova.lancia(COMUNI_INDIETRO) == 1
    assert prova.calcoli == ["comuni"]


async def test_la_previsione_saltata_si_calcola_una_volta_senza_spedire(prova: Prova) -> None:
    assert await prova.lancia(SENZA_PREVISIONE) == 1
    assert prova.calcoli == ["previsione"]
    assert prova.livelli == ["cell"]


async def test_senza_l_indirizzo_del_meteo_non_si_scrive_niente(prova: Prova) -> None:
    prova.meteo_ignoto = "openmeteo"
    assert await prova.lancia(SENZA_PREVISIONE) == 1
    assert await prova.lancia(ADDORMENTATO, worker_spento=True) == 1
    assert prova.calcoli == [] and prova.ora == 0


async def test_la_previsione_in_corso_nel_worker_si_aspetta(prova: Prova) -> None:
    prova.in_corso = True
    assert await prova.lancia(SENZA_PREVISIONE, SENZA_PREVISIONE, PRONTO) == 0
    assert prova.calcoli == []


async def test_calcola_tutto_solo_a_richiesta_e_a_worker_spento(prova: Prova) -> None:
    assert await prova.lancia(SWEEP_VECCHIO, worker_spento=True) == 1
    assert prova.calcoli == []
    assert await prova.lancia(ADDORMENTATO, PRONTO, worker_spento=True) == 0
    assert prova.calcoli == ["tutto"]


async def test_lo_stato_non_calcola_e_stampa_un_json(
    prova: Prova, capsys: pytest.CaptureFixture[str]
) -> None:
    assert await prova.lancia(ADDORMENTATO, solo_stato=True) == 1
    assert prova.calcoli == [] and prova.ora == 0
    assert json.loads(capsys.readouterr().out)["punteggi_vecchi"] == [["it-puglia", "flood"]]
