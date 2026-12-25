// La modalità demo: la SPA legge la fotografia scritta da `limen export-demo`.
// I nomi dei file replicano `src/limen/demo/contratto.py`; i casi condivisi
// stanno in `tests/fixtures/demo_nomi.json`.

import { useEffect, useState } from "react";

import type { HazardType, RiskLevel } from "../types";

export const LINK_INSTALLA = "#/installare";
export const LINK_CLAUDE =
  "https://github.com/agent-engineering-studio/limen/blob/main/docs/claude-mcp.md";

const LATO_BLOCCO = 16;
const SENZA_QUERY = "fwi-normale";
const PERCORSO = /^\/api\/[A-Za-z0-9_./-]*$/;
const QUERY = /^[A-Za-z0-9_.-]*$/;
const CELLA = /^([a-z0-9-]+)\|(\d+)\|(\d+)$/;

/** Una cella scelta dall'esportazione per la pagina degli algoritmi. */
export interface EsempioCellaDemo {
  cell_id: string;
  lon: number;
  lat: number;
  score: number;
  level: RiskLevel;
}

export interface ManifestDemo {
  formato: 1;
  generato: string;
  istantanea: string;
  limen: string;
  commit: string;
  aoi: string[];
  celle: { totale: number; complete: number; non_misurate: number };
  byte_totali: number;
  sha256_file_json: string;
  zoom_celle: [number, number];
  bollettino_dpc: boolean;
  attribuzioni: string[];
  esempi?: Partial<Record<HazardType, EsempioCellaDemo>>;
}

function dividi(richiesta: string): [string, string] {
  const senzaAncora = richiesta.split("#", 1)[0] ?? "";
  const i = senzaAncora.indexOf("?");
  return i < 0 ? [senzaAncora, ""] : [senzaAncora.slice(0, i), senzaAncora.slice(i + 1)];
}

const confronta = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0);

const coppie = (query: string): [string, string][] =>
  [...new URLSearchParams(query)].sort((a, b) => confronta(a[0], b[0]) || confronta(a[1], b[1]));

/** Il file, sotto `data/api/`, della risposta a `richiesta`. */
export function nomeFile(richiesta: string): string {
  const [percorso, query] = dividi(richiesta);
  if (!PERCORSO.test(percorso) || richiesta.includes("..")) {
    throw new Error(`richiesta non esportabile: ${richiesta}`);
  }
  const base = percorso.slice("/api/".length).replace(/^\/+|\/+$/g, "").replaceAll("/", "_");
  const parametri = coppie(query);
  if (parametri.some((coppia) => coppia.some((x) => !QUERY.test(x)))) {
    throw new Error(`query non esportabile: ${richiesta}`);
  }
  const coda = parametri.map(([k, v]) => `${k}-${v}`).join("-");
  return coda ? `${base}__${coda}.json` : `${base}.json`;
}

/** La chiave di una risposta nei file raggruppati (comuni e celle). */
export function chiave(richiesta: string): string {
  const [grezzo, query] = dividi(richiesta);
  let percorso = decodeURIComponent(grezzo);
  if (percorso.startsWith("/api/cell/")) {
    const resto = percorso.slice("/api/cell/".length);
    percorso = resto.slice(resto.indexOf("/") + 1);
    if (percorso === SENZA_QUERY) return percorso;
  }
  const q = coppie(query)
    .filter(([, v]) => v !== "")
    .map(([k, v]) => `${k}=${v}`)
    .join("&");
  return q ? `${percorso}?${q}` : percorso;
}

/** Il blocco di celle, sotto `data/`, che contiene `cellId`. */
export function fileCella(cellId: string): string {
  const m = CELLA.exec(cellId);
  if (!m) throw new Error(`id di cella non valido: ${cellId}`);
  const [, aoi, riga, colonna] = m;
  const blocco = (n: string | undefined) => Math.floor(Number(n) / LATO_BLOCCO);
  return `celle/${aoi}/${blocco(riga)}_${blocco(colonna)}.json.gz`;
}

/** L'indirizzo assoluto dei dati: MapLibre li legge anche da un worker. */
export function baseDati(): string {
  return new URL(`${import.meta.env.BASE_URL}data/`, window.location.href).href;
}

let manifest: Promise<ManifestDemo> | null = null;

async function scaricaManifest(): Promise<ManifestDemo> {
  const risposta = await fetch(`${baseDati()}manifest.json`);
  if (!risposta.ok) throw new Error(`manifest della demo: ${risposta.status}`);
  const m = (await risposta.json()) as Partial<ManifestDemo> | null;
  if (
    m?.formato !== 1 ||
    typeof m.istantanea !== "string" ||
    !/^\d{4}-\d{2}-\d{2}T/.test(m.istantanea) ||
    Number.isNaN(Date.parse(m.istantanea))
  ) {
    throw new Error("manifest della demo non valido");
  }
  return m as ManifestDemo;
}

export function caricaManifest(): Promise<ManifestDemo> {
  manifest ??= scaricaManifest().catch((errore: unknown) => {
    manifest = null;
    throw errore;
  });
  return manifest;
}

/** Il manifest, o `null` finché non c'è e se non si riesce a leggerlo. */
export function useManifest(): ManifestDemo | null {
  const [letto, setLetto] = useState<ManifestDemo | null>(null);
  useEffect(() => {
    let vivo = true;
    caricaManifest().then(
      (m) => {
        if (vivo) setLetto(m);
      },
      () => {},
    );
    return () => {
      vivo = false;
    };
  }, []);
  return letto;
}
