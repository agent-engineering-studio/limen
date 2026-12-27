// «Perché questo numero» e «Da dove viene» nella scheda della cella (#841).
//
// Ogni componente con il suo valore, il suo ruolo (terreno o innesco) e,
// dove il motore somma, la sua quota del totale. Le quote arrivano già
// calcolate dall'API (`contributions`, dai pesi dello YAML): qui non si
// ricostruisce niente. Alluvione e incendio moltiplicano, e lì una quota non
// esiste — lo si dice con la formula a parole invece di disegnare barre che
// si leggerebbero come addendi.
//
// Un innesco il cui segnale non è arrivato si scrive «non misurato» con la
// causa, mai 0,000: per un motore moltiplicativo il neutro è zero, e uno zero
// accanto a «nessun pericolo» è l'errore in direzione rassicurante.

import { useId } from "react";
import type { JSX } from "react";

import { AVVISO_DI_PIENA, copernicusModificato, meteoEcmwf } from "../lib/attribuzioni";
import { sezioneComponente } from "../lib/sezioni-algoritmi";
import { locale, testi, useLingua } from "../lib/i18n";
import { componentConcept } from "../lib/knowledge";
import type { ConceptId } from "../lib/knowledge";
import type { CellBreakdownResponse, HazardType } from "../types";
import { ComeLeggereCella } from "./ComeLeggereCella";
import { ConceptHint, useConceptDisclosure } from "./ConceptHint";

export type Ruolo = "terreno" | "innesco" | "condizione";

interface Voce {
  readonly key: string;
  readonly color: string;
  readonly ruolo: Ruolo;
  /** Il segnale del giorno da cui dipende: se manca, il valore non è misurato. */
  readonly segnale?: string;
}

// I componenti hanno nomi diversi per pericolo perché descrivono cose
// diverse: S/M/E/F/H dicono come cede un versante e non significano nulla per
// un incendio. Le chiavi sono quelle dei `factors` (`factors_payload()`).
export const COMPONENTI: Record<HazardType, readonly Voce[]> = {
  landslide: [
    { key: "s", color: "#7fa7e8", ruolo: "terreno" },
    { key: "m", color: "#ff8a1f", ruolo: "innesco", segnale: "pioggia" },
    { key: "e", color: "#c6a8ff", ruolo: "innesco" },
    { key: "f", color: "#ffa552", ruolo: "condizione" },
    { key: "h", color: "#6fd3ee", ruolo: "terreno", segnale: "pericolo_idraulico" },
  ],
  wildfire: [
    { key: "fwi_norm", color: "#ff9ad5", ruolo: "innesco", segnale: "fwi" },
    { key: "fuel", color: "#6fcf97", ruolo: "terreno" },
    { key: "slope", color: "#c6a8ff", ruolo: "terreno" },
  ],
  flood: [
    { key: "susceptibility", color: "#7fa7e8", ruolo: "terreno" },
    { key: "pluvial", color: "#6fd3ee", ruolo: "innesco", segnale: "pioggia" },
    { key: "fluvial", color: "#a8dff0", ruolo: "innesco", segnale: "portata" },
  ],
};

