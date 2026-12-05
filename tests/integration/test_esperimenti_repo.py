"""La coda del laboratorio contro un PostgreSQL vero (#834, migrazione 107)."""

from __future__ import annotations

import pytest

from limen.data.repos import esperimenti_repo as repo

pytestmark = pytest.mark.integration


async def _nuovo(nome: str, priorita: int = 0) -> int:
    return await repo.aggiungi(
        repo.Nuova(
            nome=nome,
            hazard="landslide",
            comando="backtest",
            parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
            priorita=priorita,
        )
    )


async def test_la_coda_parte_dal_piu_prioritario_poi_dal_piu_vecchio(
    reset_db: None, pg_pool: object
) -> None:
    primo = await _nuovo("primo")
    urgente = await _nuovo("urgente", priorita=5)
    await _nuovo("terzo")
    preso = await repo.prendi_prossimo()
    assert preso is not None and preso.id == urgente and preso.stato == "in_corso"
    assert preso.parametri == {"LIMEN_BACKTEST_AOI": "it-liguria"}
    dopo = await repo.prendi_prossimo()
    assert dopo is not None and dopo.id == primo
    stati = [e.stato for e in await repo.lista()]
    assert stati == ["in_corso", "in_corso", "in_coda"]


async def test_una_corsa_chiusa_ha_metriche_report_e_si_decide_solo_dopo(
    reset_db: None, pg_pool: object
) -> None:
    eid = await _nuovo("prova")
    assert not await repo.decidi(eid, "GO", "presto")
    assert await repo.prendi_prossimo() is not None
    await repo.avanza(eid, {"ore_fatte": 24, "ore_totali": 48})
    await repo.chiudi(
        eid, stato="finito", metriche={"per_comune": {"eventi": 3}}, report="# r", provenienza={}
    )
    e = await repo.dettaglio(eid)
    assert e is not None
    assert (e.stato, e.metriche, e.report) == ("finito", {"per_comune": {"eventi": 3}}, "# r")
    assert e.avanzamento == {"ore_fatte": 24, "ore_totali": 48}
    assert [x.report for x in await repo.lista()] == [None]
    assert await repo.decidi(eid, "NO-GO", "carico sopra il 10 %")
    e = await repo.dettaglio(eid)
    assert e is not None and e.decisione == "NO-GO" and e.decisione_at is not None


async def test_al_riavvio_le_corse_a_meta_sono_fallite_e_la_coda_resta(
    reset_db: None, pg_pool: object
) -> None:
    a_meta = await _nuovo("a metà")
    in_coda = await _nuovo("in coda")
    assert (await repo.prendi_prossimo()) is not None
    assert await repo.interrotti() == 1
    e = await repo.dettaglio(a_meta)
    assert e is not None and e.stato == "fallito" and "interrotto" in (e.errore or "")
    assert await repo.annulla(in_coda)
    assert not await repo.annulla(a_meta)
    assert await repo.prendi_prossimo() is None


async def test_il_programma_non_rimette_in_coda_una_misura_che_conosce(
    reset_db: None, pg_pool: object
) -> None:
    verifiche = repo.Nuova(
        nome="#825 verifiche", hazard=None, comando="verifiche-report", parametri={}, issue=825
    )
    misura = repo.Nuova(
        nome="pendenza",
        hazard="wildfire",
        comando="misura",
        parametri={},
        argomenti=["--pericolo", "wildfire"],
        issue=714,
    )
    assert await repo.accoda_se_nuove([verifiche]) == 1
    preso = await repo.prendi_prossimo()
    assert preso is not None
    await repo.chiudi(preso.id, stato="fallito", errore="x")
    assert await repo.accoda_se_nuove([verifiche, misura, misura]) == 1
    [e] = [x for x in await repo.lista() if x.nome == "pendenza"]
    assert e.argomenti == ["--pericolo", "wildfire"] and e.issue == 714
    [vecchio] = [x for x in await repo.lista() if x.id == preso.id]
    assert vecchio.hazard_type is None and vecchio.issue == 825


async def test_una_corsa_fallita_si_riprova_una_finita_no(reset_db: None, pg_pool: object) -> None:
    fallita = await _nuovo("uccisa dalla memoria")
    preso = await repo.prendi_prossimo()
    assert preso is not None and preso.id == fallita
    await repo.chiudi(fallita, stato="fallito", errore="uscito con -9")
    assert await repo.riprova(fallita)
    [e] = [x for x in await repo.lista() if x.id == fallita]
    assert (e.stato, e.errore, e.finito_at) == ("in_coda", None, None)
    assert not await repo.riprova(fallita)  # già in coda
