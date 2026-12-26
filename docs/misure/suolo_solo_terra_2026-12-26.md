# Suolo coperto contato solo sulla terra: effetto sul rischio alluvione (#1060)

Oggi nelle celle di costa anche il mare entra nella media, a zero, e la città sembra meno coperta di
quanto è ([misura](suolo_coste_2026-12-26.md)). La correzione conta solo la terra. Il mare viene da
CORINE 2018 (classi 521, 522 e 523). Tre casi restano fuori dalla regola:

- il cemento che la mappa vede dentro il mare di CORINE, cioè moli e porti, conta come terra;
- il suolo estero delle celle di confine conta come terra;
- una cella con meno di un quarto di terra tiene la media di prima.

Misura fatta **prima** di toccare il database, con la funzione vera del bootstrap su tutte le celle e
con il motore di oggi. Nessuna soglia cambia. Nessun evento reale entra nel confronto: dice quanto
cambiano i punteggi, non se sono più giusti.

## Quota di suolo coperto

| | Celle |
|---|---|
| Con dato, prima e dopo | 312.512 |
| Che salgono | 6.061 |
| Che scendono | 0 |
| Che salgono di più di 0,05 | 1.859 |
| Che salgono di più di 0,20 | 397 |
| Che superano il 30 % | 607 |

L'aumento più grande è 0,49.

## Pioggia uguale su tutta Italia

Pioggia ipotetica in 72 ore. «Ignota» è l'umidità del suolo non misurata. Nessuna cella scende di
classe.

| Pioggia | Umidità | Celle che cambiano classe | Di cui salgono ad Alta o Molto alta da una classe più bassa |
|---|---|---|---|
| 60 mm | ignota | 225 | 0 |
| 60 mm | satura | 427 | 0 |
| 80 mm | ignota | 426 | 0 |
| 80 mm | satura | 836 | 466 |
| 100 mm | ignota | 723 | 382 |
| 100 mm | satura | 760 | 225 |
| 120 mm | ignota | 744 | 248 |
| 120 mm | satura | 416 | 215 |

Con 100 mm e umidità ignota cambiano classe 204 celle in Sicilia, 136 in Puglia, 99 in Sardegna, 71 in
Calabria, 46 nel Lazio, 43 in Campania, 29 in Veneto, 26 in Toscana, 21 in Liguria, 19 in Abruzzo e 29
nelle altre regioni.

## Alcuni comuni, 100 mm e umidità ignota

| Comune | Celle | Celle che salgono | Alta o più: prima | dopo |
|---|---|---|---|---|
| Bari | 115 | 14 | 66 | 67 |
| Cagliari | 82 | 31 | 38 | 41 |
| Catania | 182 | 14 | 70 | 71 |
| Genova | 244 | 18 | 87 | 89 |
| Napoli | 118 | 10 | 81 | 81 |
| Palermo | 157 | 14 | 82 | 82 |
| Pescara | 35 | 5 | 15 | 15 |
| Rimini | 133 | 9 | 70 | 70 |
| Torre Annunziata | 7 | 2 | 7 | 7 |
| Trani | 105 | 6 | 12 | 12 |
| Venezia | 418 | 100 | 90 | 94 |

## Limiti

- L'effetto sui punteggi salvati in questi giorni e sulle allerte per comune **non è misurato**.
- CORINE è del 2018 e a 100 m: una spiaggia o un porto nuovi possono stare dalla parte sbagliata.
- Laghi e fiumi contano ancora come terra.
- Lo stesso valore è letto dai modelli in prova (ML), che andranno riaddestrati sul dato nuovo.
- La misura viene da uno script di lavoro, non da un comando di `limen`.

## Fonte

Generated using European Union's Copernicus Land Monitoring Service information, with funding by the
European Union; dati modificati (medie per cella): <https://doi.org/10.2909/982010c7-1efa-441f-a758-7ecb20bdaac4>.

## Provenienza

| | |
|---|---|
| generato | 2026-12-26T13:17:26+00:00 |
| commit | `aa5229ab4386d697ccf80398f65a2cb10b01a36b` |
| limen | 0.1.0 |
| landslide | `limen-deterministic-v1.1` |
| flood | `flood-v1.4.0` |
| wildfire | `wildfire-v1.1.1` |
| comando | `rep_terra.py` |
