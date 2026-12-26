import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { JSX } from "react";
import { Tooltip, UnstyledButton } from "@mantine/core";
import { useInterval, useReducedMotion } from "@mantine/hooks";

import { copiaIndirizzo } from "../lib/copia-link";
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
    corsaIncompleta: (nome: string, q: string) =>
      `${nome}: corsa ${q} incompleta, dove manca il dato non si può dire`,
    senzaCorsaBreve: (nome: string) => `${nome}: corsa mancante`,
    valida: (q: string, h: number) => `valida per ${q}, ${h} h dopo la corsa`,
    fermoPerMovimento: "Scorrimento automatico spento: il sistema chiede meno movimento",
    scorciatoie: "Scorciatoie da tastiera",
    tasti: [
      "← → scadenza precedente o successiva",
      "Home adesso",
      "Fine +72 h",
      "Spazio avvia o ferma lo scorrimento",
    ],
    copiaLink: "Copia link",
    linkCopiato: "Link copiato",
    copiaFallita: "Copia non riuscita: copia l'indirizzo dalla barra del browser",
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
    corsaIncompleta: (nome: string, q: string) =>
      `${nome}: run ${q} incomplete, nothing can be said where data is missing`,
    senzaCorsaBreve: (nome: string) => `${nome}: run missing`,
    valida: (q: string, h: number) => `valid for ${q}, ${h} h after the run`,
    fermoPerMovimento: "Autoplay off: the system asks for reduced motion",
    scorciatoie: "Keyboard shortcuts",
    tasti: [
      "← → previous or next forecast time",
      "Home now",
      "End +72 h",
      "Space play or stop",
    ],
    copiaLink: "Copy link",
    linkCopiato: "Link copied",
    copiaFallita: "Copy failed: copy the address from the browser bar",
  },
);

/** Dove un tasto appartiene a chi scrive o regola qualcosa, non alla timeline. */
const CAMPI =
  "input, textarea, select, [contenteditable=''], [contenteditable='true'], " +
  "[role='slider'], [role='textbox'], [role='combobox'], [role='listbox'], [role='menu']";

