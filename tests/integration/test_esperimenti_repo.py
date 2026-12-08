"""La coda del laboratorio contro un PostgreSQL vero (#834, migrazione 107)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from limen.data.repos import esperimenti_repo as repo

pytestmark = pytest.mark.integration

_RUNNER = "lab:1:prova"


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
    preso = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert preso is not None and preso.id == urgente and preso.stato == "in_corso"
    assert preso.parametri == {"LIMEN_BACKTEST_AOI": "it-liguria"}
    dopo = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert dopo is not None and dopo.id == primo
    stati = [e.stato for e in await repo.lista()]
    assert stati == ["in_corso", "in_corso", "in_coda"]


async def test_una_corsa_chiusa_ha_metriche_report_e_si_decide_solo_dopo(
    reset_db: None, pg_pool: object
) -> None:
    eid = await _nuovo("prova")
    assert not await repo.decidi(eid, "GO", "presto")
    assert await repo.prendi_prossimo(_RUNNER, "/lab") is not None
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
    assert (await repo.prendi_prossimo(_RUNNER, "/lab")) is not None
    assert await repo.interrotti(_RUNNER, 300) == (1, 0)
    e = await repo.dettaglio(a_meta)
    assert e is not None and e.stato == "fallito" and "interrotto" in (e.errore or "")
    assert await repo.annulla(in_coda)
    assert not await repo.annulla(a_meta)
    assert await repo.prendi_prossimo(_RUNNER, "/lab") is None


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
    preso = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert preso is not None
    await repo.chiudi(preso.id, stato="fallito", errore="x")
    assert await repo.accoda_se_nuove([verifiche, misura, misura]) == 1
    [e] = [x for x in await repo.lista() if x.nome == "pendenza"]
    assert e.argomenti == ["--pericolo", "wildfire"] and e.issue == 714
    [vecchio] = [x for x in await repo.lista() if x.id == preso.id]
    assert vecchio.hazard_type is None and vecchio.issue == 825


async def test_una_corsa_fallita_si_riprova_una_finita_no(reset_db: None, pg_pool: object) -> None:
    fallita = await _nuovo("uccisa dalla memoria")
    preso = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert preso is not None and preso.id == fallita
    await repo.chiudi(fallita, stato="fallito", errore="uscito con -9")
    assert await repo.riprova(fallita)
    [e] = [x for x in await repo.lista() if x.id == fallita]
    assert (e.stato, e.errore, e.finito_at) == ("in_coda", None, None)
    assert not await repo.riprova(fallita)  # già in coda


async def test_ogni_corsa_e_un_tentativo_che_resta(reset_db: None, pg_pool: object) -> None:
    """#871: `riprova` azzerava errore e metriche; ora la storia resta nei tentativi."""
    eid = await _nuovo("Lombardia 2019")
    primo = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert primo is not None and primo.tentativo == 1
    await repo.chiudi(
        eid, stato="fallito", errore="uscito con -9", codice_uscita=-9, risorse={"picco_gb": 6.9}
    )
    assert await repo.riprova(eid)
    secondo = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert secondo is not None and secondo.tentativo == 2
    await repo.chiudi(eid, stato="finito", metriche={"m": 1}, commit_sha="83e835a")
    t2, t1 = await repo.tentativi(eid)
    assert (t1.numero, t1.stato, t1.codice_uscita, t1.risorse) == (
        1,
        "fallito",
        -9,
        {"picco_gb": 6.9},
    )
    assert t1.errore == "uscito con -9" and t1.cartella == f"/lab/{eid}/1"
    assert (t2.numero, t2.stato, t2.metriche, t2.commit_sha) == (2, "finito", {"m": 1}, "83e835a")
    # Un tentativo chiuso non si riscrive.
    await repo.chiudi(eid, stato="fallito", errore="tardi")
    assert (await repo.tentativi(eid))[0].stato == "finito"


async def test_il_recupero_non_tocca_la_corsa_di_un_altro_runner_vivo(
    reset_db: None, pg_pool: object
) -> None:
    mia = await _nuovo("mia")
    sua = await _nuovo("sua")
    assert await repo.prendi_prossimo(_RUNNER, "/lab") is not None
    assert await repo.prendi_prossimo("altro:2:vivo", "/lab") is not None
    assert await repo.interrotti(_RUNNER, 300) == (1, 0)
    stati = {e.id: e.stato for e in await repo.lista()}
    assert stati == {mia: "fallito", sua: "in_corso"}
    [t] = await repo.tentativi(mia)
    assert t.stato == "fallito" and "interrotto" in (t.errore or "")
    # Senza battito oltre il lease anche la corsa dell'altro è persa.
    assert await repo.interrotti(_RUNNER, 0.0) == (1, 0)


