# 18. Anatomia degli eventi e delle prove reali

!!! abstract "In breve"
    Questo capitolo approfondisce i fondamenti scientifici e architetturali del programma Limen 90. Distingue teoria, risultati storici e ipotesi da verificare. Revisione editoriale: 5 dicembre 2026; non è una nuova misura del sistema.

## Come si legge un caso

Un caso scientifico documenta luogo e periodo, fonti disponibili prima della previsione, versione del motore, osservazioni successive, denominatore, errori e decisione. Un archivio di casi non è automaticamente un campione rappresentativo. I dati seguenti sono fotografie storiche tratte dalle issue e dal libro, non un nuovo backtest.

## Appennino bolognese e Daunia: il bias dell'inventario

La #815 riporta un esperimento di suscettibilità, non una previsione di frane a 72 ore. In area bolognese FR ha AUC 0,726 contro 0,669 per S semplificata; nella Daunia FR 0,676 contro S benchmark 0,762. Le etichette derivate da IFFI e la densità IFFI possono essere dipendenti. Il confronto non usa ancora tutta la S di produzione; non conclude che FR sia migliore. La #824 prevede mappe e provenienza per leggere questi risultati. Serve verità indipendente.

## Emilia-Romagna e Lombardia: trovare l'acqua senza allertare tutto

La #713 riporta misure storiche per celle allagate: in Emilia-Romagna hit rate 77 % e FAR 78 %, in Lombardia 80 % e FAR 43 %. Sono risultati aggregati di backtest, non prestazioni attribuibili a un singolo evento del maggio 2023. L'errore è anche di localizzazione: pioggia su molte celle non significa acqua in tutte. I correttivi topografici restano soggetti alla verifica indipendente in Calabria.

## Melito di Porto Salvo: una fonte può sbagliare

![Pioggia oraria a Melito di Porto Salvo il 10 ottobre 2026](figure/appE/melito-orarie.svg)

*Figura storica già pubblicata nell'appendice E, con la stessa fonte e data; non è una nuova elaborazione.*

L'[appendice radar](appendice-e-radar.md) documenta il caso del 10 ottobre 2026 e il confronto tra stime radar e pluviometri. Prima di attribuire un errore al motore occorre distinguere input meteorologico, misura osservata, copertura e soglia. Le osservazioni successive non erano necessariamente disponibili a 72 ore. L'esperimento IRENE appartiene al breve termine.

## Incendi: una misura nazionale non descrive ogni regione

La #714 riporta per il 2026, a soglia Moderato, il 86 % delle celle bruciate con il 31 % di carico territoriale. Non soddisfa il bersaglio del 10 %. Veneto, Lombardia, Piemonte ed Emilia-Romagna presentano prestazioni diverse; non sono un unico caso siciliano. Per un dossier su un incendio specifico occorrono timestamp EFFIS/FIRMS, fonti locali e previsione emessa. Non sono qui attribuiti risultati a eventi singoli non verificati.

## Scheda riproducibile per un nuovo evento

| Campo | Contenuto richiesto |
|---|---|
| Evento | Identificatore, pericolo, luogo, intervallo |
| Fonti | URL, licenza, data osservazione e pubblicazione |
| Previsione | Run, versione, ora di emissione, lead, classe |
| Verità | Geometria, precisione, maschera osservabile |
| Misura | Unità, denominatore, recall/FAR/carico pertinenti |
| Esito | Ipotesi, evidenze, NO-GO/GO e revisore |

??? note "Per chi sviluppa"
    Collegare dossier #832 a manifest #825/#826, visualizzazioni #834 e report in docs/misure. Non ricostruire una previsione non archiviata spacciandola per quella emessa.

## Gap e come chiuderli
- Atlante di eventi con cronologia completa, screenshot reali e artefatti: #825/#832/#834.
- Verifica della corrispondenza tra ogni misura storica e il report originale: #345.

## Per approfondire
- [Capitolo 5](05-misurare.md).
- [#815](https://github.com/agent-engineering-studio/limen/issues/815), [#713](https://github.com/agent-engineering-studio/limen/issues/713), [#714](https://github.com/agent-engineering-studio/limen/issues/714).
