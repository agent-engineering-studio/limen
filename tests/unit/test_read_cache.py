"""Le letture aggregate dalla cache dell'ultimo calcolo (`core.read_cache`).

Quadro nazionale e classifica dei comuni si calcolano una volta per impronta;
la cache non è mai una fonte, e un calcolo fallito non diventa un quadro calmo.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from limen.core import read_cache


class _Cache:
    def __init__(self, *, broken: bool = False) -> None:
        self.store: dict[str, Any] = {}
        self.ttl: dict[str, int] = {}
        self.broken = broken

    async def get_json(self, key: str) -> Any | None:
        if self.broken:
            raise ConnectionError("app_cache giù")
        return self.store.get(key)

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None:
        if self.broken:
            raise ConnectionError("app_cache giù")
        self.store[key] = value
        self.ttl[key] = ttl_seconds

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


def _stamp(value: str | None) -> Any:
    async def _read() -> str | None:
        return value

    return _read


def _counting(result: Any) -> tuple[list[int], Any]:
    calls: list[int] = []

    async def _load() -> Any:
        calls.append(1)
        return result

    return calls, _load


async def test_same_stamp_same_params_computes_once() -> None:
    cache = _Cache()
    calls, load = _counting({"n": 1})
    for _ in range(3):
        out = await read_cache.cached_read(cache, "t", {"h": "flood"}, load, stamp=_stamp("s1"))
        assert out == read_cache.CachedRead({"n": 1})
    assert len(calls) == 1
    key = next(k for k in cache.store if k.endswith(":s1"))
    assert cache.ttl[key] == read_cache.READ_CACHE_TTL_SECONDS


async def test_a_new_sweep_or_other_params_recompute() -> None:
    cache = _Cache()
    calls, load = _counting({"n": 1})
    await read_cache.cached_read(cache, "t", {"h": "flood"}, load, stamp=_stamp("s1"))
    await read_cache.cached_read(cache, "t", {"h": "flood"}, load, stamp=_stamp("s2"))
    await read_cache.cached_read(cache, "t", {"h": "wildfire"}, load, stamp=_stamp("s2"))
    assert len(calls) == 3


async def test_a_broken_cache_is_bypassed_not_an_error() -> None:
    calls, load = _counting([1, 2])
    out = await read_cache.cached_read(_Cache(broken=True), "t", {}, load, stamp=_stamp("s1"))
    assert out.value == [1, 2] and not out.stale
    assert len(calls) == 1


async def test_no_stamp_computes_without_caching() -> None:
    cache = _Cache()
    calls, load = _counting({"n": 1})
    await read_cache.cached_read(cache, "t", {}, load, stamp=_stamp(None))
    await read_cache.cached_read(cache, "t", {}, load, stamp=_stamp(None))
    assert len(calls) == 2
    assert cache.store == {}


async def test_a_failed_compute_serves_the_last_good_one_marked_stale() -> None:
    cache = _Cache()
    _calls, load = _counting({"totals": {"high_or_above": 3}})
    await read_cache.cached_read(cache, "t", {"h": "flood"}, load, stamp=_stamp("s1"))

    async def _boom() -> Any:
        raise TimeoutError("statement timeout")

    out = await read_cache.cached_read(cache, "t", {"h": "flood"}, _boom, stamp=_stamp("s2"))
    assert out == read_cache.CachedRead({"totals": {"high_or_above": 3}}, stale=True)
    last = read_cache.last_good_key("t", read_cache.build_id(), {"h": "flood"})
    assert cache.ttl[last] == read_cache.LAST_GOOD_TTL_SECONDS


async def test_a_failed_compute_without_a_last_good_one_stays_an_error() -> None:
    """Niente di calcolato prima: un quadro vuoto si leggerebbe «calmo» (#143)."""

    async def _boom() -> Any:
        raise TimeoutError("statement timeout")

    with pytest.raises(TimeoutError):
        await read_cache.cached_read(_Cache(), "t", {}, _boom, stamp=_stamp("s1"))


async def test_concurrent_requests_share_one_compute() -> None:
    cache = _Cache()
    calls: list[int] = []
    gate = asyncio.Event()

    async def _slow() -> Any:
        calls.append(1)
        await gate.wait()
        return {"ok": True}

    tasks = [
        asyncio.create_task(read_cache.cached_read(cache, "t", {}, _slow, stamp=_stamp("s1")))
        for _ in range(5)
    ]
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    gate.set()
    assert [r.value for r in await asyncio.gather(*tasks)] == [{"ok": True}] * 5
    assert len(calls) == 1
    assert read_cache._inflight == {}


async def test_a_new_stamp_mid_compute_joins_the_running_one() -> None:
    """Durante lo sweep l'impronta cambia a ogni AOI scritta: le richieste che
    arrivano non avviano un calcolo nuovo, aspettano quello in corso, che
    salva sotto l'impronta letta prima di cominciare."""
    cache = _Cache()
    calls: list[int] = []
    gate = asyncio.Event()

    async def _slow() -> Any:
        calls.append(1)
        await gate.wait()
        return {"ok": True}

    first = asyncio.create_task(read_cache.cached_read(cache, "t", {}, _slow, stamp=_stamp("s1")))
    await asyncio.sleep(0)
    second = asyncio.create_task(read_cache.cached_read(cache, "t", {}, _slow, stamp=_stamp("s2")))
    await asyncio.sleep(0)
    gate.set()
    await asyncio.gather(first, second)
    assert len(calls) == 1
    assert [k.rsplit(":", 1)[1] for k in cache.store] == ["s1", "last"]


async def test_store_false_keeps_the_value_out_of_the_cache() -> None:
    cache = _Cache()
    _calls, load = _counting({"comuni": []})
    out = await read_cache.cached_read(
        cache, "t", {}, load, stamp=_stamp("s1"), store=lambda v: bool(v["comuni"])
    )
    assert out.value == {"comuni": []}
    assert cache.store == {}


async def test_a_name_search_bypasses_the_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.data.repos import comune_risk

    seen: list[dict[str, Any]] = []

    async def _top(**kwargs: Any) -> list[dict[str, Any]]:
        seen.append(kwargs)
        return []

    monkeypatch.setattr(comune_risk, "top_comuni", _top)
    cache = _Cache()
    out = await read_cache.cached_top_comuni(
        cache,
        aoi_id=None,
        limit=10_000,
        query="Bari",
        order="now",
        hazard=None,
        to_json=lambda rows: {"comuni": rows},
    )
    assert out.value == {"comuni": []}
    assert cache.store == {}
    assert seen[0]["limit"] == read_cache.MAX_COMUNI


def test_the_build_id_carries_the_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_COMMIT", "abc1234")
    assert read_cache.build_id().endswith("+abc1234")


def test_the_key_is_canonical_and_carries_version_and_stamp() -> None:
    a = read_cache.cache_key("t", "1.0", {"b": 1, "a": None}, "s1")
    b = read_cache.cache_key("t", "1.0", {"a": None, "b": 1}, "s1")
    assert a == b
    assert a != read_cache.cache_key("t", "1.1", {"a": None, "b": 1}, "s1")
    assert a.endswith(":s1")
