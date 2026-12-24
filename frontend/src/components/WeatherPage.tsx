// «Meteo» (#861): i modelli che Limen usa, l'ultima corsa di ciascuno e da
// quanto, se previsione/archivio/portate/onde arrivano dall'istanza propria o
// dall'API pubblica, e se ogni consumatore riceve dati — la stessa logica di
// `limen weather-check`.
//
// Un modello fermo si scrive «fermo dal …», mai «ok» (DWD ha smesso di uscire
// sul bucket il 30/11/2026). Un valore che non si conosce è «—». Nessun URL:
// l'API dice solo se l'host è proprio o pubblico.

import { useCallback, useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import {
  AVVISO_DI_PIENA,
  copernicusModificato,
  meteoDwd,
  meteoEcmwf,
} from "../lib/attribuzioni";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";
import type {
  WeatherConsumer,
  WeatherEndpointId,
  WeatherModel,
  WeatherModelStatus,
  WeatherStatusResponse,
} from "../types";
import { ConceptHint } from "./ConceptHint";
import { tempoFa } from "./SourceHealthPanel";
import { config } from "../lib/env";
import SoloInstallata from "./SoloInstallata";

const AGGIORNA_OGNI_MS = 5 * 60_000;

const T = testi(
  {
    demoTesto:
      "Mostra quali modelli meteo usa l'installazione, l'ultima corsa di ciascuno e se gli indirizzi del meteo rispondono. Sono controlli dal vivo, che si fanno su un'installazione di Limen.",
    pagina: "Meteo",
    occhiello: "Ricerca · meteo",
    titolo: "Il meteo che muove la mappa",
    lede: "Quali modelli meteo legge Limen, quanto sono fresche le loro corse, da dove arrivano i dati e se ogni parte di Limen che li chiede riceve davvero valori. Una risposta vuota non è «niente pioggia»: qui si vede.",
    caricamento: "Lettura dello stato del meteo…",
    errore: "Lo stato del meteo non si legge: l'API non risponde.",
    riprova: "Riprova",
    controllato: (quando: string) =>
      `Controllato ${quando}; si rinnova ogni quarto d'ora.`,
    modelliTitolo: "Modelli in uso",
    operativo: "Modello del punteggio",
    operativoNessuno: "nessuno impostato: l'API sceglie da sé (best_match)",
    forbice: "Forbice dei modelli nella scheda cella",
    ripieghi: "Ripieghi dello sweep, in ordine",
    ripieghiNessuno: "nessuno: con la corsa ferma la cella resta «non misurata»",
    esclusi: "Fuori dalla forbice (corsa ferma)",
    modello: "Modello",
    ruolo: "Ruolo",
    ruoli: { operational: "punteggio", fallback: "ripiego", spread: "forbice" },
    stato: "Stato",
    ultimaCorsa: "Ultima corsa pubblicata",
    datiFino: "Dati sull'endpoint fino a",
    statoTesto: {
      current: "Aggiornato",
      stalled: "Fermo",
      empty: "Nessun dato",
      unknown: "—",
    } satisfies Record<WeatherModelStatus, string>,
    fermoDal: (quando: string) => `Fermo dal ${quando}`,
    statoIgnoto: "stato non noto: manca la corsa o la fine dei dati",
    dominio: (d: string) => `corsa di ${d}`,
    endpointTitolo: "Da dove arrivano i dati",
    endpointNome: {
      forecast: "Previsione",
      archive: "Archivio",
      flood: "Portata dei fiumi (GloFAS)",
      marine: "Onde",
    } satisfies Record<WeatherEndpointId, string>,
    host: { own: "istanza propria", public: "API pubblica Open-Meteo" },
    pubblicaNota:
      "L'API pubblica ha un tetto di 10.000 richieste al giorno ed è per uso non commerciale.",
    consumatoriTitolo: "Ogni consumatore riceve dati?",
    consumatoriLede:
      "Per ognuno la richiesta che fa davvero, con le sue variabili e i suoi modelli: si contano i valori non nulli di ogni serie. Le stesse sonde di limen weather-check.",
    consumatore: "Consumatore",
    esito: "Esito",
    serie: "Serie",
    indispensabile: "indispensabile al punteggio",
    facoltativo: "facoltativo",
    riceve: "Riceve dati",
    senzaDato: "Senza dato",
    vuota: "vuota",
    errore_: (e: string) => `richiesta fallita (${e})`,
    archivioTitolo: "Spazio su disco",
    archivioTesto:
      "—: l'API non vede il volume dell'istanza meteo. Sul server lo dice `du -sh` sul volume del profilo compose `meteo`.",
    attribuzioni: "Attribuzioni",
  },
  {
    demoTesto:
      "It shows which weather models the installation uses, the latest run of each and whether the weather endpoints answer. These are live checks, made on a Limen installation.",
    pagina: "Weather",
    occhiello: "Research · weather",
    titolo: "The weather that moves the map",
    lede: "Which weather models Limen reads, how fresh their runs are, where the data come from and whether every part of Limen that asks for them actually receives values. An empty answer is not «no rain»: this is where it shows.",
    caricamento: "Reading the weather status…",
    errore: "The weather status cannot be read: the API is not answering.",
    riprova: "Retry",
    controllato: (quando: string) =>
      `Checked ${quando}; refreshed every quarter of an hour.`,
    modelliTitolo: "Models in use",
    operativo: "Scoring model",
    operativoNessuno: "none set: the API chooses by itself (best_match)",
    forbice: "Model spread in the cell card",
    ripieghi: "Sweep fallbacks, in order",
    ripieghiNessuno: "none: with a stalled run the cell stays «not measured»",
    esclusi: "Left out of the spread (stalled run)",
    modello: "Model",
    ruolo: "Role",
    ruoli: { operational: "score", fallback: "fallback", spread: "spread" },
    stato: "Status",
    ultimaCorsa: "Last published run",
    datiFino: "Data on the endpoint until",
    statoTesto: {
      current: "Up to date",
      stalled: "Stalled",
      empty: "No data",
      unknown: "—",
    },
    fermoDal: (quando: string) => `Stalled since ${quando}`,
    statoIgnoto: "status unknown: the run or the end of the data is missing",
    dominio: (d: string) => `run of ${d}`,
    endpointTitolo: "Where the data come from",
    endpointNome: {
      forecast: "Forecast",
      archive: "Archive",
      flood: "River discharge (GloFAS)",
      marine: "Waves",
    },
    host: { own: "own instance", public: "public Open-Meteo API" },
    pubblicaNota:
      "The public API is capped at 10,000 requests a day and is for non-commercial use.",
    consumatoriTitolo: "Does every consumer receive data?",
    consumatoriLede:
      "For each one, the request it actually makes, with its variables and models: the non-null values of every series are counted. The same probes as limen weather-check.",
    consumatore: "Consumer",
    esito: "Result",
    serie: "Series",
    indispensabile: "required by the score",
    facoltativo: "optional",
    riceve: "Receives data",
    senzaDato: "No data",
    vuota: "empty",
    errore_: (e: string) => `request failed (${e})`,
    archivioTitolo: "Disk space",
    archivioTesto:
      "—: the API cannot see the weather instance's volume. On the server, `du -sh` on the volume of the `meteo` compose profile says it.",
    attribuzioni: "Attributions",
  },
);

/** Il semaforo: «fermo» e «nessun dato» sono rossi, «—» resta neutro. */
const SEMAFORO: Record<WeatherModelStatus, string> = {
  current: "verde",
  stalled: "rosso",
  empty: "rosso",
  unknown: "ignoto",
};

/** La parola dello stato: un modello fermo dice da quando, mai «ok». */
export function testoStato(
  m: WeatherModel,
  t: (typeof T)["it"],
  data: (iso: string) => string,
): string {
  if (m.status === "stalled" && m.stalled_since) {
    return t.fermoDal(data(m.stalled_since));
  }
  return t.statoTesto[m.status];
}

export default function WeatherPage(): JSX.Element {
  return config.demo ? <Descritta /> : <StatoMeteo />;
}

function Descritta(): JSX.Element {
  const t = useTesti(T);
  return (
    <div className="explainer sci">
      <SoloInstallata titolo={t.titolo} descrizione={t.demoTesto} />
    </div>
  );
}

function StatoMeteo(): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const [stato, setStato] = useState<WeatherStatusResponse | null>(null);
  const [errore, setErrore] = useState(false);
  const [tentativo, setTentativo] = useState(0);
  const riprova = useCallback(() => setTentativo((n) => n + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    const leggi = (): void => {
      defaultApiClient
        .getWeatherStatus(ctrl.signal)
        .then((s) => {
          setStato(s);
          setErrore(false);
        })
        .catch(() => {
          if (!ctrl.signal.aborted) setErrore(true);
        });
    };
    leggi();
    const id = window.setInterval(leggi, AGGIORNA_OGNI_MS);
    return () => {
      ctrl.abort();
      window.clearInterval(id);
    };
  }, [tentativo]);

  const data = (iso: string): string =>
    new Date(iso).toLocaleString(loc, {
      dateStyle: "short",
      timeStyle: "short",
    });

  return (
    <div className="explainer sci" aria-label={t.pagina}>
      <header>
        <p className="exp-eyebrow">{t.occhiello}</p>
        <h2>
          {t.titolo} <ConceptHint id="weatherRun" />
        </h2>
        <p className="exp-lede">{t.lede}</p>
      </header>
      {errore && (
        <p role="alert" className="installazione-errore">
          {t.errore}{" "}
          <button type="button" onClick={riprova}>
            {t.riprova}
          </button>
        </p>
      )}
      {!stato ? (
        !errore && <p role="status">{t.caricamento}</p>
      ) : (
        <>
          <p className="installazione-nota">
            {t.controllato(
              `${data(stato.checked_at)} (${tempoFa(stato.checked_at, loc)})`,
            )}
          </p>
          <Modelli stato={stato} data={data} />
          <Endpoint stato={stato} />
          <Consumatori consumers={stato.consumers} />
          <section className="salute" aria-labelledby="meteo-disco">
            <h3 id="meteo-disco">{t.archivioTitolo}</h3>
            <p className="installazione-nota">{t.archivioTesto}</p>
          </section>
          <Attribuzioni />
        </>
      )}
    </div>
  );
}

