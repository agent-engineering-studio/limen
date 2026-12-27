// `#/lab`: la vista «Oggi» (#993), per chi vuole sapere se le allerte sono
// cambiate e perché, senza conoscere il laboratorio dall'interno.
//
// Italiano semplice: niente nomi di file, di variabili o di strumenti. Le frasi
// le costruisce la pagina dagli stati e dai numeri dell'API, mai dal testo
// libero delle decisioni. Un numero che manca è «non misurato», mai zero. In
// sola lettura: nessun pulsante decide o scrive. La dashboard tecnica resta a
// `#/lab/tecnico`.

import { useState } from "react";
import type { JSX } from "react";

import { testi, useLocale, useTesti } from "../../lib/i18n";
import { LAB_REFRESH_MS, labApi, useLoad, type Loadable } from "../../lib/lab-dashboard";
import {
  compare,
  decisionStage,
  hasComparison,
  monthOf,
  outOfTen,
  plainStatus,
  regionName,
  STATUS_ICON,
  STEP_COUNT,
  type PlainStatus,
} from "../../lib/lab-today";
import type {
  LabAiDecision,
  LabFalseAlarmMonth,
  LabMonth,
  LabPlainCheckId,
  LabToday,
  LabTodayHazard,
} from "../../lib/lab-types";
import type { HazardType } from "../../types";

const HAZARDS: HazardType[] = ["landslide", "flood", "wildfire"];
type Filtro = "all" | HazardType;

const CON_ARTICOLO: Record<HazardType, string> = {
  landslide: "le frane",
  flood: "le alluvioni",
  wildfire: "gli incendi",
};
const PLURALE_EN: Record<HazardType, string> = {
  landslide: "landslides",
  flood: "floods",
  wildfire: "wildfires",
};

