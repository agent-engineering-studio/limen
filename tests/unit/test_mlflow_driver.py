"""Il driver Postgres del registro MLflow c'è, con l'indirizzo scritto come nel `.env`."""

from __future__ import annotations

import pytest


def test_un_indirizzo_postgres_semplice_trova_il_suo_driver() -> None:
    sqlalchemy = pytest.importorskip("sqlalchemy")
    engine = sqlalchemy.create_engine("postgresql://u:p@localhost/mlflow")
    assert engine.dialect.driver == "psycopg2"
