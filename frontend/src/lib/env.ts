// Lightweight env-var accessor. Vite exposes variables prefixed VITE_
// at build time via `import.meta.env`; we centralise defaults here so
// components don't reimplement fallback logic.

interface ViteEnv {
  readonly VITE_API_URL?: string;
  /** `1` = build statica che legge la fotografia dei dati (lib/demo.ts). */
  readonly VITE_DEMO?: string;
  readonly VITE_TILESERV_URL?: string;
  readonly VITE_ENABLE_TIMELINE?: string;
  readonly VITE_ENABLE_GRAPH?: string;
  readonly VITE_DEFAULT_LON?: string;
  readonly VITE_DEFAULT_LAT?: string;
  readonly VITE_DEFAULT_ZOOM?: string;
  /** URL of any PMTiles of the PAI landslide-hazard layer (e.g. built with
   * tippecanoe from the ISPRA mosaic). When unset the layer is not added. */
  readonly VITE_PAI_PMTILES_URL?: string;
  /** URL of the static `iffi_landslides.pmtiles`. Same opt-in semantics. */
  readonly VITE_IFFI_PMTILES_URL?: string;
  /** URL of the terrain-RGB `.pmtiles` produced by `limen dem-tiles` (#318).
   * When unset the «Rilievo» view is disabled, with the reason shown. */
  readonly VITE_DEM_PMTILES_URL?: string;
  /** GeoServer WMS endpoint for the ISPRA overlays (PAI, IFFI). */
  readonly VITE_GEOSERVER_WMS_URL?: string;
  readonly VITE_MAP_GLYPHS_URL?: string;
  /** Base URL of the published book (Zensical), for the contextual links. */
  readonly VITE_BOOK_URL?: string;
  /** Il sito pubblico, dove stanno le pagine che l'installazione non ha (#1066). */
  readonly VITE_PUBLIC_SITE_URL?: string;
}

const env: ViteEnv =
  typeof import.meta !== "undefined" && import.meta.env
    ? (import.meta.env as ViteEnv)
    : {};

export const num = (raw: string | undefined, fallback: number): number => {
  // Una variabile non impostata arriva da Docker come stringa **vuota**, e
  // `Number("")` vale 0, non NaN: con `VITE_DEFAULT_LON`/`_LAT` vuote la
  // mappa si apriva a 0°,0° — in mezzo all'Atlantico — invece che sull'area
  // configurata. Vuoto significa "non impostato", non "zero".
  if (raw === undefined || raw.trim() === "") return fallback;
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : fallback;
};

export const bool = (raw: string | undefined, fallback: boolean): boolean => {
  // Stessa ragione di `num`: vuoto e' "non impostato", e un default `true`
  // non deve diventare `false` solo perche' il compose passa la variabile.
  if (raw === undefined || raw.trim() === "") return fallback;
  return ["1", "true", "yes", "on"].includes(raw.toLowerCase());
};

/** Un percorso (`/`, `/tiles`) diventa un URL sull'origine della pagina.
 *
 *  Così la stessa build serve qualunque installazione, e più domini della
 *  stessa, senza chiamare l'API di un altro, che vorrebbe dire CORS e un
 *  dominio che non risponde quando l'altro cade. Assoluto
 *  comunque, e non relativo: MapLibre carica le tile in un worker, dove un
 *  URL relativo non si risolve. */
export const sullOrigine = (raw: string, origine?: string): string => {
  if (!raw.startsWith("/")) return raw;
  const base = origine ?? (typeof window !== "undefined" ? window.location.origin : "");
  return `${base}${raw}`.replace(/\/+$/, "");
};

// `||`: vuota da Docker vuol dire non impostata, come per i glifi sotto;
// "off" spegne anche la ricerca al percorso predefinito.
const rilievo: { url: string | undefined } = {
  url:
    env.VITE_DEM_PMTILES_URL && env.VITE_DEM_PMTILES_URL !== "off"
      ? env.VITE_DEM_PMTILES_URL
      : undefined,
};

