// La demo statica: fascia, pagine che chiedono un server, scheda ridotta,
// freschezza e attribuzioni.

import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import * as maplibregl from "maplibre-gl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import AvvisoAi from "../components/AvvisoAi";
import CellPopup from "../components/CellPopup";
import DivergenceMap from "../components/DivergenceMap";
import LayerCataloguePage from "../components/LayerCataloguePage";
import ComeNasce from "../components/ComeNasce";
import ConsumiAi from "../components/ConsumiAi";
import ContributoEsperto from "../components/ContributoEsperto";
import FasciaDemo, { eVecchia } from "../components/FasciaDemo";
import FreshnessBadge from "../components/FreshnessBadge";
import HomePage from "../components/HomePage";
import InstallazionePage from "../components/InstallazionePage";
import LabStoria from "../components/LabStoria";
import NotificationsPage from "../components/NotificationsPage";
import RegioniPage from "../components/RegioniPage";
import RegistrazioneSensore from "../components/RegistrazioneSensore";
import RiskMap from "../components/RiskMap";
import SourceHealthPanel from "../components/SourceHealthPanel";
import WeatherPage from "../components/WeatherPage";
import WorkspacePage from "../components/WorkspacePage";
import { ApiClient, ApiClientError, defaultApiClient } from "../lib/api-client";
import { copernicusModificato, meteoEcmwf } from "../lib/attribuzioni";
import { INTERVALLO_COMUNE_ALLERTE_MS } from "../lib/comune-alerts-layer";
import { LINK_CLAUDE, LINK_INSTALLA } from "../lib/demo";
import { config } from "../lib/env";
import { HazardProvider } from "../lib/hazard";
import { MapStateProvider } from "../lib/map-state";
import { render as renderLingua } from "../test-utils";
import type { CellBreakdownResponse } from "../types";
import { comune } from "./fixtures-workspace";

const manifest = vi.hoisted(() => ({ letto: null as {
    istantanea: string;
    aoi: string[];
    bollettino_dpc: boolean;
  } | null }));

vi.mock("../lib/demo", async (originale) => ({
  ...(await originale<typeof import("../lib/demo")>()),
  caricaManifest: () =>
    manifest.letto
      ? Promise.resolve(manifest.letto)
      : Promise.reject(new Error("manifest assente")),
  useManifest: () => manifest.letto,
}));

// Ciò che jsdom e la mappa finta non hanno, e che serve ad aprire ogni rotta.
Object.assign((maplibregl.NavigationControl as unknown as { prototype: object }).prototype, {
  onAdd: () => document.createElement("div"),
  onRemove: () => {},
});
Object.assign((maplibregl.Map as unknown as { prototype: object }).prototype, {
  resize: () => {},
  project: () => ({ x: 0, y: 0 }),
  getContainer: () => document.createElement("div"),
});
globalThis.IntersectionObserver ??= class {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
} as unknown as typeof IntersectionObserver;

const demo = (acceso: boolean): void => {
  (config as { demo: boolean }).demo = acceso;
};

const ISTANTANEA = "2026-12-24T07:05:00Z";
const CELLA = "it-basilicata|1|1";

const nonTrovato = (): ApiClientError => new ApiClientError("404", 404, null);

/** Ogni richiesta risponde 404 e il suo percorso resta annotato. */
function annotaRichieste(): string[] {
  const percorsi: string[] = [];
  vi.spyOn(
    ApiClient.prototype as unknown as { request: (p: string) => Promise<unknown> },
    "request",
  ).mockImplementation((p: string) => {
    percorsi.push(p);
    return Promise.reject(nonTrovato());
  });
  return percorsi;
}

/** Le richieste che la demo non ha (`fuori` in demo_export.yaml). */
const FUORI = [
  /^\/health/,
  /rain-outlook|rain-models/,
  /^\/api\/situation/,
  /^\/api\/sensori/,
  /^\/api\/installazione/,
  /^\/api\/notifications\/telegram/,
  /^\/api\/status\/llm/,
  /^\/api\/lab\/ai-(usage|activity)/,
  /^\/api\/lab\/esperimenti\//,
  /impronta=/,
  /^\/api\/contributi/,
  /^\/api\/weather\/status/,
  /\.pdf/,
];
const fuori = (percorsi: string[]): string[] =>
  percorsi.filter((p) => FUORI.some((r) => r.test(p)));

