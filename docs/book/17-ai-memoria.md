# 17. Intelligenza artificiale e memoria del territorio

!!! abstract "In breve"
    Questo capitolo approfondisce i fondamenti scientifici e architetturali del programma Limen 90. Distingue teoria, risultati storici e ipotesi da verificare. Revisione editoriale: 5 dicembre 2026; non è una nuova misura del sistema.

## Dai modelli fisici agli sfidanti

Il V1 resta una funzione deterministica dei fattori approvati. Lo sfidante può imparare relazioni non lineari dai dati, ma deve battere il titolare su una prova indipendente a carico comparabile. Un modello complesso non è automaticamente migliore.

LightGBM costruisce alberi in sequenza correggendo errori del modello precedente. Una CNN usa filtri locali, utile per campi spaziali; una GNN aggrega informazioni lungo archi di un grafo. Una rete temporale può modellare sequenze ma deve rispettare disponibilità e causalità. Si inizia da baseline semplici e si misura il contributo di ogni gruppo di feature.

## Memoria degli analoghi

Un metodo kNN cerca i K esempi più vicini alla situazione attuale in uno spazio di caratteristiche. Per due vettori normalizzati x e y la distanza euclidea è la radice della somma dei quadrati delle differenze. Un esempio storico deve essere precedente all'istante di previsione; episodi correlati non devono finire sui due lati della separazione training/test. La memoria non è un archivio di notizie da usare come feature futura.

## Spiegare senza inventare causalità

Le importanze delle feature e SHAP possono descrivere il contributo di variabili alla previsione rispetto a un riferimento, ma non dimostrano causalità. Variabili correlate possono rendere instabili le attribuzioni. Failure Intelligence raccoglie evidenze deterministiche e permette a un agente di suggerire ipotesi, con fonti, stato di verifica e revisione umana.

```mermaid
flowchart LR
    A[Snapshot precedenti] --> K[Analoghi]
    B[Feature disponibili oggi] --> K
    K --> C[Sfidante]
    B --> C
    C --> V[Benchmark indipendente]
    V --> H[Decisione umana]
```

??? note "Per chi sviluppa"
    #833 verifica MLflow e train/serve parity; #829 studia gli analoghi, #828 l'adattamento, #831 i grafi e #832 gli errori. Non introdurre un indice vettoriale o una GNN prima di misurare la baseline. Nessun LLM nello scoring.

## Gap e come chiuderli
- Feature store e shadow mode verificati: #833.
- Ablation su analoghi e adattamento: #829/#828.
- Fedeltà delle spiegazioni: #832.

## Per approfondire
- [Capitolo 6](06-ml-e-ai.md).
- [LightGBM](https://lightgbm.readthedocs.io/).
- [Bibliografia](appendice-b-bibliografia.md).

## Dalle ipotesi alla coda degli esperimenti

Il [capitolo 23](23-laboratorio-ricerca-ai.md) specifica come gli agenti basati su modelli esistenti producono proposte validate e come limen-ml esegue ricerca numerica a budget limitato, senza duplicare il laboratorio o accedere al test sigillato.

Gli agenti girano tutti in `limen-lab`, il servizio del laboratorio: il servizio che calcola e manda gli avvisi, `limen-core`, non ha modelli linguistici. Quando un agente trova un errore nella memoria degli eventi (un doppione, un comune sbagliato) non lo cancella: aggiunge una correzione a un registro, con il motivo, e gli originali restano come erano.