const T = testi(
  {
    titoloSempre: "Oggi le allerte usano le regole di sempre.",
    titoloModificata: "Oggi è in servizio una regola modificata.",
    modificataDa: (p: string, d: string) => `${p}: regola modificata in servizio dal ${d}.`,
    lede: "Il laboratorio prova di continuo piccoli miglioramenti. Una modifica entra in servizio solo se, rifatta sugli eventi già accaduti, avvisa prima senza dare più allerte inutili. Se dopo peggiora, si torna indietro da sola.",
    dettagliTecnici: "Dettagli tecnici",
    aggiornato: (h: string) => `Aggiornato alle ${h}`,
    caricamento: "Caricamento…",
    errore: "Lettura non riuscita: riprova fra poco.",
    nonMisurato: "non misurato",
    pericoli: { landslide: "Frane", flood: "Alluvioni", wildfire: "Incendi" } as Record<HazardType, string>,
    regoleSempre: "Regole di sempre",
    regolaModificata: "Regola modificata",
    dal: (d: string) => `in servizio dal ${d}`,
    approvate: (n: number) => (n === 1 ? "1 modifica approvata" : `${n} modifiche approvate`),
    inAttesa: (n: number) => (n === 1 ? "1 in attesa di decisione" : `${n} in attesa di decisione`),
    inProva: (n: number) => (n === 0 ? "Nessuna prova in corso" : n === 1 ? "1 prova in corso" : `${n} prove in corso`),
    percorsoTitolo: "Come una modifica arriva alle allerte",
    percorsoLede: "Cinque passaggi. Una modifica si ferma appena uno non va bene, e le regole di sempre restano in servizio.",
    passi: [
      ["Idea", "Una possibile modifica a una regola."],
      ["Prova sul passato", "Rifatta sugli eventi già accaduti."],
      ["Controlli", "Avvisa prima? Dà più allerte? È nei limiti?"],
      ["Osservazione", "Confronto con gli eventi nuovi."],
      ["In servizio", "Le allerte usano la regola nuova."],
    ] as [string, string][],
    osservazioneGiorni: (n: number) => `${n} giorni a confronto con gli eventi nuovi.`,
    adesso: (n: number) => (n === 0 ? "nessuna adesso" : `${n} adesso`),
    passoLabel: (i: number, nome: string, n: number) =>
      `Passaggio ${i + 1} di 5, ${nome}: ${n === 0 ? "nessuna modifica adesso" : `${n} adesso`}`,
    rete: "Rete di sicurezza:",
    reteTesto: "se dopo l'entrata in servizio le allerte peggiorano, si torna da sola alle regole di sempre.",
    decisoTitolo: "Cosa è stato deciso",
    filtro: "Filtra per pericolo",
    tutte: "Tutte",
    nessunaDecisione: "Ancora nessuna decisione.",
    nessunaPerFiltro: "Nessuna decisione per questo pericolo.",
    stati: {
      approved: "Approvato",
      rejected: "Respinto",
      waiting: "In attesa di più dati",
      unclear: "Non valutabile",
      started: "Prova avviata",
      reverted: "Tornati alle regole di sempre",
    } as Record<PlainStatus, string>,
    breve: {
      approved: "Ha superato i controlli.",
      rejected: "Non migliora le allerte, o non rispetta un limite.",
      waiting: "Promettente, ma servono più dati per giudicarla.",
      unclear: "Con i dati che ci sono non si può dire se funziona.",
      started: "Una nuova prova sugli eventi passati.",
      reverted: "Le allerte usano di nuovo le regole di sempre.",
    } as Record<PlainStatus, string>,
    // Articolo e accordo cambiano col pericolo («sulle frane già accadute»,
    // «sugli incendi già accaduti»): la frase intera, non un pezzo da incastrare.
    titoli: {
      parameter_version: (h: HazardType | null) =>
        `Una regola d'allerta per ${h ? CON_ARTICOLO[h] : "tutti i pericoli"}`,
      experiment: (h: HazardType | null) =>
        h === "wildfire"
          ? "Una prova sugli incendi già accaduti"
          : h
            ? `Una prova sulle ${h === "landslide" ? "frane" : "alluvioni"} già accadute`
            : "Una prova sugli eventi già accaduti",
      planner_proposal: (h: HazardType | null) =>
        `Un'idea per ${h ? CON_ARTICOLO[h] : "tutti i pericoli"}`,
    },
    decisoIl: (d: string) => `deciso ${d}`,
    aCheePunto: "A che punto è",
    traccia: (i: number, nome: string, stop: "no" | "wait" | null) =>
      `Arrivata al passaggio ${i + 1} di 5: ${nome}${stop === "no" ? ", fermata qui" : stop === "wait" ? ", in attesa" : ""}`,
    inBreve: "In breve",
    primaDopo: "Prima e dopo, rifatto sugli eventi già accaduti",
    primaDopoVuoto: "Per questa decisione non ci sono numeri da confrontare: non misurato.",
    regolaSempre: "Regole di sempre",
    conModifica: "Con la modifica",
    avvisati: "Eventi avvisati in anticipo",
    allerte: "Quante allerte dà (comuni-giorno in allerta)",
    suDieci: (n: number) => `${n} su 10`,
    verdetti: { better: "meglio", worse: "peggio", same: "uguale" },
    provataSu: (n: number) => (n === 1 ? "Provata su 1 evento." : `Provata su ${n} eventi.`),
    sicura: "Quanto è sicura la scelta",
    livelli: {
      low: "Bassa: si aspetta",
      medium: "Media",
      high: "Alta",
      none: "Non si può ancora dire",
    },
    controlli: "Controlli",
    nessunControllo: "Nessun controllo registrato per questa decisione.",
    controlliTesti: {
      gate: "Provata su anni che non aveva mai visto",
      cadence: "Nessun'altra regola dello stesso pericolo cambiata di recente",
      prospective: "Confrontata con gli eventi nuovi, arrivati dopo la proposta",
      base_rate: "Confrontata con quello che si sarebbe preso per caso",
      split_declared: "Messa a punto e verifica su periodi separati",
      sealed_period: "Gli anni tenuti da parte per la verifica non sono stati toccati",
      sample_and_intervals: "Abbastanza eventi, con il margine di incertezza",
      truth_independence: "Eventi di controllo indipendenti dalla messa a punto",
      provenance: "Si sa con quali dati è stata fatta",
      alert_load: "Dice quante allerte in più o in meno darebbe",
      decision_consistency: "La decisione è coerente con il risultato misurato",
    } as Record<LabPlainCheckId, string>,
    esiti: { ok: "superato", no: "non superato", wait: "da verificare" },
    eDopo: "E dopo?",
    dopo: {
      approvedVersion: (n: number) =>
        `Per ${n} giorni si confronta con gli eventi nuovi. Se in seguito le allerte peggiorano, si torna da sola alle regole di sempre.`,
      approvedVersionNoDays:
        "Per qualche giorno si confronta con gli eventi nuovi. Se in seguito le allerte peggiorano, si torna da sola alle regole di sempre.",
      approved: "Il risultato passa ai controlli. Le allerte non cambiano finché una modifica non li supera tutti.",
      rejected: "Le regole restano quelle di sempre. La proposta resta archiviata con il motivo, così non viene ripetuta.",
      waiting: "Si riguarda più avanti, con dati nuovi. Fino ad allora le regole restano quelle di sempre.",
      unclear: "Le regole restano quelle di sempre. La prova si ripeterà su dati nuovi.",
      started: "Quando la prova finisce, il risultato comparirà qui.",
      reverted: "Le allerte usano di nuovo le regole di sempre.",
    },
    frase: {
      approved: "Approvata.",
      rejected: "Respinta.",
      waiting: "Non si decide ancora: servono più dati.",
      unclear: "Non valutabile: i dati non bastano per dire se funziona.",
      started: "È partita una nuova prova sugli eventi passati.",
      reverted: "Si è tornati alle regole di sempre.",
    } as Record<PlainStatus, string>,
    fraseNumeri: (dopo: number, prima: number) =>
      `Rifatta sugli eventi già accaduti, la modifica avrebbe avvisato in anticipo ${dopo} eventi su 10, contro ${prima} con le regole di sempre`,
    fraseAllerte: { better: ", con meno allerte", worse: ", con più allerte", same: ", con le stesse allerte" },
    fraseControllo: (c: string) => `Controllo non superato: ${c.charAt(0).toLowerCase()}${c.slice(1)}.`,
    andamentoTitolo: "Come sono andate le allerte, mese per mese",
    andamentoLede: (h: number) =>
      `Gli eventi verificati di ogni mese, e quanti Limen aveva avvisato in anticipo (al più ${h} ore prima).`,
    graficoAvvisati: "Su 10 eventi, quanti avvisati in anticipo",
    graficoAvvisatiSub: "Meglio quanto più la colonna sta sopra il segno del caso. Una colonna vuota: nessun evento verificato nel mese, non misurato.",
    lettura: (m: string, v: number | null, caso: number | null) =>
      v == null
        ? `${m}: non misurato`
        : `${m}: ${v} su 10 avvisati in anticipo${caso == null ? "" : `; a caso se ne prenderebbero ${caso} su 10`}`,
    legendaAvvisati: "Avvisati in anticipo",
    legendaCaso: "Quanti se ne prenderebbero a caso, con le allerte già in corso",
    lineaModifica: "Linea tratteggiata: da qui è in servizio la regola modificata.",
    tabella: "Vedi i numeri in tabella",
    mese: "Mese",
    eventiMese: "Eventi verificati",
    avvisatiMese: "Avvisati in anticipo, su 10",
    casoMese: "A caso, su 10",
    falsiTitolo: "Su 10 allerte, quante senza un evento",
    falsiSub: (h: number) =>
      `Un comune in allerta per un giorno conta come allerta inutile se in quel comune non c'è stato nessun evento fino a ${h} ore dopo. Gli eventi arrivano con qualche giorno di ritardo: le allerte recenti si giudicano dopo. Sotto ogni colonna, quante allerte in tutto. Più bassa è la colonna, meglio è.`,
    falsiDal: (d: string) => `Si contano dal ${d}, da quando c'è l'allerta per comune.`,
    falsiMai: "L'allerta per comune non è ancora stata calcolata: non misurato.",
    falsiLettura: (m: string, tot: number | null, falsi: number | null, attesa: number | null, quota: number | null) =>
      tot == null
        ? `${m}: non misurato`
        : `${m}: ${tot + (attesa ?? 0) === 1 ? "1 allerta" : `${tot + (attesa ?? 0)} allerte`}${
            tot === 0
              ? ""
              : `, ${falsi} senza un evento su ${tot} già giudicabili${quota == null ? "" : ` (${quota} su 10)`}`
          }${attesa ? `; ${attesa} ancora da giudicare` : ""}`,
    legendaFalsi: "Allerte senza un evento, su 10",
    falsiMisurati: "Comuni-giorno misurati",
    falsiMese: "Allerte (comuni-giorno)",
    falsiSenza: "Senza un evento",
    falsiAttesa: "Ancora da giudicare",
    proveTitolo: "Prove in corso",
    nessunaProva: "Nessuna prova in corso o in coda. Le prove girano solo dove il laboratorio è acceso: questo elenco vuoto non dice niente sui risultati.",
    fineProve: (d: string, n: number) =>
      `${n === 1 ? "La prova dovrebbe finire" : `Le ${n} prove, una dopo l'altra, dovrebbero finire`} verso ${d}.`,
    fineProveIgnote: (n: number) =>
      n === 1 ? " Una non ha ancora una durata nota: può volerci di più." : ` ${n} non hanno ancora una durata nota: può volerci di più.`,
    fineNonStimabile: "Quando finiranno non si può ancora stimare: mancano durate di prove simili.",
    fineBreve: (d: string) => `fine stimata ${d}`,
    inCorso: "In corso",
    inCoda: "In coda",
    comandi: {
      backtest: "Rifare le allerte sulle frane già accadute",
      "backtest-flood": "Rifare le allerte sulle alluvioni già accadute",
      "backtest-wildfire": "Rifare le allerte sugli incendi già accaduti",
      benchmark: "Confrontare due regole sugli eventi già accaduti",
      "tune-alert-rule": "Cercare una regola d'allerta che avvisi prima",
      "prospective-shadow": "Confrontare una modifica con gli eventi nuovi",
      "active-health": "Controllare che la regola in servizio regga",
      "verifications-report": "Contare gli eventi verificati",
      measure: "Misurare un fattore del territorio",
    } as Record<string, string>,
    provaGenerica: "Una prova del laboratorio",
  },
  {
    titoloSempre: "Today alerts use the usual rules.",
    titoloModificata: "Today a modified rule is in service.",
    modificataDa: (p: string, d: string) => `${p}: modified rule in service since ${d}.`,
    lede: "The lab keeps trying small improvements. A change goes into service only if, replayed on past events, it warns earlier without giving more needless alerts. If it gets worse afterwards, it rolls back by itself.",
    dettagliTecnici: "Technical details",
    aggiornato: (h: string) => `Updated at ${h}`,
    caricamento: "Loading…",
    errore: "Could not read the data: try again shortly.",
    nonMisurato: "not measured",
    pericoli: { landslide: "Landslides", flood: "Floods", wildfire: "Wildfires" } as Record<HazardType, string>,
    regoleSempre: "Usual rules",
    regolaModificata: "Modified rule",
    dal: (d: string) => `in service since ${d}`,
    approvate: (n: number) => (n === 1 ? "1 change approved" : `${n} changes approved`),
    inAttesa: (n: number) => `${n} awaiting a decision`,
    inProva: (n: number) => (n === 0 ? "No trial running" : n === 1 ? "1 trial running" : `${n} trials running`),
    percorsoTitolo: "How a change reaches the alerts",
    percorsoLede: "Five steps. A change stops as soon as one fails, and the usual rules stay in service.",
    passi: [
      ["Idea", "A possible change to a rule."],
      ["Trial on the past", "Replayed on past events."],
      ["Checks", "Earlier warnings? More alerts? Within limits?"],
      ["Observation", "Compared with new events."],
      ["In service", "Alerts use the new rule."],
    ] as [string, string][],
    osservazioneGiorni: (n: number) => `${n} days compared with new events.`,
    adesso: (n: number) => (n === 0 ? "none now" : `${n} now`),
    passoLabel: (i: number, nome: string, n: number) =>
      `Step ${i + 1} of 5, ${nome}: ${n === 0 ? "no change now" : `${n} now`}`,
    rete: "Safety net:",
    reteTesto: "if alerts get worse after a change goes into service, it rolls back to the usual rules by itself.",
    decisoTitolo: "What was decided",
    filtro: "Filter by hazard",
    tutte: "All",
    nessunaDecisione: "No decisions yet.",
    nessunaPerFiltro: "No decisions for this hazard.",
    stati: {
      approved: "Approved",
      rejected: "Rejected",
      waiting: "Waiting for more data",
      unclear: "Cannot be assessed",
      started: "Trial started",
      reverted: "Back to the usual rules",
    } as Record<PlainStatus, string>,
    breve: {
      approved: "It passed the checks.",
      rejected: "It does not improve the alerts, or breaks a limit.",
      waiting: "Promising, but more data is needed to judge it.",
      unclear: "With the data available, it is not possible to say whether it works.",
      started: "A new trial on past events.",
      reverted: "Alerts use the usual rules again.",
    } as Record<PlainStatus, string>,
    titoli: {
      parameter_version: (h: HazardType | null) => `An alert rule for ${h ? PLURALE_EN[h] : "all hazards"}`,
      experiment: (h: HazardType | null) => `A trial on past ${h ? PLURALE_EN[h] : "events"}`,
      planner_proposal: (h: HazardType | null) => `An idea for ${h ? PLURALE_EN[h] : "all hazards"}`,
    },
    decisoIl: (d: string) => `decided ${d}`,
    aCheePunto: "Where it stands",
    traccia: (i: number, nome: string, stop: "no" | "wait" | null) =>
      `Reached step ${i + 1} of 5: ${nome}${stop === "no" ? ", stopped here" : stop === "wait" ? ", waiting" : ""}`,
    inBreve: "In short",
    primaDopo: "Before and after, replayed on past events",
    primaDopoVuoto: "There are no figures to compare for this decision: not measured.",
    regolaSempre: "Usual rules",
    conModifica: "With the change",
    avvisati: "Events warned in advance",
    allerte: "How many alerts it gives (municipality-days on alert)",
    suDieci: (n: number) => `${n} out of 10`,
    verdetti: { better: "better", worse: "worse", same: "same" },
    provataSu: (n: number) => (n === 1 ? "Tried on 1 event." : `Tried on ${n} events.`),
    sicura: "How sure the choice is",
    livelli: {
      low: "Low: waiting",
      medium: "Medium",
      high: "High",
      none: "Cannot say yet",
    },
    controlli: "Checks",
    nessunControllo: "No checks recorded for this decision.",
    controlliTesti: {
      gate: "Tried on years it had never seen",
      cadence: "No other rule for the same hazard changed recently",
      prospective: "Compared with new events, arrived after the proposal",
      base_rate: "Compared with what chance alone would catch",
      split_declared: "Tuning and testing on separate periods",
      sealed_period: "The years kept aside for testing were not touched",
      sample_and_intervals: "Enough events, with the margin of uncertainty",
      truth_independence: "Test events independent of the tuning",
      provenance: "It is known which data it was made with",
      alert_load: "It says how many more or fewer alerts it would give",
      decision_consistency: "The decision matches the measured result",
    } as Record<LabPlainCheckId, string>,
    esiti: { ok: "passed", no: "not passed", wait: "still to check" },
    eDopo: "What next?",
    dopo: {
      approvedVersion: (n: number) =>
        `For ${n} days it is compared with new events. If alerts get worse later, it rolls back to the usual rules by itself.`,
      approvedVersionNoDays:
        "For a few days it is compared with new events. If alerts get worse later, it rolls back to the usual rules by itself.",
      approved: "The result moves on to the checks. Alerts do not change until a change passes them all.",
      rejected: "The usual rules stay. The proposal is filed with its reason, so it is not repeated.",
      waiting: "It will be looked at again later, with new data. Until then the usual rules stay.",
      unclear: "The usual rules stay. The trial will be repeated on new data.",
      started: "When the trial ends, the result will appear here.",
      reverted: "Alerts use the usual rules again.",
    },
    frase: {
      approved: "Approved.",
      rejected: "Rejected.",
      waiting: "No decision yet: more data is needed.",
      unclear: "Cannot be assessed: the data is not enough to say whether it works.",
      started: "A new trial on past events has started.",
      reverted: "Back to the usual rules.",
    } as Record<PlainStatus, string>,
    fraseNumeri: (dopo: number, prima: number) =>
      `Replayed on past events, the change would have warned in advance of ${dopo} events out of 10, against ${prima} with the usual rules`,
    fraseAllerte: { better: ", with fewer alerts", worse: ", with more alerts", same: ", with the same alerts" },
    fraseControllo: (c: string) => `Check not passed: ${c.charAt(0).toLowerCase()}${c.slice(1)}.`,
    andamentoTitolo: "How the alerts went, month by month",
    andamentoLede: (h: number) =>
      `The verified events of each month, and how many Limen had warned of in advance (at most ${h} hours before).`,
    graficoAvvisati: "Out of 10 events, how many warned in advance",
    graficoAvvisatiSub: "The further the column rises above the chance mark, the better. An empty column: no verified event that month, not measured.",
    lettura: (m: string, v: number | null, caso: number | null) =>
      v == null
        ? `${m}: not measured`
        : `${m}: ${v} out of 10 warned in advance${caso == null ? "" : `; chance alone would catch ${caso} out of 10`}`,
    legendaAvvisati: "Warned in advance",
    legendaCaso: "How many chance alone would catch, with the alerts already in place",
    lineaModifica: "Dashed line: from here the modified rule is in service.",
    tabella: "See the figures in a table",
    mese: "Month",
    eventiMese: "Verified events",
    avvisatiMese: "Warned in advance, out of 10",
    casoMese: "By chance, out of 10",
    falsiTitolo: "Out of 10 alerts, how many without an event",
    falsiSub: (h: number) =>
      `A comune on alert for a day counts as a needless alert if no event happened in that comune up to ${h} hours later. Events arrive a few days late: recent alerts are judged later. Under each column, how many alerts in all. The lower the column, the better.`,
    falsiDal: (d: string) => `Counted since ${d}, when the per-comune alert started.`,
    falsiMai: "The per-comune alert has not been computed yet: not measured.",
    falsiLettura: (m: string, tot: number | null, falsi: number | null, attesa: number | null, quota: number | null) =>
      tot == null
        ? `${m}: not measured`
        : `${m}: ${tot + (attesa ?? 0) === 1 ? "1 alert" : `${tot + (attesa ?? 0)} alerts`}${
            tot === 0
              ? ""
              : `, ${falsi} without an event out of ${tot} that can be judged${quota == null ? "" : ` (${quota} out of 10)`}`
          }${attesa ? `; ${attesa} still to judge` : ""}`,
    legendaFalsi: "Alerts without an event, out of 10",
    falsiMisurati: "Comune-days measured",
    falsiMese: "Alerts (comune-days)",
    falsiSenza: "Without an event",
    falsiAttesa: "Still to judge",
    proveTitolo: "Trials in progress",
    nessunaProva: "No trial running or queued. Trials only run where the laboratory is on: this empty list says nothing about the results.",
    fineProve: (d: string, n: number) =>
      `${n === 1 ? "The trial should end" : `The ${n} trials, one after another, should end`} around ${d}.`,
    fineProveIgnote: (n: number) =>
      n === 1 ? " One has no known duration yet: it may take longer." : ` ${n} have no known duration yet: it may take longer.`,
    fineNonStimabile: "When they will end cannot be estimated yet: there are no durations of similar trials.",
    fineBreve: (d: string) => `estimated end ${d}`,
    inCorso: "Running",
    inCoda: "Queued",
    comandi: {
      backtest: "Replaying the alerts on past landslides",
      "backtest-flood": "Replaying the alerts on past floods",
      "backtest-wildfire": "Replaying the alerts on past wildfires",
      benchmark: "Comparing two rules on past events",
      "tune-alert-rule": "Looking for an alert rule that warns earlier",
      "prospective-shadow": "Comparing a change with new events",
      "active-health": "Checking that the rule in service holds up",
      "verifications-report": "Counting the verified events",
      measure: "Measuring a feature of the territory",
    } as Record<string, string>,
    provaGenerica: "A lab trial",
  },
);

