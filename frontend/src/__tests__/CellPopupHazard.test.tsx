// Il popup della cella per un pericolo che non sia le frane (#62).
//
// Prima il popup leggeva `s/m/e/f/h` dai `factors` e mostrava le etichette
// delle frane: una cella d'incendio dava cinque barre a 0.000 accanto a un
// punteggio non nullo. Con il marchio "solo frane" tolto dalla mappa il
// popup è raggiungibile anche per il fuoco, quindi il difetto sarebbe stato
// visibile al primo click.

import { render, screen, waitFor, within } from "@testing-library/react";
import { render as renderLingua } from "../test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CellPopup from "../components/CellPopup";
import { defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import type { CellBreakdownResponse, CellMultiHazardResponse, HazardsResponse } from "../types";

// Il selettore resta sul default. È voluto: il popup deve seguire il
// **pericolo della riga letta**, non quello selezionato — le due cose
// divergono per un istante ogni volta che una fetch è in volo, e far
// decidere al selettore significherebbe etichettare numeri d'incendio come
// frane finché la risposta non arriva.
const HAZARDS: HazardsResponse = {
  items: [
    { hazard: "landslide", label_it: "Frana" },
    { hazard: "wildfire", label_it: "Incendio" },
  ],
  default: "landslide",
};

const WILDFIRE_ROW: CellBreakdownResponse = {
  cell_id: "it-basilicata|1|1",
  hazard_type: "wildfire",
  computed_at: "2026-09-05T12:00:00Z",
  score: 0.44,
  level: "High",
  horizon: "24h",
  pipeline_version: "v1-deterministic",
  factors: {
    fwi_norm: 0.96,
    fuel: 0.35,
    slope: 0.0,
    spinup: false,
    fire_weather: { day: "2026-09-05", fwi: 47.9, chain_days: 46 },
  },
  explanation: {},
  measured: true,
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("CellPopup per pericolo", () => {
  it("mostra i componenti dell'incendio, non quelli delle frane", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue(WILDFIRE_ROW);

    render(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|1|1" />
      </HazardProvider>,
    );

    // La riga dice `wildfire`, il selettore dice `landslide`: vincono i dati.
    await waitFor(() =>
      expect(screen.getByText("FWI (tempo)")).toBeInTheDocument(),
    );
    expect(screen.getByText("Combustibile")).toBeInTheDocument();
    // Le etichette delle frane non devono comparire su una cella d'incendio.
    expect(screen.queryByText("S statico")).toBeNull();
    expect(screen.queryByText("H idrologico")).toBeNull();
    // E i valori sono quelli veri, non cinque zeri.
    expect(screen.getByText("0.960")).toBeInTheDocument();
  });

  it("dichiara l'avviamento della catena invece di nasconderlo", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue({
      ...WILDFIRE_ROW,
      factors: { ...WILDFIRE_ROW.factors, spinup: true },
    });

    render(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|1|1" />
      </HazardProvider>,
    );

    await waitFor(() =>
      expect(screen.getByText(/in avviamento/i)).toBeInTheDocument(),
    );
  });
});

