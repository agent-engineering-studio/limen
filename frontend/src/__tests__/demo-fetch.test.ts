import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import casi from "../../../tests/fixtures/demo_nomi.json";
import { ApiClient, ApiClientError } from "../lib/api-client";
import {
  baseDati,
  caricaManifest,
  chiave,
  fileCella,
  LINK_CLAUDE,
  LINK_INSTALLA,
  nomeFile,
} from "../lib/demo";
import { creaFetchDemo } from "../lib/demo-fetch";

const BASE = "https://sito.test/demo/data/";

const riga = (istat: string, name: string, aoi = "it-puglia") => ({
  istat_code: istat,
  name,
  aoi_id: aoi,
});
const CLASSIFICA = Array.from({ length: 200 }, (_, i) =>
  riga(String(100000 + i), `Comune ${i}`, i % 2 ? "it-basilicata" : "it-puglia"),
);
const comune = (istat: string, name: string) => ({
  [`/api/comune/${istat}`]: { comune: { ...riga(istat, name), worst_rank: 1 }, cells: [] },
  [`/api/comune/${istat}/geometry`]: { type: "Feature", id: istat },
  [`/api/comuni/boundaries?istat=${istat}`]: {
    type: "FeatureCollection",
    features: [{ id: istat }],
    missing: [],
    tolerance_m: 50,
  },
  [`/api/layers/coverage?istat=${istat}`]: { istat_code: istat },
});

const FILE: Record<string, unknown> = {
  "api/regioni.json": { regioni: [] },
  "api/comuni__limit-200.json": { comuni: CLASSIFICA },
  "api/comuni__hazard-flood-limit-200-order-forecast.json": { comuni: CLASSIFICA.slice(5) },
  "comuni/indice.json": [
    { ...riga("072006", "Bari"), attention: 0.4 },
    { ...riga("072011", "Binetto"), attention: null },
    { ...riga("076063", "Potenza", "it-basilicata"), attention: 0.1 },
    { ...riga("072004", "Alberobello"), attention: null },
  ],
  "comuni/072006.json.gz": comune("072006", "Bari"),
  "comuni/072011.json.gz": comune("072011", "Binetto"),
  "comuni/072004.json.gz": comune("072004", "Alberobello"),
  "celle/it-puglia/2_0.json.gz": {
    "it-puglia|33|15": {
      completa: true,
      risposte: {
        "breakdown?hazard=flood": { cell_id: "it-puglia|33|15" },
        "fwi-normale": { percentile: 40 },
      },
    },
    "it-puglia|34|2": {
      completa: false,
      risposte: { "breakdown?hazard=flood": { cell_id: "it-puglia|34|2" } },
    },
  },
};

async function comprimi(testo: string): Promise<Uint8Array<ArrayBuffer>> {
  const flusso = new Response(testo).body?.pipeThrough(new CompressionStream("gzip"));
  return new Uint8Array(await new Response(flusso).arrayBuffer());
}

/** Un server statico finto: come GitHub Pages, per un file mancante risponde 404 con HTML. */
function server(file: Record<string, unknown> = FILE, comprime = true) {
  return vi.fn<typeof fetch>(async (input) => {
    const nome = String(input).slice(BASE.length);
    if (!(nome in file)) return new Response("<html>404</html>", { status: 404 });
    const corpo = file[nome];
    if (corpo instanceof Response) return corpo.clone();
    const testo = JSON.stringify(corpo);
    return new Response(comprime && nome.endsWith(".gz") ? await comprimi(testo) : testo, {
      status: 200,
    });
  });
}

function cliente(scarica = server()) {
  return {
    scarica,
    api: new ApiClient({
      baseUrl: "http://localhost:8080",
      fetchImpl: creaFetchDemo(BASE, scarica),
    }),
  };
}

