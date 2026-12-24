// «Salute delle sorgenti» (#842): per ogni fonte esterna, se risponde, l'ultimo
// dato e l'ultimo errore con lo stato HTTP, cosa alimenta (pericolo e
// componente), e quante celle e quanti comuni sono oggi «non misurati» per
// causa probabile sua. I conteggi vengono da `latest_risk.measured` e dal
// rollup per comune: niente stime.
//
// «In ritardo» (#848) è una fonte il cui ultimo dato è più vecchio della sua
// cadenza attesa per la tolleranza (`config/sources_cadence.yaml`): non è un
// errore e non è «—». I filtri: il pericolo filtra qui, la regione chiede
// all'API i conteggi di quella regione (lo stato delle fonti è nazionale).
//
// Accanto a ogni fonte, lo storico dei suoi ultimi sette giorni (migrazione
// 134): quali giorni ha dato dati, quali solo errori.
//
// Una fonte che nessun processo ha ancora chiamato si scrive «—», mai «ok»:
// nessuno l'ha vista rispondere. Lo stato è una parola, non solo un colore, e
// non usa la scala del rischio — una fonte giù non è un pericolo alto.

import { useCallback, useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { NOMI_PERICOLO } from "../lib/hazard";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";
import type { Lingua } from "../lib/i18n";
import type {
  AoiSummary,
  CanaryConsumers,
  HazardCoverage,
  HazardType,
  SourceFeed,
  SourceHealth,
  SourceStatus,
  SourcesHealthResponse,
  UnmeasuredCount,
} from "../types";
import SourceHistoryTimeline, { GIORNI_STORICO } from "./SourceHistoryTimeline";
import { SEMAFORO, SourceStatusBadge } from "./SourceStatusBadge";
import { config } from "../lib/env";

const PERICOLI: HazardType[] = ["landslide", "flood", "wildfire"];

const AGGIORNA_OGNI_MS = 60_000;

/** Le componenti per nome, come le scrive il breakdown di ciascun pericolo. */
const COMPONENTI: Record<Lingua, Record<string, string>> = {
  it: {
    S: "S, suscettibilità",
    M: "M, pioggia",
    E: "E, sisma",
    F: "F, post-incendio",
    H: "H, idraulica",
    K: "K",
    pluvial: "pioggia",
    fluvial: "fiume",
    susceptibility: "suscettibilità",
    fwi: "FWI, meteo",
    validation: "verifica, fuori dal punteggio",
  },
  en: {
    S: "S, susceptibility",
    M: "M, rain",
    E: "E, earthquakes",
    F: "F, post-fire",
    H: "H, hydraulic",
    K: "K",
    pluvial: "rain",
    fluvial: "river",
    susceptibility: "susceptibility",
    fwi: "FWI, weather",
    validation: "validation, outside the score",
  },
};

const T = testi(
  {
    titolo: "Salute delle sorgenti",
    lede: "Le fonti esterne che muovono la mappa: se rispondono, l'ultimo dato, l'ultimo errore, cosa alimentano, e quante celle restano «non misurate» quando una manca. Una cella non misurata non è una cella calma.",
    caricamento: "Lettura delle sorgenti…",
    errore: "La salute delle sorgenti non si legge: l'API non risponde.",
    riprova: "Riprova",
    sintesi: (ok: number, err: number, ign: number, late: number) =>
      `${ok} rispondono · ${err} in errore · ${ign} senza notizie` +
      (late ? ` · ${late} in ritardo` : ""),
    filtroPericolo: "Pericolo",
    filtroRegione: "Territorio",
    tuttiPericoli: "Tutti i pericoli",
    tuttaItalia: "Tutta Italia",
    regioneNota:
      "Lo stato delle fonti è nazionale; le celle e i comuni non misurati sono quelli della regione scelta.",
    nessunaFonte: "Nessuna fonte alimenta questo pericolo.",
    cadenza: (min: string) => `attesa ogni ${min}`,
    consumatori: "Il meteo che ogni consumatore riceve",
    consumatoriNota: (quando: string) =>
      `Ultimo controllo notturno (limen weather-check): ${quando}.`,
    consumatoriMai: "Il controllo notturno del meteo non ha ancora girato: —.",
    indispensabile: "indispensabile al punteggio",
    consumatoreStato: {
      ok: "riceve dati",
      failing: "serie vuote o richiesta fallita",
      unknown: "—",
    } as Record<"ok" | "failing" | "unknown", string>,
    consumatoreIgnoto: "il controllo non ha registrato l'esito",
    copertura: "Celle non misurate, per pericolo",
    nessunaValutazione:
      "Nessuna valutazione ancora: il primo sweep orario la scrive.",
    tutteMisurate: "tutte misurate",
    celle: (n: string, tot: string) => `${n} celle su ${tot} non misurate`,
    comuni: (n: string, tot: string) => `${n} comuni su ${tot}`,
    comuniIgnoti: "comuni: —",
    causa: (c: string) => `causa probabile: ${c}`,
    causaIgnota: "causa non nota dalle fonti: vedi i log del worker",
    fonte: "Fonte",
    stato: "Stato",
    ultimoOk: "Ultimo dato",
    ultimoErrore: "Ultimo errore",
    storico: (n: number) => `Ultimi ${n} giorni`,
    alimenta: "Alimenta",
    impatto: "Non misurate per causa sua",
    statica: "dato statico",
    nonAttribuite: "nessuna attribuita",
    impattoCelle: (h: string, c: string, m: string | null) =>
      m ? `${h}: ${c} celle, ${m} comuni` : `${h}: ${c} celle`,
    decide: "senza questa fonte il pericolo può restare non misurato",
    statici: "La copertura dei dati statici, cella per cella, è nella pagina",
    installazione: "Installazione",
  },
  {
    titolo: "Source health",
    lede: "The external sources that move the map: whether they answer, the last data, the last error, what they feed, and how many cells stay «not measured» when one is missing. An unmeasured cell is not a calm cell.",
    caricamento: "Reading the sources…",
    errore: "Source health cannot be read: the API is not answering.",
    riprova: "Retry",
    sintesi: (ok: number, err: number, ign: number, late: number) =>
      `${ok} answering · ${err} failing · ${ign} with no news` +
      (late ? ` · ${late} late` : ""),
    filtroPericolo: "Hazard",
    filtroRegione: "Territory",
    tuttiPericoli: "All hazards",
    tuttaItalia: "All of Italy",
    regioneNota:
      "Source status is national; unmeasured cells and municipalities are those of the chosen region.",
    nessunaFonte: "No source feeds this hazard.",
    cadenza: (min: string) => `expected every ${min}`,
    consumatori: "The weather each consumer receives",
    consumatoriNota: (quando: string) =>
      `Last nightly check (limen weather-check): ${quando}.`,
    consumatoriMai: "The nightly weather check has not run yet: —.",
    indispensabile: "required by the score",
    consumatoreStato: {
      ok: "receives data",
      failing: "empty series or failed request",
      unknown: "—",
    } as Record<"ok" | "failing" | "unknown", string>,
    consumatoreIgnoto: "the check did not record the outcome",
    copertura: "Unmeasured cells, per hazard",
    nessunaValutazione: "No assessment yet: the first hourly sweep writes it.",
    tutteMisurate: "all measured",
    celle: (n: string, tot: string) => `${n} of ${tot} cells not measured`,
    comuni: (n: string, tot: string) => `${n} of ${tot} municipalities`,
    comuniIgnoti: "municipalities: —",
    causa: (c: string) => `likely cause: ${c}`,
    causaIgnota: "cause not known from the sources: see the worker logs",
    fonte: "Source",
    stato: "Status",
    ultimoOk: "Last data",
    ultimoErrore: "Last error",
    storico: (n: number) => `Last ${n} days`,
    alimenta: "Feeds",
    impatto: "Unmeasured because of it",
    statica: "static data",
    nonAttribuite: "none attributed",
    impattoCelle: (h: string, c: string, m: string | null) =>
      m ? `${h}: ${c} cells, ${m} municipalities` : `${h}: ${c} cells`,
    decide: "without this source the hazard can stay unmeasured",
    statici: "The coverage of the static layers, cell by cell, is on the page",
    installazione: "Installation",
  },
);

export function contaStati(
  fonti: SourceHealth[],
): Record<SourceStatus, number> {
  const n: Record<SourceStatus, number> = {
    ok: 0,
    stale: 0,
    error: 0,
    unknown: 0,
  };
  for (const f of fonti) n[f.status] += 1;
  return n;
}

/** Le fonti, le loro componenti e le coperture di un pericolo solo; tutto
 * con `null`. Una fonte che non alimenta il pericolo esce dall'elenco. */
export function filtraPerPericolo(
  stato: SourcesHealthResponse,
  pericolo: HazardType | null,
): { sources: SourceHealth[]; coverage: HazardCoverage[] } {
  if (pericolo === null)
    return { sources: stato.sources, coverage: stato.coverage };
  return {
    sources: stato.sources
      .map((s) => ({
        ...s,
        feeds: s.feeds.filter((f) => f.hazard === pericolo),
      }))
      .filter((s) => s.feeds.length > 0),
    coverage: stato.coverage.filter((c) => c.hazard === pericolo),
  };
}

/** Quanto tempo fa, con l'unità più grande che non scende sotto 1. */
export function tempoFa(
  iso: string,
  loc: string,
  adesso: number = Date.now(),
): string {
  const secondi = Math.round((Date.parse(iso) - adesso) / 1000);
  const fmt = new Intl.RelativeTimeFormat(loc, {
    numeric: "auto",
    style: "short",
  });
  const unita: [Intl.RelativeTimeFormatUnit, number][] = [
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ];
  for (const [u, s] of unita) {
    if (Math.abs(secondi) >= s) return fmt.format(Math.round(secondi / s), u);
  }
  return fmt.format(secondi, "second");
}

export default function SourceHealthPanel(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = useLocale();
  const [stato, setStato] = useState<SourcesHealthResponse | null>(null);
  const [errore, setErrore] = useState(false);
  const [tentativo, setTentativo] = useState(0);
  const riprova = useCallback(() => setTentativo((n) => n + 1), []);
  const [pericolo, setPericolo] = useState<HazardType | null>(null);
  const [regione, setRegione] = useState<string | null>(null);
  const [regioni, setRegioni] = useState<AoiSummary[]>([]);

  useEffect(() => {
    const ctrl = new AbortController();
    defaultApiClient
      .getAoiList(ctrl.signal)
      .then((r) => setRegioni(r.items))
      .catch(() => {
        // Senza l'elenco resta «Tutta Italia».
      });
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    const leggi = (): void => {
      defaultApiClient
        .getSourcesHealth(ctrl.signal, regione)
        .then((s) => {
          setStato(s);
          setErrore(false);
        })
        .catch(() => {
          if (!ctrl.signal.aborted) setErrore(true);
        });
    };
    leggi();
    const id = config.demo ? undefined : window.setInterval(leggi, AGGIORNA_OGNI_MS);
    return () => {
      ctrl.abort();
      window.clearInterval(id);
    };
  }, [tentativo, regione]);

  const numero = (n: number): string => n.toLocaleString(loc);

  if (!stato) {
    return (
      <section
        id="fonte-salute"
        className="salute"
        aria-labelledby="salute-sorgenti"
      >
        <h3 id="salute-sorgenti">{t.titolo}</h3>
        {errore ? (
          <p role="alert" className="installazione-errore">
            {t.errore}{" "}
            <button type="button" onClick={riprova}>
              {t.riprova}
            </button>
          </p>
        ) : (
          <p role="status">{t.caricamento}</p>
        )}
      </section>
    );
  }

  const n = contaStati(stato.sources);
  const nomeFonte = new Map(stato.sources.map((s) => [s.id, s.name]));
  const vista = filtraPerPericolo(stato, pericolo);

  return (
    <section
      id="fonte-salute"
      className="salute"
      aria-labelledby="salute-sorgenti"
    >
      <h3 id="salute-sorgenti">{t.titolo}</h3>
      <p className="lede">{t.lede}</p>
      {errore && (
        <p role="alert" className="installazione-errore">
          {t.errore}{" "}
          <button type="button" onClick={riprova}>
            {t.riprova}
          </button>
        </p>
      )}
      <p className="installazione-nota">
        {t.sintesi(n.ok, n.error, n.unknown, n.stale)}
      </p>

      <div className="salute-filtri">
        <label>
          {t.filtroPericolo}{" "}
          <select
            value={pericolo ?? ""}
            onChange={(e) =>
              setPericolo((e.target.value || null) as HazardType | null)
            }
          >
            <option value="">{t.tuttiPericoli}</option>
            {PERICOLI.map((h) => (
              <option key={h} value={h}>
                {NOMI_PERICOLO[lingua][h]}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t.filtroRegione}{" "}
          <select
            value={regione ?? ""}
            onChange={(e) => setRegione(e.target.value || null)}
          >
            <option value="">{t.tuttaItalia}</option>
            {regioni.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name ?? r.id}
              </option>
            ))}
          </select>
        </label>
      </div>
      {regione && <p className="installazione-nota">{t.regioneNota}</p>}

      <h4>{t.copertura}</h4>
      {vista.coverage.length === 0 ? (
        <p className="installazione-nota">{t.nessunaValutazione}</p>
      ) : (
        <ul className="salute-righe">
          {vista.coverage.map((c) => (
            <Copertura
              key={c.hazard}
              hazard={c.hazard}
              cells={c.cells}
              municipalities={c.municipalities}
              cause={c.likely_causes.map((id) => nomeFonte.get(id) ?? id)}
              numero={numero}
            />
          ))}
        </ul>
      )}

      <div className="salute-tabella" role="region" tabIndex={0} aria-labelledby="salute-sorgenti">
        <table>
          <thead>
            <tr>
              <th scope="col">{t.fonte}</th>
              <th scope="col">{t.stato}</th>
              <th scope="col">{t.ultimoOk}</th>
              <th scope="col">{t.ultimoErrore}</th>
              <th scope="col">{t.storico(GIORNI_STORICO)}</th>
              <th scope="col">{t.alimenta}</th>
              <th scope="col">{t.impatto}</th>
            </tr>
          </thead>
          <tbody>
            {vista.sources.map((s) => (
              <RigaFonte key={s.id} s={s} numero={numero} />
            ))}
          </tbody>
        </table>
        {vista.sources.length === 0 && (
          <p className="installazione-nota">{t.nessunaFonte}</p>
        )}
      </div>
      <Consumatori canary={stato.weather_consumers ?? null} />
      <p className="installazione-nota">
        {t.statici} <a href="#/installazione">{t.installazione}</a>.
      </p>
    </section>
  );
}

