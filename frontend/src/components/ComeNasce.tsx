// «Come nasce questo numero»: chi ha fatto cosa dietro una cella.
//
// La formula calcola, il meteo arriva da un modello, il machine learning
// oggi non tocca la mappa, l'AI racconta le regioni. La spiegazione dell'AI
// non sta qui: è per regione, e ripetuta nell'ispettore di ogni cella si
// leggeva come se parlasse di quel punto. Vive in «Regioni da monitorare».

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { meteoDwd, meteoEcmwf } from "../lib/attribuzioni";
import { testi, useLingua, useTesti } from "../lib/i18n";
import type {
  HazardType,
  ProvenienzaResponse,
  RainModelRequested,
  RainModelsResponse,
} from "../types";
import { config } from "../lib/env";
import { RigaSoloInstallata } from "./SoloInstallata";

const T = testi(
  {
    modelliDemo: "Il confronto fra i modelli meteo non è nella demo.",
    rigaFormule: "Calcolata dalle ",
    formule: "formule",
    rigaMeteo: " sul meteo previsto.",
    ml: "Machine learning",
    mlAttivo: "un modello di confronto gira in parallelo, senza decidere",
    mlSpento: "non entra nel numero",
    rigaAi: ": racconta le regioni, non cambia i numeri.",
    comeFunziona: "Come funziona",
    modelliMeteo: "I modelli meteo · pioggia nelle prossime 72 h",
    discordi: (da: string, a: string) =>
      `I modelli meteo non concordano: da ${da} a ${a} mm. Più la forbice è larga, più il numero sulla mappa va letto con cautela.`,
    concordi: (da: string, a: string) => `I modelli meteo concordano: da ${da} a ${a} mm.`,
    riferimento: "Il numero sulla mappa usa la previsione di riferimento per questo punto.",
    nonDisponibile: "modello non disponibile",
    vuoto: "nessun dato per questo punto dalla fonte meteo",
    bucato: (n: number, ore: number) => `serie incompleta, ${n} ore su ${ore}`,
    nonRisponde: "la fonte meteo non ha risposto",
    fermo: "la corsa del modello è ferma: fuori dalla forbice",
    titolo: "Come nasce questo numero",
    numero: "Il numero",
    numeroDd: "una formula scritta e verificabile, la stessa per ogni cella",
    meteo: "Il meteo",
    meteoDd: "previsto da Open-Meteo",
    meteoScelto: ", modello scelto per il punto",
    aiDd: "racconta la regione, non cambia i numeri:",
    aiLink: "la spiegazione è in «Regioni da monitorare»",
    ripiego: (usato: string, primario: string, perche: string) =>
      `. All'ultimo aggiornamento ha risposto ${usato}: ripiego, perché ${primario} ${perche}`,
    nonMisurato:
      ". All'ultimo aggiornamento nessun modello ha risposto: la pioggia di questa regione non è misurata",
    motivi: {
      stalled_run: "ha la corsa ferma",
      empty: "non aveva dati",
      stale_data: "aveva dati non aggiornati",
    } as Record<string, string>,
    motivoIgnoto: "non era utilizzabile",
  },
  {
    modelliDemo: "The comparison of weather models is not part of the demo.",
    rigaFormule: "Computed by the ",
    formule: "formulas",
    rigaMeteo: " on the forecast weather.",
    ml: "Machine learning",
    mlAttivo: "a comparison model runs in parallel, without deciding",
    mlSpento: "does not enter the number",
    rigaAi: ": summarises the regions, does not change the numbers.",
    comeFunziona: "How it works",
    modelliMeteo: "Weather models · rainfall over the next 72 h",
    discordi: (da: string, a: string) =>
      `The weather models disagree: from ${da} to ${a} mm. The wider the spread, the more cautiously the number on the map should be read.`,
    concordi: (da: string, a: string) => `The weather models agree: from ${da} to ${a} mm.`,
    riferimento: "The number on the map uses the reference forecast for this point.",
    nonDisponibile: "model not available",
    vuoto: "no data for this point from the weather source",
    bucato: (n: number, ore: number) => `incomplete series, ${n} of ${ore} hours`,
    nonRisponde: "the weather source did not respond",
    fermo: "the model's run is stalled: left out of the spread",
    titolo: "How this number is made",
    numero: "The number",
    numeroDd: "a written, verifiable formula, the same for every cell",
    meteo: "The weather",
    meteoDd: "forecast by Open-Meteo",
    meteoScelto: ", model chosen for the point",
    aiDd: "summarises the region, does not change the numbers:",
    aiLink: "the explanation is in «Regions to watch»",
    ripiego: (usato: string, primario: string, perche: string) =>
      `. At the last update ${usato} answered: a fallback, because ${primario} ${perche}`,
    nonMisurato:
      ". At the last update no model answered: this region's rainfall is not measured",
    motivi: {
      stalled_run: "has a stalled run",
      empty: "had no data",
      stale_data: "had out-of-date data",
    } as Record<string, string>,
    motivoIgnoto: "was not usable",
  },
);

