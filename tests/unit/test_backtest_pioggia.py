"""Il backtest frane non misura il motore su una pioggia che non è arrivata (#122)."""

from __future__ import annotations


def test_la_pioggia_tutta_a_zero_non_e_una_misura() -> None:
    """Un modello che l'archivio non serve risponde con valori nulli, letti
    come 0 mm: il 7 ottobre 2026 il backtest frane ha misurato così un
    novembre ligure asciutto, quello delle alluvioni del 2019."""
    from datetime import UTC, datetime

    from limen.cli.backtest import compatta, rain_was_measured
    from limen.core.models.risk import RainfallSample

    t = datetime(2019, 11, 23, tzinfo=UTC)
    asciutto = [[RainfallSample(timestamp=t, precipitation_mm=0.0)] for _ in range(3)]
    assert rain_was_measured(compatta(asciutto)) is False
    piove = [*asciutto, [RainfallSample(timestamp=t, precipitation_mm=4.2)]]
    assert rain_was_measured(compatta(piove)) is True
    non_misurata = [[RainfallSample(timestamp=t, precipitation_mm=None)]]
    assert rain_was_measured(compatta(non_misurata)) is False


def test_la_serie_compatta_da_la_stessa_finestra_della_lista() -> None:
    """#826: la Lombardia di un anno non entrava nella VM da 8 GB. La serie
    compatta deve rendere, campione per campione, la finestra che il filtro
    sulla lista rendeva — altrimenti le serie già misurate non si confrontano."""
    import random
    from datetime import UTC, datetime, timedelta

    from limen.cli.backtest import compatta
    from limen.integrations.openmeteo.dtos import WeatherSample

    rnd = random.Random(826)
    t0 = datetime(2019, 1, 1, tzinfo=UTC)
    campioni = [
        WeatherSample(
            timestamp=t0 + timedelta(hours=h),
            precipitation_mm=round(rnd.random() * 7, 2) if rnd.random() < 0.3 else 0.0,
        )
        for h in range(24 * 40)
    ]
    (serie,) = compatta([campioni])
    for as_of_h, ore in ((0, 48), (47, 48), (500, 72), (24 * 40 + 5, 120), (-3, 48)):
        a = t0 + timedelta(hours=as_of_h)
        da = a - timedelta(hours=ore)
        attesi = [(c.timestamp, c.precipitation_mm) for c in campioni if da <= c.timestamp <= a]
        assert [(s.timestamp, s.precipitation_mm) for s in serie.finestra(da, a)] == attesi


def test_i_nodi_con_le_stesse_ore_le_condividono() -> None:
    from datetime import UTC, datetime, timedelta

    from limen.cli.backtest import compatta
    from limen.integrations.openmeteo.dtos import WeatherSample

    t0 = datetime(2019, 1, 1, tzinfo=UTC)
    nodo = [WeatherSample(timestamp=t0 + timedelta(hours=h)) for h in range(5)]
    corto = nodo[:3]
    a, b, c = compatta([nodo, list(nodo), corto])
    assert a.ore is b.ore
    assert c.ore == a.ore[:3]
    assert len(c.mm) == 3


def test_gli_antecedenti_come_li_legge_lo_sweep() -> None:
    """Pioggia dei 30 giorni fino al giorno compreso, umidità media sulle 48 ore."""
    from datetime import UTC, datetime, timedelta

    from limen.cli.backtest import Antecedenti
    from limen.integrations.openmeteo.dtos import WeatherSample

    t0 = datetime(2019, 11, 1, tzinfo=UTC)
    campioni = [
        WeatherSample(
            timestamp=t0 + timedelta(hours=h),
            precipitation_mm=1.0 if h % 24 == 12 else 0.0,
            soil_moisture_0_7_cm=0.20 if h < 24 * 33 else 0.40,
        )
        for h in range(24 * 35)
    ]
    a = Antecedenti.da_serie(campioni)
    t = t0 + timedelta(days=34, hours=12)
    # Un millimetro al giorno, trenta giorni fino al giorno di t compreso.
    assert a.api(t) == 30.0
    # Le ultime 48 ore: metà a 0,20 e metà a 0,40, quasi.
    suolo = a.suolo(t)
    assert suolo is not None and 0.30 < suolo < 0.40
    # Prima che la serie cominci non si inventa niente.
    assert a.api(t0 - timedelta(days=60)) is None
    assert a.suolo(t0 - timedelta(days=60)) is None


def test_un_archivio_radar_senza_ore_misurate_non_e_una_misura() -> None:
    # Il mirror SRI sul disco parte dal 2017: una finestra del 2010 legge
    # zero fotogrammi, ogni ora resta del modello e il report direbbe «radar».
    from datetime import UTC, datetime

    from limen.cli.backtest import radar_ha_misurato

    t = datetime(2010, 5, 1, tzinfo=UTC)
    assert not radar_ha_misurato({})
    assert not radar_ha_misurato({t: [None, None]})
    assert radar_ha_misurato({t: [None, 0.0]})
