# ADR 0001 — Da dove prende il meteo Limen

- **Stato:** accettata (7 dicembre 2026)
- **Contesto:** #850, #852; le misure stanno in [docs/misure/weather-autonomy-audit.md](../misure/weather-autonomy-audit.md).
- **Prossime:** #853 (prova Earthkit + ECMWF Open Data), #854 (contratto dei fornitori).

Le ADR stanno in `docs/adr/NNNN-titolo.md`, una per decisione, e non si riscrivono: una decisione cambiata è una ADR nuova che sostituisce la vecchia.

## Contesto

I punteggi di frana, alluvione e incendio leggono già la pioggia e il meteo FWI dall'istanza Open-Meteo propria, cioè dai modelli `ecmwf_ifs025` e `dwd_icon_eu` sincronizzati in locale. Il resto del meteo arriva in due modi:
- **dal bucket AWS Open Data**, attraverso la stessa istanza: archivio ERA5, GloFAS, onde;
- **dall'API pubblica**, con URL scritti nel codice: GloFAS, onde, previous runs, historical forecast. L'API pubblica è solo per uso non commerciale e ha un tetto di 10.000 chiamate al giorno.

La #850 chiede che nessun dato indispensabile dipenda da un'API che non controlliamo, e che un uso istituzionale o commerciale non urti una licenza.

## Opzioni

| | A. Istanza Open-Meteo propria (oggi) | B. Adapter in Limen sui dati aperti (ECMWF/DWD GRIB, CDS) | C. Pacchetto `limen-weather` separato |
|---|---|---|---|
| Che cosa sostituisce | l'API pubblica | anche l'istanza Open-Meteo | come B, fuori da Limen |
| Footprint misurato o stimato | 10,9 GB su disco, 0,6 GB di RAM | GRIB grezzi più un archivio delle corse da dimensionare (#855) | come B |
| Dipendenze native | nessuna in Limen (il server è un container) | eccodes / cfgrib / earthkit nell'immagine di Limen | eccodes nel pacchetto |
| Licenza del codice | server AGPL-3.0 in un container separato, non modificato: nessun obbligo su Limen (EUPL-1.2) | solo librerie Apache/BSD (earthkit è Apache-2.0) | idem |
| Licenza dei dati | CC BY 4.0 (bucket e modelli ECMWF/DWD); commerciale permesso | CC BY 4.0 alla fonte | idem |
| Manutenzione | aggiornare l'immagine; i sincronizzatori sono già nel compose | parser, griglie, unità, archivio: tutto nostro | come B, più rilasci e versioni da allineare |
| Dati che coprirebbe | previsioni sincronizzate, più archivio, GloFAS e onde dal bucket | quello che scarichiamo: sì le previsioni IFS/ICON; GloFAS dall'EWDS; ERA5/CERRA dal CDS | idem |
| Rischio | il bucket è una dipendenza di rete; il server segue un unico autore | molto codice nuovo prima di qualunque guadagno misurato | come B, più un repository nuovo senza un secondo consumatore |

## Decisione

1. **L'istanza propria resta la colonna vertebrale (A).**
   - Ogni URL meteo e idrologico diventa un'impostazione con default sull'istanza propria: forecast, archive, flood, marine e, quando ci saranno, previous runs e historical forecast.
   - Nessun URL dell'API pubblica scritto nel codice. Lo fa la #858 per flood e marine, la #855 per le corse passate.
2. **I dati indispensabili si sincronizzano, non si leggono dal bucket a richiesta.**
   - La pioggia e il meteo FWI dei modelli operativi lo sono già.
   - L'archivio che serve ai consumatori (`era5` per pioggia, UR, vento, T, suolo; 30 giorni per API_30) va sincronizzato con le variabili giuste (#855 / #856).
   - Il bucket resta come riserva e per le misure una tantum.
3. **Niente B né C adesso.**
   - Un adapter sui GRIB (B) si fa solo per ciò che Open-Meteo non dà o dà vuoto: oggi CERRA, i reforecast GloFAS, ICON-2I. E solo dopo il PoC della #853, che misura latenza e footprint.
   - Un pacchetto separato (C) si apre solo se un secondo consumatore oltre Limen lo chiede: nessun repository nuovo prima di allora (#850).
4. **L'API pubblica non è un ripiego per il punteggio.** Un'istanza propria che non risponde fa degradare a «non misurato» come oggi, e non commuta in silenzio sull'API pubblica: sarebbe uso non commerciale in un servizio che potrebbe non esserlo, e cambierebbe la fonte senza che la provenienza lo dica.
5. **Attribuzioni:**
   - Open-Meteo, ECMWF e Copernicus ci sono già;
   - il DWD va aggiunto insieme alla #861, perché `dwd_icon_eu` è servito da `rain-models`;
   - il server non si modifica: se un giorno servisse, la modifica si pubblica come chiede l'AGPL.

## Conseguenze

- **Lavoro diviso per issue:**
  - #858: URL configurabili per flood e marine, con cache sul centroide;
  - #855: archivio delle corse, sync dell'archivio, metrica di latenza;
  - #856: CERRA/ERA5 dal CDS e un controllo «serie non vuota» nei consumatori d'archivio;
  - #862: `meteo-check` che prova archivio, flood, marine e `models`, e immagine allineata fra server e sincronizzatori.
- **Gate della #850:** si dichiara l'autonomia quando i buchi 1–5 dell'audit sono chiusi e `meteo-check` lo prova. Fino ad allora la #850 resta aperta.
- **Rollback:** una decisione documentale; non cambia niente in produzione.
