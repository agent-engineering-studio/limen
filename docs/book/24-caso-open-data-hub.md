# 24. Quando sale il fiume: il caso Open Data Hub

*Talk scritto · Alto Isarco, Alto Adige · Protocollo del caso di studio*

!!! abstract "La domanda"
    Se una stazione lungo l'Isarco vede il fiume salire, che cosa possiamo
    dimostrare con quel dato? E che cosa avremmo potuto sapere **prima**
    della piena?

!!! note "Stato: osservazioni acquisite, nessun replay di previsione"
    Le misure del 4–5 agosto 2021 sono congelate nel repository e si
    rileggono senza rete. Come **archivio di osservazioni** l'esito è GO;
    come **replay di una previsione** è INCONCLUSIVE, perché di allora non
    abbiamo nessuna previsione emessa. La figura 5 mostra misure vere; le
    figure 1–4 sono schemi ed esempi sintetici.
    Limen non emette allerte ufficiali e questo studio non modifica il motore.

## 1. La scena: un bacino, una piena

Immaginiamo di aprire due grafici: quello della pioggia e quello del fiume.
Nel primo compaiono le barre della pioggia; poco dopo si muove la linea nel
secondo. È una sequenza plausibile, ma non basta per dire che abbiamo previsto
un'alluvione. Prima serve mettere in ordine luogo, orari e fonti.