async def test_la_stessa_misura_con_un_altro_nome_non_torna_in_coda(
    reset_db: None, pg_pool: object
) -> None:
    def misura(nome: str, aoi: str = "it-liguria") -> repo.Nuova:
        return repo.Nuova(
            nome=nome,
            hazard="landslide",
            comando="backtest",
            parametri={"LIMEN_BACKTEST_AOI": aoi},
        )

    assert await repo.accoda_se_nuove([misura("a")]) == 1
    assert await repo.accoda_se_nuove([misura("b")]) == 0
    assert await repo.accoda_se_nuove([misura("c", "it-piemonte")]) == 1


async def test_le_righe_di_prima_prendono_l_identita(reset_db: None, pg_pool: object) -> None:
    from limen.data.db import acquire

    eid = await _nuovo("vecchia")
    async with acquire() as conn:
        await conn.execute("UPDATE esperimenti SET identita = NULL WHERE id = $1", eid)
    assert await repo.completa_identita() == 1
    assert await repo.completa_identita() == 0
    [e] = await repo.lista()
    assert e.identita is not None and len(e.identita) == 64


async def test_una_corsa_persa_torna_in_coda_al_piu_n_volte(
    reset_db: None, pg_pool: object
) -> None:
    eid = await _nuovo("persa")
    for numero in (1, 2):
        preso = await repo.prendi_prossimo(_RUNNER, "/lab")
        assert preso is not None and preso.tentativo == numero
        assert await repo.interrotti(_RUNNER, 300, max_ripresi=2) == (1, 1)
        e = await repo.dettaglio(eid)
        assert e is not None and e.stato == "in_coda" and "di nuovo in coda" in (e.errore or "")
    assert await repo.prendi_prossimo(_RUNNER, "/lab") is not None
    assert await repo.interrotti(_RUNNER, 300, max_ripresi=2) == (1, 0)
    e = await repo.dettaglio(eid)
    assert e is not None and e.stato == "fallito"
    assert [t.stato for t in await repo.tentativi(eid)] == ["fallito"] * 3


async def test_durante_una_corsa_il_controllo_non_tocca_la_propria(
    reset_db: None, pg_pool: object
) -> None:
    mia = await _nuovo("mia")
    altra = await _nuovo("altra di un runner morto")
    assert (await repo.prendi(altra, "morto:1:x", "/lab")) is not None
    from limen.data.db import acquire

    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET battito_at = now() - interval '1 hour' WHERE id = $1", altra
        )
    assert (await repo.prendi(mia, _RUNNER, "/lab")) is not None
    persi = await repo.interrotti(_RUNNER, 300, includi_propri=False, max_ripresi=2)
    assert persi == (1, 1)
    stati = {e.id: e.stato for e in await repo.lista()}
    assert stati == {mia: "in_corso", altra: "in_coda"}


async def test_prerequisiti_e_presa_con_compare_and_swap(reset_db: None, pg_pool: object) -> None:
    serie = await _nuovo("serie")
    ricerca = await repo.aggiungi(
        repo.Nuova(
            nome="ricerca",
            hazard="landslide",
            comando="catalogo-verita",
            parametri={},
            priorita=10,
            dipende_da=["serie"],
        )
    )
    scelta = await repo.scegli()
    assert scelta.chosen is not None and scelta.chosen.id == serie
    assert scelta.blocked == {ricerca: "attende «serie»"}
    assert await repo.prendi(serie, _RUNNER, "/lab") is not None
    assert await repo.prendi(serie, "altro", "/lab") is None
    await repo.chiudi(serie, stato="finito", metriche=None, report="# r", provenienza={})
    scelta = await repo.scegli()
    assert scelta.chosen is not None and scelta.chosen.id == ricerca
    e = await repo.dettaglio(ricerca)
    assert e is not None and e.dipende_da == ("serie",)


async def test_il_programma_aggiorna_i_prerequisiti_di_una_corsa_in_coda(
    reset_db: None, pg_pool: object
) -> None:
    senza = repo.Nuova(nome="b", hazard=None, comando="catalogo-verita", parametri={})
    assert await repo.accoda_se_nuove([senza]) == 1
    con = repo.Nuova(
        nome="b", hazard=None, comando="catalogo-verita", parametri={}, dipende_da=["a"]
    )
    assert await repo.accoda_se_nuove([con]) == 0
    [e] = await repo.lista()
    assert e.dipende_da == ("a",)


