// Il catalogo dei livelli della mappa (#844): ogni cosa che la mappa sa
// disegnare o che entra nel punteggio, con fonte, licenza, cadenza, copertura
// e freschezza.
//
// Non è un secondo registro: i livelli di contesto sono quelli di
// `OVERLAYS`, i dati statici quelli di `config/dati.yaml` letti
// dall'API, il rilievo quello di `rilievo.ts`. Qui si mettono in fila e si
// dice lo stato di ciascuno. Un dato che non c'è è «non caricato», in grigio
// e a parole: mai una riga vuota, che si leggerebbe come «niente da segnalare».

import type {
  HazardLayerFreshness,
  HazardType,
  LayersCoverageResponse,
  SourceHealth,
  StaticLayerCoverage,
} from "../types";
import { copernicusModificato } from "./attribuzioni";
import { NOMI_PERICOLO } from "./hazard";
import { testi, type Lingua } from "./i18n";
import { OVERLAYS, overlayDisponibile, schedaOverlay, testoOverlay, type Overlay } from "./overlays";

export type GruppoCatalogo = "rischio" | "previsione" | "predisposizione" | "contesto" | "rilievo";

export const GRUPPI_CATALOGO: readonly GruppoCatalogo[] = [
  "rischio",
  "previsione",
  "predisposizione",
  "contesto",
  "rilievo",
];

/** `ignoto`: la copertura di questo livello non si conta (o non si è potuta
 *  leggere). Non è «caricato», e non è «non caricato». */
export type StatoLivello = "caricato" | "parziale" | "non_caricato" | "ignoto";

/** Come il livello si accende sulla mappa. `null`: entra nel punteggio ma
 *  non ha un disegno proprio. */
export type AzioneLivello =
  | { tipo: "overlay"; id: string }
  | { tipo: "pericolo"; hazard: HazardType; orizzonte: number }
  | { tipo: "rilievo" }
  | null;

export interface VoceCatalogo {
  id: string;
  gruppo: GruppoCatalogo;
  nome: string;
  descrizione?: string;
  fonte: string;
  licenza?: string;
  attribuzione?: string;
  url?: string;
  cadenza: string;
  /** Se il dato entra nel calcolo del punteggio, o si guarda e basta. */
  nelPunteggio: boolean;
  stato: StatoLivello;
  /** La copertura, già a parole: «182.300 celle su 312.550». */
  copertura?: string;
  /** ISO, l'ultimo aggiornamento noto; `null` = mai, `undefined` = non si sa. */
  aggiornatoIl?: string | null;
  /** Più vecchio della sua cadenza: lo si dice invece di tacerlo. */
  vecchio?: boolean;
  /** Unità, risoluzione e CRS di un livello di contesto, «—» dove non si sa. */
  scheda?: { unita: string; risoluzione: string; crs: string };
  azione: AzioneLivello;
  pericoli: readonly HazardType[];
}

/** Il primo orizzonte della previsione: è quello che il catalogo accende. */
const ORIZZONTE_PREVISIONE = 24;

/** Oltre queste ore un dato è «vecchio»: tre giri del rischio orario, due
 *  delle quattro corse previsionali al giorno. */
const ORE_VECCHIO = { rischio: 3, previsione: 12 } as const;

/** Le fonti della pagina «Salute» che dicono l'ultimo aggiornamento di un
 *  livello di contesto. */
const SALUTE_DI: Readonly<Record<string, string>> = {
  temporali: "dpc",
  rarita: "dpc",
  bruciate: "effis",
};

