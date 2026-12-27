// La scheda della cella spiega il numero (#841): componente, ruolo, valore e,
// solo dove il motore somma, la quota; «non misurato» con la causa, mai uno
// zero; e da dove viene il numero.

import { describe, expect, it, vi } from "vitest";

import CellPopup from "../components/CellPopup";
import {
  PercheQuestoNumero,
  Provenienza,
  SegnaliMancanti,
  T,
  righeComponenti,
} from "../components/SpiegazioneCella";
import { defaultApiClient } from "../lib/api-client";
import { sezioneComponente } from "../lib/sezioni-algoritmi";
import { HazardProvider } from "../lib/hazard";
import { render, screen, within } from "../test-utils";
import type { CellBreakdownResponse } from "../types";

const FRANA: CellBreakdownResponse = {
  cell_id: "it-puglia|1|1",
  hazard_type: "landslide",
  computed_at: "2026-12-07T10:00:00Z",
  score: 0.3,
  level: "Moderate",
  horizon: "24h",
  pipeline_version: "v1-deterministic",
  factors: { s: 0.4, m: 0.4, e: 0, f: 0, h: 0 },
  explanation: {
    model_version: "limen-deterministic-v1.1",
    valuation_time: "2026-12-07T09:00:00Z",
  },
  measured: true,
  completezza: {
    presenti: 5,
    totali: 5,
    dati_mancanti: [],
    segnali_mancanti: [],
    lettura: "5 ingredienti su 5, tutti presenti",
  },
  contributions: {
    model_version: "limen-deterministic-v1.1",
    weighted_sum: 0.3,
    items: [
      { key: "s", value: 0.4, weight: 0.35, weighted: 0.14, share: 0.14 / 0.3 },
      { key: "m", value: 0.4, weight: 0.4, weighted: 0.16, share: 0.16 / 0.3 },
      { key: "e", value: 0, weight: 0.15, weighted: 0, share: 0 },
      { key: "f", value: 0, weight: 0.07, weighted: 0, share: 0 },
      { key: "h", value: 0, weight: 0.03, weighted: 0, share: 0 },
    ],
  },
};

const ALLUVIONE: CellBreakdownResponse = {
  ...FRANA,
  hazard_type: "flood",
  factors: { susceptibility: 0.8, pluvial: 0.1, fluvial: 0.7, rain_mm: 12 },
  contributions: null,
};

function riga(nome: string): HTMLElement {
  return screen.getByRole("row", { name: new RegExp(nome) });
}