function inUnCampo(el: EventTarget | null): boolean {
  return el instanceof Element && el.closest(CAMPI) !== null;
}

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
  // Chi chiede meno movimento non si vede la mappa cambiare da sola ogni
  // 2,5 secondi: le scadenze si scelgono a mano, con i tasti o i pulsanti.
  const fermo = useReducedMotion();
  const radice = useRef<HTMLDivElement>(null);
  const [copia, setCopia] = useState<"ok" | "fallita" | null>(null);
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

  useEffect(() => {
    if (!fermo) return;
    scorre.stop();
    setGira(false);
  }, [fermo, scorre]);

  const avvia = (): void => {
    if (gira) {
      scorre.stop();
      setGira(false);
    } else {
      scorre.start();
      setGira(true);
    }
  };

  const vaiA = (h: number): void => {
    scorre.stop();
    setGira(false);
    onCambia(h);
  };

  // I tasti valgono ovunque nell'area della mappa, canvas compreso, tranne
  // dentro un campo. In cattura e fermati lì: MapLibre ascolta i tasti sul
  // proprio contenitore, e ← → sposterebbero la mappa insieme alla scadenza.
  // Dove la timeline non ha niente da fare (nessuna previsione, già al bordo)
  // il tasto torna a MapLibre.
  const tastoRef = useRef<(e: KeyboardEvent) => void>(() => {});
  const tasto = (e: KeyboardEvent): void => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || inUnCampo(e.target)) return;
    const scelte: readonly number[] = previsto ? ORIZZONTI : [0];
    const i = Math.max(0, scelte.indexOf(orizzonte));
    let verso: number | null = null;
    if (e.key === "ArrowLeft") verso = scelte[i - 1] ?? null;
    else if (e.key === "ArrowRight") verso = scelte[i + 1] ?? null;
    else if (e.key === "Home") verso = 0;
    else if (e.key === "End") verso = scelte[scelte.length - 1] ?? 0;
    else if (e.key === " ") {
      // Su un pulsante lo spazio lo preme, come sempre.
      if (!previsto || fermo || (e.target instanceof Element && e.target.closest("button, a"))) return;
      e.preventDefault();
      e.stopPropagation();
      avvia();
      return;
    } else return;
    if (verso === null || verso === orizzonte) return;
    e.preventDefault();
    e.stopPropagation();
    vaiA(verso);
  };
  // Prima del disegno: con un effetto passivo un tasto premuto appena le
  // scadenze si accendono leggeva ancora quelle spente.
  useLayoutEffect(() => {
    tastoRef.current = tasto;
  });
  useEffect(() => {
    const el = radice.current;
    const area = el?.closest(".map-area") ?? el;
    if (!area) return;
    const ascolta = (e: Event): void => tastoRef.current(e as KeyboardEvent);
    area.addEventListener("keydown", ascolta, true);
    return () => area.removeEventListener("keydown", ascolta, true);
  }, []);

  // L'hash ha già l'orizzonte (`h=`, `lib/map-state`): l'URL corrente è il link.
  const copiaLink = (): void => {
    void copiaIndirizzo().then(setCopia);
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
      return { manca: true, testo: t.corsaFallita(n, q(esito.started_at), ultimaOk ? q(ultimaOk) : null) };
    }
    if (esito && schedule?.cells.gaps?.includes(h)) {
      return { manca: true, testo: t.corsaIncompleta(n, q(esito.started_at)) };
    }
    if (esito?.state === "empty") return { manca: false, testo: t.corsaVuota(n, q(esito.started_at)) };
    return ultimaOk
      ? { manca: false, testo: t.conCorsa(n, q(ultimaOk)) }
      : { manca: true, testo: t.senzaCorsaBreve(n) };
  });

  return (
    <div
      ref={radice}
      className="timeline"
      role="group"
      aria-label={t.gruppo}
      aria-keyshortcuts="ArrowLeft ArrowRight Home End Space"
    >
      <div className="timeline-corsa">
        <span className="timeline-corsa-ora">
          {ultima > 0 ? t.corsa(quandoPieno(ultima, loc)) : t.nessunaCorsa}
        </span>
        <ul className="timeline-pericoli" aria-label={t.corse}>
          {perPericolo.map((r) => (
            <li key={r.testo} className={r.manca ? "manca" : undefined}>
              {r.testo}
            </li>
          ))}
        </ul>
      </div>
      <UnstyledButton
        className="timeline-play"
        onClick={avvia}
        disabled={!previsto || fermo}
        aria-label={gira ? t.ferma : t.scorri}
        aria-keyshortcuts="Space"
        title={
          !previsto ? t.senzaCorsa(nome.toLowerCase()) : fermo ? t.fermoPerMovimento : undefined
        }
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
            onClick={() => vaiA(h)}
          >
            <span className="timeline-etichetta mono">{h === 0 ? t.ora : `+${h} h`}</span>
            <span className="timeline-sotto">{sotto}</span>
          </UnstyledButton>
        );
      })}
      <div className="timeline-azioni">
        <Tooltip
          label={
            <ul className="timeline-tasti">
              {t.tasti.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          }
          events={{ hover: true, focus: true, touch: true }}
          transitionProps={{ duration: fermo ? 0 : 150 }}
          withinPortal={false}
        >
          <UnstyledButton
            className="timeline-aiuto"
            aria-label={`${t.scorciatoie}: ${t.tasti.join("; ")}`}
          >
            ?
          </UnstyledButton>
        </Tooltip>
        <UnstyledButton className="timeline-copia" onClick={copiaLink}>
          {t.copiaLink}
        </UnstyledButton>
        <span className="timeline-esito" role="status" aria-live="polite">
          {copia === "ok" ? t.linkCopiato : copia === "fallita" ? t.copiaFallita : ""}
        </span>
      </div>
    </div>
  );
}

export default Timeline;
