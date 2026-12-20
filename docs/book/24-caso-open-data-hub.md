# 24. Quando sale il fiume: il caso Open Data Hub

*Talk scritto · Alto Isarco, Alto Adige · Protocollo del caso di studio*

!!! abstract "La domanda"
    Se una stazione lungo l'Isarco vede il fiume salire, che cosa possiamo
    dimostrare con quel dato? E che cosa avremmo potuto sapere **prima**
    della piena?

!!! note "Stato: episodio documentato, dataset da verificare"
    La piena del 4–5 agosto 2021 è documentata dalla Provincia. Il dataset
    non è ancora acquisito né validato. Le figure geografiche sono schemi;
    i grafici numerici sono **sintetici**, non misure del 2021.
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

Per l'audit dell'alto bacino il primo candidato è
[Campo di Trens](https://meteo.provincia.bz.it/it/stazioni-idrometriche/37230PG);
[Vipiteno](https://meteo.provincia.bz.it/it/stazioni-idrometriche/32470PG)
resta da verificare per quella finestra. Per vedere una misura effettiva
dell'evento si può consultare il grafico di livello di **Bressanone** nel
[Climareport provinciale E19](https://wetter.provinz.bz.it/publikationen.asp?publ_action=300&publ_image_id=606811#page=4):
è un contesto a valle, non una serie di Vipiteno né un dato già acquisito
da Limen Lab.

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
è catalogata CC0; non ne segue la stessa licenza per ogni serie del Hub.

![Schema: Provincia e Open Data Hub possono esporre la stessa misura; dopo il confronto di identità e timestamp si conserva un dato con provenienza tracciabile.](figure/odh-fonti.svg)

*Figura 2. Due canali, una sola misura se l'origine è la stessa. Se non riusciamo a verificare l'origine, la relazione resta non accertata.*

Per riconoscere un duplicato non basta confrontare due numeri. Si controllano
ente, identificativo, sensore, variabile, unità e istante; eventuali
divergenze restano visibili nel rapporto. Inoltre, **livello e portata sono
grandezze diverse**: un livello in metri è relativo allo zero idrometrico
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

L'audit cerca **due o tre stazioni** nello stesso bacino per una finestra
breve. Una volta verificata la licenza, congela file e manifest; se la
redistribuzione non è consentita, si pubblicano schema e procedura, non
i record. `limen-core` integra i dati delle librerie; `limen-lab` conduce
le misure con i worker esistenti, offline e su CPU. Limen potrà mostrare
provenienza e risultati nella propria UI; non servono `limen-gpu`, né
un giudizio di `limen-agents` per stabilire se i dati bastano.

## 5. Che cosa ci portiamo a casa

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