const stato = async (p: Promise<unknown>): Promise<number> => {
  const e = await p.then(
    () => null,
    (errore: unknown) => errore,
  );
  expect(e).toBeInstanceOf(ApiClientError);
  return (e as ApiClientError).status;
};

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("i nomi", () => {
  it("usa gli stessi nomi dell'esportatore", () => {
    for (const [richiesta, file] of Object.entries(casi.file)) {
      expect(nomeFile(richiesta)).toBe(file);
    }
  });

  it("usa le stesse chiavi dell'esportatore", () => {
    for (const [richiesta, attesa] of Object.entries(casi.chiavi)) {
      expect(chiave(richiesta)).toBe(attesa);
    }
  });

  it("mette le celle nello stesso blocco dell'esportatore e rifiuta gli id estranei", () => {
    expect(fileCella("it-puglia|33|15")).toBe("celle/it-puglia/2_0.json.gz");
    expect(() => fileCella("../x|1|1")).toThrow();
    expect(() => nomeFile("/api/../segreto")).toThrow();
    expect(() => nomeFile("/health")).toThrow();
  });

  it("punta alle guide su GitHub", () => {
    expect(LINK_INSTALLA).toBe(
      "https://github.com/agent-engineering-studio/limen/blob/main/docs/manual.md#installing-on-a-server",
    );
    expect(LINK_CLAUDE).toBe(
      "https://github.com/agent-engineering-studio/limen/blob/main/docs/claude-mcp.md",
    );
  });
});

describe("la classifica e la ricerca", () => {
  it("tronca la classifica al limite chiesto", async () => {
    const { api } = cliente();
    const r = await api.getTopComuni(undefined, 30);
    expect(r.comuni).toHaveLength(30);
    expect(r.comuni[0]?.istat_code).toBe("100000");
  });

  it("legge la classifica dello stesso ordine e pericolo, e filtra la regione", async () => {
    const { api } = cliente();
    const prevista = await api.getTopComuni(undefined, 2, undefined, undefined, "forecast", "flood");
    expect(prevista.comuni.map((c) => c.istat_code)).toEqual(["100005", "100006"]);
    const lucana = await api.getTopComuni("it-basilicata", 3);
    expect(lucana.comuni.map((c) => c.istat_code)).toEqual(["100001", "100003", "100005"]);
  });

  it("cerca un comune senza badare alle maiuscole e per codice", async () => {
    const { api } = cliente();
    const perNome = await api.getTopComuni(undefined, 8, undefined, "bARi");
    expect(perNome.comuni).toEqual([{ ...riga("072006", "Bari"), worst_rank: 1 }]);
    const perCodice = await api.getTopComuni(undefined, 1, undefined, "072006");
    expect(perCodice.comuni[0]?.name).toBe("Bari");
  });

  it("ordina la ricerca per attenzione, i non misurati in coda per nome", async () => {
    const { api } = cliente();
    const r = await api.getTopComuni(undefined, 3, undefined, "b");
    expect(r.comuni.map((c) => c.name)).toEqual(["Bari", "Alberobello", "Binetto"]);
    const uno = await api.getTopComuni(undefined, 1, undefined, "b");
    expect(uno.comuni.map((c) => c.name)).toEqual(["Bari"]);
  });

  it("una ricerca senza risultati è un elenco vuoto, senza indice è un errore", async () => {
    const { api } = cliente();
    expect((await api.getTopComuni(undefined, 8, undefined, "zzz")).comuni).toEqual([]);
    const senza = cliente(server({}));
    expect(await stato(senza.api.getTopComuni(undefined, 8, undefined, "bari"))).toBe(404);
    expect(await stato(senza.api.getTopComuni(undefined, 8))).toBe(404);
  });
});