function Copertura({
  hazard,
  cells,
  municipalities,
  cause,
  numero,
}: {
  hazard: HazardType;
  cells: UnmeasuredCount;
  municipalities: UnmeasuredCount | null;
  cause: string[];
  numero: (n: number) => string;
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const buco = cells.unmeasured > 0;
  return (
    <li className={`salute-riga semaforo-${buco ? "rosso" : "verde"}`}>
      <strong>{NOMI_PERICOLO[lingua][hazard]}</strong>:{" "}
      <span className="semaforo-etichetta">
        {buco
          ? t.celle(numero(cells.unmeasured), numero(cells.total))
          : t.tutteMisurate}
      </span>
      {buco && (
        <span className="installazione-nota">
          {" · "}
          {municipalities
            ? t.comuni(
                numero(municipalities.unmeasured),
                numero(municipalities.total),
              )
            : t.comuniIgnoti}
        </span>
      )}
      {buco && (
        <p className="installazione-nota">
          {cause.length ? t.causa(cause.join(", ")) : t.causaIgnota}
        </p>
      )}
    </li>
  );
}

function Quando({ iso }: { iso: string | null }): JSX.Element {
  const loc = useLocale();
  if (!iso) return <span>—</span>;
  const assoluto = new Date(iso).toLocaleString(loc, {
    dateStyle: "short",
    timeStyle: "short",
  });
  return (
    <time dateTime={iso} title={assoluto}>
      {assoluto}
      <span className="installazione-nota"> ({tempoFa(iso, loc)})</span>
    </time>
  );
}

function RigaFonte({
  s,
  numero,
}: {
  s: SourceHealth;
  numero: (n: number) => string;
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = useLocale();
  const nomiComp = COMPONENTI[lingua];
  const cause = s.feeds.filter((f) => f.likely_cause);
  return (
    <tr
      className={`salute-fonte semaforo-${SEMAFORO[s.status]}`}
      data-fonte={s.id}
    >
      <th scope="row">
        {s.name}
        {s.static && <span className="installazione-nota"> ({t.statica})</span>}
      </th>
      <td>
        <SourceStatusBadge
          status={s.status}
          staleAfterMinutes={s.stale_after_minutes}
        />
        {s.cadence_minutes ? (
          <div className="installazione-nota">
            {t.cadenza(minuti(s.cadence_minutes, loc))}
          </div>
        ) : null}
      </td>
      <td>
        <Quando iso={s.last_ok} />
      </td>
      <td>
        <Quando iso={s.last_error} />
        {s.last_error && s.http_status !== null && (
          <span className="salute-http"> HTTP {s.http_status}</span>
        )}
        {s.last_error && s.error && (
          <div className="installazione-nota">{s.error}</div>
        )}
      </td>
      <td>
        <SourceHistoryTimeline source={s.id} />
      </td>
      <td>
        <ul className="salute-alimenta">
          {s.feeds.map((f) => (
            <Alimenta
              key={`${f.hazard}-${f.component}`}
              f={f}
              nomi={nomiComp}
            />
          ))}
        </ul>
      </td>
      <td>
        {cause.length === 0 ? (
          <span className="installazione-nota">{t.nonAttribuite}</span>
        ) : (
          <ul className="salute-alimenta">
            {cause.map((f) => (
              <li key={f.hazard}>
                {t.impattoCelle(
                  NOMI_PERICOLO[lingua][f.hazard],
                  f.cells ? numero(f.cells.unmeasured) : "—",
                  f.municipalities ? numero(f.municipalities.unmeasured) : null,
                )}
              </li>
            ))}
          </ul>
        )}
      </td>
    </tr>
  );
}

function Alimenta({
  f,
  nomi,
}: {
  f: SourceFeed;
  nomi: Record<string, string>;
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  return (
    <li title={f.decides_measured ? t.decide : undefined}>
      {NOMI_PERICOLO[lingua][f.hazard]} · {nomi[f.component] ?? f.component}
      {f.decides_measured && <span aria-label={t.decide}> *</span>}
    </li>
  );
}

function minuti(min: number, loc: string): string {
  const [valore, unita]: [number, Intl.NumberFormatOptions["unit"]] =
    min % 1440 === 0
      ? [min / 1440, "day"]
      : min % 60 === 0
        ? [min / 60, "hour"]
        : [min, "minute"];
  return new Intl.NumberFormat(loc, {
    style: "unit",
    unit: unita,
    unitDisplay: "long",
  }).format(valore);
}

function Consumatori({
  canary,
}: {
  canary: CanaryConsumers | null;
}): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  return (
    <section
      className="salute-consumatori"
      aria-labelledby="salute-consumatori"
    >
      <h4 id="salute-consumatori">{t.consumatori}</h4>
      {canary === null ? (
        <p className="installazione-nota">{t.consumatoriMai}</p>
      ) : (
        <>
          <p className="installazione-nota">
            {t.consumatoriNota(
              canary.checked_at
                ? new Date(canary.checked_at).toLocaleString(loc, {
                    dateStyle: "short",
                    timeStyle: "short",
                  })
                : "—",
            )}
          </p>
          <ul className="salute-righe">
            {canary.consumers.map((c) => (
              <li
                key={c.probe}
                data-sonda={c.probe}
                className={`salute-riga semaforo-${
                  c.status === "ok"
                    ? "verde"
                    : c.status === "failing"
                      ? "rosso"
                      : "ignoto"
                }`}
              >
                <strong>{c.consumer}</strong>:{" "}
                <span
                  className="semaforo-etichetta"
                  title={
                    c.status === "unknown" ? t.consumatoreIgnoto : undefined
                  }
                >
                  {t.consumatoreStato[c.status]}
                </span>
                {c.required && (
                  <span className="installazione-nota">
                    {" "}
                    · {t.indispensabile}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
