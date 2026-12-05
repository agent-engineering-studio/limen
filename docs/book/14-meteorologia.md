# 14. Meteorologia e previsione probabilistica

!!! abstract "In breve"
    Questo capitolo approfondisce i fondamenti scientifici e architetturali del programma Limen 90. Distingue teoria, risultati storici e ipotesi da verificare. Revisione editoriale: 5 dicembre 2026; non è una nuova misura del sistema.

## Prevedere uno stato futuro

I modelli numerici approssimano l'evoluzione dell'atmosfera su una griglia. Condizioni iniziali, risoluzione e parametrizzazioni dei processi sotto griglia introducono errori. Un modello globale e uno regionale hanno domini e risoluzioni differenti; nessuno è automaticamente migliore su ogni territorio e orizzonte. La pioggia di un temporale può essere prevista nel contesto corretto ma spostata nello spazio.

## Una previsione, molti scenari

Una previsione deterministica rappresenta una traiettoria; un ensemble esplora scenari compatibili con incertezze iniziali e modellistiche. Se 7 membri su 20 superano 50 mm in 24 ore, la frequenza grezza è 35 %. Prima di interpretarla come probabilità calibrata occorre confrontare previsioni emesse e osservazioni. I membri non sono venti eventi indipendenti. Spread piccolo non garantisce assenza di bias.

EFI confronta la distribuzione previsionale con una climatologia del modello; SOT descrive aspetti delle code estreme. Non indicano la probabilità di un danno. Il confronto deve rispettare orizzonte, stagione, durata e versione della climatologia. La disponibilità degli archivi e le condizioni d'uso sono prerequisiti della #827.

## Il radar e la prima ora

Il [capitolo sul radar](appendice-e-radar.md) spiega riflettività, stima della pioggia e Merging. Il nowcasting usa osservazioni recenti per estrapolare o prevedere il campo a breve termine. Una traslazione semplice può mancare crescita e dissipazione delle celle; una rete neurale può introdurre altri errori. IRENE è un candidato già integrato come motore opzionale nella libreria dpc-radar secondo la sua #55, non una prova di superiorità del sistema Limen.

## Misurare il meteo prima del pericolo

CSI = TP/(TP+FP+FN) misura il superamento di una soglia su una griglia osservabile. FSS confronta frazioni di superamento in intorni di diversa dimensione, utile per errori di posizione. Brier score è la media di (p−o)^2 per previsioni probabilistiche e osservazioni binarie. Una buona skill meteorologica non implica automaticamente una buona previsione di frana o alluvione. Occorre poi confrontare recall e carico dei pericoli.

| Orizzonte | Ricerca candidata | Limite |
|---|---|---|
| 48–72 h | Ensemble e anomalie | Localizzazione convettiva |
| 12–48 h | Aggiornamenti regionali e stato antecedente | Posizione e intensità |
| 0–12 h | Radar, sensori e nowcast nel loro orizzonte valido | Copertura, latenza e sviluppo delle celle |

??? note "Per chi sviluppa"
    Conservare forecast reference time, valid time, lead, membro, unità, accumulo, versione e disponibilità. Non usare rianalisi come forecast emesso. #807 precede #808 per il contratto GloFAS.

## Gap e come chiuderli
- Archivi di forecast realmente emessi e skill per regione/lead: #827.
- Verifica radar e nowcasting: #643.
- Contratto e skill GloFAS: #807/#808.

## Per approfondire
- [ECMWF Forecast User Guide: EFI e SOT](https://confluence.ecmwf.int/spaces/FUG/pages/673551287/Section%2B8.1.9%2BExtreme%2BForecast%2BIndex%2B-%2BEFI%2Band%2BShift%2Bof%2BTails%2B-%2BSOT).
- [Bibliografia](appendice-b-bibliografia.md) e [capitolo 11](11-architettura-evolutiva.md).
