import { useEffect, useState } from "react";
import type { JSX } from "react";
import { UnstyledButton } from "@mantine/core";
import { useInterval } from "@mantine/hooks";

import { useForecastSchedule } from "../lib/forecast-schedule";
import { useHazard, useNomePericolo } from "../lib/hazard";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";

/** Gli orizzonti della timeline: quelli che la corsa notturna scrive. */
export const ORIZZONTI = [0, 24, 48, 72] as const;

/** «sab 02:00»: il momento a cui si riferisce un orizzonte. */
function quando(ms: number, loc: string): string {
  return new Date(ms).toLocaleString(loc, { weekday: "short", hour: "2-digit", minute: "2-digit" });
}

const T = testi(
  {
    gruppo: "Momento mostrato sulla mappa",
    ferma: "Ferma",
    scorri: "Fai scorrere le scadenze",
    senzaCorsa: (nome: string) => `Per ${nome} non c'è ancora una corsa previsionale`,
    adesso: "adesso",
    nonCalcolata: "non calcolata",
    passato: (q: string) => `${q} · passato`,
    ora: "Ora",
    corsa: (q: string) => `Corsa ${q}`,
    nessunaCorsa: "Nessuna corsa previsionale",
    corse: "Corse previsionali per pericolo",
    conCorsa: (nome: string, q: string) => `${nome}: corsa ${q}`,
    corsaVuota: (nome: string, q: string) =>
      `${nome}: corsa ${q}, nessuna cella da Moderato in su`,
    corsaFallita: (nome: string, q: string, mostrata: string | null) =>
      `${nome}: corsa ${q} fallita${mostrata ? `, mostrata quella ${mostrata}` : ""}`,
    senzaCorsaBreve: (nome: string) => `${nome}: corsa mancante`,
    valida: (q: string, h: number) => `valida per ${q}, ${h} h dopo la corsa`,
  },
  {
    gruppo: "Time shown on the map",
    ferma: "Stop",
    scorri: "Play through the forecast times",
    senzaCorsa: (nome: string) => `No forecast run yet for ${nome}`,
    adesso: "now",
    nonCalcolata: "not computed",
    passato: (q: string) => `${q} · past`,
    ora: "Now",
    corsa: (q: string) => `Run ${q}`,
    nessunaCorsa: "No forecast run",
    corse: "Forecast runs by hazard",
    conCorsa: (nome: string, q: string) => `${nome}: run ${q}`,
    corsaVuota: (nome: string, q: string) => `${nome}: run ${q}, no cell at Moderate or above`,
    corsaFallita: (nome: string, q: string, mostrata: string | null) =>
      `${nome}: run ${q} failed${mostrata ? `, showing ${mostrata}` : ""}`,
    senzaCorsaBreve: (nome: string) => `${nome}: run missing`,
    valida: (q: string, h: number) => `valid for ${q}, ${h} h after the run`,
  },
);

