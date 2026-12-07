"""Il bot per comune contro PostGIS vero (#838): iscrizioni, stato, /stop."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import SecretStr

from limen.config.settings import TelegramChannelSettings, TelegramSubscriptionsSettings
from limen.data.db import acquire
from limen.data.repos import telegram_subscriptions_repo as subs
from limen.notifications.telegram_bot import handle

pytestmark = pytest.mark.integration

_CFG = TelegramChannelSettings(
    bot_token=SecretStr("1:x"),
    subscriptions=TelegramSubscriptionsSettings(enabled=True, max_municipalities=2),
)
CHAT = 4242


async def _seed() -> None:
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, geom) VALUES ('it-test','Test', "
            "ST_Multi(ST_GeomFromText('POLYGON((0 0,0 4,4 4,4 0,0 0))',4326)))"
        )
        for code, nome, x in [
            ("C001", "San Marco", 0),
            ("C002", "San Marco", 1),
            ("C003", "Bari", 2),
        ]:
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1, $2, 'it-test', "
                "ST_Multi(ST_MakeEnvelope($3::float8, 0, $3::float8 + 1, 1, 4326)))",
                code,
                nome,
                float(x),
            )
        await conn.execute("SELECT refresh_mv_latest_risk()")


def _msg(text: str | None = None, **extra: Any) -> dict[str, Any]:
    m: dict[str, Any] = {
        "chat": {"id": CHAT, "type": "private"},
        "from": {"id": CHAT, "is_bot": False},
        **extra,
    }
    if text is not None:
        m["text"] = text
    return {"update_id": 1, "message": m}


async def test_la_posizione_iscrive_al_comune_e_non_si_salva(
    reset_db: None, pg_pool: object
) -> None:
    await _seed()
    [r] = await handle(_msg(location={"longitude": 2.5, "latitude": 0.5}), _CFG)
    assert "Bari" in r.text and "Iscritto" in r.text
    assert [c.istat_code for c in await subs.subscriptions_of(CHAT)] == ["C003"]
    async with acquire() as conn:
        colonne = await conn.fetch(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name IN ('telegram_chats', 'telegram_subscriptions')"
        )
    assert not {c["column_name"] for c in colonne} & {"lon", "lat", "geom", "location"}
    [fuori] = await handle(_msg(location={"longitude": 50.0, "latitude": 50.0}), _CFG)
    assert "Non trovo" in fuori.text


async def test_omonimi_pulsanti_e_tetto_dei_comuni(reset_db: None, pg_pool: object) -> None:
    await _seed()
    [scelta] = await handle(_msg("/comune San Marco"), _CFG)
    assert [d for _, d in scelta.buttons] == ["sub:C001", "sub:C002"]
    cb = {
        "update_id": 2,
        "callback_query": {"id": "q", "data": "sub:C002", "message": {"chat": {"id": CHAT}}},
    }
    [ok] = await handle(cb, _CFG)
    assert ok.callback_id == "q" and "ISTAT C002" in ok.text
    [bari] = await handle(_msg("/comune bari"), _CFG)
    assert "Iscritto" in bari.text
    [pieno] = await handle(_msg("/comune San Marco"), _CFG)
    assert pieno.buttons
    cb["callback_query"]["data"] = "sub:C001"
    [troppi] = await handle(cb, _CFG)
    assert "Hai già 2 comuni" in troppi.text


async def test_stato_dice_non_misurato_mai_nessun_pericolo(reset_db: None, pg_pool: object) -> None:
    await _seed()
    await handle(_msg("/comune Bari"), _CFG)
    [r] = await handle(_msg("/stato"), _CFG)
    assert "non misurato" in r.text and "Nessuno" not in r.text


async def test_preferenze_e_filtro_dei_destinatari(reset_db: None, pg_pool: object) -> None:
    await _seed()
    await handle(_msg("/comune Bari"), _CFG)
    [r] = await handle(_msg("/pericoli incendio"), _CFG)
    assert "incendio" in r.text
    assert await subs.recipients(["C003"], "landslide") == []
    [(prefs, codes)] = await subs.recipients(["C003", "C001"], "wildfire")
    assert prefs.chat_id == CHAT and codes == ["C003"]
    await handle(_msg("/soglia molto alto"), _CFG)
    # Esplicito: riletto dopo un riavvio, lo stesso comando non inverte niente.
    await handle(_msg("/previsioni sì"), _CFG)
    await handle(_msg("/previsioni sì"), _CFG)
    p = await subs.prefs_of(CHAT)
    assert p is not None and (p.min_level, p.forecasts, p.daily_summary) == (
        "VeryHigh",
        True,
        False,
    )


async def test_stop_cancella_tutto(reset_db: None, pg_pool: object) -> None:
    await _seed()
    await handle(_msg("/comune Bari"), _CFG)
    [r] = await handle(_msg("/stop"), _CFG)
    assert "cancellato" in r.text
    assert await subs.prefs_of(CHAT) is None
    assert await subs.subscriptions_of(CHAT) == []
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM telegram_subscriptions") == 0


async def test_rimuovi_e_messaggi_di_altri_bot(reset_db: None, pg_pool: object) -> None:
    await _seed()
    await handle(_msg("/comune Bari"), _CFG)
    [r] = await handle(_msg("/rimuovi Bari"), _CFG)
    assert "Tolto" in r.text and await subs.subscriptions_of(CHAT) == []
    bot = _msg("/comune Bari")
    bot["message"]["from"]["is_bot"] = True
    assert await handle(bot, _CFG) == []


async def test_nei_gruppi_il_testo_libero_non_e_un_comune(reset_db: None, pg_pool: object) -> None:
    await _seed()
    gruppo = _msg("Bari")
    gruppo["message"]["chat"] = {"id": -100, "type": "supergroup"}
    assert await handle(gruppo, _CFG) == []
    [r] = await handle(_msg("Bari"), _CFG)
    assert "Iscritto" in r.text


async def test_la_coda_rispetta_la_dedup_per_chat_e_le_salite_di_classe(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bari Alto alle 10, ancora Alto alle 11: un messaggio; Molto alto: un altro.

    Le previsioni vanno solo a chi le ha chieste, e un'allerta non le zittisce.
    """
    from datetime import UTC, datetime, timedelta

    from limen.core.models.hazard import HazardType
    from limen.core.models.risk import RiskLevel
    from limen.notifications import telegram_subscribers as ch

    async def tags(cells: list[str]) -> tuple[dict[str, list[str]], dict[str, str]]:
        istat = {"c1": ["C003"], "c2": ["C003"], "c9": ["C002"]}
        return {c: istat[c] for c in cells}, {"C003": "Bari", "C002": "San Marco"}

    monkeypatch.setattr(ch, "comune_tags_all", tags)
    await _seed()
    await handle(_msg("/comune Bari"), _CFG)
    await subs.subscribe(777, "C001", max_municipalities=5)

    async def giro(level: RiskLevel, forecast: ch.Forecast | None = None) -> int:
        return await ch.enqueue(
            [("c1", level), ("c2", RiskLevel.Moderate), ("c9", RiskLevel.VeryHigh)],
            hazard=HazardType.LANDSLIDE,
            aoi_id="it-test",
            map_base_url="https://limen.test",
            window=timedelta(hours=3),
            forecast=forecast,
        )

    assert await giro(RiskLevel.High) == 1
    assert await giro(RiskLevel.High) == 0
    assert await giro(RiskLevel.VeryHigh) == 1
    assert await giro(RiskLevel.Moderate) == 0
    previsione = ch.Forecast(72, datetime(2026, 12, 10, 12, tzinfo=UTC))
    assert await giro(RiskLevel.High, previsione) == 0  # non le ha chieste
    await handle(_msg("/previsioni sì"), _CFG)
    assert await giro(RiskLevel.High, previsione) == 1
    assert await giro(RiskLevel.High, previsione) == 0
    righe = await subs.pending(limit=10, max_age=timedelta(hours=1), max_attempts=5)
    assert [r.chat_id for r in righe] == [CHAT, CHAT, CHAT]
    assert "Bari" in righe[0].text and "San Marco" not in righe[0].text
    assert "previsione frana a +72 h" in righe[2].text
    # Un messaggio morto (tentativi finiti) non conta come detto: l'allerta riparte.
    async with acquire() as conn:
        await conn.execute("UPDATE telegram_outbox SET attempts = 5")
    assert await giro(RiskLevel.VeryHigh) == 1
    # Una chat sparita fra la lettura e la scrittura non toglie niente alle altre.
    await subs.delete_chat(CHAT)
    assert await giro(RiskLevel.VeryHigh) == 0


