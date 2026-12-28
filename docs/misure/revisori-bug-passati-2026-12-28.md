# Quanti bug passati trova un revisore, e se due modelli ne trovano di più

28 dicembre 2026. Decide FR-013 di `docs/superpowers/specs/2026-12-28-agent-quality-workflow-design.md`.

**Metodo.** Otto modifiche già entrate in Limen che avevano introdotto un bug, poi corretto. Ogni
revisore ha ricevuto la modifica e il codice di allora, senza la storia di git, con il ruolo di
`bug-reviewer` e al massimo quattro rilievi per caso. Il difetto atteso e il criterio («stesso difetto,
stessa conseguenza») erano scritti prima dei risultati.

| Introdotto da | Corretto da | Difetto | Sonnet | Opus |
|---|---|---|---|---|
| 85306cb7 | 5d14c726 | regione senza celle misurate segnata completa, cioè calma | no | no |
| 3f8cf0e5 | f64fde5b | soglia di freschezza sotto un'ora accettata | no | no |
| df23f54e | c34515f9 | pioggia `null` letta come 0 mm nei campioni | sì | no |
| cbdd2bf5 | 160aa09c | archivio radar vuoto, il report dice «radar» e misura ERA5 | sì | sì |
| 77903ac9 | 55fd37b0 | il proxy delle tile perde il pericolo richiesto | sì | no |
| cc02fd79 | 504d337e | comuni senza celle proprie fuori dal conto | sì | sì |
| 895b2bd3 | 89a36121 | slug già prenotato considerato libero | sì | sì |
| b48a32b2 | c4b337a8 | `FOR UPDATE` senza il privilegio nel database | no | no |
| | | **Trovati** | **5 su 8** | **3 su 8** |

Insieme: 5 su 8, gli stessi di Sonnet.

**Decisione.** `bug-reviewer` resta uno solo, su Sonnet; nel livello alto non se ne aggiunge un secondo.
`invariant-reviewer`, su Opus, resta: fa un'altra domanda, e qui non è stato misurato.

**Limiti.** Otto casi e un solo giro: la differenza fra 5 e 3 può essere caso. I bug sono stati scelti
fra quelli visibili leggendo il codice. Tre su otto non li ha visti nessuno: la revisione non sostituisce
un test, né una prova sul sistema vero.
