import { useEffect, useRef, useState } from "react";
import type { JSX } from "react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { NativeSelect, UnstyledButton } from "@mantine/core";

import { defaultApiClient } from "../lib/api-client";
import { copernicusModificato, meteoEcmwf } from "../lib/attribuzioni";
import { BASEMAP_LAYER, BASEMAP_SOURCE } from "../lib/basemap";
import { copiaIndirizzo } from "../lib/copia-link";
import { config } from "../lib/env";
import { useForecastSchedule } from "../lib/forecast-schedule";
import { useHazard, useNomePericolo } from "../lib/hazard";
import { LOCALE_MAPPA, testi, useLingua, useTesti } from "../lib/i18n";
import {
  COMPARE_FORECAST,
  COMPARE_HAZARDS,
  COMPARE_OFFSETS,
  cameraOf,
  linkCameras,
  type Camera,
  type CompareSide,
  type CompareState,
} from "../lib/map-compare";
import { useMapState } from "../lib/map-state";
import { useAttributionHeight } from "../lib/map-stack";
import { durataCamera } from "../lib/rilievo";
import {
  COLORE_IGNOTO,
  riskClassesFor,
  useEtichetteRischio,
} from "../lib/risk-colors";
import { assicuraPmtiles } from "../lib/pmtiles";
import { maxzoomSorgente, riskTileSource, riskTileUrl } from "../lib/risk-tiles";
import type { HazardType, LegendClass } from "../types";
import { filtroSoglia } from "./RiskMap";

const SOURCE_ID = "limen-risk";
const LAYER_ID = "limen-risk-fill";

const T = testi(
  {
    regione: "Confronto fra due mappe affiancate",
    lato: (n: number): string => (n === 0 ? "Mappa A" : "Mappa B"),
    pericolo: "Pericolo",
    momento: "Momento",
    adesso: "adesso",
    fa: (h: number) => `${h} h fa`,
    fra: (h: number) => `fra ${h} h`,
    senzaCorsa: "corsa mancante",
    mappa: (cosa: string) => `Mappa del rischio: ${cosa}`,
    avvicinati: (z: number) => `Avvicinati: le celle si vedono da zoom ${z}.`,
    nessunaPrevisione:
      "Per questo pericolo non c'è una corsa previsionale: la mappa vuota non vuol dire tranquillo.",
    assente: "Il livello del rischio non è disponibile: le celle mancano, non sono a zero.",
    nonMisurato: "Non misurato",
    nessunDato: "nessun dato",
    nonAllerta: "Pericolo stimato, non allerta.",
    chiudi: "Chiudi il confronto",
    copiaLink: "Copia link",
    linkCopiato: "Link copiato",
    copiaFallita: "Copia non riuscita: copia l'indirizzo dalla barra del browser",
    agganciate: "Le due mappe si muovono insieme.",
  },
  {
    regione: "Comparison of two side-by-side maps",
    lato: (n: number) => (n === 0 ? "Map A" : "Map B"),
    pericolo: "Hazard",
    momento: "Time",
    adesso: "now",
    fa: (h: number) => `${h} h ago`,
    fra: (h: number) => `in ${h} h`,
    senzaCorsa: "run missing",
    mappa: (cosa: string) => `Risk map: ${cosa}`,
    avvicinati: (z: number) => `Zoom in: cells show from zoom ${z}.`,
    nessunaPrevisione:
      "There is no forecast run for this hazard: an empty map does not mean calm.",
    assente: "The risk layer is unavailable: the cells are missing, not at zero.",
    nonMisurato: "Not measured",
    nessunDato: "no data",
    nonAllerta: "Estimated hazard, not a warning.",
    chiudi: "Close the comparison",
    copiaLink: "Copy link",
    linkCopiato: "Link copied",
    copiaFallita: "Copy failed: copy the address from the browser bar",
    agganciate: "The two maps move together.",
  },
);

type Testi = (typeof T)["it"];

function etichettaMomento(t: Testi, offset: number): string {
  if (offset === 0) return t.adesso;
  return offset > 0 ? t.fra(offset) : t.fa(-offset);
}

/** La legenda di un lato: classe, sigla e fascia del punteggio **del suo
 *  pericolo**, mai il solo colore; e l'attribuzione Copernicus quando il
 *  lato mostra l'alluvione. */