async def test_il_riepilogo_va_solo_a_chi_lo_ha_chiesto(reset_db: None, pg_pool: object) -> None:
    from datetime import timedelta

    from limen.notifications.telegram_subscribers import enqueue_daily_summaries

    await _seed()
    await handle(_msg("/comune Bari"), _CFG)
    await subs.subscribe(777, "C001", max_municipalities=5)
    assert await enqueue_daily_summaries() == 0
    await handle(_msg("/riepilogo sì"), _CFG)
    assert await enqueue_daily_summaries() == 1
    [r] = await subs.pending(limit=10, max_age=timedelta(hours=1), max_attempts=5)
    assert r.chat_id == CHAT and "riepilogo del giorno" in r.text and "non misurato" in r.text


async def test_il_bot_spedisce_la_coda_e_toglie_chi_lo_ha_bloccato(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    from datetime import timedelta

    import httpx
    import respx

    from limen.integrations._http import SharedHttpClient
    from limen.notifications.telegram_bot import TelegramBot

    await _seed()
    for chat in (1, 2, 3):
        await subs.subscribe(chat, "C003", max_municipalities=5)
        await subs.enqueue(chat, f"ciao {chat}", "landslide", [("C003", "High")])
    cfg = TelegramChannelSettings(
        bot_token=SecretStr("1:x"),
        api_base_url="https://tg.test",
        subscriptions=TelegramSubscriptionsSettings(enabled=True, max_messages_per_second=30),
    )

    def risposta(request: httpx.Request) -> httpx.Response:
        chat = json.loads(request.content)["chat_id"]
        if chat == 2:
            return httpx.Response(403, json={"ok": False, "description": "bot was blocked"})
        if chat == 3:
            return httpx.Response(
                429, json={"ok": False, "description": "x", "parameters": {"retry_after": 9}}
            )
        return httpx.Response(200, json={"ok": True, "result": {}})

    await SharedHttpClient.aclose()
    with respx.mock:
        route = respx.post("https://tg.test/bot1:x/sendMessage").mock(side_effect=risposta)
        assert await TelegramBot(cfg).drain_once() == 9
    await SharedHttpClient.aclose()
    assert route.call_count == 3
    assert await subs.prefs_of(2) is None
    [resta] = await subs.pending(limit=10, max_age=timedelta(hours=1), max_attempts=5)
    assert resta.chat_id == 3
    async with acquire() as conn:
        # Il 429 non è colpa del messaggio: niente tentativi consumati.
        assert await conn.fetchval("SELECT attempts FROM telegram_outbox WHERE chat_id = 3") == 0
        assert await conn.fetchval(
            "SELECT sent_at IS NOT NULL FROM telegram_outbox WHERE chat_id = 1"
        )


async def test_un_comune_senza_celle_sue_riceve_le_allerte(reset_db: None, pg_pool: object) -> None:
    """Atrani non ha un centro di cella: prende le celle che lo toccano (067)."""
    from limen.data.repos.comune_risk import comune_tags_all

    await _seed()
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES "
            "('it-test|0|0', 'it-test', 0, 0, ST_MakeEnvelope(2.1, 0.1, 2.2, 0.2, 4326), 1.0)"
        )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code) VALUES ('it-test|0|0', 'C003')"
        )
        await conn.execute(
            "INSERT INTO cell_comune_extra (cell_id, istat_code) VALUES ('it-test|0|0', 'C002')"
        )
    per_cella, nomi = await comune_tags_all(["it-test|0|0"])
    assert per_cella == {"it-test|0|0": ["C002", "C003"]} and nomi["C003"] == "Bari"