type Testi = (typeof T)["it"];

function useData(): { giorno: (iso: string) => string; ora: (iso: string) => string; mese: (m: string) => string } {
  const loc = useLocale();
  return {
    giorno: (iso) => new Date(iso).toLocaleDateString(loc, { day: "numeric", month: "long", year: "numeric" }),
    ora: (iso) => new Date(iso).toLocaleTimeString(loc, { hour: "2-digit", minute: "2-digit" }),
    mese: (m) => {
      const s = new Date(`${m}-15T00:00:00Z`).toLocaleDateString(loc, {
        month: "long",
        year: "numeric",
        timeZone: "UTC",
      });
      return s.charAt(0).toUpperCase() + s.slice(1);
    },
  };
}

function IconaPericolo({ hazard }: { hazard: HazardType }): JSX.Element {
  const d =
    hazard === "landslide"
      ? "M3 23 L11 9 L16 16 L19 12 L25 23 Z"
      : hazard === "flood"
        ? "M3 12 Q7 8 11 12 T19 12 T27 12 M3 19 Q7 15 11 19 T19 19 T27 19"
        : "M14 3 C17 9 22 11 22 17 A8 8 0 0 1 6 17 C6 13 9 11 10 8 C11 11 12 12 14 13 C14 9 13 6 14 3 Z";
  return (
    <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
      <path d={d} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
    </svg>
  );
}

