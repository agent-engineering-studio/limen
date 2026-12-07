"""La memoria degli eventi (#829): analoghi deterministici e senza leakage."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest
import yaml

from limen.cli import analogs as cli
from limen.cli.catalogo_verita import csv_gz, leggi_csv_gz
from limen.core import analogs as an
from limen.core.catalogo_verita import Evento, Periodo
from limen.core.models.hazard import HazardType

AT = datetime(2024, 10, 20, 12, tzinfo=UTC)
CFG = an.config()
H = CFG.hazards[HazardType.LANDSLIDE]


def _evento(
    chiave: str,
    quando: datetime,
    *,
    episodio: str | None = None,
    istat: str = "001",
    regione: str = "it-a",
    periodo: Periodo = "prova",
    hazard: HazardType = HazardType.LANDSLIDE,
) -> Evento:
    return Evento(
        hazard=hazard,
        quando=quando,
        istat=istat,
        regione=regione,
        precisione_ora="T3",
        precisione_luogo="P1",
        fonte="franeitalia",
        chiave=chiave,
        fonti=("franeitalia",),
        segnalazioni=1,
        episodio=episodio or f"ep-{chiave}",
        periodo=periodo,
    )


def _luogo(x_km: float = 0.0, *, regione: str = "it-a", static: float | None = 0.5) -> an.Place:
    return an.Place(
        region=regione, x_m=x_km * 1000, y_m=0.0, lon=15.0, lat=40.0, static=static, istat="q"
    )


def _query(sig: an.Signature | None = None, at: datetime = AT) -> an.Query:
    return an.Query(
        hazard=HazardType.LANDSLIDE, at=at, place=_luogo(), signature=sig or an.Signature()
    )


def _ammessi(
    eventi: list[Evento],
    *,
    purpose: an.Purpose = "operational",
    exclude_episodes: tuple[str, ...] = (),
) -> tuple[list[Evento], an.Exclusions]:
    return an.eligible(
        eventi,
        hazard=HazardType.LANDSLIDE,
        at=AT,
        h=H,
        purpose=purpose,
        exclude_episodes=exclude_episodes,
    )


def test_la_configurazione_copre_ogni_pericolo() -> None:
    assert set(CFG.hazards) == set(HazardType)
    for h in CFG.hazards.values():
        assert h.embargo_hours > 0


def test_embargo_stretto_al_confine() -> None:
    limite = AT - timedelta(hours=H.embargo_hours)
    eventi = [
        _evento("al-limite", limite),
        _evento("un-secondo-prima", limite - timedelta(seconds=1)),
        _evento("dopo", AT + timedelta(days=1)),
    ]
    ammessi, ex = _ammessi(eventi)
    assert [e.chiave for e in ammessi] == ["un-secondo-prima"]
    assert ex.not_before_cutoff == 2


def test_l_episodio_della_domanda_esce_per_intero() -> None:
    # Lo stesso episodio comincia ben prima dell'embargo e arriva all'istante:
    # nemmeno i suoi eventi più vecchi possono fare da analogo.
    vecchio = AT - timedelta(days=30)
    eventi = [
        _evento("inizio", vecchio, episodio="ep-corrente"),
        _evento("mezzo", AT - timedelta(days=8), episodio="ep-corrente"),
        _evento("se-stesso", AT, episodio="ep-corrente"),
        _evento("altro", vecchio, episodio="ep-altro"),
    ]
    ammessi, ex = _ammessi(eventi)
    assert [e.chiave for e in ammessi] == ["altro"]
    assert ex.open_episode == 2
    assert "ep-corrente" in ex.excluded_episodes


def test_un_episodio_indicato_esce_per_intero() -> None:
    vecchio = AT - timedelta(days=60)
    eventi = [
        _evento("a", vecchio, episodio="ep-x"),
        _evento("b", vecchio + timedelta(hours=1), episodio="ep-x"),
        _evento("c", vecchio, episodio="ep-y"),
    ]
    ammessi, ex = _ammessi(eventi, exclude_episodes=("ep-x",))
    assert [e.chiave for e in ammessi] == ["c"]
    assert ex.excluded_episode == 2


def test_la_calibrazione_non_vede_la_prova_congelata() -> None:
    vecchio = AT - timedelta(days=400)
    eventi = [
        _evento("cal", vecchio, periodo="calibrazione"),
        _evento("prova", vecchio, periodo="prova"),
        _evento("escluso", vecchio, periodo="escluso"),
    ]
    cal, ex = _ammessi(eventi, purpose="calibration")
    assert [e.chiave for e in cal] == ["cal"]
    assert ex.frozen_period == 2
    tutti, _ = _ammessi(eventi, purpose="test")
    assert len(tutti) == 3


def test_solo_lo_stesso_pericolo() -> None:
    vecchio = AT - timedelta(days=60)
    eventi = [_evento("f", vecchio, hazard=HazardType.FLOOD), _evento("l", vecchio)]
    ammessi, ex = _ammessi(eventi)
    assert [e.chiave for e in ammessi] == ["l"]
    assert ex.other_hazard == 1


def test_un_evento_dopo_l_istante_non_tiene_aperto_un_episodio_di_altro_pericolo() -> None:
    vecchio = AT - timedelta(days=60)
    eventi = [
        _evento("l", vecchio, episodio="ep-comune"),
        _evento("f", AT, episodio="ep-comune", hazard=HazardType.FLOOD),
    ]
    ammessi, _ = _ammessi(eventi)
    assert [e.chiave for e in ammessi] == ["l"]


def test_luogo_ignoto_e_troppo_lontano() -> None:
    vecchio = AT - timedelta(days=60)
    eventi = [
        _evento("vicino", vecchio, istat="1"),
        _evento("lontano-altra-regione", vecchio, istat="2"),
        _evento("lontano-stessa-regione", vecchio, istat="3"),
        _evento("senza-luogo", vecchio, istat="4"),
    ]
    oltre = H.max_distance_km + 1
    luoghi = {
        "1": _luogo(10),
        "2": _luogo(oltre, regione="it-b"),
        "3": _luogo(oltre),
    }
    ex = an.Exclusions()
    candidati = an.located(eventi, luoghi, _query(), H, ex)
    assert [c.event.chiave for c in candidati] == ["vicino", "lontano-stessa-regione"]
    assert (ex.unplaced, ex.too_far) == (1, 1)


def test_un_analogo_per_episodio_ordinato_e_deterministico() -> None:
    vecchio = AT - timedelta(days=365)
    eventi = [
        _evento("ep1-vicino", vecchio, episodio="ep1", istat="1"),
        _evento("ep1-lontano", vecchio, episodio="ep1", istat="2"),
        _evento("ep2", vecchio, episodio="ep2", istat="3"),
    ]
    luoghi = {"1": _luogo(5), "2": _luogo(150), "3": _luogo(60)}
    q = _query(an.Signature(rain_mm=80.0, antecedent_mm=150.0))
    candidati = an.located(eventi, luoghi, q, H, an.Exclusions())
    firme = [
        an.Signature(rain_mm=80.0, antecedent_mm=150.0),
        an.Signature(rain_mm=80.0, antecedent_mm=150.0),
        an.Signature(rain_mm=10.0, antecedent_mm=20.0),
    ]
    primo = an.rank(candidati, firme, q, CFG, 5, an.Exclusions())
    assert [a.event.chiave for a in primo] == ["ep1-vicino", "ep2"]
    rovescio = an.rank(candidati[::-1], firme[::-1], q, CFG, 5, an.Exclusions())
    assert [a.event.chiave for a in rovescio] == ["ep1-vicino", "ep2"]
    assert primo[0].dissimilarity < primo[1].dissimilarity
    assert an.rank(candidati, firme, q, CFG, 1, an.Exclusions())[0].event.chiave == "ep1-vicino"


def test_non_misurato_esce_dalla_media_non_vale_zero() -> None:
    # Senza la firma il termine non c'è: né «uguale» (0) né «diverso» (1).
    t = an.terms(_query(an.Signature(rain_mm=50.0)), _luogo(0), AT, None, H)
    assert t["rain"] is None
    d, coperto = an.dissimilarity(t, H.weights)
    pesi = H.weights.as_dict()
    atteso = 1 - (pesi["rain"] + pesi["antecedent"] + pesi["fwi"]) / sum(pesi.values())
    assert coperto == pytest.approx(atteso)
    noti = {k: v for k, v in t.items() if v is not None and pesi[k] > 0}
    assert d == pytest.approx(
        sum(pesi[k] * v for k, v in noti.items()) / sum(pesi[k] for k in noti)
    )


def test_sotto_la_copertura_minima_non_e_analogo() -> None:
    testo = CFG.model_dump(mode="json")
    testo["min_weight_coverage"] = 0.99
    cfg = an.read_config(yaml.safe_dump(testo))
    vecchio = AT - timedelta(days=365)
    c = an.Candidate(_evento("x", vecchio), _luogo(1))
    ex = an.Exclusions()
    assert an.rank([c], [None], _query(an.Signature(rain_mm=5.0)), cfg, 5, ex) == []
    assert ex.low_coverage == 1


def test_i_pesi_vengono_dallo_yaml() -> None:
    # Due candidati: uno vicino con pioggia diversa, uno lontano con la stessa.
    vecchio = AT - timedelta(days=365)
    candidati = [
        an.Candidate(_evento("vicino", vecchio), _luogo(1)),
        an.Candidate(_evento("stessa-pioggia", vecchio), _luogo(90)),
    ]
    firme = [an.Signature(rain_mm=0.0), an.Signature(rain_mm=100.0)]
    q = _query(an.Signature(rain_mm=100.0))

    def primo(pesi: dict[an.Term, float]) -> str:
        dati = CFG.model_dump(mode="json")
        dati["hazards"]["landslide"]["weights"] = pesi
        cfg = an.read_config(yaml.safe_dump(dati))
        return an.rank(candidati, firme, q, cfg, 1, an.Exclusions())[0].event.chiave

    zero = dict.fromkeys(H.weights.as_dict(), 0.0)
    assert primo(zero | {"distance": 1.0, "rain": 0.01}) == "vicino"
    assert primo(zero | {"distance": 0.01, "rain": 1.0}) == "stessa-pioggia"


def test_pesi_tutti_nulli_rifiutati() -> None:
    dati = CFG.model_dump(mode="json")
    dati["hazards"]["landslide"]["weights"] = dict.fromkeys(H.weights.as_dict(), 0.0)
    with pytest.raises(ValueError, match="almeno un peso"):
        an.read_config(yaml.safe_dump(dati))


def test_stagione_e_giorno_letto() -> None:
    assert an.season_gap_days(datetime(2023, 12, 31), datetime(2024, 1, 1)) == pytest.approx(
        1, abs=0.5
    )
    assert an.season_gap_days(datetime(2023, 7, 1), datetime(2020, 7, 1)) <= 1
    w = CFG.trigger
    mezzogiorno = datetime(2024, 10, 20, w.reading_hour_utc, tzinfo=UTC)
    assert an.last_reading_day(mezzogiorno, w) == date(2024, 10, 20)
    assert an.last_reading_day(mezzogiorno - timedelta(minutes=1), w) == date(2024, 10, 19)


def test_la_domanda_non_ritrova_mai_se_stessa() -> None:
    # Dall'inizio alla fine: l'evento all'istante, il suo episodio e un vicino
    # identico dentro l'embargo non tornano; torna solo l'episodio vecchio.
    eventi = [
        _evento("se-stesso", AT, episodio="ep-q", istat="1"),
        _evento("gemello", AT - timedelta(days=2), episodio="ep-vicino", istat="1"),
        _evento("storico", AT - timedelta(days=700), episodio="ep-storico", istat="2"),
    ]
    ammessi, ex = _ammessi(eventi)
    q = _query()
    candidati = an.located(ammessi, {"1": _luogo(0), "2": _luogo(30)}, q, H, ex)
    out = an.rank(candidati, [None] * len(candidati), q, CFG, 5, ex)
    assert [a.event.episodio for a in out] == ["ep-storico"]


def test_report_json() -> None:
    vecchio = AT - timedelta(days=365)
    q = _query(an.Signature(rain_mm=40.0))
    c = an.Candidate(_evento("x", vecchio), _luogo(12))
    out = an.rank([c], [an.Signature(rain_mm=30.0)], q, CFG, 3, an.Exclusions())
    corpo = cli.report(
        query=q,
        cell=None,
        purpose="operational",
        cfg=CFG,
        catalogue={"source": "test", "fingerprint": "abc", "events": 1},
        exclusions=an.Exclusions(),
        candidates=1,
        shortlisted=1,
        analogs=out,
    )
    json.dumps(corpo)
    assert corpo["advisory"] is True
    assert corpo["query"]["cutoff"] == an.cutoff(AT, H).isoformat()
    (a,) = corpo["analogs"]
    assert a["rank"] == 1 and a["episode"] == "ep-x"
    assert a["distance_km"] == 12.0
    assert a["signature"]["rain_mm"] == 30.0


def test_il_catalogo_congelato_si_rilegge_uguale() -> None:
    eventi = [
        _evento("a", AT, periodo="calibrazione"),
        _evento("b", AT + timedelta(hours=1), hazard=HazardType.WILDFIRE),
    ]
    assert leggi_csv_gz(csv_gz(eventi)) == eventi