export const T = testi(
  {
    componenti: {
      s: "S statico",
      m: "M meteo",
      e: "E sismico",
      f: "F post-incendio",
      h: "H idrologico",
      fwi_norm: "FWI (tempo)",
      fuel: "Combustibile",
      slope: "Pendenza",
      susceptibility: "Suscettibilità",
      pluvial: "Pioggia",
      fluvial: "Fiume",
    } as Record<string, string>,
    ruoli: {
      terreno: "terreno",
      innesco: "innesco",
      condizione: "condizione",
    } as Record<Ruolo, string>,
    perche: "Perché questo numero",
    colonne: { nome: "Componente", ruolo: "Ruolo", valore: "Valore", quota: "Quota" },
    formula: {
      landslide:
        "Il punteggio è una somma pesata: ogni componente porta la sua quota del totale.",
      flood:
        "Il punteggio è la suscettibilità moltiplicata per il più forte fra pioggia e fiume: i componenti non si sommano, quindi non hanno una quota.",
      wildfire:
        "Il punteggio è il meteo (FWI) moltiplicato per il terreno (base, combustibile, pendenza): il terreno modula il meteo, non si somma, quindi i componenti non hanno una quota.",
    } as Record<HazardType, string>,
    altraVersione:
      "Quote non disponibili: la riga è stata calcolata con un'altra versione del modello.",
    tagliato: (somma: string, score: string) =>
      `La somma pesata vale ${somma}, il punteggio ${score}: è stato tagliato dal cancello d'innesco (senza un innesco previsto il terreno da solo non sale oltre il tetto).`,
    nonMisurato: "non misurato",
    cause: {
      pioggia: "la pioggia prevista e osservata non è arrivata",
      portata: "la portata del fiume (GloFAS) non è arrivata",
      fwi: "la catena FWI non è disponibile per questa cella",
      pericolo_idraulico: "la pericolosità idraulica della zona non è nota",
    } as Record<string, string>,
    causaIgnota: "il segnale del giorno non è arrivato",
    mancanti: "Segnali del giorno non arrivati",
    provenienza: "Da dove viene",
    modello: "Modello",
    pipeline: "Catena di calcolo",
    valutato: "Istante valutato",
    calcolato: "Calcolato il",
    orizzonte: "Orizzonte",
    fonti: "Fonti del giorno",
    fontiPer: {
      landslide: "pioggia da Open-Meteo, terremoti INGV, incendi EFFIS",
      flood: "pioggia da Open-Meteo e radar DPC, portata dei fiumi GloFAS",
      wildfire: "catena FWI calcolata sul meteo Open-Meteo",
    } as Record<HazardType, string>,
    fontiStatiche: "Le fonti dei dati del terreno sono elencate sotto, in «Dati di base».",
    comune: (nome: string) =>
      `${nome}: nella lista dei comuni conta la cella peggiore del comune, quindi il comune può essere in una classe più alta di questa cella.`,
    libro: "Come viene calcolato",
  },
  {
    componenti: {
      s: "S static",
      m: "M weather",
      e: "E seismic",
      f: "F post-fire",
      h: "H hydrological",
      fwi_norm: "FWI (weather)",
      fuel: "Fuel",
      slope: "Slope",
      susceptibility: "Susceptibility",
      pluvial: "Rain",
      fluvial: "River",
    },
    ruoli: { terreno: "terrain", innesco: "trigger", condizione: "condition" },
    perche: "Why this number",
    colonne: { nome: "Component", ruolo: "Role", valore: "Value", quota: "Share" },
    formula: {
      landslide:
        "The score is a weighted sum: each component carries its share of the total.",
      flood:
        "The score is the susceptibility multiplied by the stronger of rain and river: the components do not add up, so they have no share.",
      wildfire:
        "The score is the weather (FWI) multiplied by the terrain (base, fuel, slope): the terrain modulates the weather rather than adding to it, so the components have no share.",
    },
    altraVersione:
      "Shares not available: the row was computed with another version of the model.",
    tagliato: (somma: string, score: string) =>
      `The weighted sum is ${somma}, the score ${score}: it was capped by the trigger gate (without a forecast trigger the terrain alone does not rise above the cap).`,
    nonMisurato: "not measured",
    cause: {
      pioggia: "the forecast and observed rain did not arrive",
      portata: "the river discharge (GloFAS) did not arrive",
      fwi: "the FWI chain is not available for this cell",
      pericolo_idraulico: "the hydraulic hazard of the area is not known",
    },
    causaIgnota: "the day's signal did not arrive",
    mancanti: "Day's signals that did not arrive",
    provenienza: "Where it comes from",
    modello: "Model",
    pipeline: "Pipeline",
    valutato: "Valuation time",
    calcolato: "Computed at",
    orizzonte: "Horizon",
    fonti: "Day's sources",
    fontiPer: {
      landslide: "rain from Open-Meteo, INGV earthquakes, EFFIS fires",
      flood: "rain from Open-Meteo and the DPC radar, GloFAS river discharge",
      wildfire: "FWI chain computed on Open-Meteo weather",
    },
    fontiStatiche: "The sources of the terrain data are listed below, under «Base data».",
    comune: (nome: string) =>
      `${nome}: the municipality list counts the municipality's worst cell, so the municipality can be in a higher class than this cell.`,
    libro: "How it is computed",
  },
);

type Testi = (typeof T)["it"];