function Carica<D>({
  l,
  t,
  children,
}: {
  l: Loadable<D>;
  t: Testi;
  children: (d: D) => JSX.Element;
}): JSX.Element {
  if (l.data) return children(l.data);
  return <p className="today-state">{l.error ? t.errore : t.caricamento}</p>;
}

function Stato({ today, t }: { today: LabToday; t: Testi }): JSX.Element {
  const f = useData();
  const attive = today.hazards.filter((h) => h.active);
  return (
    <section className="today-hero" aria-labelledby="today-title">
      <h1 id="today-title">{attive.length ? t.titoloModificata : t.titoloSempre}</h1>
      {attive.map((h) => (
        <p key={h.hazard} className="today-active-line">
          {t.modificataDa(t.pericoli[h.hazard], h.active?.activated_at ? f.giorno(h.active.activated_at) : t.nonMisurato)}
        </p>
      ))}
      <p className="today-lede">{t.lede}</p>
    </section>
  );
}

function Riquadro({ h, t }: { h: LabTodayHazard; t: Testi }): JSX.Element {
  const f = useData();
  return (
    <article className="today-card" aria-label={t.pericoli[h.hazard]}>
      <div className="today-card-head">
        <IconaPericolo hazard={h.hazard} />
        <h2>{t.pericoli[h.hazard]}</h2>
      </div>
      <div className="today-card-rule">
        <span className={`today-dot ${h.active ? "is-modified" : "is-usual"}`} aria-hidden="true" />
        <strong>{h.active ? t.regolaModificata : t.regoleSempre}</strong>
        {h.active?.activated_at ? <span className="today-muted">{t.dal(f.giorno(h.active.activated_at))}</span> : null}
      </div>
      <ul className="today-card-counts">
        <li>{t.approvate(h.approved)}</li>
        <li>{t.inAttesa(h.pending)}</li>
        <li>{t.inProva(h.trial)}</li>
      </ul>
    </article>
  );
}

