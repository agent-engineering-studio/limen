// Il trasporto della demo: risponde ad `ApiClient` dai file statici.
// Un dato che manca è un errore, mai un elenco vuoto.

import { chiave, fileCella, nomeFile } from "./demo";

const LIMITE_BLOCCHI = 32;
const LIMITE_PREDEFINITO = 50;
const LIMITE_MASSIMO = 200;
const ISTAT = /^\d{6}$/;

type Esito = { stato: 200; dato: unknown } | { stato: 404 | 501 | 502 };
type Cache = Map<string, Promise<Esito>>;
type Oggetto = Record<string, unknown>;

interface VoceIndice {
  istat_code: string;
  name: string;
  aoi_id: string;
  /** Null: nessun pericolo misurato, in coda come sul server. */
  attention: number | null;
}

const NON_C_E: Esito = { stato: 404 };
const ROTTO: Esito = { stato: 502 };
const DETTAGLIO: Record<404 | 501 | 502, string> = {
  404: "non nella demo",
  501: "la demo è in sola lettura",
  502: "dati della demo illeggibili",
};

const oggetto = (x: unknown): x is Oggetto =>
  typeof x === "object" && x !== null && !Array.isArray(x);

function voce(dato: unknown, nome: string): Esito {
  if (!oggetto(dato)) return ROTTO;
  return Object.hasOwn(dato, nome) ? { stato: 200, dato: dato[nome] } : NON_C_E;
}

/** Il testo di un file, anche compresso. Alcuni server decomprimono i `.gz` da
 *  sé: decidono i primi due byte, non il nome. */
async function testo(risposta: Response): Promise<string> {
  const byte = new Uint8Array(await risposta.arrayBuffer());
  if (byte[0] !== 0x1f || byte[1] !== 0x8b) return new TextDecoder().decode(byte);
  const aperto = new Response(byte).body?.pipeThrough(new DecompressionStream("gzip"));
  return new Response(aperto).text();
}

function annullabile<T>(promessa: () => Promise<T>, segnale?: AbortSignal | null): Promise<T> {
  if (!segnale) return promessa();
  const annullata = () => new DOMException("richiesta annullata", "AbortError");
  if (segnale.aborted) return Promise.reject(annullata());
  return new Promise<T>((risolvi, rifiuta) => {
    const ferma = () => rifiuta(annullata());
    segnale.addEventListener("abort", ferma, { once: true });
    promessa()
      .then(risolvi, rifiuta)
      .finally(() => segnale.removeEventListener("abort", ferma));
  });
}