const T = testi(
  {
    rischio: (p: string) => `Rischio ${p.toLowerCase()} (adesso)`,
    previsione: (p: string) => `Previsione ${p.toLowerCase()} (+${ORIZZONTE_PREVISIONE} h)`,
    motore: "Limen, motore deterministico V1",
    licenzaLimen: "CC BY 4.0",
    cadenzaRischio: "ogni ora",
    cadenzaPrevisione: "alle 02, 08, 14 e 20 UTC",
    cadenzaStatica: "statico: cambia quando si ricarica la fonte",
    celle: (n: string, tot: string) => `${n} celle su ${tot}`,
    misurate: (n: string, tot: string, nm: string) =>
      `${n} celle misurate su ${tot} · ${nm} non misurate`,
    righe: (n: string) => `${n} righe`,
    flag: (n: string) => `${n} celle segnate`,
    regioniSenza: (n: number) => ` · ${n} ${n === 1 ? "regione" : "regioni"} senza`,
    rilievo: "Rilievo (terreno ombreggiato)",
    fonteRilievo: "DTM nazionale, tile terrain-RGB di `limen dem-tiles`",
    cadenzaRilievo: "statico: si rigenera con `limen dem-tiles`",
    descrRilievo: "Solo per vedere il terreno sotto il rischio: non entra nel punteggio.",
  },
  {
    rischio: (p: string) => `${p} risk (now)`,
    previsione: (p: string) => `${p} forecast (+${ORIZZONTE_PREVISIONE} h)`,
    motore: "Limen, deterministic V1 engine",
    licenzaLimen: "CC BY 4.0",
    cadenzaRischio: "hourly",
    cadenzaPrevisione: "at 02, 08, 14 and 20 UTC",
    cadenzaStatica: "static: changes when the source is reloaded",
    celle: (n: string, tot: string) => `${n} cells out of ${tot}`,
    misurate: (n: string, tot: string, nm: string) =>
      `${n} cells measured out of ${tot} · ${nm} not measured`,
    righe: (n: string) => `${n} rows`,
    flag: (n: string) => `${n} cells flagged`,
    regioniSenza: (n: number) => ` · ${n} ${n === 1 ? "region" : "regions"} without it`,
    rilievo: "Relief (shaded terrain)",
    fonteRilievo: "National DTM, terrain-RGB tiles from `limen dem-tiles`",
    cadenzaRilievo: "static: rebuilt with `limen dem-tiles`",
    descrRilievo: "Only to see the terrain under the risk: it does not feed the score.",
  },
);

function numero(n: number, lingua: Lingua): string {
  return n.toLocaleString(lingua === "it" ? "it-IT" : "en-GB");
}

function oreFa(iso: string, ora: Date): number {
  return (ora.getTime() - new Date(iso).getTime()) / 3_600_000;
}

/** Lo stato di un dato statico dalla sua copertura. */
export function statoStatico(s: StaticLayerCoverage): StatoLivello {
  if (s.loaded === null) return "ignoto";
  if (s.loaded === 0) return "non_caricato";
  return s.regions_missing ? "parziale" : "caricato";
}

function coperturaStatica(
  s: StaticLayerCoverage,
  totale: number | null,
  lingua: Lingua,
): string | undefined {
  if (s.loaded === null) return undefined;
  const t = T[lingua];
  const base =
    s.counted === "rows"
      ? t.righe(numero(s.loaded, lingua))
      : s.counted === "flags"
        ? t.flag(numero(s.loaded, lingua))
        : totale !== null
          ? t.celle(numero(s.loaded, lingua), numero(totale, lingua))
          : t.righe(numero(s.loaded, lingua));
  return base + (s.regions_missing ? t.regioniSenza(s.regions_missing) : "");
}

function vocePericolo(
  gruppo: "rischio" | "previsione",
  hazard: HazardType,
  f: HazardLayerFreshness | undefined,
  totale: number | null,
  lingua: Lingua,
  ora: Date,
): VoceCatalogo {
  const t = T[lingua];
  const nome = NOMI_PERICOLO[lingua][hazard];
  const quando = gruppo === "rischio" ? f?.last_assessed_at : f?.last_forecast_at;
  const valutate = f?.assessed_cells ?? 0;
  const misurate = valutate - (f?.unmeasured_cells ?? 0);
  let stato: StatoLivello;
  if (!f) stato = "ignoto";
  else if (!quando) stato = "non_caricato";
  else if (gruppo === "rischio" && (f.unmeasured_cells > 0 || (totale !== null && valutate < totale)))
    stato = "parziale";
  else stato = "caricato";
  return {
    id: `${gruppo}-${hazard}`,
    gruppo,
    nome: gruppo === "rischio" ? t.rischio(nome) : t.previsione(nome),
    fonte: t.motore,
    licenza: t.licenzaLimen,
    attribuzione: hazard === "flood" ? copernicusModificato(ora.getFullYear(), lingua) : undefined,
    cadenza: gruppo === "rischio" ? t.cadenzaRischio : t.cadenzaPrevisione,
    nelPunteggio: true,
    stato,
    copertura:
      gruppo === "rischio" && f && valutate > 0
        ? t.misurate(
            numero(misurate, lingua),
            numero(totale ?? valutate, lingua),
            numero(f.unmeasured_cells, lingua),
          )
        : undefined,
    aggiornatoIl: f ? (quando ?? null) : undefined,
    vecchio: quando ? oreFa(quando, ora) > ORE_VECCHIO[gruppo] : false,
    azione: {
      tipo: "pericolo",
      hazard,
      orizzonte: gruppo === "rischio" ? 0 : ORIZZONTE_PREVISIONE,
    },
    pericoli: [hazard],
  };
}

