// «Notifiche» sul sito pubblico (#1066): i comuni previsti sopra soglia e gli
// avvisi partiti, dalla fotografia, e come ricevere i propri con
// un'installazione. Mai iscritti, chat o token.
//
// Un elenco vuoto dice se la previsione c'è e nessuno è sopra soglia, o se non
// è stata calcolata: il secondo caso non è una giornata calma.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { useNomiAoi } from "../lib/aoi-nomi";
import { defaultApiClient } from "../lib/api-client";
import { NOMI_PERICOLO } from "../lib/hazard";
import { locale, testi, useLingua, useTesti } from "../lib/i18n";
import { RISK_LABEL_BY_LEVEL } from "../lib/risk-colors";
import type { ComuneAlertItem, ComuneAlertsResponse, ForecastAlertsResponse, HazardType, RiskLevel } from "../types";
import { InstallaLimen } from "./SoloInstallata";
import { PassiBot } from "./StatoBot";

const PERICOLI: readonly HazardType[] = ["landslide", "flood", "wildfire"];
const ORIZZONTI = [24, 48, 72] as const;
const ORE_AVVISI = 72;
/** Quanti avvisi dà `/api/alerts/forecast` senza `limit`. */
const TETTO_AVVISI = 50;

const T = testi(
  {
    pagina: "Notifiche",
    occhiello: "Analisi · notifiche",
    titolo: "Notifiche e comuni previsti sopra soglia",
    lede: "I comuni che la previsione di Limen mette sopra soglia nelle prossime 72 ore, per pericolo, e gli avvisi partiti nelle ultime 72.",
    ufficiale:
      "Sono stime di un modello sperimentale, non allerte ufficiali: per quelle c'è la Protezione Civile. Per gli allagamenti non è un avviso di piena.",
    previsti: "Previsti sopra soglia",
    fra: (h: number) => `fra ${h} ore`,
    per: (giorno: string) => `per il ${giorno}`,
    caricamento: "Leggo la fotografia…",
    nonLetta: "Non calcolata o non disponibile in questa fotografia: non vuol dire che non ci sia pericolo.",
    nessuno: (misurati: string) => `Nessun comune sopra soglia, su ${misurati} misurati.`,
    quanti: (n: number) => (n === 1 ? "1 comune sopra soglia" : `${n} comuni sopra soglia`),
    nonMisurati: (n: number) => (n === 1 ? "1 comune non misurato: non si sa." : `${n} comuni non misurati: non si sa.`),
    avvisi: "Avvisi partiti nelle ultime 72 ore",
    nessunAvviso: "Nessun avviso partito nelle ultime 72 ore.",
    avvisiSenzaCorsa:
      "Nessun avviso in elenco, ma non risulta che il controllo degli avvisi sia girato di recente: non vuol dire che non ci sia pericolo.",
    avvisiNonLetti: "Gli avvisi non si leggono in questa fotografia.",
    soloUltimi: (n: number) => `Sono i ${n} più recenti: possono essercene altri.`,
    piu: (h: number) => `a +${h} ore`,
    celle: (n: number) => (n === 1 ? "1 cella da 1 km²" : `${n} celle da 1 km²`),
    colonne: { quando: "Partito", dove: "Dove", pericolo: "Pericolo", orizzonte: "Orizzonte", classe: "Classe" },
    ricevere: "Ricevere gli avvisi del tuo comune",
    ricevereTesto:
      "Un bot Telegram scrive a chi si iscrive quando il pericolo sale nei comuni scelti. Il bot sta in un'installazione di Limen, non su questo sito.",
  },
  {
    pagina: "Notifications",
    occhiello: "Analysis · notifications",
    titolo: "Notifications and municipalities forecast above threshold",
    lede: "The municipalities that Limen's forecast puts above threshold in the next 72 hours, by hazard, and the notices sent in the last 72.",
    ufficiale:
      "These are estimates by an experimental model, not official warnings: for those there is the Civil Protection. For floods it is not a flood warning.",
    previsti: "Forecast above threshold",
    fra: (h: number) => `in ${h} hours`,
    per: (giorno: string) => `for ${giorno}`,
    caricamento: "Reading the snapshot…",
    nonLetta: "Not computed or not available in this snapshot: it does not mean there is no hazard.",
    nessuno: (misurati: string) => `No municipality above threshold, out of ${misurati} measured.`,
    quanti: (n: number) => (n === 1 ? "1 municipality above threshold" : `${n} municipalities above threshold`),
    nonMisurati: (n: number) => (n === 1 ? "1 municipality not measured: unknown." : `${n} municipalities not measured: unknown.`),
    avvisi: "Notices sent in the last 72 hours",
    nessunAvviso: "No notice sent in the last 72 hours.",
    avvisiSenzaCorsa:
      "No notice listed, but there is no sign that the notice check ran recently: it does not mean there is no hazard.",
    avvisiNonLetti: "Notices cannot be read in this snapshot.",
    soloUltimi: (n: number) => `These are the ${n} most recent: there may be more.`,
    piu: (h: number) => `at +${h} hours`,
    celle: (n: number) => (n === 1 ? "one 1 km² cell" : `${n} cells of 1 km²`),
    colonne: { quando: "Sent", dove: "Where", pericolo: "Hazard", orizzonte: "Horizon", classe: "Class" },
    ricevere: "Receiving your municipality's notices",
    ricevereTesto:
      "A Telegram bot writes to subscribers when the hazard rises in the municipalities they chose. The bot lives in a Limen installation, not on this site.",
  },
);

