# Il collaudo delle previsioni

Questo documento dice come si decide se le previsioni di Limen sono buone. È scritto **prima** di
leggere un risultato: le regole non si cambiano dopo aver visto i numeri. È diverso dal
[collaudo della prima versione](./collaudo.md), che ha provato che il programma funziona.

Si lancia un pericolo alla volta, legge soltanto e non cambia soglie, punteggi o allerte:

```bash
LIMEN_ACCEPTANCE_HAZARD=landslide uv run limen forecast-acceptance   # o flood, wildfire
```

Parte anche da solo, ogni settimana, appena ci sono 30 eventi in 10 episodi. A che punto è lo dice
`limen checks`, o la pagina del laboratorio.

## Che cosa conta come previsione colta

- Un **evento** è una frana, un'alluvione o un incendio del registro, verificato sulle notizie.
- È **colto** se, in almeno uno dei suoi comuni, una previsione a 24, 48 o 72 ore era in allerta per
  quel giorno ed era scritta **prima della mezzanotte** che lo apre.
- Per contare, ogni comune dell'evento deve avere tutte e tre le previsioni misurate. Altrimenti
  l'evento è «non misurato» e sta a parte, anche se una delle altre avvisava: contarlo solo in quel
  caso gonfierebbe i colti.
- Gli ultimi tre giorni restano fuori: la ricerca delle notizie non è ancora finita.
- I **replay** del passato rifanno i conti con il meteo d'archivio. Non sono previsioni: sono
  elencati a parte e non entrano nel verdetto.

## Gli undici punti

**I dati sono veri**

1. **Fonti.** Ogni evento ha due testate diverse, o una testata e un ente, e una persona o Claude le ha rilette. Fino a 30
   eventi si rileggono tutti, poi un campione di 30 scelto con un seme fisso. La rilettura si segna
   con `limen event-review SLUG --ok --note "…"` o `--wrong`. Vale finché l'evento non cambia. Un
   errore si corregge con `event_corrections`, poi si rilegge e si ricomincia il conto.
2. **Punteggi.** Rifatti dai fattori salvati, 200 punteggi scelti a caso tornano entro 0,001.

**Il metodo è corretto**

3. **Prima dell'evento.** Le previsioni scritte a giorno iniziato non valgono come avviso.
4. **Eventi mai usati.** Nessun evento contato appartiene al periodo con cui si sono scelte le soglie.
5. **Tasso di base.** Accanto ai colti c'è la quota di comuni-giorno in allerta.
6. **Secondo conteggio.** Gli stessi numeri, contati da capo in SQL, coincidono. L'elenco degli
   eventi è lo stesso per i due: il secondo conto rifà tutto il resto.
7. **Meglio del caso.** Ogni evento si sposta in un giorno a caso della stessa stagione, 2.000 volte.
   I colti veri devono superare quasi tutti quelli a caso (il 97,5 %). Chi avvisa sempre negli stessi
   posti coglie anche le date a caso, e qui si ferma.

**Il risultato basta**

8. **Casi.** Almeno 30 eventi misurati, in almeno 10 episodi diversi.
9. **Eventi non misurati.** Contandoli tutti come mancati, il verdetto non deve cambiare. Altrimenti
   è «inconclusive»: un guasto proprio nei giorni peggiori non può far sembrare buona la previsione.
10. **Colti.** Almeno il 90 % entro 72 ore.
11. **Allerte.** Al più il 10 % dei comuni-giorno in allerta.

I numeri dei punti 8, 10 e 11 sono quelli di `benchmark.yaml`, fissati il 7 dicembre 2026.

## Il verdetto

| Verdetto | Quando |
|---|---|
| **GO** | tutti gli undici punti superati |
| **NO-GO** | casi sufficienti, e almeno un punto non superato |
| **inconclusive** | casi insufficienti, o un punto che non si è potuto verificare |

Accanto, senza decidere niente, ci sono la pioggia prevista e quella del radar nei comuni degli
eventi e i giorni senza bollettino. Un miglioramento passa sempre dal laboratorio, con la sua prova
e la sua autorizzazione. Un criterio non si abbassa per far tornare un risultato.

## Limiti

- Gli eventi vengono dalle notizie: mancano quelli piccoli o in zone poco abitate.
- Una corsa finita dopo la mezzanotte sostituisce quella di prima: in quel caso l'avviso si perde, e
  il conto è più severo con Limen.
- Il punto 7 confronta ogni evento con i giorni dei **suoi** comuni, non con tutta Italia.