const RIGA: CellBreakdownResponse = {
  cell_id: CELLA,
  hazard_type: "landslide",
  computed_at: ISTANTANEA,
  score: 0.21,
  level: "Low",
  horizon: "24h",
  pipeline_version: "v1-deterministic",
  factors: { s: 0.4, m: 0.1 },
  explanation: {},
  measured: true,
};

beforeEach(() => {
  vi.restoreAllMocks();
  demo(true);
  manifest.letto = {
    istantanea: ISTANTANEA,
    aoi: Array.from({ length: 20 }, (_, i) => `it-r${i}`),
    bollettino_dpc: true,
  };
  window.location.hash = "";
});

afterEach(() => {
  vi.useRealTimers();
  demo(false);
});

describe("FasciaDemo", () => {
  it("mostra la data dell'istantanea in ora di Roma", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date("2026-12-24T09:00:00Z"));
    renderLingua(<FasciaDemo />);

    expect(
      await screen.findByText(
        "Dati del 24 dicembre 2026, 08:05 · non è un'allerta ufficiale",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.queryByText(/più di 24 ore/)).toBeNull();
  });

  it("a 24 ore e un minuto dice che è vecchia, anche senza ricaricare", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date("2026-12-25T07:04:30Z"));
    renderLingua(<FasciaDemo />, { lingua: "en" });

    await screen.findByText(/Data from 24 December 2026, 08:05 · not an official warning/);
    expect(screen.queryByText(/over 24 hours old/)).toBeNull();

    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(
      screen.getByText(
        "This snapshot is over 24 hours old: the situation may have changed",
      ),
    ).toBeInTheDocument();
  });

  it("eVecchia: oltre 24 ore, non a 24 esatte", () => {
    const t = Date.parse(ISTANTANEA);
    expect(eVecchia(ISTANTANEA, t + 24 * 3600_000)).toBe(false);
    expect(eVecchia(ISTANTANEA, t + 24 * 3600_000 + 60_000)).toBe(true);
  });

  it("un'istantanea nel futuro mostra solo la data", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date("2026-12-23T09:00:00Z"));
    renderLingua(<FasciaDemo />);

    expect(
      await screen.findByText("Dati del 24 dicembre 2026 · non è un'allerta ufficiale"),
    ).toBeInTheDocument();
  });

  it("senza manifest dice che i dati non ci sono e non inventa una data", async () => {
    manifest.letto = null;
    renderLingua(<FasciaDemo />);

    expect(await screen.findByText("Dati della demo non disponibili")).toBeInTheDocument();
    expect(screen.queryByText(/dati del \d/i)).toBeNull();
    expect(screen.getByText("non è un'allerta ufficiale")).toBeInTheDocument();
  });
});

describe("freschezza", () => {
  it("in demo l'intestazione non scrive mai LIVE e non chiede lo stato", () => {
    const stato = vi.spyOn(defaultApiClient, "getJobStatus");
    renderLingua(<FreshnessBadge />);

    expect(screen.getByText(/fotografia del 24\/12\/2026, 08:05/)).toBeInTheDocument();
    expect(screen.queryByText("LIVE")).toBeNull();
    expect(stato).not.toHaveBeenCalled();
  });

  it("in demo nessuna rilettura periodica dei dati", () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const salute = vi
      .spyOn(defaultApiClient, "getSourcesHealth")
      .mockReturnValue(new Promise(() => {}));
    renderLingua(<SourceHealthPanel />);

    act(() => {
      vi.advanceTimersByTime(10 * 60_000);
    });
    expect(salute).toHaveBeenCalledTimes(1);
  });
});