type Letto<V> = V | "errore" | null;

export default function NotificationsPage(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  return (
    <div className="explainer sci" aria-label={t.pagina}>
      <header>
        <p className="exp-eyebrow">{t.occhiello}</p>
        <h2>{t.titolo}</h2>
        <p className="exp-lede">{t.lede}</p>
        <p role="note">{t.ufficiale}</p>
      </header>
      <section aria-labelledby="notifiche-previsti">
        <h3 id="notifiche-previsti">{t.previsti}</h3>
        {PERICOLI.map((h) => (
          <section key={h} aria-label={NOMI_PERICOLO[lingua][h]}>
            <h4>{NOMI_PERICOLO[lingua][h]}</h4>
            <ul>
              {ORIZZONTI.map((ore) => (
                <Previsti key={ore} pericolo={h} ore={ore} />
              ))}
            </ul>
          </section>
        ))}
      </section>
      <Avvisi />
      <section aria-labelledby="notifiche-ricevere">
        <h3 id="notifiche-ricevere">{t.ricevere}</h3>
        <p>
          {t.ricevereTesto} <InstallaLimen />
        </p>
        <PassiBot />
      </section>
    </div>
  );
}

function Previsti({ pericolo, ore }: { pericolo: HazardType; ore: number }): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = locale(lingua);
  const [dati, setDati] = useState<Letto<ComuneAlertsResponse>>(null);
  useEffect(() => {
    const ctrl = new AbortController();
    defaultApiClient
      .getComuneAlerts(pericolo, ore, ctrl.signal)
      .then(setDati)
      .catch(() => {
        if (!ctrl.signal.aborted) setDati("errore");
      });
    return () => ctrl.abort();
  }, [pericolo, ore]);

  const quando = t.fra(ore);
  if (dati === null) return <li>{quando}: <span role="status">{t.caricamento}</span></li>;
  if (dati === "errore" || !dati.day || dati.items.every((c) => c.alert === null)) {
    return <li>{quando}: {t.nonLetta}</li>;
  }
  const sopra = dati.items.filter((c) => c.alert === true);
  const ignoti = dati.items.filter((c) => c.alert === null).length;
  const giorno = new Date(`${dati.day}T12:00:00Z`).toLocaleDateString(loc, { day: "numeric", month: "long" });
  return (
    <li>
      {quando}, {t.per(giorno)}:{" "}
      {sopra.length === 0 ? (
        t.nessuno((dati.items.length - ignoti).toLocaleString(loc))
      ) : (
        <details>
          <summary>{t.quanti(sopra.length)}</summary>
          <PerRegione comuni={sopra} />
        </details>
      )}
      {ignoti > 0 ? <> {t.nonMisurati(ignoti)}</> : null}
    </li>
  );
}