export function creaFetchDemo(
  base: string,
  scarica: typeof fetch = globalThis.fetch.bind(globalThis),
): typeof fetch {
  const radice = base.replace(/\/*$/, "/");
  const altri: Cache = new Map();
  const celle: Cache = new Map();
  const comuni: Cache = new Map();

  async function scaricaFile(file: string): Promise<Esito> {
    // Senza segnale: lo stesso scaricamento può servire più componenti.
    const risposta = await scarica(`${radice}${file}`);
    if (risposta.status === 404) return NON_C_E;
    if (!risposta.ok) return ROTTO;
    try {
      return { stato: 200, dato: JSON.parse(await testo(risposta)) as unknown };
    } catch {
      return ROTTO;
    }
  }

  function leggi(file: string, cache: Cache = altri, limite = Infinity): Promise<Esito> {
    const nota = cache.get(file);
    if (nota) {
      // In coda: si scarta il meno usato di recente.
      cache.delete(file);
      cache.set(file, nota);
      return nota;
    }
    const dimentica = () => {
      if (cache.get(file) === nuova) cache.delete(file);
    };
    const nuova: Promise<Esito> = scaricaFile(file).then(
      (esito) => {
        if (esito.stato !== 200) dimentica();
        return esito;
      },
      (errore: unknown) => {
        dimentica();
        throw errore;
      },
    );
    cache.set(file, nuova);
    if (cache.size > limite) cache.delete(cache.keys().next().value as string);
    return nuova;
  }

  const fileComune = (istat: string) =>
    leggi(`comuni/${istat}.json.gz`, comuni, LIMITE_BLOCCHI);

  async function delComune(istat: string, richiesta: string): Promise<Esito> {
    if (!ISTAT.test(istat)) return NON_C_E;
    const file = await fileComune(istat);
    return file.stato === 200 ? voce(file.dato, chiave(richiesta)) : file;
  }

  async function dellaCella(id: string, richiesta: string): Promise<Esito> {
    let nome: string;
    try {
      nome = fileCella(id);
    } catch {
      return NON_C_E;
    }
    const blocco = await leggi(nome, celle, LIMITE_BLOCCHI);
    if (blocco.stato !== 200) return blocco;
    const cella = voce(blocco.dato, id);
    if (cella.stato !== 200) return cella;
    if (!oggetto(cella.dato)) return ROTTO;
    return voce(cella.dato.risposte, chiave(richiesta));
  }

  async function confini(codici: string[]): Promise<Esito> {
    if (!codici.every((c) => ISTAT.test(c))) return NON_C_E;
    const singoli = await Promise.all(
      codici.map((c) => delComune(c, `/api/comuni/boundaries?istat=${c}`)),
    );
    const features: unknown[] = [];
    const missing: unknown[] = [];
    let testa: Oggetto = { type: "FeatureCollection" };
    for (const [i, esito] of singoli.entries()) {
      if (esito.stato === 404) {
        missing.push(codici[i]);
        continue;
      }
      if (esito.stato !== 200) return esito;
      const c = esito.dato;
      if (!oggetto(c) || !Array.isArray(c.features)) return ROTTO;
      features.push(...(c.features as unknown[]));
      if (Array.isArray(c.missing)) missing.push(...(c.missing as unknown[]));
      testa = { type: c.type, tolerance_m: c.tolerance_m };
    }
    return { stato: 200, dato: { ...testa, features, missing } };
  }

  async function cerca(q: string, aoi: string | null, limite: number): Promise<Esito> {
    const indice = await leggi("comuni/indice.json");
    if (indice.stato !== 200) return indice;
    if (!Array.isArray(indice.dato)) return ROTTO;
    const cercato = q.toLowerCase();
    const trovati = (indice.dato as VoceIndice[])
      .filter((c) => !aoi || c.aoi_id === aoi)
      .filter((c) => c.name.toLowerCase().includes(cercato) || c.istat_code === q)
      .sort(
        (a, b) =>
          (b.attention ?? -1) - (a.attention ?? -1) || a.name.localeCompare(b.name, "it"),
      )
      .slice(0, limite);
    const dettagli = await Promise.all(
      trovati.map((c) => delComune(c.istat_code, `/api/comune/${c.istat_code}`)),
    );
    const righe: unknown[] = [];
    for (const esito of dettagli) {
      if (esito.stato !== 200) return esito;
      if (!oggetto(esito.dato) || !oggetto(esito.dato.comune)) return ROTTO;
      righe.push(esito.dato.comune);
    }
    return { stato: 200, dato: { comuni: righe } };
  }

  async function classifica(parametri: URLSearchParams): Promise<Esito> {
    const chiesto = Number(parametri.get("limit") ?? LIMITE_PREDEFINITO);
    const limite = Math.max(1, Math.min(chiesto, LIMITE_MASSIMO));
    const aoi = parametri.get("aoi");
    const q = parametri.get("q");
    if (q) return cerca(q, aoi, limite);
    const esportata = new URLSearchParams({ limit: String(LIMITE_MASSIMO) });
    const ordine = parametri.get("order");
    if (ordine && ordine !== "now") esportata.set("order", ordine);
    const pericolo = parametri.get("hazard");
    if (pericolo) esportata.set("hazard", pericolo);
    const file = await leggi(`api/${nomeFile(`/api/comuni?${esportata.toString()}`)}`);
    if (file.stato !== 200) return file;
    if (!oggetto(file.dato) || !Array.isArray(file.dato.comuni)) return ROTTO;
    const righe = (file.dato.comuni as VoceIndice[])
      .filter((c) => !aoi || c.aoi_id === aoi)
      .slice(0, limite);
    return { stato: 200, dato: { ...file.dato, comuni: righe } };
  }

  async function instrada(percorso: string, query: string): Promise<Esito> {
    const richiesta = `${percorso}${query}`;
    const parametri = new URLSearchParams(query);
    const [, , famiglia, id] = percorso.split("/");

    if (famiglia === "cell" && id) return dellaCella(decodeURIComponent(id), richiesta);
    if (famiglia === "comune" && id) return delComune(id, richiesta);
    if (percorso === "/api/comuni") return classifica(parametri);
    const istat = parametri.get("istat");
    if (istat !== null && percorso === "/api/comuni/boundaries") {
      return confini(istat.split(","));
    }
    if (istat !== null && percorso === "/api/layers/coverage") return delComune(istat, richiesta);

    let nome: string;
    try {
      nome = nomeFile(richiesta);
    } catch {
      return NON_C_E;
    }
    return leggi(`api/${nome}`);
  }

  async function rispondi(url: URL, metodo: string): Promise<Response> {
    const inizio = url.pathname.indexOf("/api/");
    const esito: Esito =
      metodo !== "GET"
        ? { stato: 501 }
        : inizio < 0
          ? NON_C_E
          : await instrada(url.pathname.slice(inizio), url.search);
    const corpo = esito.stato === 200 ? esito.dato : { detail: DETTAGLIO[esito.stato] };
    return new Response(JSON.stringify(corpo), {
      status: esito.stato,
      headers: { "Content-Type": "application/json" },
    });
  }

  return (input, init) => {
    const richiesta = input instanceof Request ? input : null;
    const url = new URL(richiesta ? richiesta.url : String(input), radice);
    const metodo = (init?.method ?? richiesta?.method ?? "GET").toUpperCase();
    return annullabile(() => rispondi(url, metodo), init?.signal ?? richiesta?.signal);
  };
}
