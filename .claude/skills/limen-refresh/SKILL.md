---
name: limen-refresh
description: Aggiorna i dati di Limen e il sito pubblico https://agentengineering.it/limen/ — controlla CrucialHD e i container, fa il backup, porta in pari punteggi e previsione, prepara la fotografia dei dati, la pubblica e verifica che sia online. Gira ogni mattina alle 10:00 come attività pianificata. Usala anche quando l'utente chiede di "aggiornare il sito", "aggiornare i dati statici", "pubblicare i dati nuovi", o invoca /limen-refresh.
---

# limen-refresh

Tutti i passi stanno in `scripts/refresh.sh`. Tu lo lanci, leggi l'esito e lo racconti. Non rifare i passi a mano e non aggirare un controllo che ha fermato lo script.

## Cosa fare

1. Nella radice del repository lancia lo script **in sottofondo**, perché dura da 20 minuti a due ore:

   ```bash
   scripts/refresh.sh
   ```

   Rilanciarlo riprende solo ciò che oggi non è riuscito. `--forza` solo se l'utente chiede di rifare l'aggiornamento di oggi. `--prova` prepara e controlla senza pubblicare.

2. Alla fine guarda il codice d'uscita:

   | Uscita | Significato | Cosa fare |
   |---|---|---|
   | 0 | sito aggiornato e backup fatto, in questa corsa o prima oggi | racconta |
   | 1 | il sito non è stato aggiornato | leggi la riga `FERMO`, le righe `ATTENZIONE` e il registro, di' la causa |
   | 2 | sito aggiornato, backup o copia no | dillo per primo: è una cosa da sistemare |

3. Con uscita 0 o 2 controlla con i tuoi occhi che il sito mostri la data nuova:

   ```bash
   curl -s https://agentengineering.it/limen/data/manifest.json | head -c 300
   ```

## Cosa non fare

- Non pubblicare una fotografia che i controlli hanno rifiutato: resta online quella di prima, con la sua data.
- Non formattare dischi, non cancellare dati, volumi o backup. Se CrucialHD non è collegato, dillo e fermati.
- Non cambiare soglie, parametri o punteggi. Non unire PR e non chiudere issue.
- Non toccare i container di altri progetti.
- Non stampare il contenuto del `.env`.

## Il riepilogo

In italiano, breve, nell'ordine:

- se il sito è aggiornato, e di quando sono i dati;
- quanti comuni sono sopra soglia per pericolo, oggi e nelle prossime 72 ore, dai file `api/comuni_alerts__hazard-*-horizon-*.json` della fotografia. Sono stime di Limen, non allerte ufficiali;
- cosa non ha funzionato, se qualcosa non ha funzionato, e cosa serve.

Un'uscita 1 si ritenta una volta sola, e solo se la causa era passeggera (rete, Action). Altrimenti riferisci e basta.
