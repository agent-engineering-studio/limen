// Lo stato della mappa condiviso (#317): pericolo, orizzonte, soglia,
// selezione, livelli di contesto, area inquadrata e vista.
//
// Un contesto e non props: una seconda vista (il rilievo, o una scena 3D)
// deve leggere lo **stesso** stato, o cambiando pericolo in 3D si torna in
// 2D su un altro pericolo. Lo stato fa il giro dell'URL
// (`#/mappa?vista=…&hazard=…&h=…`), così un link condiviso apre la stessa
// vista.
//
// Il pericolo non sta nel reducer: lo tiene `HazardProvider`, che lo risolve
// da `/api/hazards` e che una dozzina di pannelli legge già. Qui lo si
// espone accanto al resto, e lo si legge e scrive nell'URL.

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useState,
  type JSX,
  type ReactNode,
} from "react";

import { ORIZZONTI } from "../components/Timeline";
import type { CellSelection, ComuneGeometry, HazardType, HazardView, RiskLevel } from "../types";
import { config } from "./env";
import { useHazard } from "./hazard";
import { cellaDaHash } from "./link-cella";
import { parseCompare, serializeCompare, type CompareState } from "./map-compare";
import { OVERLAYS } from "./overlays";
import { ESAGERAZIONE_RILIEVO, ESAGERAZIONI } from "./rilievo";

export type Vista = "2d" | "rilievo" | "3d";
const VISTE: readonly Vista[] = ["2d", "rilievo", "3d"];
const PERICOLI: readonly HazardView[] = ["multi", "landslide", "flood", "wildfire"];

/** L'area inquadrata. Il bbox non va nell'URL: centro e zoom bastano a
 *  riaprire la stessa vista, e il bbox dipende dalla finestra di chi apre. */
export interface Area {
  lon: number;
  lat: number;
  zoom: number;
}

/** Ciò che la tile della previsione dice della cella cliccata. */
export interface CellaPrevista {
  orizzonte: number;
  score: number;
  level: RiskLevel;
  hazard: string;
  target: string | null;
}

export type CellaScelta = CellSelection & { previsto?: CellaPrevista };

export interface StatoMappa {
  vista: Vista;
  /** Esagerazione verticale del rilievo: 1 è il terreno vero. */
  esagerazione: number;
  /** Ore nel futuro: 0 è adesso, 24/48/72 la previsione per cella. */
  orizzonte: number;
  soloSoglia: boolean;
  overlayAttivi: ReadonlySet<string>;
  /** Opacità per livello di contesto, in percento: solo quelle sotto il 100. */
  opacitaOverlay: ReadonlyMap<string, number>;
  cella: CellaScelta | null;
  comune: ComuneGeometry | null;
  /** `null` è la vista di partenza della mappa. */
  area: Area | null;
  /** Il pannello dei comuni aperto o chiuso; `null` è il default del
   *  dispositivo (aperto sul desktop, chiuso sul telefono). */
  panel: boolean | null;
  /** Le due mappe affiancate (#848), o `null` per la mappa sola. */
  confronta: CompareState | null;
}

/** Fino a questa larghezza il pannello dei comuni parte chiuso. */
export const MOBILE_PANEL_QUERY = "(max-width: 768px)";

/** Il default del pannello per la finestra di adesso. */
export function panelOpenByDefault(): boolean {
  return !window.matchMedia(MOBILE_PANEL_QUERY).matches;
}

export const STATO_INIZIALE: StatoMappa = {
  vista: "2d",
  esagerazione: ESAGERAZIONE_RILIEVO,
  orizzonte: 0,
  // Acceso di default, come nel design: con un quarto d'Italia in classe
  // bassa la mappa era una coperta, e si cercava il moderato sotto di essa.
  // Il sito pubblico mostra tutte le celle: in un giorno calmo la mappa delle
  // sole aree sopra soglia è vuota, e sembra rotta.
  soloSoglia: !config.demo,
  overlayAttivi: new Set(),
  opacitaOverlay: new Map(),
  cella: null,
  comune: null,
  area: null,
  panel: null,
  confronta: null,
};

