# 13. La matematica di Limen

!!! abstract "In breve"
    Questo capitolo approfondisce i fondamenti scientifici e architetturali del programma Limen 90. Distingue teoria, risultati storici e ipotesi da verificare. Revisione editoriale: 5 dicembre 2026; non è una nuova misura del sistema.

## Dalla misura al numero confrontabile

I millimetri di pioggia e i gradi di pendenza non si sommano direttamente. Una trasformazione min-max x' = (x − a)/(b − a) rende confrontabili intervalli dichiarati, se b > a. Occorre stabilire come trattare valori fuori intervallo e mancanti. I parametri appresi si stimano sul training, non sul test. Un punteggio pesato S = Σ wi xi è un indice, non una probabilità; i pesi e le trasformazioni operative sono descritti nel [capitolo 4](04-i-motori.md).

## Distribuzioni, percentili e valori estremi

Il percentile q99 è un valore che lascia approssimativamente il 99 % delle osservazioni sotto di sé, secondo la convenzione di stima. Un rapporto pioggia/q99 descrive rarità relativa, non probabilità di frana. Una climatologia deve dichiarare stagione, località, durata di accumulo e periodo di riferimento. Se una pioggia è 60 mm e q99 è 40 mm, il rapporto è 1,5; non significa probabilità del 150 %. La teoria dei valori estremi usa, per esempio, massimi a blocchi o superamenti di soglia; le stime delle code sono incerte quando i dati sono pochi o il clima cambia.

## Probabilità condizionata e Bayes

P(E|X) è la probabilità di evento E date le informazioni X. La formula di Bayes P(E|X) = P(X|E)P(E)/P(X) distingue il tasso di base dalla capacità discriminante di un segnale. In un esempio didattico, se l'1 % dei giorni ha un evento, un segnale compare nell'80 % dei giorni con evento e nel 10 % degli altri, la probabilità condizionata al segnale è 0,008/(0,008+0,099), circa 7,5 %. Anche un buon segnale può avere molti falsi positivi se gli eventi sono rari.

## Misure e ottimizzazione vincolata

Recall = TP/(TP+FN); precisione = TP/(TP+FP); FAR = FP/(TP+FP), dove TP, FP e FN sono veri positivi, falsi positivi e falsi negativi per una stessa unità statistica. Il carico territoriale della #345 è invece la quota di comuni-giorno almeno Moderato. Non è FAR. Si cerca una configurazione θ che massimizzi il recall(θ) sotto il vincolo carico(θ) ≤ 0,10. Le soglie si scelgono in calibrazione; il test rimane indipendente. Per eventi rari PR-AUC è spesso più informativa della sola ROC-AUC, ma dipende dalla prevalenza e dal campione.

## Spazio e tempo

Celle confinanti e giorni consecutivi sono correlati. Un campionamento casuale può far comparire quasi lo stesso evento nel training e nel test. Blocchi spaziali, periodi separati e raggruppamento per episodio riducono questo rischio. Nelle serie temporali si dichiarano tempo di osservazione, disponibilità e orizzonte: una media mobile centrata contiene dati futuri e non è una feature causale.

Un grafo G = (V,E) rappresenta nodi e archi. Nel drenaggio gli archi possono seguire la direzione dell'acqua; un'aggregazione a monte deve rispettare il tempo di propagazione. Una rete neurale su grafo è un'ipotesi da confrontare con aggregazioni fisiche semplici (#831).

??? note "Per chi sviluppa"
    Mantenere formule, unità e parametri versionati; verificare denominatori nulli e valori mancanti. Usare limen_core.backtest e #826 per misure appaiate e split congelati.

## Dal concetto al codice

| Concetto | Punto di ingresso nel codice | Stato della revisione |
|---|---|---|
| Soglia I–D | [rainfall_thresholds.threshold.PowerLawThreshold](https://github.com/agent-engineering-studio/rainfall-thresholds/blob/main/src/rainfall_thresholds/threshold.py) | Contratto delle unità; validazione dei non finiti proposta nella [#38](https://github.com/agent-engineering-studio/rainfall-thresholds/issues/38) |
| ROC-AUC e contingenza | [limen_core.verification](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/verification.py) | Distinguere denominatori e non misurato |
| Tetto di carico e split | [limen_core.backtest](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/backtest.py) | La parità storica usa arrotondamento del conteggio; il contratto strettamente ≤10 % richiede il floor e un test indipendente |
| D8 e TWI | [limen_core.terrain](https://github.com/agent-engineering-studio/limen-core/blob/main/src/limen_core/terrain.py) | DEM, cell size, nodata e bordo espliciti |
| Skill delle probabilità | [glofas_ewds.skill](https://github.com/agent-engineering-studio/glofas-ewds/blob/main/src/glofas_ewds/skill.py) | Riferimento alla rianalisi, non osservazione idrometrica indipendente |

Un limite concreto della verifica attuale: con sei score positivi distinti,
arrotondare 0,10 × 6 a 1 permette di segnalare 1/6, cioè il 16,7 %.
Il tetto matematico ammette invece al massimo floor(0,10 × 6) = 0.
La [limen-core#62](https://github.com/agent-engineering-studio/limen-core/issues/62)
documenta questa differenza, il cutoff interpolato del recall e il caso
di calibrazione sul test quando manca il training. Sono problemi del
protocollo di misura, non prove di un errore in ogni previsione di Limen.
La semantica storica resta distinta dalla futura modalità rigorosa.

## Prova tu
Il [laboratorio didattico](21-laboratorio-didattico.md) permette di variare recall, carico, soglie e membri ensemble senza modificare Limen. È un simulatore nel browser, da non confondere con `limen-lab`, il servizio che misura e corregge Limen sui dati veri ([capitolo 23](23-laboratorio-ricerca-ai.md)).

## Gap e come chiuderli
- Verificare che ogni trasformazione e ogni metrica abbia unità, dominio e test dichiarati: #826, #833.
- Valutare metodi adattivi solo su holdout indipendente: #828.

## Per approfondire
- [Bibliografia: ML e statistica](appendice-b-bibliografia.md).
- [Capitolo 5](05-misurare.md) e [capitolo 11](11-architettura-evolutiva.md).
