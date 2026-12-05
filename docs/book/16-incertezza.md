# 16. Incertezza e affidabilità scientifica

!!! abstract "In breve"
    Questo capitolo approfondisce i fondamenti scientifici e architetturali del programma Limen 90. Distingue teoria, risultati storici e ipotesi da verificare. Revisione editoriale: 5 dicembre 2026; non è una nuova misura del sistema.

## Quattro cose da non confondere

Un punteggio elevato, una probabilità elevata, un'elevata completezza dei dati e un modello ben validato sono proprietà diverse. Due celle con score 0,72 possono avere copertura delle fonti differente. Il valore 0,72 è qui illustrativo; la completezza non autorizza a trasformarlo in probabilità del 72 %.

L'incertezza aleatoria riguarda variabilità non eliminabile nel modello adottato; quella epistemica riguarda conoscenza, parametri e struttura incompleti. La distinzione dipende dalle informazioni disponibili. Dati mancanti, bias degli inventari, errori dei sensori e ritardi di pubblicazione sono ulteriori cause da rendere esplicite.

## Intervalli e campioni

Se un modello prende 9 eventi su 10, il recall osservato è 90 %, ma il campione è piccolo. L'intervallo di Wilson per una proporzione binomiale indipendente è circa 60–98 % al 95 %. Questo esempio non si applica direttamente a celle correlate. Per Limen si raggruppano episodi e territori, usando intervalli a blocchi e differenze appaiate fra motori sullo stesso campione. Dichiarare sempre numerosità e denominatore.

## Calibrazione probabilistica

Fra previsioni veramente probabilistiche vicine a 0,7, ci si aspetta una frequenza osservata vicina a 0,7 in un campione adeguato. Diagrammi di affidabilità e Brier score aiutano a verificarlo. Una trasformazione monotona può cambiare la calibrazione senza cambiare l'ordinamento dei casi. Non applicare queste interpretazioni agli score V1 non calibrati.

## Conformal prediction

I metodi conformali possono produrre insiemi predittivi o intervalli con copertura marginale sotto ipotesi appropriate, tipicamente scambiabilità dei dati di calibrazione e test. In presenza di dipendenze spaziali, deriva e cambiamento di distribuzione la garanzia standard non è automatica. È una linea sperimentale, da misurare per gruppi e orizzonti, non un'etichetta di affidabilità garantita.

## Incertezza dell'ora dell'evento

Un evento noto soltanto al giorno è censurato in un intervallo:
si conosce il giorno ma non il momento esatto. Le convenzioni
end-of-day di IdroGEO e dei perimetri incendio sono utili in alcune
analisi retrospettive, ma il preavviso rispetto a quell'estremo è
un limite superiore. Per esempio, un forecast delle 18:00 seguito
da un evento registrato soltanto per la stessa data non dimostra
sei ore di preavviso: l'evento potrebbe essere accaduto alle 10:00.
La [limen-core#63](https://github.com/agent-engineering-studio/limen-core/issues/63)
propone di distinguere anticipazione garantita, possibile e indeterminata,
con sensibilità ai confini dell'intervallo e all'ora locale.

## Dati mancanti e comportamento operativo

Distinguere assente, non applicabile, fuori copertura, scaduto, errore della fonte e zero misurato. Il fallback può consentire il calcolo ma deve conservare il motivo e la provenienza. Un campo di completezza non è la probabilità che la previsione sia corretta. Un'interfaccia deve dichiarare quando una misura non è disponibile e non colorare artificialmente la fiducia.

??? note "Per chi sviluppa"
    Riusare #484, #826 e #834 per schema, intervalli e rappresentazione; verificare in CI la distinzione zero/unknown. Nessuna modifica automatica del motore.

## Gap e come chiuderli
- Quantificare copertura e stabilità territoriale: #825/#826.
- Separare score, probabilità calibrata e affidabilità delle fonti nella UI: #834.

## Per approfondire
- [Capitolo 5](05-misurare.md), [capitolo 6](06-ml-e-ai.md).
- [A Gentle Introduction to Conformal Prediction](https://arxiv.org/abs/2107.07511).