/** Ciò che un link dice dello stato. Un campo assente non dice niente. */
export interface StatoDaLink {
  vista?: Vista;
  esagerazione?: number;
  pericolo?: HazardView;
  orizzonte?: number;
  soloSoglia?: boolean;
  overlayAttivi?: ReadonlySet<string>;
  opacitaOverlay?: ReadonlyMap<string, number>;
  panel?: boolean;
  confronta?: CompareState;
  area: Area | null;
}

/** Le rotte che mostrano la mappa. `#/italia` è un vecchio deep-link. */
export function rottaMappa(hash: string): boolean {
  const rotta = hash.split("?")[0] ?? "";
  return rotta === "#/dashboard" || rotta === "#/mappa" || rotta === "#/italia";
}

export function statoDaHash(hash: string): StatoDaLink {
  const p = new URLSearchParams(hash.split("?")[1] ?? "");
  const out: StatoDaLink = { area: null };
  const vista = p.get("vista");
  if (VISTE.includes(vista as Vista)) out.vista = vista as Vista;
  const esag = Number(p.get("esag") ?? "");
  if (p.get("esag") && ESAGERAZIONI.includes(esag)) out.esagerazione = esag;
  const pericolo = p.get("hazard");
  if (PERICOLI.includes(pericolo as HazardView)) out.pericolo = pericolo as HazardView;
  const h = Number(p.get("h") ?? "");
  if (p.get("h") && (ORIZZONTI as readonly number[]).includes(h)) out.orizzonte = h;
  const soglia = p.get("soglia");
  if (soglia === "0" || soglia === "1") out.soloSoglia = soglia === "1";
  const livelli = p.get("livelli");
  if (livelli !== null) {
    const noti = new Set(OVERLAYS.map((o) => o.id));
    out.overlayAttivi = new Set(livelli.split(",").filter((id) => noti.has(id)));
  }
  const opacita = p.get("opacita");
  if (opacita !== null) {
    const noti = new Set(OVERLAYS.map((o) => o.id));
    out.opacitaOverlay = new Map(
      opacita
        .split(",")
        .map((c) => c.split(":"))
        .map(([id, v]) => [id ?? "", Number(v ?? "")] as const)
        .filter(([id, v]) => noti.has(id) && Number.isInteger(v) && v >= 0 && v < 100),
    );
  }
  const panel = p.get("panel");
  if (panel === "0" || panel === "1") out.panel = panel === "1";
  const confronta = parseCompare(p.get("confronta"));
  if (confronta) out.confronta = confronta;
  const [lon, lat] = (p.get("centro") ?? "").split(",").map(Number);
  const zoom = Number(p.get("z") ?? "");
  // MapLibre lancia su una latitudine fuori scala, e al primo caricamento
  // un link sbagliato smonterebbe l'app invece di aprire la vista di default.
  const valida =
    [lon, lat, zoom].every(Number.isFinite) &&
    Math.abs(lat as number) <= 90 &&
    Math.abs(lon as number) <= 180 &&
    zoom >= 0 &&
    zoom <= 24;
  if (p.get("centro") && p.get("z") && valida) {
    out.area = { lon: lon as number, lat: lat as number, zoom };
  }
  return out;
}

const CHIAVI = ["vista", "esag", "hazard", "h", "soglia", "livelli", "opacita", "panel", "confronta", "centro", "z"];

/** L'hash con lo stato dentro. Solo i campi lontani dal default, così la
 *  mappa di chi non tocca niente resta `#/dashboard`; gli altri parametri
 *  (`cella`, `lang`) restano dove sono. */
