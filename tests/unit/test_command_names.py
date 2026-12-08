"""I nomi inglesi della CLI e i vecchi nomi italiani come alias nascosti."""

from __future__ import annotations

import argparse
import os
from unittest.mock import patch

import pytest

from limen.cli import main as cli_main
from limen.core import lab as core_lab
from limen.core.command_names import (
    COMMANDS,
    ENV,
    OPTIONS,
    SUBCOMMANDS,
    canonical_arguments,
    translate_argv,
    translate_env,
)


def _subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _options(parser: argparse.ArgumentParser) -> set[str]:
    return {o for a in parser._actions for o in a.option_strings}


def test_every_new_command_is_registered_and_no_old_one_is() -> None:
    commands = _subparsers(cli_main._build_parser())
    assert set(COMMANDS.values()) <= set(commands)
    assert not set(COMMANDS) & set(commands)


def test_every_new_subcommand_and_option_exists_in_the_parser() -> None:
    commands = _subparsers(cli_main._build_parser())
    for command, subs in SUBCOMMANDS.items():
        children = _subparsers(commands[command])
        if children:
            assert set(subs.values()) <= set(children), command
            assert not set(subs) & set(children), command
    for path, options in OPTIONS.items():
        command, _, sub = path.partition(" ")
        parser = commands[command]
        if sub:
            parser = _subparsers(parser)[sub]
        assert set(options.values()) <= _options(parser), path
        assert not set(options) & _options(parser), path


def test_help_does_not_show_the_old_names() -> None:
    parser = cli_main._build_parser()
    testo = parser.format_help()
    for old in ("registra-verifica", "catalogo-verita", "misura-coltivi", "raccolta-eventi"):
        assert old not in testo
    lab = _subparsers(parser)["lab"].format_help()
    for old in ("aggiungi", "decidi", "proponi-da-errori"):
        assert old not in lab


@pytest.mark.parametrize(
    ("argv", "attese"),
    [
        (["record-verification", "a.json"], {"command": "record-verification"}),
        (["truth-catalog"], {"command": "truth-catalog"}),
        (
            [
                "measure",
                "--hazard",
                "wildfire",
                "--feature",
                "slope_deg",
                "--estimate",
                "2021-2023",
                "--verify",
                "2024-2026",
            ],
            {"command": "measure", "pericolo": "wildfire", "stima": "2021-2023"},
        ),
        (
            ["lab", "add", "x", "--command", "verifications-report", "--priority", "3"],
            {"azione": "add", "comando": "verifications-report", "priorita": 3},
        ),
        (["lab", "decide", "12", "GO", "--note", "ok"], {"azione": "decide", "nota": "ok"}),
        (["lab", "propose-from-failures", "--enqueue"], {"accoda": True}),
        (["data", "download", "--all"], {"dati_command": "download", "tutte": True}),
        (["sensor", "quarantine", "--registrant", "a@b.it"], {"registrante": "a@b.it"}),
        (["static-snapshot", "package", "--output", "x"], {"azione": "package"}),
        (["backup", "list"], {"azione": "list"}),
        (["lead-time", "077014", "wildfire", "2026-10-10T15:00+02:00"], {"pericolo": "wildfire"}),
    ],
)
def test_new_names_parse(argv: list[str], attese: dict[str, object]) -> None:
    args = cli_main._build_parser().parse_args(argv)
    for chiave, valore in attese.items():
        assert getattr(args, chiave) == valore


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (["registra-verifica", "a.json"], ["record-verification", "a.json"]),
        (
            ["misura", "--pericolo", "flood", "--stima=2021"],
            ["measure", "--hazard", "flood", "--estimate=2021"],
        ),
        (
            ["lab", "aggiungi", "x", "--comando", "misura-coltivi", "--argomento=--verifica"],
            ["lab", "add", "x", "--command", "measure-crop-burning", "--arg=--verifica"],
        ),
        (
            ["lab", "aggiungi", "x", "--comando=catalogo-verita"],
            ["lab", "add", "x", "--command=truth-catalog"],
        ),
        (["lab", "decidi", "1", "GO", "--nota", "n"], ["lab", "decide", "1", "GO", "--note", "n"]),
        (["lab", "esegui"], ["lab", "run"]),
        (["dati", "scarica", "--tutte"], ["data", "download", "--all"]),
        (["sensore", "ripristina-ca", "--dove", "d"], ["sensor", "restore-ca", "--dir", "d"]),
        (
            ["static-snapshot", "pacchetto", "--uscita", "o"],
            ["static-snapshot", "package", "--output", "o"],
        ),
        (["backup", "elenco"], ["backup", "list"]),
        (["restore", "--conferma", "--chiave", "k"], ["restore", "--confirm", "--key", "k"]),
        (["--version"], ["--version"]),
    ],
)
def test_old_names_are_rewritten(old: list[str], new: list[str]) -> None:
    assert translate_argv(old)[0] == new