function PerRegione({ comuni }: { comuni: readonly ComuneAlertItem[] }): JSX.Element {
  const nome = useNomiAoi();
  const { lingua } = useLingua();
  const regioni = new Map<string, ComuneAlertItem[]>();
  for (const c of comuni) regioni.set(c.aoi_id, [...(regioni.get(c.aoi_id) ?? []), c]);
  return (
    <dl>
      {[...regioni]
        .sort((a, b) => b[1].length - a[1].length)
        .map(([aoi, dentro]) => (
          <div key={aoi}>
            <dt>
              {nome(aoi)} ({dentro.length})
            </dt>
            <dd>
              {[...dentro]
                .sort((a, b) => (b.value ?? 0) - (a.value ?? 0))
                .map((c) => (c.level ? `${c.name} (${RISK_LABEL_BY_LEVEL[lingua][c.level]})` : c.name))
                .join(", ")}
            </dd>
          </div>
        ))}
    </dl>
  );
}

function Avvisi(): JSX.Element {
  const t = useTesti(T);
  const nome = useNomiAoi();
  const { lingua } = useLingua();
  const loc = locale(lingua);
  const [avvisi, setAvvisi] = useState<Letto<ForecastAlertsResponse>>(null);
  const [controllati, setControllati] = useState<boolean | null>(null);
  useEffect(() => {
    const ctrl = new AbortController();
    const fallita = () => {
      if (!ctrl.signal.aborted) setAvvisi("errore");
    };
    defaultApiClient.getForecastAlerts({ sinceHours: ORE_AVVISI }, ctrl.signal).then(setAvvisi).catch(fallita);
    defaultApiClient
      .getForecastSchedule(ctrl.signal)
      .then((s) => setControllati(s.notices_checked === true))
      .catch(() => {
        if (!ctrl.signal.aborted) setControllati(false);
      });
    return () => ctrl.abort();
  }, []);

  return (
    <section aria-labelledby="notifiche-avvisi">
      <h3 id="notifiche-avvisi">{t.avvisi}</h3>
      {avvisi === null || controllati === null ? (
        <p role="status">{t.caricamento}</p>
      ) : avvisi === "errore" ? (
        <p>{t.avvisiNonLetti}</p>
      ) : avvisi.items.length === 0 ? (
        <p>{controllati ? t.nessunAvviso : t.avvisiSenzaCorsa}</p>
      ) : (
        <div className="guida-tabella">
          <table>
            <thead>
              <tr>
                {Object.entries(t.colonne).map(([k, v]) => (
                  <th key={k} scope="col">
                    {v}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {avvisi.items.map((a) => (
                <tr key={`${a.dispatched_at}-${a.aoi_id}-${a.istat_code ?? ""}-${a.hazard_type}-${a.horizon_h}`}>
                  <td>
                    {new Date(a.dispatched_at).toLocaleString(loc, {
                      timeZone: "Europe/Rome",
                      day: "2-digit",
                      month: "2-digit",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </td>
                  <td>
                    {a.comune ? `${a.comune}, ${nome(a.aoi_id)}` : `${nome(a.aoi_id)}, ${t.celle(a.cells_alerted)}`}
                  </td>
                  <td>{NOMI_PERICOLO[lingua][a.hazard_type]}</td>
                  <td>{t.piu(a.horizon_h)}</td>
                  <td>{RISK_LABEL_BY_LEVEL[lingua][a.max_level as RiskLevel] ?? a.max_level}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {avvisi.items.length >= TETTO_AVVISI ? <p>{t.soloUltimi(TETTO_AVVISI)}</p> : null}
        </div>
      )}
    </section>
  );
}