export function hashDaStato(hash: string, stato: StatoMappa, pericolo: HazardView): string {
  const [rotta = "", query = ""] = hash.split("?");
  const p = new URLSearchParams(query);
  for (const k of CHIAVI) p.delete(k);
  if (stato.vista !== STATO_INIZIALE.vista) p.set("vista", stato.vista);
  if (stato.esagerazione !== STATO_INIZIALE.esagerazione) p.set("esag", String(stato.esagerazione));
  if (pericolo !== "multi") p.set("hazard", pericolo);
  if (stato.orizzonte !== 0) p.set("h", String(stato.orizzonte));
  if (stato.soloSoglia !== STATO_INIZIALE.soloSoglia) p.set("soglia", stato.soloSoglia ? "1" : "0");
  if (stato.overlayAttivi.size > 0) {
    p.set("livelli", OVERLAYS.filter((o) => stato.overlayAttivi.has(o.id)).map((o) => o.id).join(","));
  }
  if (stato.opacitaOverlay.size > 0) {
    p.set(
      "opacita",
      OVERLAYS.filter((o) => stato.opacitaOverlay.has(o.id))
        .map((o) => `${o.id}:${stato.opacitaOverlay.get(o.id)}`)
        .join(","),
    );
  }
  if (stato.panel !== null) p.set("panel", stato.panel ? "1" : "0");
  if (stato.confronta) p.set("confronta", serializeCompare(stato.confronta));
  if (stato.area) {
    p.set("centro", `${stato.area.lon.toFixed(4)},${stato.area.lat.toFixed(4)}`);
    p.set("z", stato.area.zoom.toFixed(2));
  }
  // Virgola e due punti sono leciti in un frammento: `%2C` e `%3A` renderebbero
  // il link illeggibile. Lo stesso per `@`, `|` e `+` del confronto
  // (`landslide@now|flood@+24`), e solo lì: altrove un `+` letto torna
  // spazio, e soltanto `parseCompare` lo sa.
  const q = p
    .toString()
    .replace(/%2C/gi, ",")
    .replace(/%3A/gi, ":")
    .replace(/(^|&)confronta=[^&]*/, (m) =>
      m.replace(/%40/gi, "@").replace(/%7C/gi, "|").replace(/%2B/gi, "+"),
    );
  return q ? `${rotta}?${q}` : rotta;
}

type Azione =
  | { tipo: "vista"; vista: Vista }
  | { tipo: "esagerazione"; valore: number }
  | { tipo: "orizzonte"; orizzonte: number }
  | { tipo: "soloSoglia"; valore: boolean }
  | { tipo: "overlay"; id: string }
  | { tipo: "opacita"; id: string; valore: number }
  | { tipo: "cella"; cella: CellaScelta | null }
  | { tipo: "clic"; cellId: string; lngLat?: { lng: number; lat: number }; proprieta?: Record<string, unknown> }
  | { tipo: "comune"; comune: ComuneGeometry | null }
  | { tipo: "area"; area: Area | null }
  | { tipo: "panel"; valore: boolean | null }
  | { tipo: "confronta"; valore: CompareState | null }
  | { tipo: "link"; link: StatoDaLink };

export function riduci(stato: StatoMappa, a: Azione): StatoMappa {
  switch (a.tipo) {
    case "vista":
      return { ...stato, vista: a.vista };
    case "esagerazione":
      return { ...stato, esagerazione: a.valore };
    case "orizzonte":
      return { ...stato, orizzonte: a.orizzonte };
    case "soloSoglia":
      return { ...stato, soloSoglia: a.valore };
    case "overlay": {
      const dopo = new Set(stato.overlayAttivi);
      if (dopo.has(a.id)) dopo.delete(a.id);
      else dopo.add(a.id);
      return { ...stato, overlayAttivi: dopo };
    }
    case "opacita": {
      const dopo = new Map(stato.opacitaOverlay);
      // Il 100 è il livello com'è disegnato: non si scrive, né nello stato né nel link.
      if (a.valore >= 100) dopo.delete(a.id);
      else dopo.set(a.id, Math.max(0, Math.round(a.valore)));
      return { ...stato, opacitaOverlay: dopo };
    }
    case "cella":
      return { ...stato, cella: a.cella };
    case "clic": {
      // Il punto cliccato, non il centro della cella: l'ispettore si apre lì
      // accanto, dove l'occhio già sta.
      const p = a.proprieta;
      const previsto: CellaPrevista | undefined =
        stato.orizzonte > 0 && p && typeof p["risk_score"] === "number"
          ? {
              orizzonte: stato.orizzonte,
              score: p["risk_score"],
              level: p["risk_level"] as RiskLevel,
              hazard: String(p["worst_hazard"] ?? ""),
              target: typeof p["target_at"] === "string" ? p["target_at"] : null,
            }
          : undefined;
      return {
        ...stato,
        cella: { cellId: a.cellId, lon: a.lngLat?.lng ?? null, lat: a.lngLat?.lat ?? null, previsto },
      };
    }
    case "comune":
      return { ...stato, comune: a.comune };
    case "area":
      return { ...stato, area: a.area };
    case "panel":
      return { ...stato, panel: a.valore };
    case "confronta":
      return { ...stato, confronta: a.valore };
    case "link": {
      // Un campo che il link non nomina resta com'è: tornando dalla guida a
      // `#/dashboard` pericolo e orizzonte erano quelli lasciati, e devono
      // restarlo. L'area no: la mappa riparte dalla vista del link, o da
      // quella di default.
      const l = a.link;
      return {
        ...stato,
        vista: l.vista ?? stato.vista,
        esagerazione: l.esagerazione ?? stato.esagerazione,
        orizzonte: l.orizzonte ?? stato.orizzonte,
        soloSoglia: l.soloSoglia ?? stato.soloSoglia,
        overlayAttivi: l.overlayAttivi ?? stato.overlayAttivi,
        opacitaOverlay: l.opacitaOverlay ?? stato.opacitaOverlay,
        panel: l.panel ?? stato.panel,
        confronta: l.confronta ?? stato.confronta,
        area: l.area,
      };
    }
  }
}