/** La provenienza, chiesta una volta per pagina: non cambia fra due clic. */
let provenienzaInVolo: Promise<ProvenienzaResponse> | null = null;
export function useProvenienza(): ProvenienzaResponse | null {
  const [p, setP] = useState<ProvenienzaResponse | null>(null);
  useEffect(() => {
    let vivo = true;
    provenienzaInVolo ??= defaultApiClient.getProvenienza().catch((e: unknown) => {
      provenienzaInVolo = null;
      throw e;
    });
    provenienzaInVolo.then((r) => vivo && setP(r)).catch(() => undefined);
    return () => {
      vivo = false;
    };
  }, []);
  return p;
}

/** Una riga per il pannello della previsione: cosa c'è dietro i numeri futuri. */
export function RigaProvenienza(): JSX.Element | null {
  const t = useTesti(T);
  const p = useProvenienza();
  if (!p) return null;
  return (
    <p className="riga-provenienza">
      {t.rigaFormule}
      <strong>{t.formule}</strong>
      {t.rigaMeteo} <strong>{t.ml}</strong>: {p.sfidante_ml_attivo ? t.mlAttivo : t.mlSpento}.{" "}
      <strong>AI</strong>
      {t.rigaAi} <a href="#/come-funziona/la-previsione">{t.comeFunziona}</a>
    </p>
  );
}

/** Che cosa ha usato davvero l'ultimo sweep per la regione e il pericolo (#859):
 *  un ripiego o una catena esaurita si dicono, il caso normale no. */
export function meteoUsato(
  t: (typeof T)["it"],
  p: ProvenienzaResponse | null,
  aoiId: string,
  hazard: HazardType,
): string {
  const r = p?.weather_sweep?.regions.find((x) => x.aoi_id === aoiId && x.hazard === hazard);
  if (!r) return "";
  if (!r.measured) return t.nonMisurato;
  if (!r.fallback || !r.model) return "";
  const saltato = r.skipped[0];
  const perche = saltato ? (t.motivi[saltato.reason] ?? t.motivoIgnoto) : t.motivoIgnoto;
  return t.ripiego(r.model, r.primary ?? saltato?.model ?? "", perche);
}

function motivo(t: (typeof T)["it"], m: RainModelRequested, ore: number): string {
  if (m.reason === "gappy") return t.bucato(m.valid_hours, ore);
  if (m.reason === "no_response") return t.nonRisponde;
  if (m.reason === "stalled") return t.fermo;
  return t.vuoto;
}