function LegendaLato({ side, titolo }: { side: CompareSide; titolo: string }): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const etichette = useEtichetteRischio();
  const [ranges, setRanges] = useState<Record<string, [number, number]>>({});
  useEffect(() => {
    setRanges({});
    const controller = new AbortController();
    defaultApiClient
      .getLegend(controller.signal, side.hazard)
      .then((legend) => {
        const bounds: Record<string, [number, number]> = {};
        legend.classes.forEach((c: LegendClass) => {
          bounds[c.level] = [c.lo, c.hi];
        });
        setRanges(bounds);
      })
      .catch(() => {
        // Restano le fasce statiche: quelle del backend sono un di più.
      });
    return () => controller.abort();
  }, [side.hazard]);
  return (
    <details className="legend-panel confronto-legenda">
      <summary>{titolo}</summary>
      <p className="legend-note">{t.nonAllerta}</p>
      <ul>
        {riskClassesFor(side.hazard).map((c) => {
          const r = ranges[c.level] ?? c.range;
          return (
            <li key={c.level} className="legend-row">
              <span className="legend-swatch" aria-hidden style={{ background: c.color }} />
              <span>
                {etichette[c.level]} <small>({c.short})</small>
              </span>
              <span className="legend-range">{`${r[0].toFixed(2)}-${r[1].toFixed(2)}`}</span>
            </li>
          );
        })}
        <li className="legend-row">
          <span className="legend-swatch" aria-hidden style={{ background: COLORE_IGNOTO }} />
          <span>
            {t.nonMisurato} <small>(—)</small>
          </span>
          <span className="legend-range">{t.nessunDato}</span>
        </li>
      </ul>
      {side.hazard === "flood" ? (
        <p className="legend-note confronto-attribuzione">{copernicusModificato(undefined, lingua)}</p>
      ) : null}
    </details>
  );
}

interface LatoProps {
  indice: 0 | 1;
  side: CompareSide;
  /** Dove nasce la mappa: la camera dell'altra, o quella della pagina. */
  partenza: () => Camera;
  onMappa: (indice: 0 | 1, m: maplibregl.Map | null) => void;
  onCambia: (side: CompareSide) => void;
  zoom: number;
}