/** Ciò che l'ultimo hash diceva di un posto: la cella di un link diretto e
 *  l'area inquadrata. Cambia solo a un `hashchange`, non a ogni movimento. */
export interface LinkPosto {
  cella: ReturnType<typeof cellaDaHash>;
  area: Area | null;
  /** Il pericolo nominato dal link, per aprire la scheda su quello. */
  pericolo?: HazardType;
}

function linkDaHash(hash: string): LinkPosto {
  const stato = rottaMappa(hash) ? statoDaHash(hash) : null;
  return {
    cella: cellaDaHash(hash),
    area: stato?.area ?? null,
    pericolo: stato?.pericolo === "multi" ? undefined : stato?.pericolo,
  };
}

export interface MapStateValue extends StatoMappa {
  pericolo: HazardView;
  link: LinkPosto;
  /** Alla prima apertura la mappa va sulla posizione del browser, a meno
   *  che un link non abbia già un posto da mostrare. */
  geolocalizza: boolean;
  impostaVista: (v: Vista) => void;
  impostaEsagerazione: (x: number) => void;
  impostaPericolo: (v: HazardView) => void;
  impostaOrizzonte: (h: number) => void;
  impostaSoloSoglia: (v: boolean) => void;
  commutaOverlay: (id: string) => void;
  impostaOpacita: (id: string, valore: number) => void;
  selezionaCella: (c: CellaScelta | null) => void;
  cliccaCella: (
    cellId: string,
    lngLat?: { lng: number; lat: number },
    proprieta?: Record<string, unknown>,
  ) => void;
  evidenziaComune: (c: ComuneGeometry | null) => void;
  impostaArea: (a: Area | null) => void;
  impostaConfronta: (c: CompareState | null) => void;
  /** Il pannello dei comuni com'è adesso, default del dispositivo compreso. */
  panelOpen: boolean;
  setPanelOpen: (open: boolean) => void;
}

const MapStateContext = createContext<MapStateValue | null>(null);

function statoIniziale(): StatoMappa {
  const hash = window.location.hash;
  return rottaMappa(hash) ? riduci(STATO_INIZIALE, { tipo: "link", link: statoDaHash(hash) }) : STATO_INIZIALE;
}

/** Il pericolo di un link, per aprire `HazardProvider` già su quello. */
export function pericoloDaHash(hash: string): HazardView | undefined {
  return rottaMappa(hash) ? statoDaHash(hash).pericolo : undefined;
}