describe("Perché questo numero", () => {
  it("frana: ruolo, valore e quota dall'API", () => {
    render(<PercheQuestoNumero data={FRANA} hazard="landslide" />);

    expect(screen.getByRole("columnheader", { name: "Quota" })).toBeInTheDocument();
    const s = within(riga("S statico"));
    expect(s.getByText("terreno")).toBeInTheDocument();
    expect(s.getByText("0.400")).toBeInTheDocument();
    expect(s.getByText("47%")).toBeInTheDocument();
    const m = within(riga("M meteo"));
    expect(m.getByText("innesco")).toBeInTheDocument();
    expect(m.getByText("53%")).toBeInTheDocument();
    // Un componente a zero ha quota zero: è un valore, non un'assenza.
    expect(within(riga("E sismico")).getByText("0%")).toBeInTheDocument();
  });

  it("frana senza pioggia: l'innesco è «non misurato» con la causa, non 0,000", () => {
    render(
      <PercheQuestoNumero
        data={{
          ...FRANA,
          factors: { ...FRANA.factors, m: 0 },
          completezza: { ...FRANA.completezza!, segnali_mancanti: ["pioggia"] },
        }}
        hazard="landslide"
      />,
    );

    const m = within(riga("M meteo"));
    expect(m.getByText("non misurato")).toBeInTheDocument();
    expect(m.getByText(/pioggia prevista e osservata non è arrivata/)).toBeInTheDocument();
    expect(m.queryByText("0.000")).toBeNull();
    expect(m.queryByText("0%")).toBeNull();
  });

  it("frana di un'altra versione del modello: niente quote, e lo dice", () => {
    render(<PercheQuestoNumero data={{ ...FRANA, contributions: null }} hazard="landslide" />);

    expect(screen.queryByRole("columnheader", { name: "Quota" })).toBeNull();
    expect(screen.getByText(/un'altra versione del modello/)).toBeInTheDocument();
  });

  it("frana tagliata dal cancello: dice somma pesata e punteggio", () => {
    render(
      <PercheQuestoNumero
        data={{ ...FRANA, score: 0.2, contributions: { ...FRANA.contributions!, weighted_sum: 0.3 } }}
        hazard="landslide"
      />,
    );

    expect(screen.getByText(/tagliato dal cancello d'innesco/)).toBeInTheDocument();
  });

  it("alluvione: formula moltiplicativa, nessuna quota", () => {
    render(<PercheQuestoNumero data={ALLUVIONE} hazard="flood" />);

    expect(screen.queryByRole("columnheader", { name: "Quota" })).toBeNull();
    expect(screen.getByText(/non si sommano/)).toBeInTheDocument();
    expect(within(riga("Suscettibilità")).getByText("terreno")).toBeInTheDocument();
    expect(within(riga("Fiume")).getByText("innesco")).toBeInTheDocument();
    expect(within(riga("Fiume")).getByText("0.700")).toBeInTheDocument();
  });

  it("in inglese: ruoli e intestazioni tradotti", () => {
    render(<PercheQuestoNumero data={FRANA} hazard="landslide" />, { lingua: "en" });

    expect(screen.getByText("Why this number")).toBeInTheDocument();
    expect(within(riga("S static")).getByText("terrain")).toBeInTheDocument();
    expect(within(riga("M weather")).getByText("trigger")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Share" })).toBeInTheDocument();
  });

  it("righeComponenti: un segnale mancante svuota solo il suo componente", () => {
    const righe = righeComponenti(T.it, "flood", {
      factors: ALLUVIONE.factors,
      contributions: null,
      completezza: { ...FRANA.completezza!, segnali_mancanti: ["portata"] },
    });
    expect(righe.find((r) => r.key === "fluvial")?.value).toBeNull();
    expect(righe.find((r) => r.key === "pluvial")?.value).toBe(0.1);
    expect(righe.find((r) => r.key === "susceptibility")?.value).toBe(0.8);
  });
});

describe("Da dove viene", () => {
  it("modello, istante valutato, orizzonte e fonti", () => {
    render(<Provenienza data={FRANA} hazard="landslide" place="Bari" />);

    expect(screen.getByText("limen-deterministic-v1.1")).toBeInTheDocument();
    expect(screen.getByText("v1-deterministic")).toBeInTheDocument();
    expect(screen.getByText("Istante valutato")).toBeInTheDocument();
    expect(screen.getByText("24h")).toBeInTheDocument();
    expect(screen.getByText(/terremoti INGV/)).toBeInTheDocument();
    expect(screen.getByText(/cella peggiore del comune/)).toBeInTheDocument();
    expect(screen.queryByText(/Copernicus Emergency Management Service/)).toBeNull();
    expect(screen.getByRole("link", { name: "Come viene calcolato" })).toHaveAttribute(
      "href",
      "#/come-funziona",
    );
  });

  it("alluvione: sempre l'attribuzione Copernicus e l'avviso, anche senza piena", () => {
    render(<Provenienza data={ALLUVIONE} hazard="flood" />);

    expect(screen.getByText(/Copernicus Emergency Management Service/)).toBeInTheDocument();
    expect(screen.getByText(/non sono un avviso di piena/)).toBeInTheDocument();
  });

  it("senza model_version usa la catena di calcolo, senza ripeterla", () => {
    render(<Provenienza data={{ ...FRANA, explanation: {} }} hazard="landslide" />);

    expect(screen.getAllByText("v1-deterministic")).toHaveLength(1);
    expect(screen.queryByText("Istante valutato")).toBeNull();
  });
});

describe("cella non misurata", () => {
  it("elenca i segnali mancanti con la causa", () => {
    render(<SegnaliMancanti ids={["fwi", "ignoto"]} />);

    expect(screen.getByText(/catena FWI non è disponibile/)).toBeInTheDocument();
    expect(screen.getByText(/ignoto: il segnale del giorno non è arrivato/)).toBeInTheDocument();
  });

  it("nella scheda: causa e provenienza, nessuno zero", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue({
      items: [{ hazard: "wildfire", label_it: "Incendio" }],
      default: "wildfire",
    });
    vi.spyOn(defaultApiClient, "getCellMultiHazard").mockRejectedValue(new Error("x"));
    vi.spyOn(defaultApiClient, "getCellRainOutlook").mockRejectedValue(new Error("x"));
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue({
      ...FRANA,
      hazard_type: "wildfire",
      score: 0,
      level: "None",
      measured: false,
      factors: { fwi_norm: 0, fuel: 0.4, slope: 0 },
      contributions: null,
      completezza: { ...FRANA.completezza!, segnali_mancanti: ["fwi"] },
    });

    const { container } = render(
      <HazardProvider>
        <CellPopup cellId="it-puglia|1|1" />
      </HazardProvider>,
    );

    expect(await screen.findByText(/catena FWI non è disponibile/)).toBeInTheDocument();
    expect(screen.getByText("Da dove viene")).toBeInTheDocument();
    expect(container.textContent).not.toContain("0.00");
  });
});

describe("la frase che dice da dove nasce il punteggio", () => {
  it("frana: decide la quota nel totale, non il valore grezzo", async () => {
    vi.spyOn(defaultApiClient, "getCellMultiHazard").mockRejectedValue(new Error("x"));
    vi.spyOn(defaultApiClient, "getCellRainOutlook").mockRejectedValue(new Error("x"));
    // L'acqua vale 0,885 ma pesa 0,03; il versante 0,361 e pesa 0,35.
    vi.spyOn(defaultApiClient, "getCellBreakdown").mockResolvedValue({
      ...FRANA,
      score: 0.23,
      level: "Low",
      factors: { ...FRANA.factors, s: 0.361, m: 0.194, h: 0.885 },
      contributions: {
        model_version: "limen-deterministic-v1.1",
        weighted_sum: 0.23,
        items: [
          { key: "s", value: 0.361, weight: 0.35, weighted: 0.126, share: 0.55 },
          { key: "m", value: 0.194, weight: 0.4, weighted: 0.078, share: 0.34 },
          { key: "h", value: 0.885, weight: 0.03, weighted: 0.027, share: 0.12 },
        ],
      },
    });
    const { container } = render(
      <HazardProvider>
        <CellPopup cellId="it-puglia|1|1" />
      </HazardProvider>,
    );
    expect(await screen.findByText(/nasce soprattutto dalla natura del versante/)).toBeInTheDocument();
    expect(container.textContent).not.toContain("Nessuna preoccupazione");
  });
});

describe("dal nome del componente agli algoritmi", () => {
  it("la funzione dà l'ancora, o null se il componente non ha una sezione", () => {
    expect(sezioneComponente("landslide", "s")).toBe("#/algoritmi/s-il-posto");
    expect(sezioneComponente("flood", "pluvial")).toBe("#/algoritmi/la-spinta-della-pioggia");
    expect(sezioneComponente("flood", "s")).toBeNull();
    expect(sezioneComponente("wildfire", "constructor")).toBeNull();
  });

  it("il nome è un link alla sua sezione, e il «?» resta", () => {
    render(<PercheQuestoNumero data={FRANA} hazard="landslide" />);
    const s = within(riga("S statico"));
    expect(s.getByRole("link", { name: "S statico" })).toHaveAttribute(
      "href",
      "#/algoritmi/s-il-posto",
    );
    expect(s.getByRole("button")).toBeInTheDocument();
  });

  it("anche per gli altri pericoli, e anche dove il valore non è misurato", () => {
    render(
      <PercheQuestoNumero
        data={{
          ...ALLUVIONE,
          completezza: { ...FRANA.completezza!, segnali_mancanti: ["portata"] },
        }}
        hazard="flood"
      />,
    );
    expect(screen.getByRole("link", { name: "Fiume" })).toHaveAttribute(
      "href",
      "#/algoritmi/la-spinta-del-fiume",
    );
  });
});