describe("pagine che chiedono un server", () => {
  const descritta = (titolo: string): void => {
    expect(screen.getByRole("heading", { name: titolo })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Installa Limen" })).toHaveAttribute(
      "href",
      LINK_INSTALLA,
    );
  };

  it.each([
    ["installazione", <InstallazionePage key="i" />, "Installazione e salute"],
    ["sensori", <RegistrazioneSensore key="s" />, "Registrare un sensore"],
    ["Telegram", <NotificationsPage key="t" />, "Le allerte del tuo comune su Telegram"],
  ])("%s si descrive e non chiede niente", (_nome, pagina, titolo) => {
    const percorsi = annotaRichieste();
    renderLingua(pagina);

    descritta(titolo);
    expect(percorsi).toEqual([]);
  });

  it("il modulo dei contributi diventa una riga", () => {
    renderLingua(<ContributoEsperto cellId={CELLA} hazard="landslide" />);

    expect(screen.getByText(/«Sei un esperto\?» non è nella demo/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("le regioni non offrono il PDF", async () => {
    vi.spyOn(defaultApiClient, "getRegioni").mockResolvedValue({ regioni: [] });
    const { container } = renderLingua(<RegioniPage />);

    expect(await screen.findByText(/I PDF non sono nella demo/)).toBeInTheDocument();
    expect(container.querySelector('a[href*=".pdf"]')).toBeNull();
  });

  it("il dossier non offre il PDF e non chiede la situazione", async () => {
    window.location.hash = "#/workspace/dossier/072006";
    const situazione = vi.spyOn(defaultApiClient, "getComuneSituation");
    vi.spyOn(defaultApiClient, "getComune").mockResolvedValue({ comune: comune(), cells: [] });
    annotaRichieste();
    const { container } = renderLingua(
      <HazardProvider>
        <WorkspacePage />
      </HazardProvider>,
    );

    expect(await screen.findByText(/I PDF non sono nella demo/)).toBeInTheDocument();
    expect(screen.getByText(/OpenDecision non è nella demo/)).toBeInTheDocument();
    expect(container.querySelector('a[href*=".pdf"]')).toBeNull();
    expect(situazione).not.toHaveBeenCalled();
  });

  it("i consumi dell'AI: una riga, nessuna richiesta, nessun caricamento", () => {
    const percorsi = annotaRichieste();
    renderLingua(
      <>
        <ConsumiAi />
        <AvvisoAi />
      </>,
    );

    expect(screen.getByText(/I consumi dell'AI non sono nella demo/)).toBeInTheDocument();
    expect(screen.queryByText(/caricamento/i)).toBeNull();
    expect(percorsi).toEqual([]);
  });

  it("il confronto dei modelli meteo: una riga", () => {
    const modelli = vi.spyOn(defaultApiClient, "getCellRainModels");
    annotaRichieste();
    renderLingua(<ComeNasce cellId={CELLA} hazard="landslide" />);

    expect(screen.getByText(/modelli meteo non è nella demo/)).toBeInTheDocument();
    expect(modelli).not.toHaveBeenCalled();
  });

  it("la storia di un'impronta non si chiede", async () => {
    const storia = vi.spyOn(defaultApiClient, "getStoriaLab");
    renderLingua(<LabStoria hash="#/laboratorio/storia?impronta=ab12cd" />);

    expect(await screen.findByText(/Questa storia non è nella demo/)).toBeInTheDocument();
    expect(storia).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("si chiede solo la storia delle issue del programma", async () => {
    vi.spyOn(defaultApiClient, "getProgrammaLab").mockResolvedValue({
      issue: [{ numero: 712 }],
    } as never);
    const storia = vi
      .spyOn(defaultApiClient, "getStoriaLab")
      .mockResolvedValue({ esperimenti: [] } as never);

    const { unmount } = renderLingua(<LabStoria hash="#/laboratorio/storia?issue=999" />);
    expect(await screen.findByText(/Questa storia non è nella demo/)).toBeInTheDocument();
    expect(storia).not.toHaveBeenCalled();
    unmount();

    renderLingua(<LabStoria hash="#/laboratorio/storia?issue=712" />);
    await waitFor(() => expect(storia).toHaveBeenCalledTimes(1));
  });

  it("il piè di pagina porta a GitHub", () => {
    annotaRichieste();
    renderLingua(<HomePage />);

    expect(screen.getByRole("link", { name: "Installa Limen" })).toHaveAttribute(
      "href",
      LINK_INSTALLA,
    );
    expect(
      screen.getByRole("link", { name: "Parla con Limen da Claude" }),
    ).toHaveAttribute("href", LINK_CLAUDE);
  });
});

describe("scheda della cella in demo", () => {
  const monta = () =>
    renderLingua(
      <HazardProvider>
        <CellPopup cellId={CELLA} />
      </HazardProvider>,
    );

  it("la scheda ridotta mostra il breakdown e dice cosa manca", async () => {
    const percorsi = annotaRichieste();
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue(RIGA);
    monta();

    expect(
      await screen.findByText("Dettagli non inclusi nella demo per questa cella"),
    ).toBeInTheDocument();
    expect(screen.getByText("0.21")).toBeInTheDocument();
    expect(screen.queryByText(/caricamento|Carico/i)).toBeNull();
    expect(screen.queryByText(/Errore/)).toBeNull();
    expect(fuori(percorsi)).toEqual([]);
  });

  it("la non misurata resta grigia, mai calma", async () => {
    annotaRichieste();
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue({
      ...RIGA,
      score: 0,
      level: "None",
      measured: false,
    });
    const { container } = monta();

    expect(await screen.findAllByText("non misurato")).not.toHaveLength(0);
    expect(container.querySelector(".popup-score")).toBeNull();
    expect(container.querySelector(".level-chip.is-unknown")).not.toBeNull();
  });

  it("un pericolo non calcolato è «non valutata», mai calma", async () => {
    annotaRichieste();
    vi.spyOn(defaultApiClient, "getCellMultiHazard").mockResolvedValue({
      scope: "cell",
      cell_id: CELLA,
      worst_hazard: "flood",
      per_hazard: [{ hazard: "landslide", score: 0.2, level: "Low" }],
    } as never);
    const { container } = monta();

    expect(await screen.findByText("non valutata")).toHaveClass("is-unknown");
    expect(screen.getByText(/non è stato calcolato su questa cella/)).toBeInTheDocument();
    expect(screen.queryByText(/Riprova/)).toBeNull();
    expect(container.querySelector(".popup-score")).toBeNull();
    // Le schede restano, e quelle senza valore non hanno il colore di «nessuno».
    const schede = screen.getAllByRole("tab");
    expect(schede).toHaveLength(3);
    const chip = schede[1]!.querySelector<HTMLElement>(".popup-scheda-chip")!;
    expect(chip.style.background).toBe("var(--muted)");
  });

  it("un 502 resta un errore", async () => {
    annotaRichieste();
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockRejectedValue(
      new ApiClientError("dati illeggibili", 502, null),
    );
    monta();

    expect(await screen.findByText(/Errore 502/)).toBeInTheDocument();
  });

  it("la scheda completa dice che la pioggia a 48 ore non c'è, e cita il meteo", async () => {
    const percorsi = annotaRichieste();
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue(RIGA);
    vi.spyOn(defaultApiClient, "getCellMultiHazard").mockResolvedValue({
      scope: "cell",
      cell_id: CELLA,
      worst_hazard: "landslide",
      per_hazard: [],
    } as never);
    const { container } = monta();

    expect(
      await screen.findByText(/pioggia a 48 ore non è nella demo/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Dettagli non inclusi nella demo per questa cella")).toBeNull();
    expect(container.textContent).toContain(meteoEcmwf());
    expect(fuori(percorsi)).toEqual([]);
  });
});

describe("fascia: ciò che la fotografia non copre", () => {
  it("tace quando ci sono tutte le regioni e il bollettino", async () => {
    renderLingua(<FasciaDemo />);
    await screen.findByText(/^Dati del/);
    expect(screen.queryByText(/altrove la mappa vuota/)).toBeNull();
    expect(screen.queryByText(/Manca il bollettino/)).toBeNull();
  });

  it("nomina le regioni presenti e il bollettino mancante", async () => {
    manifest.letto = {
      istantanea: ISTANTANEA,
      aoi: ["it-puglia", "it-basilicata"],
      bollettino_dpc: false,
    };
    renderLingua(<FasciaDemo />);
    expect(
      await screen.findByText(/^Solo Puglia, Basilicata: altrove la mappa vuota/),
    ).toBeTruthy();
    expect(screen.getByText(/Manca il bollettino.*non vuol dire nessuna allerta/)).toBeTruthy();
  });
});

describe("attribuzioni in demo", () => {
  it("restano sulla mappa e nelle regioni", async () => {
    annotaRichieste();
    vi.spyOn(defaultApiClient, "getRegioni").mockResolvedValue({ regioni: [] });
    const FakeMap = maplibregl.Map as unknown as { ultimeOpzioni: unknown };

    const mappa = renderLingua(
      <HazardProvider iniziale="flood">
        <MapStateProvider>
          <RiskMap />
        </MapStateProvider>
      </HazardProvider>,
    );
    const stile = JSON.stringify((FakeMap.ultimeOpzioni as { style?: unknown } | null)?.style);
    expect(stile).toContain(copernicusModificato());
    expect(stile).toContain("OpenStreetMap");
    mappa.unmount();

    FakeMap.ultimeOpzioni = null;
    renderLingua(<RegioniPage />);
    await waitFor(() =>
      expect(JSON.stringify((FakeMap.ultimeOpzioni as { style?: unknown } | null)?.style)).toContain("OpenStreetMap"),
    );
    // Le classi di alluvione delle regioni vengono anche da GloFAS.
    expect(document.body.textContent).toContain(copernicusModificato());
  });
});

describe("App", () => {
  const monta = () =>
    renderLingua(
      <HazardProvider>
        <MapStateProvider>
          <App />
        </MapStateProvider>
      </HazardProvider>,
    );

  it("la previsione vista da lontano dice che vuota non vuol dire calma", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    demo(true);
    window.location.hash = "#/dashboard?hazard=landslide&h=24&centro=12.6,42.7&z=5.2";
    const lontano = monta();
    expect(await screen.findByText(/Vuota non vuol dire calma/)).toBeInTheDocument();
    expect(screen.getByText(/la neve che cade è contata come pioggia/)).toBeInTheDocument();
    lontano.unmount();
    window.location.hash = "#/dashboard?hazard=landslide&h=24&centro=12.6,42.7&z=8";
    monta();
    expect(await screen.findByText(/previsione per cella/)).toBeInTheDocument();
    expect(screen.queryByText(/Vuota non vuol dire calma/)).toBeNull();
  });

  it("a inquadratura nazionale dice che i colori sono delle sole frane", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    demo(true);
    window.location.hash = "#/dashboard?centro=12.6,42.7&z=5.2";
    const lontano = monta();
    expect(await screen.findByText(/i colori sono delle sole frane/)).toBeInTheDocument();
    expect(screen.queryByText(/il peggiore in ogni cella/)).toBeNull();
    lontano.unmount();
    window.location.hash = "#/dashboard?centro=12.6,42.7&z=8";
    monta();
    expect(await screen.findByText(/il peggiore in ogni cella/)).toBeInTheDocument();
    expect(screen.queryByText(/i colori sono delle sole frane/)).toBeNull();
  });

  it("fuori dalla demo la fascia non c'è", () => {
    demo(false);
    annotaRichieste();
    const { container } = monta();

    expect(container.querySelector(".fascia-demo")).toBeNull();
    expect(screen.queryByRole("link", { name: "Installa Limen" })).toBeNull();
  });

  it.each([
    "#/",
    "#/dashboard",
    "#/regioni",
    "#/verifiche",
    "#/atlante",
    "#/workspace",
    "#/livelli",
    "#/notifiche",
    "#/lab",
    "#/lab/tecnico",
    "#/laboratorio/stato",
    "#/osservatorio",
    "#/come-funziona",
    "#/modello",
    "#/diagnostica-ml",
    "#/integrazioni",
    "#/sensori",
    "#/fonti",
    "#/meteo",
    "#/privacy",
    "#/partecipare",
    "#/installazione",
  ])("%s si apre senza errori e senza richieste fuori dalla demo", async (rotta) => {
    const errori = vi.spyOn(console, "error").mockImplementation(() => {});
    const percorsi = annotaRichieste();
    window.location.hash = rotta;
    const { container, unmount } = monta();
    await act(async () => {
      await new Promise((r) => setTimeout(r, 30));
    });
    // I pannelli che aprono richieste al clic restano chiusi.
    container.querySelectorAll("summary").forEach((s) => fireEvent.click(s));

    expect(container.querySelector(".fascia-demo")).not.toBeNull();
    expect(fuori(percorsi)).toEqual([]);
    // I 404 finti li scrive il codice stesso: non dicono niente della pagina.
    expect(
      errori.mock.calls
        .map((c) => c.map(String).join(" "))
        .filter((m) => !m.includes("ApiClientError: 404")),
    ).toEqual([]);
    unmount();
  });
});

describe("lo stato del meteo", () => {
  it("in demo è descritto e non si chiede", () => {
    const meteo = vi.spyOn(defaultApiClient, "getWeatherStatus");
    renderLingua(<WeatherPage />);

    expect(screen.getByRole("link", { name: "Installa Limen" })).toHaveAttribute(
      "href",
      LINK_INSTALLA,
    );
    expect(screen.queryByText(/caricamento|lettura/i)).toBeNull();
    expect(meteo).not.toHaveBeenCalled();
  });
});

/** Gli ascoltatori che i componenti registrano sulla mappa finta. */
function ascolti(): Map<string, (e: unknown) => void> {
  const su = new Map<string, (e: unknown) => void>();
  const finta = maplibregl.Map.prototype as unknown as {
    on: (tipo: string, a: unknown) => unknown;
  };
  vi.spyOn(finta, "on").mockImplementation(function (this: unknown, tipo, a) {
    if (typeof a === "function") su.set(tipo, a as (e: unknown) => void);
    return this;
  });
  return su;
}

describe("livelli che la demo non ha", () => {
  it("il catalogo dice perché e porta a Installa Limen", async () => {
    annotaRichieste();
    renderLingua(
      <HazardProvider>
        <MapStateProvider>
          <LayerCataloguePage />
        </MapStateProvider>
      </HazardProvider>,
    );

    const motivi = await screen.findAllByText(
      /^Non incluso nella demo: disponibile installando Limen/,
      { selector: ".liv-nota" },
    );
    expect(motivi.length).toBeGreaterThan(0);
    for (const m of motivi) {
      expect(m.querySelector("a")).toHaveAttribute("href", LINK_INSTALLA);
    }
    expect(screen.queryByText("Non disponibile su questo sito.")).toBeNull();
  });

  it("un link con un livello assente non lo conta fra quelli attivi", async () => {
    const errori = vi.spyOn(console, "error").mockImplementation(() => {});
    annotaRichieste();
    window.location.hash = "#/dashboard?livelli=pai,dpc";
    const { container, unmount } = renderLingua(
      <HazardProvider>
        <MapStateProvider>
          <App />
        </MapStateProvider>
      </HazardProvider>,
    );
    await act(async () => {
      await new Promise((r) => setTimeout(r, 30));
    });

    expect(container.querySelector(".map-conta")?.textContent).toBe("1");
    expect(
      errori.mock.calls
        .map((c) => c.map(String).join(" "))
        .filter((m) => !m.includes("ApiClientError: 404")),
    ).toEqual([]);
    unmount();
  });

  it("la divergenza chiede di ingrandire sotto zoom 7 e dice se l'archivio manca", () => {
    const su = ascolti();
    renderLingua(<DivergenceMap />);
    expect(screen.queryByText("Ingrandisci la mappa per vedere le celle")).toBeNull();

    // La mappa finta sta a zoom 6.
    act(() => su.get("zoom")?.({}));
    expect(screen.getByText("Ingrandisci la mappa per vedere le celle")).toBeInTheDocument();

    act(() => su.get("error")?.({ sourceId: "limen-divergence" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Dati della demo non disponibili");
  });

  it("fuori dalla demo la divergenza non aggiunge avvisi", () => {
    demo(false);
    const su = ascolti();
    renderLingua(<DivergenceMap />);

    expect(su.has("zoom")).toBe(false);
    expect(su.has("error")).toBe(false);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it.each([
    [true, 0],
    [false, 1],
  ])("i comuni in allerta si rileggono a tempo solo fuori dalla demo (%s)", (acceso, volte) => {
    demo(acceso);
    annotaRichieste();
    const intervalli = vi.spyOn(window, "setInterval");
    renderLingua(
      <HazardProvider>
        <MapStateProvider>
          <RiskMap overlayAttivi={new Set(["comuni-allerta"])} />
        </MapStateProvider>
      </HazardProvider>,
    );

    expect(
      intervalli.mock.calls.filter((c) => c[1] === INTERVALLO_COMUNE_ALLERTE_MS),
    ).toHaveLength(volte);
  });
});
