"""La SPA dichiara le licenze del catalogo dei dati (#491).

``config/dati.yaml`` è la fonte unica di licenza e titolare; la pagina
``#/fonti`` (``frontend/src/lib/fonti.ts``) e le righe di attribuzione degli
strati della mappa li ripetono a mano. È successo che divergessero: IFFI e i
mosaici ISPRA dati per CC BY 4.0 invece di CC BY-SA 4.0, la litologia
attribuita a ISPRA invece che al Ministero dell'Ambiente. Un errore di licenza
si propaga a chi riusa i dati, e lo share-alike è proprio la clausola che
sparisce.

Il controllo legge i file TypeScript come testo invece di far importare alla
SPA un JSON generato dal YAML: niente dipendenza YAML nel frontend, niente
passo di generazione da dimenticare, e gira nel gate veloce di ogni PR.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from limen.cli.main import _build_parser
from limen.config.catalogo_dati import VoceDato, carica_catalogo

_RADICE = Path(__file__).resolve().parents[2]
_SPA = _RADICE / "frontend" / "src"

# voce del catalogo → (voce di fonti.ts, titolare che entrambe devono nominare)
_CORRISPONDENZE: dict[str, tuple[str, str]] = {
    "iffi": ("ispra-iffi", "ISPRA"),
    "pai_frana": ("ispra-pai", "ISPRA"),
    "idraulica": ("ispra-idraulica", "ISPRA"),
    "pir_comuni": ("ispra-pir", "ISPRA"),
    "dtm": ("cnr-irpi-dtm", "CNR-IRPI"),
    "corine": ("corine", "Copernicus Land Monitoring Service"),
    "impermeabilizzazione": ("imperviousness", "Copernicus Land Monitoring Service"),
    "acqua_temporanea": ("water-wetness", "Copernicus Land Monitoring Service"),
    "comuni": ("istat", "ISTAT"),
    "strade": ("osm-reti", "OpenStreetMap"),
    "edifici_sensibili": ("osm-reti", "OpenStreetMap"),
    "litologia": ("mase-geologia", "Ministero dell'Ambiente e della Sicurezza Energetica"),
    "perimetri_effis": ("effis", "EFFIS"),
    "firms_storico": ("firms", "NASA"),
    "catasti_incendi": ("catasti-incendi", "Regione"),
}

_FRASE_ECMWF = (
    "ECMWF does not accept any liability whatsoever for any error or omission in the data"
)


def _normalizza(licenza: str) -> str:
    """«CC-BY 4.0», «CC-BY-4.0» e «CC BY 4.0» sono la stessa licenza."""
    return re.sub(r"[\s\-]+", " ", licenza.strip().upper())


def _voci_fonti() -> dict[str, str]:
    """Il testo di ogni voce di ``FONTI``, per id."""
    testo = (_SPA / "lib" / "fonti.ts").read_text(encoding="utf-8")
    elenco = testo.split("export const FONTI", 1)[1]
    blocchi = re.split(r'\n  \{\n    id: "', elenco)[1:]
    return {b.split('"', 1)[0]: b for b in blocchi}


def _campo(blocco: str, nome: str) -> str:
    trovato = re.search(rf'^    {nome}: "((?:[^"\\]|\\.)*)",$', blocco, re.MULTILINE)
    assert trovato, f"campo {nome} mancante"
    return trovato.group(1)


def _catalogo() -> dict[str, VoceDato]:
    return {v.id: v for v in carica_catalogo().voci}


def test_ogni_voce_del_catalogo_con_licenza_propria_ha_la_sua_fonte() -> None:
    # Una voce nuova nel catalogo obbliga a dire dove la SPA la dichiara.
    proprie = {v.id for v in _catalogo().values() if v.deriva_da is None}
    assert proprie <= _CORRISPONDENZE.keys(), proprie - _CORRISPONDENZE.keys()


@pytest.mark.parametrize("voce_catalogo", sorted(_CORRISPONDENZE))
def test_fonti_ts_ripete_licenza_e_titolare_del_catalogo(voce_catalogo: str) -> None:
    voce = _catalogo()[voce_catalogo]
    id_fonte, titolare = _CORRISPONDENZE[voce_catalogo]
    blocco = _voci_fonti()[id_fonte]

    assert _normalizza(_campo(blocco, "licenza")) == _normalizza(voce.licenza)
    assert titolare in _campo(blocco, "ente").replace("\\'", "'")
    assert voce.attribuzione is not None
    assert titolare in voce.attribuzione


def test_gli_strati_ispra_della_mappa_dichiarano_la_licenza_del_catalogo() -> None:
    # La PAI 2024 è CC BY 4.0 (#670), IFFI e idraulica restano CC BY-SA 4.0:
    # ogni strato dichiara la licenza della sua voce.
    catalogo = _catalogo()
    pai = _normalizza(catalogo["pai_frana"].licenza)
    altri = {_normalizza(catalogo[i].licenza) for i in ("iffi", "idraulica")}
    assert len(altri) == 1

    trovate: list[tuple[str, str, str]] = []
    for file in _SPA.rglob("*.ts*"):
        if "__tests__" in file.parts or "content" in file.parts:
            continue
        testo = file.read_text(encoding="utf-8")
        trovate += [
            (file.name, nome, lic)
            for nome, lic in re.findall(r"(ISPRA[^\"\n(]*)\((CC[^)]*)\)", testo)
        ]

    assert trovate, "nessuna attribuzione ISPRA trovata: il controllo non vede più la SPA"
    sbagliate = [
        (f, nome, lic)
        for f, nome, lic in trovate
        if {_normalizza(lic)} != ({pai} if "PAI" in nome else altri)
    ]
    assert not sbagliate, sbagliate


def test_la_frase_ecmwf_accompagna_il_meteo() -> None:
    attribuzioni = (_SPA / "lib" / "attribuzioni.ts").read_text(encoding="utf-8")
    assert _FRASE_ECMWF in attribuzioni
    for dove in (
        "components/RiskMap.tsx",
        "components/zen/PiePagina.tsx",
        "lib/fonti.ts",
        "lib/fonti-export.ts",
    ):
        assert "meteoEcmwf(" in (_SPA / dove).read_text(encoding="utf-8"), dove
    # Fuori dalla mappa la frase la porta il piè di pagina.
    for dove in ("App.tsx", "components/zen/HomeZen.tsx"):
        assert "<PiePagina />" in (_SPA / dove).read_text(encoding="utf-8"), dove


def test_il_dwd_e_citato_dove_si_vedono_i_suoi_modelli() -> None:
    """ICON-EU è CC BY 4.0 a condizione di citare il DWD (#859, buco 10 dell'audit)."""
    attribuzioni = (_SPA / "lib" / "attribuzioni.ts").read_text(encoding="utf-8")
    assert "Based on data from Deutscher Wetterdienst" in attribuzioni
    for dove in ("components/ComeNasce.tsx", "lib/fonti.ts"):
        assert "meteoDwd(" in (_SPA / dove).read_text(encoding="utf-8"), dove


def _valori(nome: str) -> list[str]:
    """Ogni ``nome: "…"`` dentro i blocchi ``ottenere`` di fonti.ts."""
    testo = (_SPA / "lib" / "fonti.ts").read_text(encoding="utf-8")
    return re.findall(rf'^      {nome}: "([^"]+)",$', testo, re.MULTILINE)


def test_ogni_variabile_delle_fonti_e_negli_esempi_di_env() -> None:
    esempi = [_RADICE / ".env.example", *sorted((_RADICE / "env").glob("*.env.example"))]
    chiavi = {
        chiave
        for esempio in esempi
        for chiave in re.findall(
            r"^#?([A-Z][A-Z0-9_]*)=", esempio.read_text(encoding="utf-8"), re.MULTILINE
        )
    }
    variabili = _valori("variabile")
    assert variabili, "nessuna variabile trovata: il controllo non vede più fonti.ts"
    assert set(variabili) <= chiavi, set(variabili) - chiavi


def test_ogni_comando_delle_fonti_esiste() -> None:
    sottocomandi: set[str] = set()
    for azione in _build_parser()._actions:
        if azione.dest == "command" and azione.choices is not None:
            sottocomandi = set(azione.choices)
    comandi = _valori("comando")
    assert comandi, "nessun comando trovato: il controllo non vede più fonti.ts"
    for comando in comandi:
        parole = comando.split()
        if parole[0] == "limen":
            assert parole[1] in sottocomandi, comando
        else:
            assert (_RADICE / parole[0]).is_file(), comando