def test_new_names_are_left_alone() -> None:
    argv = ["lab", "add", "x", "--command", "measure", "-p", "LIMEN_BACKTEST_AOI=it-puglia"]
    assert translate_argv(argv) == (argv, [])


def test_old_alias_runs_and_warns() -> None:
    seen: list[str] = []

    async def runner() -> int:
        return 0

    with (
        patch.dict(os.environ, {"LIMEN_SENZA_DOTENV": "1"}),
        patch.object(cli_main, "_run_qualita_dati", runner),
        patch.object(cli_main.log, "warning", lambda event, **kw: seen.append(f"{event}:{kw}")),
    ):
        assert cli_main.main(["qualita-dati"]) == 0
    assert any("cli.deprecated_alias" in s and "data-quality" in s for s in seen)


def test_old_env_is_copied_to_the_new_one_and_the_new_one_wins() -> None:
    env = {
        "LIMEN_BACKTEST_SFIDANTE": "v1",
        "LIMEN_RADAR_DAL": "2024-01-01",
        "LIMEN_RADAR_FROM": "x",
    }
    renamed = translate_env(env)
    assert env["LIMEN_BACKTEST_CHALLENGER"] == "v1"
    assert env["LIMEN_RADAR_FROM"] == "x"
    assert ("LIMEN_BACKTEST_SFIDANTE", "LIMEN_BACKTEST_CHALLENGER") in renamed
    assert all(new.startswith("LIMEN_") for new in ENV.values())


def test_lab_accepts_old_and_new_command_names() -> None:
    assert core_lab.COMANDI["misura"] is core_lab.COMANDI["measure"]
    assert "catalogo-verita" in core_lab.COMANDI
    assert "catalogo-verita" not in list(core_lab.COMANDI)
    assert core_lab.valida("misura", {}, ["--pericolo", "wildfire"]) == {}
    assert core_lab.command_hazard("misura", None, ["--pericolo=flood"]) == "flood"


def test_lab_identity_does_not_change_with_the_rename() -> None:
    old = core_lab.identita("misura", "flood", {}, ["--pericolo", "flood", "--verifica=2024"])
    new = core_lab.identita("measure", "flood", {}, ["--hazard", "flood", "--verify=2024"])
    assert old == new
    assert core_lab.identita("verifiche-report", None, {}, []) == core_lab.identita(
        "verifications-report", None, {}, []
    )


def test_lab_challenger_is_refused_under_both_names() -> None:
    for name in ("LIMEN_BACKTEST_SFIDANTE", "LIMEN_BACKTEST_CHALLENGER"):
        with pytest.raises(core_lab.ParametriNonValidiError):
            core_lab.valida("backtest", {"LIMEN_BACKTEST_AOI": "it-puglia", name: "3"}, [])


def test_canonical_arguments() -> None:
    assert canonical_arguments("misura-coltivi", ["--regioni", "a", "--stima-fino=2023"]) == [
        "--regions",
        "a",
        "--estimate-until=2023",
    ]