function Percorso({ today, t }: { today: LabToday; t: Testi }): JSX.Element {
  const f = useData();
  const p = today.pipeline;
  const conti = [p.idea, p.trial, p.checks, p.observation, p.service];
  const fine = p.trial > 0 && today.trials_end?.at ? f.giorno(today.trials_end.at) : null;
  return (
    <section id="percorso" className="today-section" aria-labelledby="percorso-title">
      <h2 id="percorso-title">{t.percorsoTitolo}</h2>
      <p className="today-lede">{t.percorsoLede}</p>
      <div className="today-panel">
        <ol className="today-steps">
          {t.passi.map(([nome, testo], i) => (
            <li key={nome} className={i === STEP_COUNT - 1 ? "is-service" : undefined}>
              <div className="today-step" aria-label={t.passoLabel(i, nome, conti[i] ?? 0)}>
                <div className="today-step-head">
                  <span className="today-step-n" aria-hidden="true">{i + 1}</span>
                  <strong>{nome}</strong>
                </div>
                <div className="today-step-text">{i === 3 ? t.osservazioneGiorni(today.observation_days) : testo}</div>
                <div className="today-step-count">{t.adesso(conti[i] ?? 0)}</div>
                {i === 1 && fine ? <div className="today-muted">{t.fineBreve(fine)}</div> : null}
              </div>
              {i < STEP_COUNT - 1 ? (
                <svg className="today-arrow" width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
                  <path d="M3 9 H14 M10 5 L14 9 L10 13" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              ) : null}
            </li>
          ))}
        </ol>
        <p className="today-safety">
          <span aria-hidden="true">↺</span>
          <span>
            <strong>{t.rete}</strong> {t.reteTesto}
          </span>
        </p>
      </div>
    </section>
  );
}

function titolo(d: LabAiDecision, t: Testi): string {
  return t.titoli[d.subject_kind](d.hazard_type ?? null);
}

/** «In breve»: una frase costruita dallo stato e dai numeri, mai dal testo libero. */
function inBreve(d: LabAiDecision, t: Testi): string {
  const s = plainStatus(d);
  const b = d.summary?.before_after;
  const parti = [t.frase[s]];
  if (b?.lead_recall != null && b.reference_lead_recall != null) {
    const carico = compare(b.reference_load, b.load, false);
    parti.push(
      `${t.fraseNumeri(outOfTen(b.lead_recall), outOfTen(b.reference_lead_recall))}${carico ? t.fraseAllerte[carico] : ""}.`,
    );
  }
  const fallito = d.summary?.checks.find((c) => c.passed === false);
  if (s === "rejected" && fallito) parti.push(t.fraseControllo(t.controlliTesti[fallito.id]));
  if (b?.events != null) parti.push(t.provataSu(b.events));
  return parti.join(" ");
}

function Barra({ v, classe }: { v: number | null; classe: string }): JSX.Element {
  return (
    <div className="today-bar-track" aria-hidden="true">
      {v != null ? <div className={`today-bar ${classe}`} style={{ width: `${Math.max(0, Math.min(1, v)) * 100}%` }} /> : null}
    </div>
  );
}

