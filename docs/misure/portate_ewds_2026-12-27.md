# Allagamenti: accendere la portata dei fiumi con lo storico Copernicus

27/12/2026. Regole fissate prima in [protocollo_portate_ewds.md](protocollo_portate_ewds.md).

**Esito: NO-GO.** La portata coglie molte più celle allagate, ma tiene in allerta
le stesse celle circa un giorno su quattro: il limite era il 10 %.

## Prova: otto finestre 2025-2026

| | Oggi, solo pioggia | Con la portata | Criterio | |
|---|---:|---:|---|---|
| Celle allagate colte | 364 su 569 (64,0 %) | 447 su 569 (78,6 %) | almeno +5 punti | sì, +14,6 |
| FAR per giorno-cella | 82,2 % | 86,7 % | al più +5 punti | sì, +4,5 |
| Tasso di base | circa 6 % | circa 25 % | entro il 10 % | **no** |

| Finestra | Colte prima | Colte dopo | Base prima | Base dopo |
|---|---:|---:|---:|---:|
| Toscana, marzo 2025 | 150 su 179 | 150 | 5 % | 14 % |
| Piemonte, aprile 2025 | 12 su 12 | 12 | 20 % | 30 % |
| Lombardia, settembre 2025 | 20 su 46 | 20 | 5 % | 5 % |
| Lazio, gennaio 2026 | 4 su 39 | 5 | 1 % | 2 % |
| Sardegna, gennaio 2026 | 67 su 101 | 90 | 6 % | 28 % |
| Puglia, marzo 2026 | 42 su 43 | 42 | 10 % | 54 % |
| Molise, marzo 2026 | 69 su 73 | 69 | 15 % | 41 % |
| Basilicata, marzo 2026 | 0 su 76 | 59 | 0 % | 35 % |

Il guadagno viene quasi tutto da Basilicata e Sardegna. In Puglia e Molise la
portata non coglie una cella in più e moltiplica i giorni di allerta.

## A parte: 2023-2024, dove le soglie sono nate

| | Oggi | Con la portata |
|---|---:|---:|
| Celle allagate colte | 1.542 su 3.541 (43,5 %) | 2.033 su 3.541 (57,4 %) |
| FAR per giorno-cella | 53,4 % | 69,3 % |
| Tasso di base | circa 5 % | circa 21 % |

Il guadagno è nell'Emilia-Romagna di maggio 2023 (da 918 a 1.379 celle su 1.693) e
in Toscana a novembre 2023. Nel 2024 la portata non cambia niente: i fiumi salirono
a 2-5 volte la piena ordinaria, e per la classe Alta ne servono di più.

## I dati c'erano

Pioggia e umidità ERA5 ci sono per ogni ora e ogni nodo delle otto finestre (zero
valori mancanti, su una griglia di circa 0,25° controllata a parte). In Basilicata il
massimo in 24 ore è 42 mm: lo zero della colonna «prima» è pioggia bassa, non un
dato assente. La portata copre questi nodi vicini alle celle valutate:

| Finestra | Nodi con portata |
|---|---:|
| Toscana, marzo 2025 | 34 su 34 |
| Piemonte, aprile 2025 | 2 su 2 |
| Lombardia, settembre 2025 | 42 su 42 |
| Lazio, gennaio 2026 | 7 su 7 |
| Sardegna, gennaio 2026 | 37 su 50 |
| Puglia, marzo 2026 | 15 su 16 |
| Molise, marzo 2026 | 22 su 25 |
| Basilicata, marzo 2026 | 21 su 23 |

Le celle dei nodi senza portata restano giudicate dalla sola pioggia.

## Che cosa si impara

- Il segnale dei fiumi è vero: in Basilicata la pioggia ERA5 da sola non vedeva niente.
- Un'ipotesi sul difetto, da misurare: il rapporto usa il picco dei **sette giorni
  seguenti**, quindi l'allerta si accende molto prima delle 72 ore dell'evento.
  Accorciare quella finestra, o le soglie, è un'altra prova con le sue regole, su
  finestre diverse da queste.
- Il tasso di base è misurato su finestre di 17-18 giorni attorno a un'alluvione,
  non su un anno: in un periodo tranquillo sarebbe più basso.

## Come è stato calcolato

`limen backtest-flood`, replica `observed`, livello Alto, `flood-v1.4.0`. Pioggia e
suolo ERA5 dall'istanza Open-Meteo propria, portata GloFAS v4 consolidata da EWDS
(aprile 2021 - dicembre 2026), piena ordinaria sui due anni prima di ogni finestra.
Pioggia e portata sono osservate, non previste: è un massimo, e i numeri non si
confrontano con i rapporti che usavano la pioggia delle previsioni. Niente è
stato scritto in produzione.

**Per rifarla non basta il comando.** Oggi `limen backtest-flood` legge la pioggia
dall'archivio delle previsioni, che l'istanza propria non ha, e la portata nodo per
nodo da EWDS. Per questa prova uno script esterno, non versionato, ha sostituito le
due letture con ERA5 e con i file GloFAS già scaricati; per la colonna «prima» ha
tolto la portata. Motore, soglie, verità e metriche sono quelli del comando.

Le otto finestre cadono nel periodo di prova del catalogo degli eventi (luglio
2024 - giugno 2026): per gli allagamenti questa prova lo ha aperto, e una prossima
taratura non può più considerarle mai viste.

Contiene informazioni modificate del Copernicus Climate Change Service (ERA5) 2026.

Contains modified Copernicus Emergency Management Service information 2026.