function voceOverlay(
  o: Overlay,
  statici: ReadonlyMap<string, StaticLayerCoverage>,
  totale: number | null,
  salute: readonly SourceHealth[],
  lingua: Lingua,
): VoceCatalogo {
  const testo = testoOverlay(o, lingua);
  const dato = o.dato ? statici.get(o.dato) : undefined;
  const fonteSalute = SALUTE_DI[o.id];
  const ultimo = fonteSalute ? salute.find((s) => s.id === fonteSalute) : undefined;
  const pericoli = (["landslide", "flood", "wildfire"] as const).filter((h) => h === o.gruppo);
  return {
    id: `overlay-${o.id}`,
    gruppo: "contesto",
    nome: testo.label,
    fonte: testo.fonte,
    licenza: dato?.licence,
    attribuzione: dato?.attribution ?? undefined,
    url: dato?.url ?? undefined,
    cadenza: o.cadenza[lingua],
    nelPunteggio: false,
    stato: !overlayDisponibile(o) ? "non_caricato" : dato ? statoStatico(dato) : "ignoto",
    copertura: dato ? coperturaStatica(dato, totale, lingua) : undefined,
    aggiornatoIl: ultimo ? ultimo.last_ok : undefined,
    scheda: schedaOverlay(o, lingua),
    azione: overlayDisponibile(o) ? { tipo: "overlay", id: o.id } : null,
    pericoli,
  };
}

export interface InputCatalogo {
  copertura: LayersCoverageResponse | null;
  salute: readonly SourceHealth[];
  pericoli: readonly HazardType[];
  /** Perché il rilievo non si può accendere, o `null` se si può. */
  motivoSenzaRilievo: string | null;
  lingua: Lingua;
  ora?: Date;
}

/** Tutte le voci del catalogo, nell'ordine dei gruppi. */
export function costruisciCatalogo(input: InputCatalogo): VoceCatalogo[] {
  const { copertura, salute, pericoli, lingua } = input;
  const ora = input.ora ?? new Date();
  const t = T[lingua];
  const totale = copertura?.total_cells ?? null;
  const freschezza = new Map((copertura?.hazards ?? []).map((h) => [h.hazard, h]));
  const statici = new Map((copertura?.static ?? []).map((s) => [s.id, s]));
  // Un dato statico che ha già un livello di contesto si accende da lì.
  const overlayDi = new Map(
    OVERLAYS.filter((o) => o.dato && overlayDisponibile(o)).map((o) => [o.dato!, o.id]),
  );
  // Copertura illeggibile: il pericolo resta «non so», non «mai valutato».
  const fr = (h: HazardType): HazardLayerFreshness | undefined =>
    copertura ? (freschezza.get(h) ?? { hazard: h, assessed_cells: 0, unmeasured_cells: 0, last_assessed_at: null, last_forecast_at: null }) : undefined;

  const voci: VoceCatalogo[] = [
    ...pericoli.map((h) => vocePericolo("rischio", h, fr(h), totale, lingua, ora)),
    ...pericoli.map((h) => vocePericolo("previsione", h, fr(h), totale, lingua, ora)),
    ...(copertura?.static ?? []).map((s): VoceCatalogo => {
      const ov = overlayDi.get(s.id);
      return {
        id: `statico-${s.id}`,
        gruppo: "predisposizione",
        nome: s.name,
        descrizione: s.purpose,
        fonte: s.source,
        licenza: s.licence,
        attribuzione: s.attribution ?? undefined,
        url: s.url ?? undefined,
        cadenza: t.cadenzaStatica,
        // «avanzato» serve al modello in ombra o ai backtest, non alla mappa.
        nelPunteggio: s.level !== "avanzato",
        stato: statoStatico(s),
        copertura: coperturaStatica(s, totale, lingua),
        azione: ov ? { tipo: "overlay", id: ov } : null,
        pericoli: s.hazards,
      };
    }),
    ...OVERLAYS.map((o) => voceOverlay(o, statici, totale, salute, lingua)),
    {
      id: "rilievo",
      gruppo: "rilievo",
      nome: t.rilievo,
      descrizione: input.motivoSenzaRilievo ?? t.descrRilievo,
      fonte: t.fonteRilievo,
      cadenza: t.cadenzaRilievo,
      nelPunteggio: false,
      stato: input.motivoSenzaRilievo ? "non_caricato" : "caricato",
      azione: input.motivoSenzaRilievo ? null : { tipo: "rilievo" },
      pericoli: [],
    },
  ];
  return voci;
}

/** Le voci che rispondono a una ricerca: nome, fonte, licenza, descrizione. */
export function filtraCatalogo(voci: readonly VoceCatalogo[], cerca: string): VoceCatalogo[] {
  const q = cerca.trim().toLowerCase();
  if (!q) return [...voci];
  return voci.filter((v) =>
    [v.nome, v.fonte, v.licenza, v.descrizione]
      .filter(Boolean)
      .some((x) => x!.toLowerCase().includes(q)),
  );
}