describe("comuni e celle", () => {
  it("serve le risposte di un comune dal suo file", async () => {
    const { api, scarica } = cliente();
    expect((await api.getComune("072006")).comune.name).toBe("Bari");
    await api.getComuneGeometry("072006");
    await api.getComuneLayersCoverage("072006");
    expect(scarica).toHaveBeenCalledTimes(1);
  });

  it("compone i confini e dice quali comuni mancano", async () => {
    const { api } = cliente();
    const r = await api.getComuniBoundaries(["072006", "099999", "072011"]);
    expect(r).toEqual({
      type: "FeatureCollection",
      features: [{ id: "072006" }, { id: "072011" }],
      missing: ["099999"],
      tolerance_m: 50,
    });
  });

  it("legge un file compresso anche se il server lo ha già aperto", async () => {
    for (const comprime of [true, false]) {
      const { api } = cliente(server(FILE, comprime));
      expect((await api.getComune("072006")).comune.name).toBe("Bari");
    }
  });

  it("un file compresso troncato è un errore", async () => {
    const intero = await comprimi(JSON.stringify(comune("072006", "Bari")));
    const { api } = cliente(
      server({ "comuni/072006.json.gz": new Response(intero.subarray(0, 40)) }),
    );
    expect(await stato(api.getComune("072006"))).toBe(502);
  });

  it("un confine danneggiato non diventa un comune mancante", async () => {
    const { api } = cliente(server({ "comuni/072006.json.gz": new Response("<html>") }));
    expect(await stato(api.getComuniBoundaries(["072006"]))).toBe(502);
  });

  it("scarica una volta sola il blocco di due celle vicine", async () => {
    const { api, scarica } = cliente();
    const [a, b] = await Promise.all([
      api.getCellBreakdown("it-puglia|33|15", undefined, "flood"),
      api.getCellBreakdown("it-puglia|34|2", undefined, "flood"),
    ]);
    expect(a.cell_id).toBe("it-puglia|33|15");
    expect(b.cell_id).toBe("it-puglia|34|2");
    await api.getCellFwiNormale("it-puglia|33|15", 12.3, 7);
    expect(scarica).toHaveBeenCalledTimes(1);
    expect(scarica).toHaveBeenCalledWith(`${BASE}celle/it-puglia/2_0.json.gz`);
  });

  it("tiene in memoria al più 32 blocchi di celle", async () => {
    const { api, scarica } = cliente(
      server(
        Object.fromEntries(
          Array.from({ length: 33 }, (_, i) => [
            `celle/it-puglia/${i}_0.json.gz`,
            { [`it-puglia|${i * 16}|0`]: { risposte: { "multi-hazard": {} } } },
          ]),
        ),
      ),
    );
    for (let i = 0; i < 33; i++) await api.getCellMultiHazard(`it-puglia|${i * 16}|0`);
    await api.getCellMultiHazard("it-puglia|512|0");
    expect(scarica).toHaveBeenCalledTimes(33);
    await api.getCellMultiHazard("it-puglia|0|0");
    expect(scarica).toHaveBeenCalledTimes(34);
  });
});

