# 21. Laboratorio didattico

!!! abstract "In breve"
    Cinque piccoli esperimenti per capire le formule senza modificare il motore. Tutti i valori sono ipotetici, non dati di Limen, non previsioni e non indicazioni operative.

Questo laboratorio è un'aula: non ha niente a che fare con `limen-lab`, il
servizio di Limen che misura sui dati veri, propone correzioni e le applica
sotto supervisione ([capitolo 23](23-laboratorio-ricerca-ai.md)). Qui non
si tocca né la mappa né il servizio.

Apri il [simulatore interattivo](assets/laboratorio-limen.html) nel browser.
Funziona senza connessione dopo il caricamento, non invia dati e non usa
servizi esterni. Le formule sono intenzionalmente semplici e non
riproducono lo scoring operativo.

| Esperimento | Che cosa si varia | Che cosa si osserva |
|---|---|---|
| Recall e carico | Eventi anticipati, comuni-giorno in allerta | Rispetto delle due soglie della #345 |
| Pioggia | Intensità, durata, coefficienti | Rapporto con una soglia empirica |
| Ensemble | Membri sopra soglia e membri totali | Frequenza grezza, non probabilità calibrata |
| Versante | Pendenza, coesione, attrito, pressione interstiziale | Fattore di sicurezza idealizzato |
| Incendio | Vento, umidità, combustibile | Indice illustrativo, non FWI o velocità di propagazione |

Il [quaderno riproducibile](assets/limen-lab.ipynb) contiene esempi in Python standard: celle di codice, esercizi e controlli dei risultati. Non richiede il database o servizi esterni.

## Esercizi

1. Porta il recall a 95 % e il carico al 30 %. Il primo obiettivo è
   rispettato, il secondo no. Poi cerca una coppia che rispetti entrambi.
2. Mantieni costante l'intensità della pioggia e aumenta la durata.
   La soglia empirica cambia, ma l'esperimento non certifica una frana.
3. Confronta 1 membro su 2 con 10 su 20: la frequenza è identica,
   ma la numerosità differisce; nessuno dei due risultati è automaticamente calibrato.
4. Aumenta la pressione nei pori mantenendo fissi gli altri parametri.
   Nel modello idealizzato la resistenza diminuisce.
5. Confronta due combinazioni di vento e umidità con indice uguale:
   un indice non identifica univocamente le condizioni fisiche.

Per un esperimento riproducibile con dati reali, consultare i quaderni
delle librerie indicati nel [capitolo 2](02-le-librerie.md) e il
[protocollo scientifico](11-architettura-evolutiva.md).

## Gap e come chiuderli
- Verificare accessibilità, resa mobile e test browser del laboratorio.
- Aggiungere esercizi basati su manifest reali, soltanto dopo #825/#826.

## Per approfondire
[Matematica](13-matematica.md), [meteorologia](14-meteorologia.md),
[scienza dei fenomeni](12-scienza-fenomeni.md), [incertezza](16-incertezza.md).
