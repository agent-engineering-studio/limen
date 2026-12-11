# Richiesta al Dipartimento della Protezione Civile sugli ambiti di decisione e sul CAP

Bozza dell'11/12/2026, **non ancora inviata** (#618, voci spostate dalla #768).
Il destinatario va preso dai contatti sul sito del Dipartimento
(<https://www.protezionecivile.gov.it>; la PEC, se si vuole una risposta
protocollata). Le parti fra parentesi quadre le completa chi invia. Ambiti,
criteri, controlli e mappatura CAP sono quelli del codice alla stessa data:
`src/limen/core/opendecision.py` e `src/limen/config/cap.yaml` (blocco
`situazione`), riassunti in [opendecision.md](../opendecision.md) §2. Prima di
inviarla, ricontrollare che non siano cambiati.

Quando arriva la risposta: archiviarla (PDF o link) nell'epica #618, riportare
le modifiche chieste in una PR su `opendecision.py` e `cap.yaml`, e aggiornare
[opendecision.md](../opendecision.md) §2.

---

**Oggetto:** Limen, progetto open source sul pericolo di frana, alluvione e incendio — richiesta di un parere su criteri di decisione e su una mappatura CAP di esercitazione

Gentili responsabili,

scrivo per conto del progetto **Limen**, un sistema open source (licenza
EUPL-1.2, codice pubblico su https://github.com/agent-engineering-studio/limen)
che stima ogni ora il pericolo di frana, alluvione e incendio boschivo su una
griglia di celle da 1 km² del territorio italiano, usando solo dati pubblici,
fra cui i vostri bollettini di criticità e i dati della piattaforma Radar-DPC.

Premetto che **Limen non è un sistema di allertamento e non emette allerte
ufficiali**. Non sostituisce il Dipartimento, i Centri Funzionali né IT-Alert:
è uno strumento di supporto, che mostra una stima con la sua fonte e la sua
data. Ogni testo che produce lo dice, e quando conosce un'allerta ufficiale
della zona la mostra accanto alla propria stima, come riferimento che fa fede.

Limen sta per essere collegato a **OpenDecision**, uno strumento aperto con
cui una persona (per esempio un tecnico comunale) prepara e firma una
decisione sul territorio, come chiudere una strada o confermare un evento
all'aperto. Limen non decide: porta le prove sul comune, con fonte e data, e
dice che cosa non sa. La decisione, la motivazione e la firma restano della
persona.

Per farlo abbiamo dovuto scrivere due cose che non sono nostre competenze, e
su cui vi chiediamo un parere.

1. **Criteri e controlli per le decisioni.** Quattro ambiti (frane,
   alluvioni, incendi boschivi, multirischio), con quattro criteri uguali per
   tutti:
   - esposizione: quante persone e quali beni stanno dove il pericolo è più
     alto;
   - urgenza a 72 ore: che cosa cambia secondo le previsioni;
   - reversibilità: se la scelta si può correggere quando la situazione
     cambia;
   - dati mancanti: su quali pericoli mancano i dati e quanto pesa non
     saperlo.

   E tre controlli che, se la risposta è sì, segnalano la decisione:
   - la scelta ignora un'allerta ufficiale della Protezione Civile in corso?
   - la scelta tratta come tranquilla una zona che Limen non ha potuto
     misurare?
   - la scelta presenta la stima di Limen come un'allerta ufficiale?

   Vi chiediamo: questi criteri sono quelli che un tecnico userebbe? Ne manca
   uno importante? Le domande d'esempio («Chiudiamo la strada sotto il
   versante di [comune] nei prossimi giorni?», «Teniamo aperto il sottopasso
   di [comune] con le piogge previste?») sono formulate in modo corretto?

2. **Una mappatura delle classi di Limen sul formato CAP.** Dopo la firma,
   OpenDecision riceve da Limen la situazione del comune anche nel formato
   CAP 1.2 (OASIS Common Alerting Protocol). Il messaggio è sempre marcato
   `status: Exercise` (esercitazione) e porta in testa la frase «Limen non è
   un sistema di allertamento ufficiale […] Questo messaggio non è un avviso
   da diffondere al pubblico»; il formato del file impedisce di scrivere
   `Actual`. Limen non lo invia a nessuno: lo restituisce a chi lo chiede.
   La mappatura è:

   | Classe di Limen | urgency | severity | certainty |
   |---|---|---|---|
   | Nessuna, Bassa | Future | Minor | Unlikely |
   | Moderata | Expected | Minor | Possible |
   | Alta | Expected | Moderate | Possible |
   | Molto alta | Expected | Severe | Likely |
   | Non misurato | Unknown | Unknown | Unknown |

   Vi chiediamo: questa corrispondenza è coerente con l'uso del CAP nel
   sistema italiano? C'è un riferimento (una linea guida, un profilo CAP
   italiano) a cui dovremmo allinearci? Preferite che un sistema non ufficiale
   come Limen **non** produca affatto messaggi CAP, anche marcati come
   esercitazione? In quel caso li toglieremo.

Se esiste già un documento che risponde a queste domande, ci basta
l'indicazione di dove trovarlo. Tutto il codice e le scelte sono pubblici, e
siamo a disposizione per mostrare il collegamento con OpenDecision in una
dimostrazione.

Ringraziamo per l'attenzione e per il lavoro di pubblicazione dei dati e dei
bollettini.

Cordiali saluti,

[Nome e cognome]
[Ruolo nel progetto Limen]
[Recapito per la risposta]