function Modelli({
  stato,
  data,
}: {
  stato: WeatherStatusResponse;
  data: (iso: string) => string;
}): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const nome = new Map(stato.models.map((m) => [m.id, m.name]));
  return (
    <section className="salute" aria-labelledby="meteo-modelli">
      <h3 id="meteo-modelli">{t.modelliTitolo}</h3>
      <ul className="salute-righe">
        <li>
          <strong>{t.operativo}</strong>:{" "}
          {stato.operational_model
            ? `${nome.get(stato.operational_model) ?? stato.operational_model} (${stato.operational_model})`
            : t.operativoNessuno}
        </li>
        <li>
          <strong>{t.forbice}</strong>:{" "}
          {stato.spread_models.map((m) => nome.get(m) ?? m).join(", ")}
        </li>
        {stato.fallback_models !== undefined && (
          <li>
            <strong>{t.ripieghi}</strong>:{" "}
            {stato.fallback_models.length > 0
              ? stato.fallback_models.map((m) => nome.get(m) ?? m).join(" → ")
              : t.ripieghiNessuno}
          </li>
        )}
        {stato.spread_excluded !== undefined && stato.spread_excluded.length > 0 && (
          <li>
            <strong>{t.esclusi}</strong>:{" "}
            {stato.spread_excluded.map((m) => nome.get(m) ?? m).join(", ")}
          </li>
        )}
      </ul>
      <div className="salute-tabella" role="region" tabIndex={0} aria-labelledby="meteo-modelli">
        <table>
          <thead>
            <tr>
              <th scope="col">{t.modello}</th>
              <th scope="col">{t.ruolo}</th>
              <th scope="col">{t.stato}</th>
              <th scope="col">{t.ultimaCorsa}</th>
              <th scope="col">{t.datiFino}</th>
            </tr>
          </thead>
          <tbody>
            {stato.models.map((m) => (
              <tr
                key={m.id}
                className={`salute-fonte semaforo-${SEMAFORO[m.status]}`}
                data-modello={m.id}
              >
                <th scope="row">
                  {m.name}
                  <div className="installazione-nota">{m.id}</div>
                </th>
                <td>{m.roles.map((r) => t.ruoli[r]).join(", ")}</td>
                <td>
                  <span
                    className="semaforo-etichetta"
                    title={m.status === "unknown" ? t.statoIgnoto : undefined}
                    aria-label={
                      m.status === "unknown" ? t.statoIgnoto : undefined
                    }
                  >
                    {testoStato(m, t, data)}
                  </span>
                </td>
                <td>
                  {m.last_run ? (
                    <time dateTime={m.last_run}>
                      {data(m.last_run)}
                      <span className="installazione-nota">
                        {" "}
                        ({tempoFa(m.last_run, loc)})
                      </span>
                    </time>
                  ) : (
                    "—"
                  )}
                  {m.domain && m.domain !== m.id && (
                    <div className="installazione-nota">
                      {t.dominio(m.domain)}
                    </div>
                  )}
                </td>
                <td>
                  {m.data_until ? (
                    <time dateTime={m.data_until}>{data(m.data_until)}</time>
                  ) : (
                    "—"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Endpoint({ stato }: { stato: WeatherStatusResponse }): JSX.Element {
  const t = useTesti(T);
  const pubblico = stato.endpoints.some((e) => e.host === "public");
  return (
    <section className="salute" aria-labelledby="meteo-endpoint">
      <h3 id="meteo-endpoint">{t.endpointTitolo}</h3>
      <ul className="salute-righe">
        {stato.endpoints.map((e) => (
          <li
            key={e.id}
            className={`salute-riga semaforo-${e.host === "own" ? "verde" : "giallo"}`}
            data-endpoint={e.id}
          >
            <strong>{t.endpointNome[e.id]}</strong>:{" "}
            <span className="semaforo-etichetta">{t.host[e.host]}</span>
          </li>
        ))}
      </ul>
      {pubblico && <p className="installazione-nota">{t.pubblicaNota}</p>}
    </section>
  );
}

function Consumatori({
  consumers,
}: {
  consumers: WeatherConsumer[];
}): JSX.Element {
  const t = useTesti(T);
  return (
    <section className="salute" aria-labelledby="meteo-consumatori">
      <h3 id="meteo-consumatori">{t.consumatoriTitolo}</h3>
      <p className="installazione-nota">{t.consumatoriLede}</p>
      <div className="salute-tabella" role="region" tabIndex={0} aria-labelledby="meteo-consumatori">
        <table>
          <thead>
            <tr>
              <th scope="col">{t.consumatore}</th>
              <th scope="col">{t.esito}</th>
              <th scope="col">{t.serie}</th>
            </tr>
          </thead>
          <tbody>
            {consumers.map((c) => (
              <tr
                key={c.name}
                className={`salute-fonte semaforo-${c.ok ? "verde" : "rosso"}`}
                data-consumatore={c.name}
              >
                <th scope="row">
                  {c.consumer}
                  <div className="installazione-nota">
                    {c.name} · {t.endpointNome[c.endpoint]} ·{" "}
                    {c.required ? t.indispensabile : t.facoltativo}
                    {c.models.length > 0 && ` · ${c.models.join(", ")}`}
                  </div>
                </th>
                <td>
                  <span className="semaforo-etichetta">
                    {c.ok ? t.riceve : t.senzaDato}
                  </span>
                  {c.error && (
                    <div className="installazione-nota">
                      {t.errore_(c.error)}
                    </div>
                  )}
                </td>
                <td>
                  <ul className="salute-alimenta">
                    {c.series.map((s) => (
                      <li key={s.series}>
                        {s.series}: {s.known}/{s.total}
                        {s.known === 0 && ` (${t.vuota})`}
                      </li>
                    ))}
                  </ul>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Attribuzioni(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const anno = new Date().getFullYear();
  return (
    <section className="salute" aria-labelledby="meteo-attribuzioni">
      <h3 id="meteo-attribuzioni">{t.attribuzioni}</h3>
      <p className="installazione-nota">{meteoEcmwf(anno, lingua)}</p>
      <p className="installazione-nota">{meteoDwd(lingua)}</p>
      <p className="installazione-nota">
        {copernicusModificato(anno, lingua)}. {AVVISO_DI_PIENA[lingua]}
      </p>
    </section>
  );
}
