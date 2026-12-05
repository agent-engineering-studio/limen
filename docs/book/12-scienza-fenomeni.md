# 12. La scienza dei fenomeni naturali

!!! abstract "In breve"
    Questo capitolo approfondisce i fondamenti scientifici e architetturali del programma Limen 90. Distingue teoria, risultati storici e ipotesi da verificare. Revisione editoriale: 5 dicembre 2026; non è una nuova misura del sistema.

## Pericolo, esposizione, vulnerabilità e rischio

La pericolosità descrive la possibilità e l'intensità di un fenomeno in un luogo e periodo. L'esposizione riguarda persone, beni e infrastrutture presenti; la vulnerabilità descrive la loro propensione a subire danni. Il rischio riguarda le conseguenze attese. La relazione concettuale rischio = funzione di pericolo, esposizione, vulnerabilità e capacità di risposta non autorizza a moltiplicare tre indicatori arbitrari. Limen stima soprattutto condizioni di pericolo: non produce una stima completa delle perdite.

## Frane: quando il versante perde equilibrio

La gravità esercita una sollecitazione lungo il versante. La resistenza al taglio di un terreno, nel modello di Mohr-Coulomb, è τf = c' + (σn − u) tan φ', dove c' è la coesione efficace, σn la tensione normale, u la pressione dell'acqua nei pori e φ' l'angolo di attrito efficace. A parità di altre condizioni, un aumento di u riduce la resistenza. Il fattore di sicurezza è il rapporto fra forze resistenti e destabilizzanti; sotto uno il modello idealizzato indica instabilità. Non basta conoscere la pendenza: occorrono geologia, acqua, geometria e storia del versante. La formula non è lo scoring operativo di Limen.

La pioggia può infiltrarsi, aumentare la pressione interstiziale o ridurre la suzione. Intensità, durata e condizioni antecedenti contano insieme. Una soglia empirica I = α D^(-β), con intensità I e durata D espresse nelle unità della calibrazione, sintetizza la relazione osservata. Non descrive da sola la stabilità del singolo pendio. Gli inventari possono essere incompleti: assenza di frane censite non significa stabilità.

## Alluvioni: dall'acqua al bacino

Il bilancio idrologico, su un volume di controllo e un intervallo coerenti, può essere scritto P = Q + ET + ΔS, trascurando altri scambi attraverso il confine: precipitazione, deflusso uscente, evapotraspirazione e variazione di immagazzinamento. Un suolo saturo può produrre più deflusso di uno asciutto; superfici impermeabili e drenaggi urbani cambiano i tempi di risposta. Una piena fluviale arriva anche da pioggia caduta a monte. Una piena improvvisa in un piccolo bacino non si può dedurre soltanto dalla portata prevista di un grande fiume.

L'acqua segue la topografia ma anche argini, ponti, canali e reti fognarie. HAND misura la quota sopra il drenaggio associato, non l'altezza prevista dell'acqua. È un predittore da validare, non una carta idraulica.

## Incendi: innesco e propagazione

Combustibile, ossigeno e calore rendono possibile la combustione; l'innesco dipende anche da attività umane e fulmini. Vento, umidità, combustibile e pendenza modificano la propagazione. L'indice FWI sintetizza condizioni meteorologiche favorevoli: non è una probabilità di accensione. Una previsione utile può richiedere segnali separati di innesco e propagazione. Un hotspot satellitare non è necessariamente un incendio boschivo.

## Pericoli concatenati

Un incendio può modificare vegetazione, infiltrazione ed erosione, aumentando in alcune condizioni la risposta alle piogge successive. Una frana può ostruire un corso d'acqua. Le relazioni dipendono da luogo, intensità e tempo trascorso. Non sommare probabilità o punteggi eterogenei come se fossero indipendenti. Il [capitolo 4](04-i-motori.md) descrive i modelli effettivamente adottati; le estensioni fisiche vanno provate secondo il [capitolo 11](11-architettura-evolutiva.md).

```mermaid
flowchart TD
    P[Pioggia e condizioni antecedenti] --> S[Acqua nel suolo]
    S --> F[Stabilità dei versanti]
    P --> D[Deflusso nel bacino]
    D --> A[Allagamento]
    M[Meteo e combustibile] --> I[Innesco e propagazione]
    I -. possibili effetti successivi .-> S
```

??? note "Per chi sviluppa"
    Documentare unità, ipotesi e limiti dei predittori in limen-core e nelle librerie di dominio. Non sostituire i motori con queste equazioni didattiche senza benchmark.

## Gap e come chiuderli
- Dati indipendenti su innesco e condizioni antecedenti: #825, #712, #714.
- Connettività idrologica e validazione territoriale: #831, #713.

## Per approfondire
- [Bibliografia del libro](appendice-b-bibliografia.md), sezioni frane, alluvioni e incendi.
- [UNDRR: definizione di rischio di disastri](https://www.undrr.org/terminology/disaster-risk).
- [USGS: Landslide Handbook](https://pubs.usgs.gov/circ/1325/).