function Confronto({
  label,
  prima,
  dopo,
  scala,
  testo,
  meglioSeAlto,
  t,
}: {
  label: string;
  prima: number | null;
  dopo: number | null;
  scala: number;
  testo: (v: number) => string;
  meglioSeAlto: boolean;
  t: Testi;
}): JSX.Element {
  const v = compare(prima, dopo, meglioSeAlto);
  return (
    <div className="today-compare">
      <div className="today-compare-head">
        <strong>{label}</strong>
        {v ? <span className={`today-verdict is-${v}`}>{t.verdetti[v]}</span> : null}
      </div>
      <div className="today-compare-grid">
        <span className="today-muted">{t.regolaSempre}</span>
        <Barra v={prima == null ? null : prima / scala} classe="is-before" />
        <span>{prima == null ? t.nonMisurato : testo(prima)}</span>
        <span className="today-muted">{t.conModifica}</span>
        <Barra v={dopo == null ? null : dopo / scala} classe="is-after" />
        <strong>{dopo == null ? t.nonMisurato : testo(dopo)}</strong>
      </div>
    </div>
  );
}

function Dettaglio({ d, today, t }: { d: LabAiDecision; today: LabToday | null; t: Testi }): JSX.Element {
  const f = useData();
  const loc = useLocale();
  const s = plainStatus(d);
  const { stage, stop } = decisionStage(d);
  const b = d.summary?.before_after;
  const livello = d.summary?.confidence_level ?? null;
  const pieni = livello === "high" ? 3 : livello === "medium" ? 2 : livello === "low" ? 1 : 0;
  const caricoMax = Math.max(b?.load ?? 0, b?.reference_load ?? 0) || 1;
  const pct = (v: number): string => `${(v * 100).toLocaleString(loc, { maximumFractionDigits: 1 })} %`;
  const dopo =
    s === "approved" && d.subject_kind === "parameter_version"
      ? today
        ? t.dopo.approvedVersion(today.observation_days)
        : t.dopo.approvedVersionNoDays
      : t.dopo[s];
  const regione = regionName(d.region);
  return (
    <article className="today-detail" aria-live="polite">
      <div className="today-detail-head">
        <span className={`today-badge is-${s} is-big`}>
          <span aria-hidden="true">{STATUS_ICON[s]}</span> {t.stati[s]}
        </span>
        <h3>{titolo(d, t)}</h3>
        <div className="today-muted">
          {[d.hazard_type ? t.pericoli[d.hazard_type] : null, regione, t.decisoIl(f.giorno(d.decided_at))]
            .filter(Boolean)
            .join(" · ")}
        </div>
      </div>
      <div>
        <div className="today-label">{t.aCheePunto}</div>
        <ol className="today-track">
          {t.passi.map(([nome], i) => {
            const qui = i === stage;
            const fatto = i < stage;
            const segno = qui ? (stop === "no" ? "✕" : stop === "wait" ? "…" : "●") : fatto ? "✓" : "";
            return (
              <li
                key={nome}
                className={`${fatto ? "is-done" : ""} ${qui ? `is-here${stop ? ` is-stop-${stop}` : ""}` : ""}`}
                aria-label={qui ? t.traccia(i, nome, stop) : undefined}
                aria-current={qui ? "step" : undefined}
              >
                <div className="today-track-bar" aria-hidden="true" />
                <div className="today-track-label" aria-hidden={qui ? "true" : undefined}>
                  {segno ? <span aria-hidden="true">{segno} </span> : null}
                  {nome}
                </div>
              </li>
            );
          })}
        </ol>
      </div>
      <div className="today-brief">
        <div className="today-label">{t.inBreve}</div>
        <p>{inBreve(d, t)}</p>
      </div>
      <div>
        <div className="today-label">{t.primaDopo}</div>
        {hasComparison(b) && b ? (
          <div className="today-compares">
            <Confronto
              label={t.avvisati}
              prima={b.reference_lead_recall}
              dopo={b.lead_recall}
              scala={1}
              testo={(v) => t.suDieci(outOfTen(v))}
              meglioSeAlto
              t={t}
            />
            <Confronto
              label={t.allerte}
              prima={b.reference_load}
              dopo={b.load}
              scala={caricoMax}
              testo={pct}
              meglioSeAlto={false}
              t={t}
            />
          </div>
        ) : (
          <p className="today-muted">{t.primaDopoVuoto}</p>
        )}
      </div>
      <div className="today-duo">
        <div>
          <div className="today-label">{t.sicura}</div>
          <div className="today-sure" aria-hidden="true">
            {[1, 2, 3].map((i) => (
              <span key={i} className={i <= pieni ? "is-on" : undefined} />
            ))}
          </div>
          <strong>{livello ? t.livelli[livello] : t.livelli.none}</strong>
        </div>
        <div>
          <div className="today-label">{t.controlli}</div>
          {d.summary?.checks.length ? (
            <ul className="today-checks">
              {d.summary.checks.map((c) => {
                const k = c.passed === true ? "ok" : c.passed === false ? "no" : "wait";
                return (
                  <li key={c.id}>
                    <span className={`today-check-mark is-${k}`} aria-label={t.esiti[k]} role="img">
                      {k === "ok" ? "✓" : k === "no" ? "✕" : "…"}
                    </span>
                    <span>{t.controlliTesti[c.id]}</span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="today-muted">{t.nessunControllo}</p>
          )}
        </div>
      </div>
      <div className="today-next">
        <div className="today-label">{t.eDopo}</div>
        <p>{dopo}</p>
      </div>
    </article>
  );
}

function Filtri({ value, onChange, t }: { value: Filtro; onChange: (f: Filtro) => void; t: Testi }): JSX.Element {
  const opzioni: [Filtro, string][] = [["all", t.tutte], ...HAZARDS.map((h): [Filtro, string] => [h, t.pericoli[h]])];
  return (
    <div className="today-filters" role="group" aria-label={t.filtro}>
      {opzioni.map(([k, label]) => (
        <button key={k} type="button" aria-pressed={value === k} className="today-chip" onClick={() => onChange(k)}>
          {label}
        </button>
      ))}
    </div>
  );
}

function Decisioni({
  decisions,
  today,
  t,
}: {
  decisions: LabAiDecision[];
  today: LabToday | null;
  t: Testi;
}): JSX.Element {
  const f = useData();
  const [filtro, setFiltro] = useState<Filtro>("all");
  const [scelta, setScelta] = useState<number | null>(null);
  const lista = decisions.filter((d) => filtro === "all" || d.hazard_type === filtro);
  const sel = lista.find((d) => d.id === scelta) ?? lista[0] ?? null;
  return (
    <section id="decisioni" className="today-section" aria-labelledby="decisioni-title">
      <div className="today-section-head">
        <h2 id="decisioni-title">{t.decisoTitolo}</h2>
        <Filtri value={filtro} onChange={setFiltro} t={t} />
      </div>
      {decisions.length === 0 ? (
        <p className="today-state">{t.nessunaDecisione}</p>
      ) : lista.length === 0 ? (
        <p className="today-state">{t.nessunaPerFiltro}</p>
      ) : (
        <div className="today-split">
          <ul className="today-decisions">
            {lista.map((d) => {
              const s = plainStatus(d);
              return (
                <li key={d.id}>
                  <button
                    type="button"
                    className={`today-decision${sel?.id === d.id ? " is-selected" : ""}`}
                    aria-pressed={sel?.id === d.id}
                    onClick={() => setScelta(d.id)}
                  >
                    <span className="today-decision-top">
                      <span className={`today-badge is-${s}`}>
                        <span aria-hidden="true">{STATUS_ICON[s]}</span> {t.stati[s]}
                      </span>
                      <span className="today-muted">
                        {[d.hazard_type ? t.pericoli[d.hazard_type] : null, regionName(d.region), f.giorno(d.decided_at)]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </span>
                    <span className="today-decision-title">{titolo(d, t)}</span>
                    <span className="today-decision-short">{t.breve[s]}</span>
                  </button>
                </li>
              );
            })}
          </ul>
          {sel ? <Dettaglio d={sel} today={today} t={t} /> : null}
        </div>
      )}
    </section>
  );
}

function Andamento({ today, t }: { today: LabToday; t: Testi }): JSX.Element {
  const f = useData();
  const [hazard, setHazard] = useState<HazardType>("landslide");
  const [hover, setHover] = useState<number | null>(null);
  const mesi: LabMonth[] = today.monthly[hazard] ?? [];
  const attiva = today.hazards.find((h) => h.hazard === hazard)?.active;
  const meseModifica = monthOf(attiva?.activated_at);
  const at = hover ?? mesi.length - 1;
  const valore = (m: LabMonth | undefined): number | null =>
    m?.hit_rate == null ? null : outOfTen(m.hit_rate);
  // Senza il tasso di base un mese non si legge: resta «non misurato».
  const caso = (m: LabMonth | undefined): number | null =>
    m?.base_rate == null ? null : outOfTen(m.base_rate);
  const lettura = (m: LabMonth): string =>
    t.lettura(f.mese(m.month), m.base_rate == null ? null : valore(m), caso(m));
  const corrente = mesi[at];
  return (
    <section id="andamento" className="today-section" aria-labelledby="andamento-title">
      <div className="today-section-head">
        <h2 id="andamento-title">{t.andamentoTitolo}</h2>
        <div className="today-filters" role="group" aria-label={t.filtro}>
          {HAZARDS.map((h) => (
            <button
              key={h}
              type="button"
              aria-pressed={hazard === h}
              className="today-chip"
              onClick={() => {
                setHazard(h);
                setHover(null);
              }}
            >
              {t.pericoli[h]}
            </button>
          ))}
        </div>
      </div>
      <p className="today-lede">{t.andamentoLede(today.hit_window_hours)}</p>
      <figure className="today-chart">
        <figcaption>
          <strong>{t.graficoAvvisati}</strong>
          <span className="today-muted">{t.graficoAvvisatiSub}</span>
        </figcaption>
        <div className="today-readout" aria-live="polite">
          {corrente ? lettura(corrente) : t.nonMisurato}
        </div>
        <div className="today-plot">
          <div className="today-axis" aria-hidden="true">
            <span>10</span>
            <span>5</span>
            <span>0</span>
          </div>
          <div className="today-cols">
            {mesi.map((m, i) => {
              const v = m.base_rate == null ? null : valore(m);
              return (
                <div
                  key={m.month}
                  className={`today-col${i === at ? " is-current" : ""}`}
                  tabIndex={0}
                  role="img"
                  aria-label={lettura(m)}
                  onMouseEnter={() => setHover(i)}
                  onMouseLeave={() => setHover(null)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                >
                  {m.month === meseModifica ? <div className="today-change-line" aria-hidden="true" /> : null}
                  {v == null ? (
                    <span className="today-col-empty" aria-hidden="true">–</span>
                  ) : (
                    <div className="today-col-bar" style={{ height: `${v * 10}%` }} />
                  )}
                  {v != null && m.base_rate != null ? (
                    <div
                      className="today-chance"
                      style={{ bottom: `${Math.max(0, Math.min(1, m.base_rate)) * 100}%` }}
                      aria-hidden="true"
                    />
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
        <div className="today-months" aria-hidden="true">
          {mesi.map((m) => (
            <span key={m.month}>{f.mese(m.month).slice(0, 3)}</span>
          ))}
        </div>
        <ul className="today-legend">
          <li>
            <span className="today-legend-bar" aria-hidden="true" />
            {t.legendaAvvisati}
          </li>
          <li>
            <span className="today-legend-chance" aria-hidden="true" />
            {t.legendaCaso}
          </li>
        </ul>
        {meseModifica && mesi.some((m) => m.month === meseModifica) ? (
          <p className="today-change-note">{t.lineaModifica}</p>
        ) : null}
      </figure>
      <details className="today-table">
        <summary>{t.tabella}</summary>
        <table>
          <thead>
            <tr>
              <th scope="col">{t.mese}</th>
              <th scope="col">{t.eventiMese}</th>
              <th scope="col">{t.avvisatiMese}</th>
              <th scope="col">{t.casoMese}</th>
            </tr>
          </thead>
          <tbody>
            {mesi.map((m) => (
              <tr key={m.month}>
                <th scope="row">{f.mese(m.month)}</th>
                <td>{m.events}</td>
                <td>{(m.base_rate == null ? null : valore(m)) ?? t.nonMisurato}</td>
                <td>{caso(m) ?? t.nonMisurato}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <AllerteSenzaEvento today={today} hazard={hazard} t={t} />
    </section>
  );
}

function AllerteSenzaEvento({ today, hazard, t }: { today: LabToday; hazard: HazardType; t: Testi }): JSX.Element {
  const f = useData();
  const [hover, setHover] = useState<number | null>(null);
  const serie = today.false_alarms?.[hazard];
  const mesi: LabFalseAlarmMonth[] = serie?.months ?? [];
  const at = hover ?? mesi.length - 1;
  const quota = (m: LabFalseAlarmMonth | undefined): number | null =>
    m?.share == null ? null : outOfTen(m.share);
  const lettura = (m: LabFalseAlarmMonth): string =>
    t.falsiLettura(f.mese(m.month), m.alerts, m.false_alarms, m.pending, quota(m));
  const corrente = mesi[at];
  return (
    <figure className="today-chart" aria-labelledby="falsi-title">
      <figcaption>
        <strong id="falsi-title">{t.falsiTitolo}</strong>
        <span className="today-muted">{t.falsiSub(today.hit_window_hours)}</span>
        <span className="today-muted">{serie?.since ? t.falsiDal(f.giorno(serie.since)) : t.falsiMai}</span>
      </figcaption>
      <div className="today-readout" aria-live="polite">
        {corrente ? lettura(corrente) : t.nonMisurato}
      </div>
      <div className="today-plot">
        <div className="today-axis" aria-hidden="true">
          <span>10</span>
          <span>5</span>
          <span>0</span>
        </div>
        <div className="today-cols">
          {mesi.map((m, i) => {
            const v = quota(m);
            return (
              <div
                key={m.month}
                className={`today-col${i === at ? " is-current" : ""}`}
                tabIndex={0}
                role="img"
                aria-label={lettura(m)}
                onMouseEnter={() => setHover(i)}
                onMouseLeave={() => setHover(null)}
                onFocus={() => setHover(i)}
                onBlur={() => setHover(null)}
              >
                {v == null ? (
                  <span className="today-col-empty" aria-hidden="true">–</span>
                ) : (
                  <div className="today-col-bar is-false" style={{ height: `${v * 10}%` }} />
                )}
              </div>
            );
          })}
        </div>
      </div>
      <div className="today-months" aria-hidden="true">
        {mesi.map((m) => (
          <span key={m.month}>{f.mese(m.month).slice(0, 3)}</span>
        ))}
      </div>
      <div className="today-months today-counts" aria-hidden="true">
        {mesi.map((m) => (
          <span key={m.month}>{m.alerts == null ? "–" : m.alerts + (m.pending ?? 0)}</span>
        ))}
      </div>
      <ul className="today-legend">
        <li>
          <span className="today-legend-bar is-false" aria-hidden="true" />
          {t.legendaFalsi}
        </li>
      </ul>
      <details className="today-table">
        <summary>{t.tabella}</summary>
        <table>
          <thead>
            <tr>
              <th scope="col">{t.mese}</th>
              <th scope="col">{t.falsiMisurati}</th>
              <th scope="col">{t.falsiMese}</th>
              <th scope="col">{t.falsiSenza}</th>
              <th scope="col">{t.falsiAttesa}</th>
            </tr>
          </thead>
          <tbody>
            {mesi.map((m) => (
              <tr key={m.month}>
                <th scope="row">{f.mese(m.month)}</th>
                <td>{m.measured_days ?? t.nonMisurato}</td>
                <td>{m.alerts == null ? t.nonMisurato : m.alerts + (m.pending ?? 0)}</td>
                <td>{m.false_alarms ?? t.nonMisurato}</td>
                <td>{m.pending ?? t.nonMisurato}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

function Prove({ today, t }: { today: LabToday; t: Testi }): JSX.Element {
  const f = useData();
  return (
    <section id="prove" className="today-section" aria-labelledby="prove-title">
      <h2 id="prove-title">{t.proveTitolo}</h2>
      {today.trials_end && today.trials_end.runs > 0 ? (
        <p className="today-lede">
          {today.trials_end.at
            ? t.fineProve(f.giorno(today.trials_end.at), today.trials_end.runs) +
              (today.trials_end.unestimated > 0 ? t.fineProveIgnote(today.trials_end.unestimated) : "")
            : t.fineNonStimabile}
        </p>
      ) : null}
      {today.runs.length === 0 ? (
        <p className="today-state">{t.nessunaProva}</p>
      ) : (
        <ul className="today-panel today-runs">
          {today.runs.map((r) => {
            const nome = t.comandi[r.command] ?? t.provaGenerica;
            const pericolo = r.hazard && r.hazard in t.pericoli ? t.pericoli[r.hazard as HazardType] : null;
            const pct = r.progress == null ? null : Math.round(r.progress * 100);
            return (
              <li key={r.id}>
                <div className="today-run-name">
                  <strong>{pericolo ? `${pericolo}: ${nome.charAt(0).toLowerCase()}${nome.slice(1)}` : nome}</strong>
                  <span className="today-muted">{r.state === "in_corso" ? t.inCorso : t.inCoda}</span>
                </div>
                {pct != null ? (
                  <div className="today-run-progress">
                    <div className="today-bar-track" aria-hidden="true">
                      <div className="today-bar is-after" style={{ width: `${pct}%` }} />
                    </div>
                    <span>{`${pct} %`}</span>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export function LabTodayPage(): JSX.Element {
  const t = useTesti(T);
  const f = useData();
  const today = useLoad("today", (s) => labApi.getLabToday(s), LAB_REFRESH_MS);
  const decisions = useLoad("decisions", (s) => labApi.getLabAiDecisions(50, s), LAB_REFRESH_MS);
  return (
    <div className="today-page">
      <div className="today-topbar">
        {today.data ? <span className="today-muted">{t.aggiornato(f.ora(today.data.generated_at))}</span> : <span />}
        <a href="#/lab/tecnico" className="today-link">
          {t.dettagliTecnici}
        </a>
      </div>
      <Carica l={today} t={t}>
        {(d) => (
          <>
            <Stato today={d} t={t} />
            <div className="today-cards">
              {d.hazards.map((h) => (
                <Riquadro key={h.hazard} h={h} t={t} />
              ))}
            </div>
            <Percorso today={d} t={t} />
          </>
        )}
      </Carica>
      <Carica l={decisions} t={t}>
        {(d) => <Decisioni decisions={d} today={today.data} t={t} />}
      </Carica>
      {today.data ? (
        <>
          <Andamento today={today.data} t={t} />
          <Prove today={today.data} t={t} />
        </>
      ) : null}
    </div>
  );
}