describe("CellPopup alluvione", () => {
  it("distingue il segnale del fiume da quello della pioggia", async () => {
    // I due trigger sono mitigati da cose diverse — un argine e una caditoia
    // — quindi dire quale dei due sta parlando è metà dell'informazione.
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue({
      cell_id: "it-basilicata|2|2",
      hazard_type: "flood",
      computed_at: "2026-11-03T12:00:00Z",
      score: 0.62,
      level: "High",
      horizon: "24h",
      pipeline_version: "v1-deterministic",
      factors: {
        susceptibility: 0.8,
        pluvial: 0.1,
        fluvial: 0.78,
        mapped: true,
        discharge_ratio: 3.4,
        rain_mm: 12.0,
      },
      explanation: {},
      measured: true,
      piena: {
        anni: 5,
        picco_m3s: 340,
        soglie_m3s: { "2": 150, "5": 300 },
        giorno_picco: "2026-11-14",
        lettura: "",
      },
    });

    render(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|2|2" />
      </HazardProvider>,
    );

    await waitFor(() =>
      expect(screen.getByText("Suscettibilità")).toBeInTheDocument(),
    );
    expect(screen.getByText("Fiume")).toBeInTheDocument();
    expect(screen.getByText(/viene dal fiume/i)).toBeInTheDocument();
    // #522: la piena in periodi di ritorno, con l'attribuzione CEMS e l'avviso.
    expect(
      screen.getByText(/sopra la piena da 5 anni, picco previsto il 14 novembre/),
    ).toBeInTheDocument();
    expect(screen.getByText(/Copernicus Emergency Management Service/)).toBeInTheDocument();
    expect(screen.getByText(/non sono un avviso di piena/)).toBeInTheDocument();
    // Nessuna etichetta degli altri due pericoli.
    expect(screen.queryByText("S statico")).toBeNull();
    expect(screen.queryByText("FWI (tempo)")).toBeNull();
  });

  it("dichiara quando la cella è fuori dalle zone mappate", async () => {
    // Il mosaico ISPRA copre i bacini ufficialmente studiati: presentare il
    // valore di ripiego come una perimetrazione sarebbe una falsa precisione.
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue({
      cell_id: "it-basilicata|3|3",
      hazard_type: "flood",
      computed_at: "2026-11-03T12:00:00Z",
      score: 0.15,
      level: "Low",
      horizon: "24h",
      pipeline_version: "v1-deterministic",
      factors: {
        susceptibility: 0.15,
        pluvial: 1.0,
        fluvial: 0.0,
        mapped: false,
        discharge_ratio: null,
        rain_mm: 200.0,
      },
      explanation: {},
  measured: true,
    });

    render(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|3|3" />
      </HazardProvider>,
    );

    await waitFor(() =>
      expect(screen.getByText(/fuori dalle zone idrauliche mappate/i)).toBeInTheDocument(),
    );
  });
});

describe("cella non misurata", () => {
  it("non mostra un punteggio che sarebbe zero per assenza di dato", async () => {
    // Sulla mappa è grigia, e questo è il posto dove si viene a chiedere
    // perché (#143). Uno 0,00 accanto a «nessun pericolo» è la bugia da
    // togliere: la cella non è tranquilla, è ignota.
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue({
      ...WILDFIRE_ROW,
      score: 0,
      level: "None",
      measured: false,
    });

    const { container } = render(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|1|1" />
      </HazardProvider>,
    );

    await waitFor(() => expect(container.textContent).toContain("non misurato"));
    expect(container.textContent).not.toContain("0.00");
    expect(container.textContent).toContain("non è arrivato");
  });
});

describe("schede dei pericoli", () => {
  it("mostra tutti e tre i pericoli con il loro numero, e cambia al clic", async () => {
    // Il popup chiedeva un pericolo solo — quello del selettore, che in vista
    // d'insieme vale «frane» — e una cella con l'incendio alto mostrava le
    // barre delle frane senza dire che ce n'era uno peggiore.
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellMultiHazard").mockResolvedValue({
      scope: "cell",
      cell_id: "it-basilicata|1|1",
      aoi_id: "it-basilicata",
      worst_hazard: "wildfire",
      worst_level: "High",
      hazards_at_moderate: ["landslide", "wildfire"],
      hazards_at_high: ["wildfire"],
      per_hazard: [
        { hazard: "landslide", score: 0.38, level: "Moderate", computed_at: null },
        { hazard: "flood", score: 0.0, level: "None", computed_at: null },
        { hazard: "wildfire", score: 0.67, level: "High", computed_at: null },
      ],
    });
    const breakdown = vi
      .spyOn(defaultApiClient, "getCellBreakdown")
      .mockResolvedValue(WILDFIRE_ROW);

    const { container } = render(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|1|1" />
      </HazardProvider>,
    );

    await waitFor(() => expect(container.querySelectorAll(".popup-scheda")).toHaveLength(3));
    expect(container.textContent).toContain("Incendio 0,67");
    expect(container.textContent).toContain("Frana 0,38");
    // Si apre sul pericolo peggiore della cella, non sulle frane per default.
    await waitFor(() =>
      expect(breakdown).toHaveBeenLastCalledWith("it-basilicata|1|1", expect.anything(), "wildfire"),
    );

    const frana = [...container.querySelectorAll(".popup-scheda")].find((b) =>
      b.textContent?.startsWith("Frana"),
    );
    expect(frana).toBeDefined();
    (frana as HTMLElement).click();
    await waitFor(() =>
      expect(breakdown).toHaveBeenLastCalledWith("it-basilicata|1|1", expect.anything(), "landslide"),
    );
  });
});