async def test_riprova_azzera_le_riprese_e_l_attesa(reset_db: None, pg_pool: object) -> None:
    eid = await _nuovo("persa e ripresa a mano")
    for _ in range(3):
        assert await repo.prendi_prossimo(_RUNNER, "/lab") is not None
        await repo.interrotti(_RUNNER, 300, max_ripresi=2)
    e = await repo.dettaglio(eid)
    assert e is not None and e.stato == "fallito"
    assert await repo.riprova(eid)
    assert await repo.prendi_prossimo(_RUNNER, "/lab") is not None
    assert await repo.interrotti(_RUNNER, 300, max_ripresi=2) == (1, 1)
    e = await repo.dettaglio(eid)
    assert e is not None and e.stato == "in_coda" and e.in_coda_da is not None
    assert e.iniziato_at is None


async def test_i_picchi_che_contano_sono_l_ultimo_riuscito_e_i_persi_dopo(
    reset_db: None, pg_pool: object
) -> None:
    eid = await _nuovo("memoria")
    e = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert e is not None
    await repo.picco_in_corso(eid, e.tentativo, 2.9)
    await repo.chiudi(
        eid, stato="finito", metriche=None, report="# r", provenienza={}, risorse={"picco_gb": 2.9}
    )
    assert await repo.riprova(eid) is False
    from limen.data.db import acquire

    async with acquire() as conn:
        await conn.execute("UPDATE esperimenti SET stato = 'in_coda' WHERE id = $1", eid)
    e = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert e is not None
    await repo.chiudi(
        eid, stato="finito", metriche=None, report="# r", provenienza={}, risorse={"picco_gb": 1.1}
    )
    async with acquire() as conn:
        await conn.execute("UPDATE esperimenti SET stato = 'in_coda' WHERE id = $1", eid)
    e = await repo.prendi_prossimo(_RUNNER, "/lab")
    assert e is not None
    await repo.picco_in_corso(eid, e.tentativo, 1.8)
    await repo.interrotti(_RUNNER, 300, max_ripresi=2)
    assert sorted(await repo.picchi_gb(e.identita)) == [1.1, 1.8]


async def test_il_programma_aggiorna_i_parametri_di_una_corsa_in_coda(
    reset_db: None, pg_pool: object
) -> None:
    """#871: una riga in coda col glob di prima prende l'ingresso dai prerequisiti."""
    vecchia = repo.Nuova(
        nome="b",
        hazard=None,
        comando="benchmark",
        parametri={"LIMEN_BENCHMARK_SERIE": "/var/lib/limen/reports/lab/**/s_*.csv.gz"},
    )
    assert await repo.accoda_se_nuove([vecchia]) == 1
    [prima] = await repo.lista()
    nuova = repo.Nuova(
        nome="b",
        hazard=None,
        comando="benchmark",
        parametri={"LIMEN_BENCHMARK_SERIE": "dopo:s_*.csv.gz"},
    )
    assert await repo.accoda_se_nuove([nuova]) == 0
    [dopo] = await repo.lista()
    assert dopo.parametri == {"LIMEN_BENCHMARK_SERIE": "dopo:s_*.csv.gz"}
    assert dopo.identita != prima.identita


async def test_gli_ingressi_vengono_dall_ultimo_tentativo_riuscito(
    reset_db: None, pg_pool: object, tmp_path: Path
) -> None:
    """#871: elenco esplicito con le impronte, mai i file di un tentativo fallito."""
    from limen.cli.lab import IngressiMancantiError, risolvi_ingressi

    eid = await _nuovo("Liguria 2019")
    await repo.prendi_prossimo(_RUNNER, str(tmp_path))
    (tmp_path / str(eid) / "1").mkdir(parents=True)
    (tmp_path / str(eid) / "1" / "serie_x.csv.gz").write_bytes(b"rotta")
    await repo.chiudi(eid, stato="fallito", errore="uscito con -9")
    assert await repo.riprova(eid)
    await repo.prendi_prossimo(_RUNNER, str(tmp_path))
    (tmp_path / str(eid) / "2").mkdir(parents=True)
    buona = tmp_path / str(eid) / "2" / "serie_x.csv.gz"
    buona.write_bytes(b"buona")
    await repo.chiudi(eid, stato="finito", metriche={})

    parametri, manifest = await risolvi_ingressi(
        {"LIMEN_BENCHMARK_SERIE": "dopo:serie_*.csv.gz", "ALTRO": "1"},
        ["Liguria 2019"],
        tmp_path,
    )
    assert parametri == {"LIMEN_BENCHMARK_SERIE": str(buona), "ALTRO": "1"}
    [voce] = manifest
    assert (voce["experiment_id"], voce["attempt"], voce["file"]) == (eid, 2, str(buona))
    assert voce["sha256"] == hashlib.sha256(b"buona").hexdigest()

    with pytest.raises(IngressiMancantiError, match="non ha file"):
        await risolvi_ingressi({"V": "dopo:altro_*.csv"}, ["Liguria 2019"], tmp_path)
    with pytest.raises(IngressiMancantiError, match="non è finito"):
        await risolvi_ingressi({"V": "dopo:serie_*.csv.gz"}, ["mai partita"], tmp_path)
    # Senza `dopo:` niente da risolvere.
    assert await risolvi_ingressi({"V": "/x"}, [], tmp_path) == ({"V": "/x"}, [])


