import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import WorkspacePage, { FissaNelWorkspace } from "../components/WorkspacePage";
import { ApiClientError, defaultApiClient } from "../lib/api-client";
import { STORAGE_KEY } from "../lib/workspace";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { ComuniBoundaries, EventsAtlasResponse, ForecastRunsResponse } from "../types";
import { comune, evento } from "./fixtures-workspace";

function atlante(): EventsAtlasResponse {
  return {
    generated_at: "2026-12-08T09:00:00Z",
    events_from: "2026-09-09",
    alerts_from: "2026-09-09",
    alerts_to: "2026-12-08",
    counts: [],
    events: [evento(), evento({ id: "altrove", municipalities: ["001001"], place: "Altrove" })],
    alerts_without_event: [],
  };
}

function corse(): ForecastRunsResponse {
  return {
    hazard: "landslide",
    stored_from: "Moderate",
    horizons: [24, 48, 72],
    runs: [
      {
        slot: "2026-12-08T08:00:00Z",
        issued_at: "2026-12-08T08:03:00Z",
        state: "rows",
        steps: [
          { horizon_h: 24, valid_at: "2026-12-09T08:00:00Z", stored: false, measured: true, score: null, level: null },
          { horizon_h: 48, valid_at: "2026-12-10T08:00:00Z", stored: true, measured: true, score: 0.6, level: "High" },
        ],
      },
    ],
  };
}

function confini(): ComuniBoundaries {
  return {
    type: "FeatureCollection",
    tolerance_m: 30,
    missing: [],
    features: [
      {
        type: "Feature",
        properties: { istat_code: "072006", name: "Bari" },
        geometry: {
          type: "Polygon",
          coordinates: [[[16.7, 41.0], [17.0, 41.0], [17.0, 41.2], [16.7, 41.2], [16.7, 41.0]]],
        },
        bbox: [16.7, 41.0, 17.0, 41.2],
      },
    ],
  };
}