Il caso parte dalla **piena del 4–5 agosto 2021** nell'Isarco. Il
[rapporto provinciale](https://assets-eu-01.kc-usercontent.com/f25c3e79-d836-0158-96a2-5418035fd6a5/4e19f413-3db0-4627-9d76-a24672b32c99/Report_Pericoli_Naturali_2021.pdf#page=24)
la documenta con l'evento ED30 **2021046** e mostra il passaggio della piena
a Chiusa, a valle. È un riscontro storico, non un perimetro di allagamento
del tratto di Vipiteno. Il successivo episodio del 7–8 agosto nell'alta
valle è distinto e non va usato per completare questa serie.

Le stazioni scelte nell'alto bacino sono tre idrometri,
[Campo di Trens](https://meteo.provincia.bz.it/it/stazioni-idrometriche/37230PG),
[Vipiteno](https://meteo.provincia.bz.it/it/stazioni-idrometriche/32470PG) e
Rio Ridanna a Vipiteno, più il pluviometro di Vipiteno. Che cosa hanno
misurato è nel paragrafo 5. Più a valle, il
[Climareport provinciale E19](https://wetter.provinz.bz.it/publikationen.asp?publ_action=300&publ_image_id=606811#page=4)
riporta il livello a **Bressanone**: è contesto, e non fa parte dei nostri dati.

![Schema concettuale: un pluviometro misura la pioggia, un idrometro legge il livello del corso d'acqua, un rapporto indipendente descrive eventuali impatti.](figure/odh-bacino.svg)

*Figura 1. Schema concettuale, non in scala. Nessuna posizione disegnata è una coordinata.*

## 2. Il primo equivoco: due API non sono due sensori

Limen aveva già censito le serie idrometriche dell'Open Data Hub nella
[ricognizione delle reti regionali](https://github.com/agent-engineering-studio/limen/issues/501).
Si confronteranno il [catalogo Open Data Hub](https://discovery.opendatahub.com/)
e il [portale provinciale delle misure meteo e idrografiche](https://data.civis.bz.it/it/dataset/misure-meteo-e-idrografiche).
Il [regime di accesso e licenza](https://docs.opendatahub.com/licensing/) va
controllato per le misure effettive, non dedotto dai metadati della stazione.
La [risorsa storica provinciale](https://data.civis.bz.it/it/dataset/misure-meteo-e-idrografiche/resource/8cc47a38-1a93-47bf-871d-07b49dce56d0)
è catalogata CC0. Per l'Hub la documentazione dice che le misure dei dataset
aperti sono in genere CC0: non è una dichiarazione serie per serie.

![Schema: Provincia e Open Data Hub possono esporre la stessa misura; dopo il confronto di identità e timestamp si conserva un dato con provenienza tracciabile.](figure/odh-fonti.svg)

*Figura 2. Due canali, una sola misura se l'origine è la stessa. Se non riusciamo a verificare l'origine, la relazione resta non accertata.*

Per riconoscere un duplicato non basta confrontare due numeri. Si controllano
ente, identificativo, sensore, variabile, unità e istante; eventuali
divergenze restano visibili nel rapporto. Inoltre, **livello e portata sono
grandezze diverse**: un livello in centimetri è relativo allo zero idrometrico
della stazione; non si confronta direttamente con un altro idrometro e
non si trasforma in metri cubi al secondo senza una relazione verificata.

## 3. Due grafici e un orologio

![Due grafici sintetici su asse comune: barre della pioggia oraria e curva del livello interrotta da una lettura mancante. Una linea verticale separa il cutoff di previsione dalle osservazioni successive.](figure/odh-idrogramma.svg)

*Figura 3. Dati inventati a scopo didattico. Il pannello superiore mostra
precipitazione per intervallo orario; quello sotto il livello rispetto allo
zero della stazione. L'interruzione è un dato mancante, non uno zero. Le
osservazioni a destra della linea tratteggiata non potevano alimentare una
previsione emessa a quell'ora.*

Nel dataset conserveremo **quando il sensore ha misurato** e, se
dimostrabile, **quando la misura era disponibile**. Una lettura misurata
prima del cutoff ma pubblicata dopo non era un ingresso disponibile.
Se conosciamo solo l'orario di acquisizione, possiamo usarla per ricostruire
l'episodio a posteriori, non certificarne l'uso in previsione.

![Matrice sintetica di copertura: O osservazione utilizzabile prima del cutoff, R lettura arrivata in ritardo, tratto per dato mancante, punto interrogativo per disponibilità ignota.](figure/odh-copertura.svg)

*Figura 4. Esempio sintetico di controllo della copertura. R, tratto e
punto interrogativo non sono ammissibili come ingressi al cutoff. Un
punto interrogativo non dice nulla sul livello del rischio.*

## 4. Dal caso al dataset del Lab

| Strato | Cosa conserviamo | A cosa serve |
| --- | --- | --- |
| Anagrafica | Identità canonica, alias Hub/Provincia, coordinate, bacino, variabili, unità e fonte | Evitare duplicati e confronti fra stazioni non comparabili |
| Osservazioni | Timestamp della misura e di disponibilità, valore, qualità, fonte e accumulo | Ricostruire pioggia e livello senza colmare tacitamente i buchi |
| Riferimento | Rapporti o perimetri d'impatto indipendenti, con tempo e geometria dichiarati | Distinguere piena osservata da allagamento al suolo verificato |
| Previsioni archiviate, se esistono | Emissione, validità, versione, sorgente e anticipo | Ripetere solo un confronto davvero possibile a quella data |
| Manifest | Finestra UTC, licenza, attribuzione, versioni, checksum e trasformazioni | Ripetere la prova sulla stessa copia senza dipendere da API live |

La Provincia, che è l'origine delle misure, le pubblica come CC0: per questo
conserviamo i record e non solo lo schema. Lo snapshot è nella cartella `src/limen/data/casi/isarco-2021-08/`:
le risposte originali, compresse, e un manifest con indirizzi, orari di
scarico e impronte. Un comando rilegge tutto, senza rete e senza database:

```bash
uv run limen case-report
```

Se un file cambia, il comando si ferma. Non servono GPU né modelli.

## 5. Che cosa hanno visto le stazioni

![Pioggia oraria a Vipiteno e portata in tre stazioni fra il 4 e il 6 agosto 2021: la pioggia si concentra fra il pomeriggio del 4 e le tre di notte del 5; le portate salgono dalla sera e hanno il massimo intorno a mezzanotte.](figure/odh-piena-2021.svg)

*Figura 5. Misure della Provincia autonoma di Bolzano, licenza CC0, grezze e
non validate. Una lettura mancante interromperebbe la linea; qui non ne manca
nessuna.*

| Stazione | Letture | Massimo | Quando |
| --- | --- | --- | --- |
| Isarco a Campo di Trens | 288 su 288 | 192 m³/s | 5 agosto, 00:20 |
| Rio Ridanna a Vipiteno | 288 su 288 | 111 m³/s | 5 agosto, 00:10 |
| Isarco a Vipiteno | 288 su 288 | 42,9 m³/s | 4 agosto, 22:20 |
| Pioggia a Vipiteno | 576 su 576 | 60,1 mm in due giorni | — |

«Quando» è la prima lettura al massimo: in tutte e tre le stazioni lo stesso
valore torna almeno un'altra volta.

Dove i due canali hanno la stessa stazione, ogni istante comune ha lo stesso
valore: è lo stesso sensore, visto da due porte. Due trappole trovate per strada:

- l'Open Data Hub tiene insieme letture da 5 minuti e totali giornalieri di
  pioggia. Sommandoli, 60,1 mm diventano 127,4;
- l'ora di registrazione dell'Hub è circa due ore dopo la misura, quanto il
  fuso estivo: un vero ritardo, o un'ora locale scritta come UTC. La portata
  dell'Isarco a Vipiteno porta invece un'ora del 2022, perché è stata
  ricaricata. Per questo non certifichiamo che cosa si sapesse quella sera.

Il [rapporto completo](https://github.com/agent-engineering-studio/limen/blob/main/docs/misure/caso_isarco-2021-08.md) ha coperture, limiti e impronte.

## 6. Che cosa ci portiamo a casa

- **Esito osservativo:** un dataset con provenienza, copertura e buchi
  tracciati è utile per ricostruire questa piena. Una misura di livello
  non dimostra l'estensione dell'allagamento.
- **Esito previsionale, distinto:** si può confrontare una previsione con
  l'evento solo se si recupera una previsione realmente emessa allora,
  con anticipo, fonti e cutoff verificabili. Altrimenti: **INCONCLUSIVE**,
  senza sostituire i dati mancanti con una rianalisi.
- **Decisione:** un caso non giustifica nuove soglie, una dipendenza dal
  Hub o una dichiarazione di maggiore accuratezza a 72 ore. Se i due canali
  ripubblicano le stesse misure, il beneficio da misurare è semmai
  l'accessibilità dei dati.

## Seguire il lavoro

1. [#1073 · Caso d'uso e percorso del dataset](https://github.com/agent-engineering-studio/limen/issues/1073)
2. [#1074 · Audit delle stazioni e confronto delle fonti](https://github.com/agent-engineering-studio/limen/issues/1074)
3. [#1075 · Snapshot versionato, test ed eventuale replay](https://github.com/agent-engineering-studio/limen/issues/1075)

Approfondimenti: [misurare prima di cambiare](05-misurare.md) e
[laboratorio di ricerca](23-laboratorio-ricerca-ai.md).
