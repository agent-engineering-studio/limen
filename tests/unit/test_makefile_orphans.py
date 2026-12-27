"""`make up` e `make deploy` tolgono il vecchio `limen-worker` (#884).

Il servizio `worker` è diventato `core`: senza `--remove-orphans` il container
vecchio resta, con il suo scheduler, accanto a quello nuovo. Il Makefile chiama
soltanto gli script: lo stack sta in `scripts/stack.sh`, il deploy in
`scripts/deploy.sh`.
"""

from __future__ import annotations

import re
from pathlib import Path

RADICE = Path(__file__).resolve().parents[2]
MAKEFILE = (RADICE / "Makefile").read_text(encoding="utf-8")
STACK = (RADICE / "scripts" / "stack.sh").read_text(encoding="utf-8")
DEPLOY = (RADICE / "scripts" / "deploy.sh").read_text(encoding="utf-8")


def _ricetta(bersaglio: str) -> str:
    m = re.search(rf"^{bersaglio}:.*?(?=^\S|\Z)", MAKEFILE, re.S | re.M)
    assert m, bersaglio
    return m.group(0)


def test_il_makefile_chiama_gli_script() -> None:
    for bersaglio in ("up", "down", "build"):
        assert f"scripts/stack.sh {bersaglio}" in _ricetta(bersaglio)
    assert "scripts/deploy.sh" in _ricetta("deploy")


def test_up_toglie_gli_orfani() -> None:
    assert "up -d --remove-orphans" in STACK


def test_deploy_toglie_gli_orfani_con_i_file_dello_stack() -> None:
    assert "up -d --no-deps --remove-orphans" in DEPLOY
    assert "scripts/stack.sh" in DEPLOY


def test_meteo_e_irene_stanno_nel_progetto_limen() -> None:
    """Un `up --remove-orphans` senza i loro file cancellerebbe i loro container."""
    assert "docker-compose.meteo.yml" in STACK
    assert "docker-compose.irene.yml" in STACK
    radice = RADICE / "infra/docker"
    for nome in ("docker-compose.meteo.yml", "docker-compose.irene.yml"):
        testo = (radice / nome).read_text(encoding="utf-8")
        assert not re.search(r"^name:", testo, re.M), nome
        assert "external: true" not in testo, nome


def test_deploy_riavvia_le_tile_dopo_una_migrazione() -> None:
    """pg_tileserv legge il catalogo all'avvio: una colonna nuova non si vedrebbe."""
    ricrea = DEPLOY.index('compose up -d --no-deps --remove-orphans "${services[@]}"')
    assert DEPLOY.index('[ "$migrations" = 0 ] || compose restart pg_tileserv') > ricrea
    mac = (RADICE / "scripts" / "mac.sh").read_text(encoding="utf-8")
    assert mac.index("compose restart pg_tileserv") > mac.index('"${vista[@]}"; then')