beforeEach(() => {
  vi.spyOn(defaultApiClient, "getComuniBoundaries").mockResolvedValue(confini());
  vi.spyOn(defaultApiClient, "getComuneSituation").mockResolvedValue({ opendecision_url: null });
  vi.spyOn(defaultApiClient, "getEventsAtlas").mockResolvedValue(atlante());
  vi.spyOn(defaultApiClient, "getLegend").mockResolvedValue({
    classes: [],
    model_version: "limen-deterministic-v1.1",
  });
  vi.spyOn(defaultApiClient, "getProvenienza").mockResolvedValue({
    motore: "deterministic",
    sfidante: null,
    sfidante_ml_attivo: false,
    meteo_modello: "best_match",
    correttore_pioggia: { stato: "raccolta_dati", nodi_raccolti: 0, nodi_obiettivo: 0 },
    spiegazioni_modello: null,
  });
  vi.spyOn(defaultApiClient, "getComune").mockImplementation((istat: string) =>
    istat === "072006"
      ? Promise.resolve({ comune: comune(), cells: [] })
      : Promise.reject(new ApiClientError("404", 404, null)),
  );
  vi.spyOn(defaultApiClient, "getComuneForecastRuns").mockResolvedValue(corse());
  vi.spyOn(defaultApiClient, "getComuneLayersCoverage").mockResolvedValue({
    generated_at: "2026-12-08T09:00:00Z",
    istat_code: "072006",
    name: "Bari",
    aoi_id: "it-puglia",
    cells: 10,
    layers: [],
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  window.localStorage.clear();
  window.history.replaceState(null, "", "#/");
});

describe("la pagina del workspace", () => {
  it("vuoto: dice come cominciare e porta comunque l'avvertenza", async () => {
    window.history.replaceState(null, "", "#/workspace");
    render(<WorkspacePage />);
    expect(screen.getByText(/Nessun comune fissato/)).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(/Protezione Civile/);
    expect(
      screen.getAllByText(/Contiene informazioni modificate del Copernicus Emergency Management Service, \d{4}/).length,
    ).toBeGreaterThan(0);
  });

  it("un link condiviso apre i suoi comuni: classi scritte, non misurato, eventi del comune", async () => {
    window.history.replaceState(null, "", "#/workspace?comuni=072006,999999");
    render(<WorkspacePage />);
    const scheda = await screen.findByRole("article", { name: /Bari/ });
    await within(scheda).findByText("Moderato");
    const righe = within(scheda).getAllByRole("row");
    const flood = righe.find((r) => r.getAttribute("data-hazard") === "flood")!;
    expect(within(flood).getByText("non misurato")).toBeInTheDocument();
    const wildfire = righe.find((r) => r.getAttribute("data-hazard") === "wildfire")!;
    expect(within(wildfire).getByText("sotto Moderato")).toBeInTheDocument();
    expect(within(scheda).getByText(/Non misurato: Allagamento/)).toBeInTheDocument();
    expect(await within(scheda).findByRole("link", { name: /Frana · Bari/ })).toHaveAttribute(
      "href",
      "#/atlante/frana-bari",
    );
    expect(within(scheda).queryByText(/Altrove/)).toBeNull();
    expect(await screen.findByText("Nessun comune con codice 999999.")).toBeInTheDocument();
    expect(screen.getByText(/Stai guardando un workspace condiviso/)).toBeInTheDocument();
    // Il link condiviso non sovrascrive il workspace di chi lo apre finché non lo chiede.
    expect(window.localStorage.getItem(STORAGE_KEY)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Tienilo come mio workspace" }));
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe("072006,999999");
  });

  it("il dossier PDF dell'insieme viene dal server, con tutti i comuni fissati", async () => {
    window.history.replaceState(null, "", "#/workspace?comuni=072006,999999");
    render(<WorkspacePage />);
    const pdf = await screen.findByRole("link", { name: "Scarica il dossier PDF dei comuni" });
    expect(pdf.getAttribute("href")).toMatch(/\/api\/workspace\/dossier\.pdf\?istat=072006,999999$/);
    expect(pdf).toHaveAttribute("download");
  });

  it("togliere un comune aggiorna storage e link", async () => {
    window.localStorage.setItem(STORAGE_KEY, "072006");
    window.history.replaceState(null, "", "#/workspace");
    render(<WorkspacePage />);
    await screen.findByRole("article", { name: /Bari/ });
    fireEvent.click(screen.getByRole("button", { name: "Togli Bari" }));
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe("");
    expect(window.location.hash).toBe("#/workspace");
    expect(screen.getByText(/Nessun comune fissato/)).toBeInTheDocument();
  });

  it("si cerca e si fissa un comune", async () => {
    vi.spyOn(defaultApiClient, "getTopComuni").mockResolvedValue({ comuni: [comune()] });
    window.history.replaceState(null, "", "#/workspace");
    render(<WorkspacePage />);
    fireEvent.change(screen.getByLabelText("Nome o codice ISTAT a sei cifre"), {
      target: { value: "Bari" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Cerca" }));
    fireEvent.click(await screen.findByRole("button", { name: "Fissa Bari (072006)" }));
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe("072006");
    expect(window.location.hash).toBe("#/workspace?comuni=072006");
    expect(await screen.findByRole("article", { name: /Bari/ })).toBeInTheDocument();
  });

  it("l'export CSV parte nel browser con la provenienza", async () => {
    const blobs: Blob[] = [];
    const crea = vi.fn((b: Blob) => {
      blobs.push(b);
      return "blob:x";
    });
    Object.assign(URL, { createObjectURL: crea, revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    window.history.replaceState(null, "", "#/workspace?comuni=072006");
    render(<WorkspacePage />);
    await screen.findByText("Moderato");
    const bottone = screen.getByRole("button", { name: "Scarica CSV" });
    await waitFor(() => expect(bottone).toBeEnabled());
    fireEvent.click(bottone);
    expect(click).toHaveBeenCalled();
    const testo = await blobs[0]!.text();
    expect(testo).toContain("landslide=limen-deterministic-v1.1");
    expect(testo).toContain("# disclaimer:");
    expect(testo).toMatch(/072006,Bari,it-puglia,landslide/);
  });

  it("la scheda disegna il confine, e l'export GeoJSON porta il poligono", async () => {
    const blobs: Blob[] = [];
    Object.assign(URL, {
      createObjectURL: vi.fn((b: Blob) => {
        blobs.push(b);
        return "blob:x";
      }),
      revokeObjectURL: vi.fn(),
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    window.history.replaceState(null, "", "#/workspace?comuni=072006,999999");
    render(<WorkspacePage />);
    const scheda = await screen.findByRole("article", { name: /Bari/ });
    const sagoma = await within(scheda).findByRole("img", { name: "Confine di Bari" });
    expect(sagoma.querySelector("path")?.getAttribute("d")).toMatch(/^M0\.0,.*Z$/);
    // Una sola richiesta per tutti i comuni fissati.
    expect(defaultApiClient.getComuniBoundaries).toHaveBeenCalledTimes(1);
    expect(defaultApiClient.getComuniBoundaries).toHaveBeenCalledWith(["072006", "999999"], expect.anything());
    const bottone = screen.getByRole("button", { name: "Scarica GeoJSON" });
    await waitFor(() => expect(bottone).toBeEnabled());
    fireEvent.click(bottone);
    const gj = JSON.parse(await blobs[0]!.text()) as GeoJSON.FeatureCollection;
    expect(gj.features[0]!.geometry.type).toBe("Polygon");
    expect(gj.features[0]!.properties).toMatchObject({ boundary_tolerance_m: 30, centroid: [16.87, 41.12] });
  });

  it("senza confini la scheda resta senza sagoma", async () => {
    vi.spyOn(defaultApiClient, "getComuniBoundaries").mockRejectedValue(new Error("giù"));
    window.history.replaceState(null, "", "#/workspace?comuni=072006");
    render(<WorkspacePage />);
    const scheda = await screen.findByRole("article", { name: /Bari/ });
    await within(scheda).findByText("Moderato");
    expect(within(scheda).queryByRole("img", { name: /Confine/ })).toBeNull();
  });

  it("parla inglese", async () => {
    window.history.replaceState(null, "", "#/workspace?comuni=072006");
    render(<WorkspacePage />, { lingua: "en" });
    await screen.findByText("Moderate");
    expect(screen.getByText("not measured")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download GeoJSON" })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(/national Civil Protection Department/);
  });
});

describe("il dossier", () => {
  it("mostra situazione, ultima corsa, eventi, limiti e attribuzione, e si stampa", async () => {
    const stampa = vi.spyOn(window, "print").mockImplementation(() => {});
    window.history.replaceState(null, "", "#/workspace/dossier/072006");
    render(<WorkspacePage />);
    expect(await screen.findByRole("heading", { name: "Dossier · Bari" })).toBeInTheDocument();
    expect(screen.getAllByRole("note")[0]).toHaveTextContent(/non è un sistema di allertamento ufficiale/);
    const corse = screen.getByRole("region", { name: "Ultima corsa previsionale archiviata" });
    expect((await within(corse).findAllByText("sotto Moderato o non archiviata")).length).toBe(3);
    expect(within(corse).getAllByText("Alto")).toHaveLength(3);
    expect(screen.getByRole("region", { name: "Limiti" })).toHaveTextContent(/non l'esposizione/);
    expect(screen.getAllByText(/Contiene informazioni modificate del Copernicus/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Stampa o salva in PDF" }));
    expect(stampa).toHaveBeenCalled();
  });

  it("offre il PDF del server, e la stampa del browser resta", async () => {
    window.history.replaceState(null, "", "#/workspace/dossier/072006");
    render(<WorkspacePage />, { lingua: "en" });
    await screen.findByRole("heading", { name: "Dossier · Bari" });
    const pdf = screen.getByRole("link", { name: "Download PDF" });
    expect(pdf.getAttribute("href")).toMatch(/\/api\/workspace\/dossier\.pdf\?istat=072006$/);
    expect(pdf).toHaveAttribute("download");
    expect(screen.getByRole("button", { name: "Print or save as PDF" })).toBeInTheDocument();
  });

  it("disegna il confine e porta al laboratorio; OpenDecision solo se configurato", async () => {
    window.history.replaceState(null, "", "#/workspace/dossier/072006");
    render(<WorkspacePage />);
    await screen.findByRole("heading", { name: "Dossier · Bari" });
    expect(await screen.findByRole("img", { name: "Confine di Bari" })).toBeInTheDocument();
    expect(screen.getByText("Confine ISTAT semplificato a 30 m.")).toBeInTheDocument();
    const link = screen.getByRole("region", { name: "Collegamenti" });
    expect(within(link).getByRole("link", { name: "Apri nel laboratorio" })).toHaveAttribute("href", "#/lab");
    await waitFor(() => expect(defaultApiClient.getComuneSituation).toHaveBeenCalled());
    expect(within(link).queryByRole("link", { name: "Apri in OpenDecision" })).toBeNull();
  });

  it("con OpenDecision configurato il link è quello della situazione", async () => {
    const od = "https://od.example.org/nuova?app=limen&kind=comune&id=072006";
    vi.spyOn(defaultApiClient, "getComuneSituation").mockResolvedValue({ opendecision_url: od });
    window.history.replaceState(null, "", "#/workspace/dossier/072006");
    render(<WorkspacePage />, { lingua: "en" });
    expect(await screen.findByRole("link", { name: "Open in OpenDecision" })).toHaveAttribute("href", od);
    expect(screen.getByRole("link", { name: "Open in the lab" })).toHaveAttribute("href", "#/lab");
  });

  it("un comune che non c'è lo dice", async () => {
    window.history.replaceState(null, "", "#/workspace/dossier/999999");
    render(<WorkspacePage />);
    expect(await screen.findByText("Nessun comune con codice 999999.")).toBeInTheDocument();
  });

  it("un errore si dice e si riprova", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getComune")
      .mockRejectedValueOnce(new Error("giù"))
      .mockResolvedValue({ comune: comune(), cells: [] });
    window.history.replaceState(null, "", "#/workspace/dossier/072006");
    render(<WorkspacePage />);
    const avviso = await screen.findByRole("alert");
    fireEvent.click(within(avviso).getByRole("button", { name: "Riprova" }));
    expect(await screen.findByRole("heading", { name: "Dossier · Bari" })).toBeInTheDocument();
    expect(spia).toHaveBeenCalledTimes(2);
  });
});

describe("dalla lista dei comuni", () => {
  it("il bottone fissa il comune nel workspace", () => {
    render(<FissaNelWorkspace istat="072006" nome="Bari" />);
    fireEvent.click(screen.getByRole("button", { name: "Fissa Bari nel workspace" }));
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe("072006");
    expect(screen.getByRole("button", { name: "Nel workspace" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Apri il workspace" })).toHaveAttribute(
      "href",
      "#/workspace?comuni=072006",
    );
  });
});
