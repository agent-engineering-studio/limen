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

Le celle non sono ritagliate sulla riva. Le celle di costa con una parte fuori dai comuni sono 7.788;
2.006 celle sul confine con l'estero sono escluse. Dei loro 430.163 pixel fuori dai comuni, 215.748
hanno un valore e non «senza dato» (contando anche il confine estero, il 93 % di questi valori è 0).
La media li comprende, quindi una cella di riva risulta più permeabile della sua parte di terra.

| Differenza fra «solo terra» e valore attuale | Tutte | Con almeno il 20 % di terra |
|---|---|---|
| più di 0,02 | 2.989 | 2.153 |
| più di 0,05 | 2.097 | 1.402 |
| più di 0,10 | 1.379 | 832 |
| più di 0,20 | 691 | 330 |
| più di 0,30 | 363 | 132 |

| Cella | Comune | Oggi | Solo terra | Quota di mare |
|---|---|---|---|---|
| `it-sicilia\|197\|291` | Melilli | 0,219 | 0,791 | 0,75 |
| `it-campania\|78\|60` | Torre Annunziata | 0,300 | 0,851 | 0,76 |
| `it-sardegna\|226\|117` | Olbia | 0,259 | 0,805 | 0,74 |
| `it-liguria\|69\|108` | Genova | 0,341 | 0,855 | 0,70 |
| `it-puglia\|147\|127` | Trani | 0,291 | 0,795 | 0,76 |

Con almeno il 20 % di terra, 428 celle passerebbero 0,30: fuori dalla mappa ISPRA è il valore da cui
il motore considera una cella tutta costruita. L'amplificazione della pioggia cresce invece su tutte.

## Limiti

- La direzione è rassicurante: il pericolo da pioggia può risultare più basso sulle coste costruite.
  Quanto cambiano i punteggi **non è misurato qui**.
- I confini comunali sono la maschera di terra: porti e moli fuori dal confine contano come mare.
- Le celle verso l'estero sono tolte con riquadri di coordinate: vicino a Ventimiglia e Trieste il
  taglio è approssimato.
- Con lo strato 2018 l'effetto non è stato controllato.
- La misura viene da uno script di lavoro, non da un comando di `limen`.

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