export function MapStateProvider({ children }: { children: ReactNode }): JSX.Element {
  const { view, select, available } = useHazard();
  const [stato, dispatch] = useReducer(riduci, undefined, statoIniziale);
  const [link, setLink] = useState<LinkPosto>(() => linkDaHash(window.location.hash));
  // Un hash che riporta sulla mappa va riscritto anche se lo stato non
  // cambia: il link della testata è `#/dashboard`, senza parametri.
  const [arrivi, setArrivi] = useState(0);
  // Il pericolo di un link arrivato a mappa aperta. Si applica solo se il
  // deployment lo offre, come per il link d'apertura (`HazardProvider`):
  // altrimenti mappa e pannelli chiederebbero dati che non esistono, e con
  // un pericolo solo non ci sarebbe nemmeno il selettore per tornare indietro.
  const [pericoloChiesto, setPericoloChiesto] = useState<HazardView | null>(null);
  const [panelDefault, setPanelDefault] = useState(panelOpenByDefault);

  useEffect(() => {
    const mq = window.matchMedia(MOBILE_PANEL_QUERY);
    const onChange = (): void => setPanelDefault(!mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const onHash = (): void => {
      const hash = window.location.hash;
      setLink(linkDaHash(hash));
      if (!rottaMappa(hash)) return;
      const l = statoDaHash(hash);
      dispatch({ tipo: "link", link: l });
      if (l.pericolo) setPericoloChiesto(l.pericolo);
      setArrivi((n) => n + 1);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    // Finché `/api/hazards` non risponde non si sa cosa c'è: si aspetta.
    if (!pericoloChiesto || available.length === 0) return;
    setPericoloChiesto(null);
    if (pericoloChiesto === view) return;
    const offerto =
      pericoloChiesto === "multi"
        ? available.length >= 2
        : available.some((h) => h.hazard === pericoloChiesto);
    if (offerto) select(pericoloChiesto);
  }, [pericoloChiesto, available, view, select]);

  useEffect(() => {
    const hash = window.location.hash;
    if (!rottaMappa(hash)) return;
    const nuovo = hashDaStato(hash, stato, view);
    // `replaceState` e non `location.hash`: niente `hashchange`, niente voce
    // nella cronologia a ogni trascinamento della mappa.
    if (nuovo !== hash) window.history.replaceState(window.history.state, "", nuovo);
  }, [stato, view, arrivi]);

  const azioni = useMemo(
    () => ({
      impostaVista: (vista: Vista) => dispatch({ tipo: "vista", vista }),
      impostaEsagerazione: (valore: number) => dispatch({ tipo: "esagerazione", valore }),
      impostaOrizzonte: (orizzonte: number) => dispatch({ tipo: "orizzonte", orizzonte }),
      impostaSoloSoglia: (valore: boolean) => dispatch({ tipo: "soloSoglia", valore }),
      commutaOverlay: (id: string) => dispatch({ tipo: "overlay", id }),
      impostaOpacita: (id: string, valore: number) => dispatch({ tipo: "opacita", id, valore }),
      selezionaCella: (cella: CellaScelta | null) => dispatch({ tipo: "cella", cella }),
      cliccaCella: (
        cellId: string,
        lngLat?: { lng: number; lat: number },
        proprieta?: Record<string, unknown>,
      ) => dispatch({ tipo: "clic", cellId, lngLat, proprieta }),
      evidenziaComune: (comune: ComuneGeometry | null) => dispatch({ tipo: "comune", comune }),
      impostaArea: (area: Area | null) => dispatch({ tipo: "area", area }),
      impostaConfronta: (valore: CompareState | null) => dispatch({ tipo: "confronta", valore }),
    }),
    [],
  );
  // Una scelta uguale al default del dispositivo non si scrive nel link:
  // chi lo apre su un altro schermo ritrova il default del suo.
  const setPanelOpen = useCallback(
    (open: boolean) => dispatch({ tipo: "panel", valore: open === panelDefault ? null : open }),
    [panelDefault],
  );
  const value = useMemo(
    () => ({
      ...stato,
      ...azioni,
      pericolo: view,
      impostaPericolo: select,
      link,
      geolocalizza: !link.cella && !link.area,
      panelOpen: stato.panel ?? panelDefault,
      setPanelOpen,
    }),
    [stato, azioni, view, select, link, panelDefault, setPanelOpen],
  );
  return <MapStateContext.Provider value={value}>{children}</MapStateContext.Provider>;
}

export function useMapState(): MapStateValue {
  const ctx = useContext(MapStateContext);
  if (ctx === null) throw new Error("useMapState fuori da MapStateProvider");
  return ctx;
}

/** Per `RiskMap`, che i test montano anche senza provider: `null` lì, e le
 *  props fanno da sole come prima. */
export function useMapStateOpzionale(): MapStateValue | null {
  return useContext(MapStateContext);
}