async def test_la_migrazione_119_aggiunge_l_impronta_con_gli_indici(
    reset_db: None, pg_pool: object
) -> None:
    from limen.data.db import acquire

    async with acquire() as conn:
        colonne = await conn.fetch(
            "SELECT table_name, column_name, is_nullable FROM information_schema.columns"
            " WHERE table_name IN ('esperimenti', 'esperimenti_tentativi')"
            " AND column_name IN ('fingerprint', 'fingerprint_inputs')"
        )
        indici = {
            r["indexname"]
            for r in await conn.fetch(
                "SELECT indexname FROM pg_indexes WHERE tablename LIKE 'esperimenti%'"
            )
        }
    assert {(r["table_name"], r["column_name"]) for r in colonne} == {
        ("esperimenti", "fingerprint"),
        ("esperimenti", "fingerprint_inputs"),
        ("esperimenti_tentativi", "fingerprint"),
        ("esperimenti_tentativi", "fingerprint_inputs"),
    }
    assert all(r["is_nullable"] == "YES" for r in colonne)
    assert {
        "esperimenti_fingerprint_idx",
        "esperimenti_tentativi_fingerprint_idx",
        "esperimenti_issue_idx",
    } <= indici


async def test_l_impronta_trova_le_corse_gia_fatte_e_la_storia_le_racconta(
    reset_db: None, pg_pool: object
) -> None:
    impronta = "ab" * 32
    eid = await repo.aggiungi(
        repo.Nuova(
            nome="C9 Liguria",
            hazard="landslide",
            comando="backtest",
            parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
            issue=871,
            fingerprint=impronta,
            fingerprint_inputs={"schema": 1},
        )
    )
    # In coda: la riga conta, senza tentativo.
    [coda] = await repo.runs_with_fingerprint(impronta)
    assert (coda.experiment_id, coda.state, coda.attempt) == (eid, "in_coda", None)

    assert await repo.prendi_prossimo(_RUNNER, "/lab") is not None
    await repo.set_attempt_fingerprint(eid, 1, impronta, {"schema": 1, "code": {"commit": "x"}})
    await repo.chiudi(eid, stato="finito", metriche={"carico": 0.31}, commit_sha="x")
    assert await repo.decidi(eid, "NO-GO", "carico 31 %")
    # Un tentativo chiuso non prende un'impronta nuova.
    await repo.set_attempt_fingerprint(eid, 1, "cd" * 32, {})

    [fatta] = await repo.runs_with_fingerprint(impronta)
    assert (fatta.state, fatta.attempt, fatta.decision, fatta.decision_note) == (
        "finito",
        1,
        "NO-GO",
        "carico 31 %",
    )
    assert await repo.runs_with_fingerprint("cd" * 32) == []

    riga = await repo.dettaglio(eid)
    assert riga is not None and riga.identita is not None
    for storia in (
        await repo.history(issue=871),
        await repo.history(key=impronta[:12]),
        await repo.history(key=riga.identita[:12]),
    ):
        [e] = storia
        assert e["id"] == eid and e["decision"] == "NO-GO" and e["metrics"] == {"carico": 0.31}
        assert e["fingerprint"] == impronta
        [t] = e["attempts"]
        assert t["state"] == "finito" and t["fingerprint"] == impronta and t["commit"] == "x"
    assert await repo.history(issue=1) == []
    with pytest.raises(ValueError):
        await repo.history()


async def test_l_istantanea_dei_dati_e_l_ultima_versione_per_coppia(
    reset_db: None, pg_pool: object
) -> None:
    from limen.data.db import acquire

    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO dataset_versions (source, dataset, version, fetched_at) VALUES"
            " ('nasa', 'firms_hotspots', 'v1', now() - interval '1 day'),"
            " ('nasa', 'firms_hotspots', 'v2', now()),"
            " ('ispra', 'iffi', 'x', now())"
        )
    assert await repo.data_snapshot() == {"ispra/iffi": "x", "nasa/firms_hotspots": "v2"}