function Lato({ indice, side, partenza, onMappa, onCambia, zoom }: LatoProps): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const nomePericolo = useNomePericolo();
  const { available } = useHazard();
  const { soloSoglia } = useMapState();
  const schedule = useForecastSchedule();
  const container = useRef<HTMLDivElement | null>(null);
  const mappaRef = useRef<maplibregl.Map | null>(null);
  const [assente, setAssente] = useState(false);
  // Le attribuzioni (con l'avviso Copernicus) vanno a capo: la legenda in
  // basso sale di quanto sono alte, invece di coprirle.
  const { ref: attribuzioneRef, style: attribuzioneStile } = useAttributionHeight();
  const sorgente = riskTileSource(side.hazard, false, side.offset);
  const url = riskTileUrl(config.tileservUrl, sorgente);
  const partenzaRef = useRef(partenza);
  partenzaRef.current = partenza;
  const onMappaRef = useRef(onMappa);
  onMappaRef.current = onMappa;
  const sogliaRef = useRef(soloSoglia);
  sogliaRef.current = soloSoglia;

  const corse = schedule?.cells.last_run_by_hazard ?? null;
  const conPrevisione = (h: HazardType): boolean => corse === null || h in corse;
  const senzaPrevisione = side.offset > 0 && !conPrevisione(side.hazard);
  const pericoli = COMPARE_HAZARDS.filter(
    (h) => available.length === 0 || available.some((a) => a.hazard === h),
  );
  const titolo = `${nomePericolo(side.hazard)} · ${etichettaMomento(t, side.offset)}`;

  // La mappa si ricostruisce quando cambia la sorgente: sorgente, layer MVT,
  // zoom minimo e colori cambiano insieme. La camera riparte dall'altra
  // mappa, quindi chi guarda non perde il posto.
  useEffect(() => {
    if (!container.current) return;
    setAssente(false);
    const c = partenzaRef.current();
    const filtro = filtroSoglia(sorgente.classAttribute, sogliaRef.current);
    if (config.demo) assicuraPmtiles();
    const map = new maplibregl.Map({
      container: container.current,
      style: {
        version: 8,
        glyphs: config.mapGlyphsUrl,
        transition: { duration: durataCamera(300), delay: 0 },
        sources: {
          osm: BASEMAP_SOURCE,
          [SOURCE_ID]: {
            type: "vector",
            tiles: [url],
            attribution: [
              ...(sorgente.copernicus ? [copernicusModificato(undefined, lingua)] : []),
              meteoEcmwf(undefined, lingua),
            ].join(" · "),
            minzoom: sorgente.cellMinZoom,
            maxzoom: maxzoomSorgente("celle", 14),
          },
        },
        layers: [
          BASEMAP_LAYER,
          {
            id: LAYER_ID,
            type: "fill",
            source: SOURCE_ID,
            "source-layer": sorgente.sourceLayer,
            minzoom: sorgente.cellMinZoom,
            paint: {
              "fill-color": sorgente.fillColor as never,
              "fill-opacity": 0.7,
              "fill-outline-color": "#0a0e13",
            },
            ...(filtro ? { filter: filtro } : {}),
          },
        ],
      },
      center: c.center,
      zoom: c.zoom,
      bearing: c.bearing,
      fadeDuration: durataCamera(300),
      locale: LOCALE_MAPPA[lingua],
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: true }), "bottom-right");
    // Un guasto delle *nostre* tile si riconosce dall'id della sorgente: la
    // cartografia di base resterebbe perfetta, e la mappa sembrerebbe calma.
    map.on("error", (e: unknown) => {
      if ((e as { sourceId?: string }).sourceId === SOURCE_ID) setAssente(true);
    });
    map.on("sourcedata", (e: maplibregl.MapSourceDataEvent) => {
      if (e.sourceId === SOURCE_ID && e.isSourceLoaded) setAssente(false);
    });
    mappaRef.current = map;
    onMappaRef.current(indice, map);
    attribuzioneRef(container.current.querySelector<HTMLElement>(".maplibregl-ctrl-bottom-right"));
    return () => {
      attribuzioneRef(null);
      mappaRef.current = null;
      onMappaRef.current(indice, null);
      map.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, lingua]);

  // «Solo sopra soglia» vale anche qui, senza ricostruire la mappa.
  useEffect(() => {
    const map = mappaRef.current;
    if (!map) return;
    const apply = (): void => {
      if (map.getLayer(LAYER_ID)) {
        map.setFilter(LAYER_ID, filtroSoglia(sorgente.classAttribute, soloSoglia));
      }
    };
    if (map.isStyleLoaded()) apply();
    else map.once("idle", apply);
  }, [soloSoglia, sorgente.classAttribute]);

  return (
    <section
      className="confronto-lato"
      aria-label={`${t.lato(indice)}: ${titolo}`}
      style={attribuzioneStile}
    >
      <div className="confronto-testa">
        <strong className="confronto-nome">{t.lato(indice)}</strong>
        <NativeSelect
          size="xs"
          label={t.pericolo}
          value={side.hazard}
          onChange={(e) => onCambia({ ...side, hazard: e.currentTarget.value as HazardType })}
          data={pericoli.map((h) => ({ value: h, label: nomePericolo(h) }))}
        />
        <NativeSelect
          size="xs"
          label={t.momento}
          value={String(side.offset)}
          onChange={(e) => onCambia({ ...side, offset: Number(e.currentTarget.value) })}
          data={COMPARE_OFFSETS.map((o) => {
            const manca = COMPARE_FORECAST.includes(o) && !conPrevisione(side.hazard);
            return {
              value: String(o),
              label: manca ? `${etichettaMomento(t, o)} · ${t.senzaCorsa}` : etichettaMomento(t, o),
              disabled: manca,
            };
          })}
        />
      </div>
      <div
        ref={container}
        className="confronto-mappa"
        data-testid={`confronto-mappa-${indice}`}
        data-tile-url={url}
        aria-label={t.mappa(titolo)}
      />
      {senzaPrevisione ? (
        <div className="confronto-avviso" role="status">
          {t.nessunaPrevisione}
        </div>
      ) : assente ? (
        <div className="confronto-avviso" role="alert">
          {t.assente}
        </div>
      ) : zoom < sorgente.cellMinZoom ? (
        <div className="confronto-avviso" role="status">
          {t.avvicinati(sorgente.cellMinZoom)}
        </div>
      ) : null}
      <div className="confronto-legenda-posto">
        <LegendaLato side={side} titolo={titolo} />
      </div>
    </section>
  );
}

