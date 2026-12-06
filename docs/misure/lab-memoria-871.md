# Laboratorio — memoria degli esperimenti (#871, parte 1)

Stato al 6/12/2026. Parte di #866.

## Perché
Il 6/12/2026 sei corse del programma #826 (Lombardia, Piemonte, Liguria) sono fallite. Quattro le ha uccise la memoria, due le ha interrotte la ripartenza della VM Docker. Il registro sapeva solo questo:
- `riprova` azzerava errore e metriche della corsa precedente;
- il runner cancellava i file della cartella dell'id prima di ogni corsa.

L'unica traccia dei tentativi falliti erano i log del container.

## Cosa c'è ora
| Elemento | Dove | Cosa garantisce |
|---|---|---|
| Identità | `esperimenti.identita`, `limen.core.lab.identita` | sha256 del JSON canonico di comando, pericolo, parametri e argomenti. La stessa misura sotto un altro nome non torna in coda. |
| Tentativi | `esperimenti_tentativi` (migrazione 108) | Ogni corsa ha un numero, una cartella `<id>/<n>`, commit, codice d'uscita, risorse (`picco_gb` da `VmHWM`, `cpu_s`, `durata_s`), metriche ed errore. Un tentativo chiuso non si riscrive. |
| Battito | `esperimenti.runner`, `battito_at`, `LAB__LEASE_SECONDI` (300 s) | Un battito ogni `LAB__AVANZAMENTO_SECONDI`, anche mentre il figlio tace. Al riavvio si chiudono solo le corse proprie o quelle senza battito oltre il lease. |
| Un runner per database | advisory lock di sessione `limen-lab-runner` | Un secondo laboratorio aspetta invece di raddoppiare la memoria. Il lock cade con la connessione. |
| API | `GET /api/lab/esperimenti?limite=&scarto=`, `GET /api/lab/esperimenti/{id}/tentativi` | Sola lettura, nessun segreto: i parametri sono le sole variabili `LIMEN_*` di misura. |

Le righe nate prima della 108 restano a `tentativo = 0`, senza tentativi registrati: la loro storia non c'è, e non si ricostruisce. Il runner calcola la loro identità all'avvio (`completa_identita`, idempotente).

## Prove
- Unit: `tests/unit/test_lab.py` copre la cartella per tentativo senza cancellazioni, il battito senza righe di log, il parsing di `/proc` e l'identità. `tests/unit/test_api_lab.py` copre la paginazione e i tentativi.
- Integrazione: `tests/integration/test_esperimenti_repo.py`, su PostgreSQL vero (9 verdi). Copre la storia dei tentativi dopo `riprova`, un tentativo chiuso immutabile, il recupero che non tocca un runner vivo, la deduplicazione per identità e il completamento dell'identità.

## Non ancora (parte 2 di #871)
- **Manifest espliciti** invece del glob delle serie nel benchmark di `lab_programma.yaml`.
- **DAG delle dipendenze**: oggi il benchmark #826 parte per priorità e può leggere serie mancanti.
- Ipotesi, preregistrazione, baseline e prossime ipotesi (`hypothesis_id`, `parent`).
- Token e costo per le corse con LLM.
- La pagina `#/laboratorio` non mostra ancora i tentativi: è un lavoro di #879.

## Limiti
- `picco_gb` e `cpu_s` vengono da `/proc`, quindi esistono solo su Linux (il container). Altrove mancano, e non valgono zero.
- Il picco è campionato a ogni battito e a ogni riga di avanzamento. Un processo ucciso dal kernel fra due campioni ha un picco reale più alto di quello registrato: lo dice il codice d'uscita -9.
- **GO** per l'uso nel laboratorio. Nessun effetto su scoring, allerte o produzione.