export interface RigaComponente {
  key: string;
  label: string;
  color: string;
  ruolo: Ruolo;
  /** null = non misurato: il segnale da cui dipende non è arrivato. */
  value: number | null;
  causa: string | null;
  share: number | null;
}

/** Le righe della tabella: valori dai `factors`, quote dall'API. */
export function righeComponenti(
  t: Testi,
  hazard: HazardType,
  data: Pick<CellBreakdownResponse, "factors" | "contributions" | "completezza">,
): RigaComponente[] {
  const mancanti = new Set(data.completezza?.segnali_mancanti ?? []);
  const quote = new Map((data.contributions?.items ?? []).map((c) => [c.key, c.share]));
  return COMPONENTI[hazard].map((v) => {
    const grezzo = data.factors[v.key];
    const assente = v.segnale !== undefined && mancanti.has(v.segnale);
    return {
      key: v.key,
      label: t.componenti[v.key] ?? v.key,
      color: v.color,
      ruolo: v.ruolo,
      value: assente ? null : typeof grezzo === "number" ? grezzo : 0,
      causa: assente ? (t.cause[v.segnale!] ?? t.causaIgnota) : null,
      share: assente ? null : (quote.get(v.key) ?? null),
    };
  });
}

function percento(x: number, loc: string): string {
  return x.toLocaleString(loc, { style: "percent", maximumFractionDigits: 0 });
}

interface PropsRiga {
  readonly r: RigaComponente;
  readonly hazard: HazardType;
  readonly additivo: boolean;
  readonly t: Testi;
  readonly loc: string;
}

/** Una riga della tabella; il «?» del componente, se il registro lo conosce. */
function RigaTabella(props: PropsRiga): JSX.Element {
  const id = componentConcept(props.hazard, props.r.key);
  return id ? <RigaConSpiegazione id={id} {...props} /> : <CelleRiga {...props} hint={null} />;
}

/** Il pannello aperto va in una riga sua, larga quanto la tabella (#846). */
function RigaConSpiegazione({ id, ...props }: PropsRiga & { readonly id: ConceptId }): JSX.Element {
  const { button, panel } = useConceptDisclosure(id);
  return (
    <>
      <CelleRiga {...props} hint={button} />
      {panel ? (
        <tr className="kh-riga">
          <td colSpan={props.additivo ? 4 : 3}>{panel}</td>
        </tr>
      ) : null}
    </>
  );
}

function CelleRiga({
  r,
  hazard,
  additivo,
  t,
  loc,
  hint,
}: PropsRiga & { readonly hint: JSX.Element | null }): JSX.Element {
  const sezione = sezioneComponente(hazard, r.key);
  return (
    <tr data-ruolo={r.ruolo}>
      <th scope="row">
        <span className="sc-pallino" style={{ background: r.color }} aria-hidden />
        {sezione ? <a href={sezione}>{r.label}</a> : r.label}
        {hint}
      </th>
      <td>
        <span className={`sc-ruolo sc-ruolo-${r.ruolo}`}>{t.ruoli[r.ruolo]}</span>
      </td>
      {r.value === null ? (
        <td colSpan={additivo ? 2 : 1}>
          <span className="level-chip is-unknown">{t.nonMisurato}</span>
          <span className="sc-causa">{r.causa}</span>
        </td>
      ) : (
        <>
          <td className="sc-valore">{r.value.toFixed(3)}</td>
          {additivo ? (
            <td className="sc-quota">
              {r.share === null ? (
                "—"
              ) : (
                <>
                  <span className="sc-barra" aria-hidden>
                    <span
                      style={{
                        width: `${Math.min(100, r.share * 100)}%`,
                        background: r.color,
                      }}
                    />
                  </span>
                  {percento(r.share, loc)}
                </>
              )}
            </td>
          ) : null}
        </>
      )}
    </tr>
  );
}

