# 19. Architettura agentica e OpenDecision

!!! abstract "In breve"
    Questo capitolo approfondisce i fondamenti scientifici e architetturali del programma Limen 90. Distingue teoria, risultati storici e ipotesi da verificare. Revisione editoriale: 5 dicembre 2026; non è una nuova misura del sistema.

## L'agente come lettore di evidenze

Un agente combina un modello linguistico e strumenti con contratti espliciti. In Limen il motore calcola i numeri; l'agente li interpreta e cita. Una risposta linguistica non costituisce una misura, una nuova fonte osservativa o una decisione ufficiale.

MCP consente a un client di scoprire e invocare strumenti strutturati; A2A riguarda interoperabilità tra agenti. Non sono garanzie di veridicità né autorizzazioni implicite. Validare input, output, identità, timeout e permessi; trattare testi provenienti da fonti come dati non fidati.

## Contratto per una situation room

La #768 prevede integrazione con OpenDecision. Le operazioni proposte descrivono l'applicazione, raccolgono evidenze, ricevono decisioni umane e riportano esiti. La forma esatta va verificata contro il protocollo OpenDecision vigente. Ogni evidenza deve distinguere fonte, data, area, versione, valore, unità, stato di verifica e limite. Se una fonte fallisce, riportare unknown, non inventare un numero.

```mermaid
flowchart TD
    V[Motore e dati verificati] --> E[API evidenze]
    E --> M[MCP / adattatore]
    M --> S[OpenDecision situation room]
    S --> H[Operatore ed esperti]
    H --> R[Decisione e motivazione umane]
    R --> A[Registro esiti]
```

## Sicurezza e governo

Separare capacità di lettura e scrittura. Il modello non deve ricevere segreti superflui né cambiare score, pubblicare allerte o firmare decisioni. Proteggere strumenti da istruzioni contenute in documenti esterni. Testare citazioni, input mancanti, timeout, limiti territoriali e accessi. Registrare versioni e interventi umani senza pubblicare dati personali.

??? note "Per chi sviluppa"
    Riusare API/MCP già esistenti, #768 e #832; consumare metriche #834 solo quando realmente disponibili. Il diagramma descrive l'obiettivo, non certifica che l'intero adattatore sia già in produzione.

## Gap e come chiuderli
- Test contrattuali con OpenDecision: #768.
- Valutazione delle citazioni e revisione delle ipotesi: #832.
- Evidenze versionate: #834.

## Per approfondire
- [Capitolo 6](06-ml-e-ai.md).
- [MCP](https://modelcontextprotocol.io/).
- [OpenDecision](https://github.com/agent-engineering-studio/open-decision).