describe("ciò che non c'è", () => {
  it("un dato che la demo non ha risponde 404", async () => {
    const { api } = cliente();
    expect(await stato(api.getLlmStatus())).toBe(404);
    expect(await stato(api.getCellMultiHazard("it-puglia|33|15"))).toBe(404);
    expect(await stato(api.getCellMultiHazard("it-puglia|35|2"))).toBe(404);
    expect(await stato(api.getCellMultiHazard("it-puglia|900|2"))).toBe(404);
    expect(await stato(api.getComune("099999"))).toBe(404);
    expect(await stato(api.health())).toBe(404);
    const errore = await api.getLlmStatus().catch((e: unknown) => e);
    expect((errore as ApiClientError).body).toEqual({ detail: "non nella demo" });
  });

  it("una scrittura risponde 501 e non tocca la rete", async () => {
    const { api, scarica } = cliente();
    expect(await stato(api.avviaElaborazione("t"))).toBe(501);
    expect(await stato(api.avviaDownload(["x"], "t"))).toBe(501);
    expect(scarica).not.toHaveBeenCalled();
  });

  it("un file che manca o non è JSON diventa un errore, mai un elenco vuoto", async () => {
    const rotto = cliente(server({ "api/regioni.json": new Response("<html>ciao") }));
    expect(await stato(rotto.api.getRegioni())).toBe(502);
    const guasto = cliente(server({ "api/regioni.json": new Response("", { status: 500 }) }));
    expect(await stato(guasto.api.getRegioni())).toBe(502);
    expect(await stato(cliente(server({})).api.getRegioni())).toBe(404);
  });

  it("uno scaricamento fallito non resta in memoria", async () => {
    const scarica = server();
    scarica.mockRejectedValueOnce(new TypeError("rete"));
    scarica.mockResolvedValueOnce(new Response("", { status: 503 }));
    const { api } = cliente(scarica);
    await expect(api.getRegioni()).rejects.toThrow("rete");
    expect(await stato(api.getRegioni())).toBe(502);
    await expect(api.getRegioni()).resolves.toEqual({ regioni: [] });
  });

  it("chi annulla riceve AbortError senza far fallire chi aspetta lo stesso file", async () => {
    let libera: (r: Response) => void = () => {};
    const scarica = vi.fn<typeof fetch>(
      () => new Promise<Response>((risolvi) => (libera = risolvi)),
    );
    const { api } = cliente(scarica);
    const annulla = new AbortController();
    const primo = api.getRegioni(annulla.signal);
    const secondo = api.getRegioni();
    annulla.abort();
    await expect(primo).rejects.toMatchObject({ name: "AbortError" });
    await expect(api.getRegioni(annulla.signal)).rejects.toMatchObject({ name: "AbortError" });
    libera(new Response('{"regioni":[]}'));
    await expect(secondo).resolves.toEqual({ regioni: [] });
    expect(scarica).toHaveBeenCalledTimes(1);
  });
});

describe("il manifest", () => {
  const manifest = { formato: 1, istantanea: "2026-12-24T07:05:00Z" };
  const rispondi = (corpo: unknown, status = 200) =>
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(corpo), { status })),
    );

  beforeEach(() => vi.resetModules());

  it("sta sotto il percorso di base del sito", () => {
    vi.stubEnv("BASE_URL", "/demo/");
    expect(baseDati()).toBe(`${window.location.origin}/demo/data/`);
  });

  it("rifiuta un formato ignoto, una data che non è una data e un errore", async () => {
    for (const corpo of [
      { ...manifest, formato: 2 },
      { ...manifest, istantanea: "ieri" },
      { formato: 1 },
      null,
    ]) {
      rispondi(corpo);
      await expect(caricaManifest()).rejects.toThrow();
    }
    rispondi(manifest, 404);
    await expect(caricaManifest()).rejects.toThrow();
  });

  it("useManifest dà null se non c'è e il manifest quando arriva", async () => {
    const { renderHook, waitFor } = await import("@testing-library/react");
    const { useManifest } = await import("../lib/demo");
    rispondi(null, 404);
    const assente = renderHook(() => useManifest());
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(assente.result.current).toBeNull();
    assente.unmount();
    rispondi(manifest);
    const presente = renderHook(() => useManifest());
    expect(presente.result.current).toBeNull();
    await waitFor(() => expect(presente.result.current).toEqual(manifest));
  });
});

describe("defaultApiClient", () => {
  beforeEach(() => vi.resetModules());

  it("in demo legge i file, fuori dalla demo chiama l'API", async () => {
    for (const [demo, atteso] of [
      ["1", `${window.location.origin}/data/api/regioni.json`],
      ["", "http://localhost:8080/api/regioni"],
    ] as const) {
      vi.resetModules();
      vi.stubEnv("VITE_DEMO", demo);
      vi.stubEnv("VITE_API_URL", "http://localhost:8080");
      const rete = vi.fn(async (_url: string) => new Response('{"regioni":[]}'));
      vi.stubGlobal("fetch", rete);
      const { defaultApiClient } = await import("../lib/api-client");
      await defaultApiClient.getRegioni();
      expect(rete.mock.calls[0]?.[0]).toBe(atteso);
    }
  });
});