/**
 * Due mappe affiancate (#848): ognuna sceglie pericolo e momento — adesso,
 * qualche ora fa (`risk_at`), una scadenza della previsione
 * (`forecast_at`) — e le due camere restano agganciate nei due sensi. Lo
 * stato sta nel link (`confronta=landslide@now|flood@+24`), così «Copia
 * link» condivide il confronto. Sul telefono le mappe si impilano.
 */
export function CompareMaps({
  confronto,
  mapRef,
}: {
  confronto: CompareState;
  /** La mappa A, per chi muove la mappa da fuori (la colonna dei comuni). */
  mapRef?: { current: maplibregl.Map | null };
}): JSX.Element {
  const t = useTesti(T);
  const { impostaConfronta, area, impostaArea } = useMapState();
  const [mappe, setMappe] = useState<[maplibregl.Map | null, maplibregl.Map | null]>([null, null]);
  const [zoom, setZoom] = useState(area?.zoom ?? config.defaultZoom);
  const [copia, setCopia] = useState<"ok" | "fallita" | null>(null);
  const cameraRef = useRef<Camera>({
    center: area ? [area.lon, area.lat] : [config.defaultLon, config.defaultLat],
    zoom: area?.zoom ?? config.defaultZoom,
    bearing: 0,
  });
  const impostaAreaRef = useRef(impostaArea);
  impostaAreaRef.current = impostaArea;

  const onMappa = (i: 0 | 1, m: maplibregl.Map | null): void => {
    if (i === 0 && mapRef) mapRef.current = m;
    setMappe((prima) => (i === 0 ? [m, prima[1]] : [prima[0], m]));
  };

  useEffect(() => {
    const [a, b] = mappe;
    if (!a || !b) return;
    // La nuova nasce sulla camera dell'altra; se nel frattempo l'altra si è
    // mossa, la si riallinea prima di agganciarle.
    b.jumpTo(cameraOf(a));
    return linkCameras(a, b);
  }, [mappe]);

  // La camera finisce nel link, come per la mappa sola: un solo ascoltatore,
  // sulla mappa A, perché le due sono agganciate.
  useEffect(() => {
    const [a, b] = mappe;
    const m = a ?? b;
    if (!m) return;
    const fine = (): void => {
      const c = cameraOf(m);
      cameraRef.current = c;
      setZoom(c.zoom);
      impostaAreaRef.current({ lon: c.center[0], lat: c.center[1], zoom: c.zoom });
    };
    m.on("moveend", fine);
    return () => {
      m.off("moveend", fine);
    };
  }, [mappe]);

  const partenza = (altro: 0 | 1) => (): Camera => {
    const m = mappe[altro];
    return m ? cameraOf(m) : cameraRef.current;
  };

  const cambia = (i: 0 | 1) => (side: CompareSide): void => {
    impostaConfronta(i === 0 ? [side, confronto[1]] : [confronto[0], side]);
  };

  return (
    <div className="confronto" role="region" aria-label={t.regione}>
      <p className="sr-only">{t.agganciate}</p>
      <div className="confronto-mappe">
        <Lato
          indice={0}
          side={confronto[0]}
          partenza={partenza(1)}
          onMappa={onMappa}
          onCambia={cambia(0)}
          zoom={zoom}
        />
        <Lato
          indice={1}
          side={confronto[1]}
          partenza={partenza(0)}
          onMappa={onMappa}
          onCambia={cambia(1)}
          zoom={zoom}
        />
      </div>
      <div className="confronto-azioni">
        <UnstyledButton
          className="map-bottone"
          onClick={() => {
            void copiaIndirizzo().then(setCopia);
          }}
        >
          {t.copiaLink}
        </UnstyledButton>
        <UnstyledButton className="map-bottone" onClick={() => impostaConfronta(null)}>
          {t.chiudi}
        </UnstyledButton>
        <span className="confronto-esito" role="status" aria-live="polite">
          {copia === "ok" ? t.linkCopiato : copia === "fallita" ? t.copiaFallita : ""}
        </span>
      </div>
    </div>
  );
}

export default CompareMaps;