/** La tabella dei componenti con ruolo, valore e quota. */
export function PercheQuestoNumero({
  data,
  hazard,
}: {
  readonly data: CellBreakdownResponse;
  readonly hazard: HazardType;
}): JSX.Element {
  const { lingua } = useLingua();
  const t = T[lingua];
  const loc = locale(lingua);
  const id = useId();
  const righe = righeComponenti(t, hazard, data);
  const contributi = data.contributions ?? null;
  const additivo = hazard === "landslide" && contributi !== null;
  const tagliato =
    contributi !== null && contributi.weighted_sum > data.score + 0.005
      ? t.tagliato(
          contributi.weighted_sum.toLocaleString(loc, { maximumFractionDigits: 3 }),
          data.score.toLocaleString(loc, { maximumFractionDigits: 3 }),
        )
      : null;
  return (
    <section className="spiegazione-cella" aria-labelledby={id}>
      <span className="eyebrow" id={id}>
        {t.perche}
      </span>
      <div className="sc-formula-riga">
        <p className="sc-formula">{t.formula[hazard]}</p>
        <ConceptHint id={`${hazard}.score`} />
      </div>
      {hazard === "landslide" && contributi === null ? (
        <p className="sc-nota">{t.altraVersione}</p>
      ) : null}
      <table className="sc-tabella">
        <thead>
          <tr>
            <th scope="col">{t.colonne.nome}</th>
            <th scope="col">{t.colonne.ruolo}</th>
            <th scope="col">{t.colonne.valore}</th>
            {additivo ? <th scope="col">{t.colonne.quota}</th> : null}
          </tr>
        </thead>
        <tbody>
          {righe.map((r) => (
            <RigaTabella key={r.key} r={r} hazard={hazard} additivo={additivo} t={t} loc={loc} />
          ))}
        </tbody>
      </table>
      {tagliato ? <p className="sc-nota">{tagliato}</p> : null}
    </section>
  );
}

/** I segnali del giorno mancanti, con la causa: per la scheda non misurata. */
export function SegnaliMancanti({ ids }: { readonly ids: readonly string[] }): JSX.Element | null {
  const { lingua } = useLingua();
  const t = T[lingua];
  if (ids.length === 0) return null;
  return (
    <div className="spiegazione-cella">
      <span className="eyebrow">{t.mancanti}</span>
      <ul className="sc-mancanti">
        {ids.map((id) => (
          <li key={id}>{t.cause[id] ?? `${id}: ${t.causaIgnota}`}</li>
        ))}
      </ul>
    </div>
  );
}

function quando(iso: unknown, loc: string): string | null {
  if (typeof iso !== "string") return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d.toLocaleString(loc);
}

/** Modello, istanti, fonti e attribuzioni del numero mostrato. */
export function Provenienza({
  data,
  hazard,
  place,
}: {
  readonly data: CellBreakdownResponse;
  readonly hazard: HazardType;
  readonly place?: string | null;
}): JSX.Element {
  const { lingua } = useLingua();
  const t = T[lingua];
  const loc = locale(lingua);
  const modello =
    typeof data.explanation["model_version"] === "string"
      ? data.explanation["model_version"]
      : data.pipeline_version;
  const valutato = quando(data.explanation["valuation_time"], loc);
  const id = useId();
  return (
    <section className="spiegazione-cella" aria-labelledby={id}>
      <span className="eyebrow" id={id}>
        {t.provenienza}
      </span>
      <dl className="sc-provenienza">
        <dt>{t.modello}</dt>
        <dd className="mono">{modello}</dd>
        {modello !== data.pipeline_version ? (
          <>
            <dt>{t.pipeline}</dt>
            <dd className="mono">{data.pipeline_version}</dd>
          </>
        ) : null}
        {valutato ? (
          <>
            <dt>{t.valutato}</dt>
            <dd>{valutato}</dd>
          </>
        ) : null}
        <dt>{t.calcolato}</dt>
        <dd>{quando(data.computed_at, loc) ?? "—"}</dd>
        <dt>{t.orizzonte}</dt>
        <dd className="mono">{data.horizon}</dd>
        <dt>{t.fonti}</dt>
        <dd>{t.fontiPer[hazard]}</dd>
      </dl>
      <p className="sc-nota">{t.fontiStatiche}</p>
      {place ? <p className="sc-nota">{t.comune(place)}</p> : null}
      <p className="sc-nota">
        {meteoEcmwf(undefined, lingua)}
        {hazard === "flood" ? (
          <>
            {" "}
            {copernicusModificato(undefined, lingua)}. {AVVISO_DI_PIENA[lingua]}
          </>
        ) : null}
      </p>
      <ComeLeggereCella hazard={hazard} />
      <a className="sc-libro" href="#/come-funziona">
        {t.libro}
      </a>
    </section>
  );
}