/** «sab 8 dic 08:20 CET»: il momento con il fuso, per chi lo legge a voce. */
function quandoPieno(ms: number, loc: string): string {
  return new Date(ms).toLocaleString(loc, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

/** La timeline sulla mappa (#155, fase 3): adesso e le tre scadenze della
 *  previsione per cella, con un pulsante che le fa scorrere.
 *
 *  Sotto ogni scadenza c'è il momento vero a cui si riferisce, calcolato
 *  dall'ultima corsa e non dall'ora attuale: se la corsa notturna salta,
 *  «+24 h» è un momento già passato, e la timeline lo deve dire invece di
 *  presentarlo come futuro. */
export function Timeline({
  orizzonte,
  onCambia,
}: {
  orizzonte: number;
  onCambia: (h: number) => void;
}): JSX.Element {
  const schedule = useForecastSchedule();
  const { multi, selected, available } = useHazard();
  const t = useTesti(T);
  const loc = useLocale();
  const nomePericolo = useNomePericolo();
  const { lingua } = useLingua();
  const [gira, setGira] = useState(false);
  const corse = schedule?.cells.last_run_by_hazard ?? {};
  // Il pericolo scelto ha una corsa previsionale? Se c'è stata, una cella
  // senza riga è prevista sotto Moderato; se non c'è stata, non si sa —
  // e allora il futuro non si sceglie.
  const previsto = multi ? Object.keys(corse).length > 0 : selected in corse;
  const nome =
    lingua === "it"
      ? (available.find((h) => h.hazard === selected)?.label_it ?? selected)
      : nomePericolo(selected);
  const ultima = Object.entries(corse)
    .filter(([h]) => multi || h === selected)
    .map(([, iso]) => new Date(iso).getTime())
    .reduce((a, b) => Math.max(a, b), 0);

  const scorre = useInterval(
    () => {
      const i = ORIZZONTI.indexOf(orizzonte as (typeof ORIZZONTI)[number]);
      onCambia(ORIZZONTI[(i + 1) % ORIZZONTI.length] ?? 0);
    },
    2500,
  );

  // Passando a un pericolo senza previsione per cella si torna all'adesso:
  // restare su «+48 h» mostrerebbe una mappa vuota che sembra tranquilla.
  // E si ferma la riproduzione: lasciata andare, riporterebbe il futuro ogni
  // 2,5 secondi e questo effetto lo toglierebbe, in un ciclo senza fine.
  useEffect(() => {
    if (schedule === null || previsto) return;
    scorre.stop();
    setGira(false);
    if (orizzonte > 0) onCambia(0);
  }, [schedule, previsto, orizzonte, onCambia, scorre]);

  const avvia = (): void => {
    if (gira) {
      scorre.stop();
      setGira(false);
    } else {
      scorre.start();
      setGira(true);
    }
  };

  // Ogni pericolo con l'esito della sua ultima corsa, dal registro dello
  // scheduler: riuscita con celle, riuscita senza nessuna cella da Moderato
  // in su (la frana v1.1 dal 5/12: una mappa vuota che è un risultato), o
  // mancante/fallita. Dedurlo dalle righe diceva «nessuna corsa» di una
  // corsa riuscita.
  const registro = schedule?.cells.runs_by_hazard ?? {};
  const perPericolo = (multi ? available.map((h) => h.hazard) : [selected]).map((h) => {
    const n = nomePericolo(h);
    const ultimaOk = corse[h];
    const esito = registro[h];
    const q = (iso: string): string => quando(new Date(iso).getTime(), loc);
    if (esito?.state === "failed") {
      return t.corsaFallita(n, q(esito.started_at), ultimaOk ? q(ultimaOk) : null);
    }
    if (esito?.state === "empty") return t.corsaVuota(n, q(esito.started_at));
    return ultimaOk ? t.conCorsa(n, q(ultimaOk)) : t.senzaCorsaBreve(n);
  });

  return (
    <div className="timeline" role="group" aria-label={t.gruppo}>
      <div className="timeline-corsa">
        <span className="timeline-corsa-ora">
          {ultima > 0 ? t.corsa(quandoPieno(ultima, loc)) : t.nessunaCorsa}
        </span>
        <ul className="timeline-pericoli" aria-label={t.corse}>
          {perPericolo.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      </div>
      <UnstyledButton
        className="timeline-play"
        onClick={avvia}
        disabled={!previsto}
        aria-label={gira ? t.ferma : t.scorri}
        title={previsto ? undefined : t.senzaCorsa(nome.toLowerCase())}
      >
        {gira ? (
          <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden>
            <path d="M6 4h4v16H6zM14 4h4v16h-4z" />
          </svg>
        ) : (
          <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden>
            <path d="M7 4l13 8-13 8z" />
          </svg>
        )}
      </UnstyledButton>
      {ORIZZONTI.map((h) => {
        const bersaglio = ultima > 0 ? ultima + h * 3600_000 : null;
        const passato = h > 0 && bersaglio !== null && bersaglio < Date.now();
        const sotto =
          h === 0
            ? t.adesso
            : !previsto
              ? t.nonCalcolata
              : bersaglio === null
                ? "—"
                : passato
                  ? t.passato(quando(bersaglio, loc))
                  : quando(bersaglio, loc);
        return (
          <UnstyledButton
            key={h}
            className={`timeline-tappa ${orizzonte === h ? "on" : ""} ${passato ? "is-passato" : ""}`}
            aria-pressed={orizzonte === h}
            title={
              h > 0 && previsto && bersaglio !== null
                ? t.valida(quandoPieno(bersaglio, loc), h)
                : undefined
            }
            disabled={h > 0 && !previsto}
            onClick={() => {
              scorre.stop();
              setGira(false);
              onCambia(h);
            }}
          >
            <span className="timeline-etichetta mono">{h === 0 ? t.ora : `+${h} h`}</span>
            <span className="timeline-sotto">{sotto}</span>
          </UnstyledButton>
        );
      })}
    </div>
  );
}

export default Timeline;
