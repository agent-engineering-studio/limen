// «Salute delle sorgenti» (#842): per ogni fonte esterna, se risponde, l'ultimo
// dato e l'ultimo errore con lo stato HTTP, cosa alimenta (pericolo e
// componente), e quante celle e quanti comuni sono oggi «non misurati» per
// causa probabile sua. I conteggi vengono da `latest_risk.measured` e dal
// rollup per comune: niente stime.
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
  HazardType,
  SourceFeed,
  SourceHealth,
  SourceStatus,
  SourcesHealthResponse,
  UnmeasuredCount,
} from "../types";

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
    sintesi: (ok: number, err: number, ign: number) =>
      `${ok} rispondono · ${err} in errore · ${ign} senza notizie`,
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
    alimenta: "Alimenta",
    impatto: "Non misurate per causa sua",
    statica: "dato statico",
    nonAttribuite: "nessuna attribuita",
    impattoCelle: (h: string, c: string, m: string | null) =>
      m ? `${h}: ${c} celle, ${m} comuni` : `${h}: ${c} celle`,
    decide: "senza questa fonte il pericolo può restare non misurato",
    statoTesto: {
      ok: "Risponde",
      error: "In errore",
      unknown: "—",
    } satisfies Record<SourceStatus, string>,
    statoIgnoto: "stato non noto: nessuna chiamata registrata",
    statici: "La copertura dei dati statici, cella per cella, è nella pagina",
    installazione: "Installazione",
  },
  {
    titolo: "Source health",
    lede: "The external sources that move the map: whether they answer, the last data, the last error, what they feed, and how many cells stay «not measured» when one is missing. An unmeasured cell is not a calm cell.",
    caricamento: "Reading the sources…",
    errore: "Source health cannot be read: the API is not answering.",
    riprova: "Retry",
    sintesi: (ok: number, err: number, ign: number) =>
      `${ok} answering · ${err} failing · ${ign} with no news`,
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
    alimenta: "Feeds",
    impatto: "Unmeasured because of it",
    statica: "static data",
    nonAttribuite: "none attributed",
    impattoCelle: (h: string, c: string, m: string | null) =>
      m ? `${h}: ${c} cells, ${m} municipalities` : `${h}: ${c} cells`,
    decide: "without this source the hazard can stay unmeasured",
    statoTesto: {
      ok: "Answering",
      error: "Failing",
      unknown: "—",
    } satisfies Record<SourceStatus, string>,
    statoIgnoto: "status unknown: no call recorded",
    statici: "The coverage of the static layers, cell by cell, is on the page",
    installazione: "Installation",
  },
);

/** La classe del semaforo: non la scala del rischio, e «ignoto» è neutro. */
const SEMAFORO: Record<SourceStatus, string> = {
  ok: "verde",
  error: "rosso",
  unknown: "ignoto",
};

export function contaStati(
  fonti: SourceHealth[],
): Record<SourceStatus, number> {
  const n: Record<SourceStatus, number> = { ok: 0, error: 0, unknown: 0 };
  for (const f of fonti) n[f.status] += 1;
  return n;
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
  const loc = useLocale();
  const [stato, setStato] = useState<SourcesHealthResponse | null>(null);
  const [errore, setErrore] = useState(false);
  const [tentativo, setTentativo] = useState(0);
  const riprova = useCallback(() => setTentativo((n) => n + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    const leggi = (): void => {
      defaultApiClient
        .getSourcesHealth(ctrl.signal)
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
        {t.sintesi(n.ok, n.error, n.unknown)}
      </p>

      <h4>{t.copertura}</h4>
      {stato.coverage.length === 0 ? (
        <p className="installazione-nota">{t.nessunaValutazione}</p>
      ) : (
        <ul className="salute-righe">
          {stato.coverage.map((c) => (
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

      <div className="salute-tabella">
        <table>
          <thead>
            <tr>
              <th scope="col">{t.fonte}</th>
              <th scope="col">{t.stato}</th>
              <th scope="col">{t.ultimoOk}</th>
              <th scope="col">{t.ultimoErrore}</th>
              <th scope="col">{t.alimenta}</th>
              <th scope="col">{t.impatto}</th>
            </tr>
          </thead>
          <tbody>
            {stato.sources.map((s) => (
              <RigaFonte key={s.id} s={s} numero={numero} />
            ))}
          </tbody>
        </table>
      </div>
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
        <span
          className="semaforo-etichetta"
          title={s.status === "unknown" ? t.statoIgnoto : undefined}
          aria-label={s.status === "unknown" ? t.statoIgnoto : undefined}
        >
          {t.statoTesto[s.status]}
        </span>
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
