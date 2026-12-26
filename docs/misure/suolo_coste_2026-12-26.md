# Suolo impermeabilizzato 2024 su coste e isole (#1060)

Sola misura: nessun dato della mappa cambia. Mosaico nazionale 2024 a 100 m contro le 312.550 celle
in archivio; terra = dentro un confine comunale. Un pixel appartiene a una cella sola: circa 3.400
celle sul confine fra due regioni si sovrappongono a un'altra e qui non sono valutate.

## Copertura

| | |
|---|---|
| Pixel di terra senza dato | 16 su 30.138.444 |
| Celle senza valore nel database | 38; 3 toccano la terra (Villaputzu, Portoferraio, Livorno) |
| Isole minori controllate | 14 (Lampedusa, Pantelleria, Ustica, Capri, Ischia, Lipari, Tremiti, Ponza, La Maddalena, Carloforte, Elba-Portoferraio, Giglio, Capraia, Favignana), più Venezia |
| Isole con celle di terra senza valore | una cella a Portoferraio |

## Il mare conta come terreno permeabile

Dei 532.951 pixel di mare dentro le celle, 295.557 valgono 0 e non «senza dato». La media della cella
li comprende, quindi una cella di riva risulta più permeabile della sua parte di terra.

| Differenza fra «solo terra» e valore attuale | Celle |
|---|---|
| più di 0,02 | 3.010 |
| più di 0,05 | 2.109 |
| più di 0,10 | 1.386 |
| più di 0,20 | 693 |
| più di 0,30 | 365 |

Molte di queste celle sono quasi tutte mare. Con almeno il 20 % di terra, 1.411 celle cambiano di più
di 0,05 e 430 passerebbero 0,30, il valore da cui il motore considera una cella tutta costruita.

| Cella | Comune | Oggi | Solo terra | Quota di mare |
|---|---|---|---|---|
| `it-puglia\|135\|166` | Bari | 0,180 | 0,935 | 0,94 |
| `it-puglia\|66\|196` | Taranto | 0,173 | 0,877 | 0,93 |
| `it-campania\|72\|62` | Castellammare di Stabia | 0,257 | 0,984 | 0,89 |
| `it-friuli-venezia-giulia\|3\|115` | Trieste | 0,106 | 0,864 | 0,91 |

## Limiti

- La direzione è rassicurante: il pericolo da pioggia può risultare più basso sulle coste costruite.
  Quanto cambiano i punteggi **non è misurato qui**.
- I confini comunali sono la maschera di terra: porti e moli fuori dal confine contano come mare.
- Con lo strato 2018 l'effetto non è stato controllato.

## Fonte

Generated using European Union's Copernicus Land Monitoring Service information, with funding by the
European Union; dati modificati (medie per cella): <https://doi.org/10.2909/982010c7-1efa-441f-a758-7ecb20bdaac4>.

## Provenienza

| | |
|---|---|
| generato | 2026-12-26T12:52:29+00:00 |
| commit | `f24260765d05f966462b8134843d66b2b573c7ff` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `coste_rep.py` |