function Forbice({ dati }: { dati: RainModelsResponse }): JSX.Element | null {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const modelli = dati.modelli;
  // Un modello chiesto e non arrivato si dice (#859): sparire in silenzio
  // faceva sembrare la forbice più stretta di quanto si sa.
  const mancanti = (dati.requested ?? []).filter((m) => !m.available);
  if (modelli.length < 2 && mancanti.length === 0) return null;
  const max = Math.max(...modelli.map((m) => m.mm), 1);
  const primo = modelli[0];
  const ultimo = modelli[modelli.length - 1];
  const rapporto = primo && ultimo && primo.mm > 0.5 ? ultimo.mm / primo.mm : null;
  const conDwd = modelli.some((m) => m.id.startsWith("dwd_") || m.id.startsWith("icon"));
  return (
    <div className="cn-blocco">
      <span className="eyebrow">{t.modelliMeteo}</span>
      <ul className="cn-forbice">
        {modelli.map((m) => (
          <li key={m.id}>
            <span className="cn-modello">{m.nome}</span>
            <span className="cn-barra" aria-hidden>
              <span style={{ width: `${(m.mm / max) * 100}%` }} />
            </span>
            <span className="mono">{m.mm.toFixed(0)} mm</span>
          </li>
        ))}
        {mancanti.map((m) => (
          <li key={m.id}>
            <span className="cn-modello">{m.nome}</span>
            <span className="cn-assente" title={motivo(t, m, dati.hours)}>
              {t.nonDisponibile}
            </span>
          </li>
        ))}
      </ul>
      {modelli.length >= 2 && primo && ultimo ? (
        <p className="cn-nota">
          {rapporto !== null && rapporto >= 2
            ? t.discordi(primo.mm.toFixed(0), ultimo.mm.toFixed(0))
            : t.concordi(primo.mm.toFixed(0), ultimo.mm.toFixed(0))}{" "}
          {t.riferimento}
        </p>
      ) : null}
      {mancanti.length > 0 ? (
        <p className="cn-nota">
          {mancanti.map((m) => `${m.nome}: ${motivo(t, m, dati.hours)}`).join(" · ")}
        </p>
      ) : null}
      <p className="cn-nota">{meteoEcmwf(undefined, lingua)}</p>
      {conDwd ? <p className="cn-nota">{meteoDwd(lingua)}</p> : null}
    </div>
  );
}

/** Il blocco in fondo all'ispettore della cella. */
export default function ComeNasce({
  cellId,
  hazard,
}: {
  cellId: string;
  hazard: HazardType;
}): JSX.Element {
  const t = useTesti(T);
  const provenienza = useProvenienza();
  const aoiId = cellId.split("|")[0] ?? "";
  const [modelli, setModelli] = useState<RainModelsResponse | null>(null);
  const conPioggia = hazard !== "wildfire";

  useEffect(() => {
    setModelli(null);
    if (config.demo || !conPioggia) return;
    const ctrl = new AbortController();
    defaultApiClient
      .getCellRainModels(cellId, ctrl.signal)
      .then(setModelli)
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [cellId, conPioggia]);


  return (
    <section className="come-nasce" aria-label={t.titolo}>
      <span className="eyebrow">{t.titolo}</span>
      <dl className="cn-chi">
        <dt>{t.numero}</dt>
        <dd>{t.numeroDd}</dd>
        <dt>{t.meteo}</dt>
        <dd>
          {t.meteoDd}
          {provenienza && provenienza.meteo_modello !== "best_match"
            ? ` (${provenienza.meteo_modello})`
            : t.meteoScelto}
          {meteoUsato(t, provenienza, aoiId, hazard)}
        </dd>
        <dt>{t.ml}</dt>
        <dd>{provenienza?.sfidante_ml_attivo ? t.mlAttivo : t.mlSpento}</dd>
        <dt>AI</dt>
        <dd>
          {t.aiDd} <a href={`#/regioni/${aoiId}`}>{t.aiLink}</a>
        </dd>
      </dl>
      {modelli ? <Forbice dati={modelli} /> : null}
      {config.demo && conPioggia ? <RigaSoloInstallata testo={t.modelliDemo} /> : null}
    </section>
  );
}