/** L'URL delle tile del rilievo trovato a runtime (#318). */
export function impostaRilievo(url: string | undefined): void {
  rilievo.url = url;
}

/** Dove si apre la mappa senza un link: il sito pubblico sull'Italia intera
 *  (più a nord del centro: la testata copre le Alpi), l'installazione sulle
 *  regioni pilota. */
export const vistaIniziale = (
  demo: boolean,
  larghezza: number,
): { lon: number; lat: number; zoom: number } =>
  demo
    ? { lon: 12.6, lat: 42.7, zoom: larghezza < 700 ? 4.5 : 5.2 }
    : { lon: 16.6, lat: 40.5, zoom: 7 };

const vista = vistaIniziale(
  bool(env.VITE_DEMO, false),
  typeof window === "undefined" ? 1280 : window.innerWidth,
);

export const config = {
  demo: bool(env.VITE_DEMO, false),
  apiUrl: sullOrigine(env.VITE_API_URL ?? "http://localhost:8080"),
  tileservUrl: sullOrigine(env.VITE_TILESERV_URL ?? "http://localhost:7800"),
  enableGraph: bool(env.VITE_ENABLE_GRAPH, false),
  defaultLon: num(env.VITE_DEFAULT_LON, vista.lon),
  defaultLat: num(env.VITE_DEFAULT_LAT, vista.lat),
  defaultZoom: num(env.VITE_DEFAULT_ZOOM, vista.zoom),
  // Optional static PMTiles of the layer (any file, e.g. built with
  // tippecanoe from the ISPRA mosaic). When unset the layers are not added.
  paiPmtilesUrl: env.VITE_PAI_PMTILES_URL,
  iffiPmtilesUrl: env.VITE_IFFI_PMTILES_URL,
  // Un getter: non impostata alla build, la cerca `trovaRilievo`
  // (lib/rilievo.ts) prima del primo disegno e la scrive con `impostaRilievo`.
  get demPmtilesUrl(): string | undefined {
    return rilievo.url;
  },
  // `||` e non `??`: passata da Docker una variabile non impostata arriva
  // come stringa **vuota**, e `??` la considererebbe un valore valido. Con i
  // glifi il risultato e' uno stile senza caratteri, cioe' di nuovo la mappa
  // bianca — verificato sul bundle prodotto, che non conteneva l'URL.
  // Un percorso (`/geoserver/ispra/wms`, l'immagine di GHCR) diventa assoluto
  // come per API e tile: le sorgenti raster le carica il worker di MapLibre.
  geoserverWmsUrl: sullOrigine(
    env.VITE_GEOSERVER_WMS_URL || "http://localhost:8081/geoserver/ispra/wms",
  ),
  // Da dove MapLibre prende i caratteri per le etichette. Senza questa voce
  // lo stile non e' valido: un livello `symbol` con `text-field` la pretende,
  // e MapLibre rifiuta lo stile **intero** — mappa completamente bianca,
  // sfondo compreso, con un solo errore in console.
  // Il default e' un server pubblico perche' la mappa deve funzionare appena
  // installata, come gia' accade per lo sfondo OpenStreetMap; un deployment
  // che non vuole dipendenze esterne punta questa variabile ai propri glifi.
  mapGlyphsUrl:
    env.VITE_MAP_GLYPHS_URL || "https://fonts.openmaptiles.org/{fontstack}/{range}.pbf",
  // Il libro pubblicato: un'installazione che lo ospita da sé punta qui la
  // sua copia. Il default è il `site_url` di zensical.toml. Solo link: la
  // scheda della cella non dipende mai dal sito del libro per mostrare i dati.
  bookUrl: (env.VITE_BOOK_URL || "https://agentengineering.it/limen/libro/").replace(/\/*$/, "/"),
  /** L'indice di `docs/`, la wiki completa: GitHub ne mostra il README. */
  docsUrl: "https://github.com/agent-engineering-studio/limen/tree/main/docs#readme",
  publicSiteUrl: (env.VITE_PUBLIC_SITE_URL || "https://agentengineering.it/limen/").replace(
    /\/*$/,
    "/",
  ),
} as const;