describe("un pericolo non misurato nelle schede", () => {
  it("è «—» e grigio, mai «0,00»; uno zero misurato resta «0,00»", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellMultiHazard").mockResolvedValue({
      scope: "cell",
      cell_id: "it-basilicata|1|1",
      aoi_id: "it-basilicata",
      worst_hazard: "wildfire",
      worst_level: "High",
      hazards_at_moderate: ["wildfire"],
      hazards_at_high: ["wildfire"],
      per_hazard: [
        { hazard: "landslide", score: 0, level: "None", computed_at: null, measured: true },
        { hazard: "flood", score: 0, level: "None", computed_at: null, measured: false },
        { hazard: "wildfire", score: 0.67, level: "High", computed_at: null, measured: true },
      ],
    });
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue(WILDFIRE_ROW);
    const { container } = render(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|1|1" />
      </HazardProvider>,
    );
    await waitFor(() => expect(container.querySelectorAll(".popup-scheda")).toHaveLength(3));
    const [frana, allagamento] = [...container.querySelectorAll(".popup-scheda")];
    expect(frana!.textContent).toContain("0,00");
    expect(allagamento!.textContent).toContain("—");
    expect(allagamento!.textContent).toContain("non misurato");
    expect(allagamento!.textContent).not.toContain("0,00");
    const chip = allagamento!.querySelector<HTMLElement>(".popup-scheda-chip");
    expect(chip!.style.background).toContain("--muted");
  });
});

describe("CellPopup in inglese", () => {
  it("traduce componenti, classe e lettura dell'incendio, con il punto decimale", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue(WILDFIRE_ROW);

    renderLingua(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|1|1" exposure="abitato" />
      </HazardProvider>,
      { lingua: "en" },
    );

    await waitFor(() => expect(screen.getByText("FWI (weather)")).toBeInTheDocument());
    expect(screen.getByText("Fuel")).toBeInTheDocument();
    // La classe sta nel titolo e, di nuovo, nella colonna «now» della riga
    // delle prossime 72 ore.
    expect(within(document.getElementById("cell-id")!).getByText("High")).toBeInTheDocument();
    expect(screen.getByText(/Needs attention now/)).toBeInTheDocument();
    expect(screen.getByText(/Nearby: a built-up area\./)).toBeInTheDocument();
    // 47,9 in italiano, 47.9 in inglese.
    expect(screen.getByText(/FWI weather index 47\.9: Very High \(38–50\) class/)).toBeInTheDocument();
    expect(screen.queryByText("Combustibile")).toBeNull();
    expect(screen.getByRole("button", { name: /Are you an expert/ })).toBeInTheDocument();
  });
});

describe("CellPopup aperto da un link che dice il pericolo", () => {
  it("apre quella scheda, non la peggiore della cella", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(HAZARDS);
    vi.spyOn(defaultApiClient, "getCellMultiHazard").mockResolvedValue({
      cell_id: "it-basilicata|1|1",
      worst_hazard: "landslide",
      per_hazard: [],
    } as unknown as CellMultiHazardResponse);
    const chiesto = vi
      .spyOn(defaultApiClient, "getCellBreakdown")
      .mockResolvedValue(WILDFIRE_ROW);

    render(
      <HazardProvider>
        <CellPopup cellId="it-basilicata|1|1" apriSu="wildfire" />
      </HazardProvider>,
    );

    await waitFor(() => expect(screen.getByText("Combustibile")).toBeInTheDocument());
    expect(chiesto.mock.calls.map((c) => c[2])).toEqual(["wildfire"]);
  });
});
