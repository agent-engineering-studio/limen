# La wiki di Limen

Tutta la documentazione del progetto, divisa per domanda. La mappa e le pagine più semplici sono sul [sito pubblico](https://agentengineering.it/limen/).

**English:** start from the [manual](./manual.md), the [guide](./guida/limen.en.md) and [Limen in one page](./divulgazione/01-limen-in-una-pagina.en.md). Pages with an English version are marked (EN).

Limen aiuta a decidere. I suoi risultati sono stime, **non allerte ufficiali della Protezione Civile**.

## Capire Limen

| Pagina | Di che cosa parla |
|---|---|
| [Limen in una pagina](./divulgazione/01-limen-in-una-pagina.md) ([EN](./divulgazione/01-limen-in-una-pagina.en.md)) | Che cos'è, in breve |
| [Limen, spiegato a chi non fa questo mestiere](./divulgazione/README.md) | Le pagine divulgative, una per argomento |
| [Come funziona](./guida/limen.md) ([EN](./guida/limen.en.md)) | La guida: mappa, dati, motori, previsione, limiti |
| [Glossario](./divulgazione/glossario.md) ([EN](./divulgazione/glossario.en.md)) | Le parole tecniche |
| [Il libro](./book/index.md) | Scienza, architettura e AI, capitolo per capitolo. Si legge meglio [sul sito](https://agentengineering.it/limen/libro/) |

## Come calcola il rischio

| Pagina | Di che cosa parla |
|---|---|
| [Gli algoritmi](./guida/algoritmi.md) ([EN](./guida/algoritmi.en.md)) | Le formule, una per una |
| [Il modello delle frane](./scoring-model.md) | Componenti, pesi e soglie |
| [Come nasce un'allerta](./warning-logic.md) | Dal punteggio all'avviso |
| [Il machine learning](./ml.md) | Addestramento, confronto con il motore in uso, promozione |
| [Le citazioni scientifiche](./grounding.md) | Come i testi portano le fonti |

## I dati

| Pagina | Di che cosa parla |
|---|---|
| [Le fonti](./divulgazione/04-fonti-dati-open.md) ([EN](./divulgazione/04-fonti-dati-open.en.md)) | Da dove vengono i dati |
| [Le integrazioni](./guida/integrazioni.md) ([EN](./guida/integrazioni.en.md)) | Come si collegano le fonti e chi usa Limen |
| [I sensori](./guida/sensori.md) ([EN](./guida/sensori.en.md)) | Collegare un sensore proprio |
| [I sensori, in dettaglio](./iot.md) | Messaggi, formati e controlli |
| [Il database](./data-model.md) | Tabelle e relazioni |
| [ADR 0001: da dove prende il meteo](./adr/0001-autonomia-meteo.md) | Perché Limen ha un meteo proprio |

## Installarlo e usarlo

| Pagina | Di che cosa parla |
|---|---|
| [Installare Limen](./guida/installare.md) ([EN](./guida/installare.en.md)) | Dal download alla prima mappa |
| [Il manuale](./manuale.md) ([EN](./manual.md)) | Tutto: configurazione, comandi, licenze |
| [Comandi e mappa del repository](./commands.md) (in inglese) | I comandi principali con le loro variabili, dove sta il codice, stato delle fasi |
| [Parla con Limen da Claude](./claude-mcp.md) | Il server MCP e i suoi strumenti |
| [Demo su un'area piccola](./demo.md) | Provarlo senza i dati di tutta l'Italia |
| [Deployment](./deployment.md) | Metterlo in servizio su un server |
| [Pubblicarlo su una VPS](./pubblicazione-vps.md) | Dominio, proxy e sicurezza |
| [Il runbook](./runbook.md) | Che cosa fare quando qualcosa non va |

## Costruirci sopra

| Pagina | Di che cosa parla |
|---|---|
| [L'architettura](./architecture.md) | Le parti e le decisioni prese |
| [Le API](./api.md) | Tutte le richieste e le risposte |
| [Lo schema della situazione](./contracts/situation-1.1.schema.json) | Il formato JSON per altri programmi |
| [I modelli linguistici](./inference.md) | Come si collega un modello, quando serve |
| [OpenClaw](./openclaw.md) e [OpenDecision](./opendecision.md) | Due programmi che usano Limen |
| [Partecipare](./guida/partecipare.md) ([EN](./guida/partecipare.en.md)) | Come dare una mano |
| [Dati personali](./guida/privacy.md) ([EN](./guida/privacy.en.md)) | Che cosa si conserva e che cosa no |
| [ADR 0002: account e contributi](./adr/0002-account-e-contributi.md) | Perché non ci sono utenti registrati |

## Quanto ci azzecca

| Pagina | Di che cosa parla |
|---|---|
| [Il collaudo della prima versione](./collaudo.md) | Le undici prove, i criteri e i risultati |
| [Il collaudo delle previsioni](./collaudo-previsioni.md) | Quando una previsione è buona: gli undici punti, fissati prima dei risultati |
| [Le misure](./misure/) | I rapporti dei confronti con gli eventi veri, ognuno con la sua provenienza |
| [Backtest cosismico 2016](./artifacts/backtest_cosismico_2016.md) e [tempesta dell'ottobre 2018](./artifacts/backtest_oct_2018.md) | Due casi storici |

## Il progetto

| Pagina | Di che cosa parla |
|---|---|
| [A chi può servire](./OSS_IMPACT.md) | Il valore come progetto aperto (in inglese) |
| [Finanziare Limen](./finanziare-limen.md) ([EN](./finanziare-limen.en.md)) | Come sostenerlo |
| [Offerta alla pubblica amministrazione](./analisi-offerta-pa.md), [costi cloud](./analisi-costi-cloud.md), [costi dei modelli](./costi-llm.md) | Le analisi economiche |
| [Le lettere](./lettere/) | Le richieste ufficiali su dati e licenze |

## Documenti di lavoro

Fotografano un momento e non si aggiornano: valgono per la data che portano.

[Passaggio di consegne](./HANDOFF.md) · [Residui dell'epica #884](./residui-master.md) · [Azioni rimaste per l'esercizio](./esercizio-e-comunita.md) · [Verifica dell'interfaccia, dicembre 2026](./verifica-ui-2026-12.md) · [Specifiche](./superpowers/specs/) · [Piani](./superpowers/plans/)
