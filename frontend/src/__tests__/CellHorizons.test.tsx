// «Come cambia nelle prossime 72 ore» nella scheda della cella (#843): ogni
// valore con la sua classe in parole, il non misurato grigio e mai 0, e il
// file scaricato con quello che la riga mostra.

import { afterEach, describe, expect, it, vi } from "vitest";

import CellHorizons, {
  CELL_EXPORT_FORMAT,
  CellHorizonsView,
  buildCellExport,
  horizonPoints,
} from "../components/CellHorizons";
import { defaultApiClient } from "../lib/api-client";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { CellBreakdownResponse, CellForecastHorizonsResponse } from "../types";

const RIGA: CellBreakdownResponse = {
  cell_id: "it-puglia|3|4",
  hazard_type: "landslide",
  computed_at: "2026-12-10T08:00:00+00:00",
  score: 0.42,
  level: "Moderate",
  horizon: "now",
  pipeline_version: "v1",
  factors: {},
  explanation: { model_version: "limen-deterministic-v1.1" },
  measured: true,
};

const RUN = "2026-12-10T02:20:00+00:00";

const PREVISIONE: CellForecastHorizonsResponse = {
  cell_id: "it-puglia|3|4",
  hazard: "landslide",
  stored_from: "Moderate",
  run: { state: "rows", started_at: RUN, last_ok_at: RUN },
  steps: [
    {
      horizon_h: 24,
      state: "forecast",
      measured: true,
      score: 0.71,
      level: "High",
      run_at: RUN,
      valid_at: "2026-12-11T02:20:00+00:00",
    },
    {
      horizon_h: 48,
      state: "unmeasured",
      measured: false,
      score: null,
      level: null,
      run_at: RUN,
      valid_at: "2026-12-12T02:20:00+00:00",
    },
    {
      horizon_h: 72,
      state: "below",
      measured: true,
      score: null,
      level: null,
      run_at: RUN,
      valid_at: "2026-12-13T02:20:00+00:00",
    },
  ],
};

function passi(): HTMLElement[] {
  return within(
    screen.getByRole("region", { name: "Come cambia nelle prossime 72 ore" }),
  ).getAllByRole("listitem");
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("CellHorizonsView", () => {
  it("mette ogni valore accanto alla sua classe in parole", () => {
    render(<CellHorizonsView data={RIGA} hazard="landslide" forecast={PREVISIONE} />);
    const [adesso, p24] = passi();
    expect(adesso).toHaveTextContent("adesso");
    expect(adesso).toHaveTextContent("0,42");
    expect(adesso).toHaveTextContent("Moderato");
    expect(p24).toHaveTextContent("+24 h");
    expect(p24).toHaveTextContent("0,71");
    expect(p24).toHaveTextContent("Alto");
  });

  it("il non misurato è grigio con l'etichetta, mai 0", () => {
    render(<CellHorizonsView data={RIGA} hazard="landslide" forecast={PREVISIONE} />);
    const p48 = passi()[2]!;
    expect(p48).toHaveTextContent("non misurato");
    expect(p48).not.toHaveTextContent(/\d,\d/);
    expect(p48.querySelector(".level-chip.is-unknown")).not.toBeNull();
  });

  it("sotto Moderato si dice, senza numero né colore della scala", () => {
    render(<CellHorizonsView data={RIGA} hazard="landslide" forecast={PREVISIONE} />);
    const p72 = passi()[3]!;
    expect(p72).toHaveTextContent("sotto Moderato");
    expect(p72).not.toHaveTextContent(/\d,\d/);
    expect(p72.querySelector(".level-chip.is-below")).not.toBeNull();
    expect(screen.getByText(/solo da Moderato in su/)).toBeInTheDocument();
  });

  it("anche l'adesso non misurato resta senza numero", () => {
    render(
      <CellHorizonsView
        data={{ ...RIGA, measured: false, score: 0 }}
        hazard="landslide"
        forecast={PREVISIONE}
      />,
    );
    const adesso = passi()[0]!;
    expect(adesso).toHaveTextContent("non misurato");
    expect(adesso).not.toHaveTextContent("0,00");
  });

  it("senza previsione le scadenze sono non disponibili, non calme", () => {
    render(<CellHorizonsView data={RIGA} hazard="landslide" forecast={null} />);
    const [, ...scadenze] = passi();
    for (const p of scadenze) expect(p).toHaveTextContent("non disponibile");
  });

  it("parla inglese", () => {
    render(<CellHorizonsView data={RIGA} hazard="landslide" forecast={PREVISIONE} />, {
      lingua: "en",
    });
    expect(screen.getByText("How it changes over the next 72 hours")).toBeInTheDocument();
    expect(screen.getByText("not measured")).toBeInTheDocument();
    expect(screen.getByText("below Moderate")).toBeInTheDocument();
    expect(screen.getByText("High")).toBeInTheDocument();
  });
});

describe("l'export", () => {
  const ORA = new Date("2026-12-10T09:00:00Z");

  it("porta solo quello che la riga mostra", () => {
    const out = buildCellExport({
      data: RIGA,
      hazard: "landslide",
      place: "Bari",
      forecast: PREVISIONE,
      now: ORA,
      lingua: "it",
    });
    expect(out["format"]).toBe(CELL_EXPORT_FORMAT);
    expect(out["cell_id"]).toBe("it-puglia|3|4");
    expect(out["comune"]).toBe("Bari");
    expect(out["model_version"]).toBe("limen-deterministic-v1.1");
    expect(out["pipeline_version"]).toBe("v1");
    expect(out["forecast_run"]).toEqual(PREVISIONE.run);
    expect(out["attribution"]).toBeUndefined();
    const orizzonti = out["horizons"] as Record<string, unknown>[];
    expect(orizzonti.map((o) => o["horizon_h"])).toEqual([0, 24, 48, 72]);
    expect(orizzonti[2]).toMatchObject({ state: "unmeasured", measured: false, score: null });
    expect(orizzonti[1]).toMatchObject({ score: 0.71, level: "High", measured: true });
  });

  it("per l'alluvione porta l'attribuzione Copernicus", () => {
    const out = buildCellExport({
      data: { ...RIGA, hazard_type: "flood" },
      hazard: "flood",
      forecast: null,
      now: ORA,
      lingua: "en",
    });
    expect(out["attribution"]).toContain(
      "Contains modified Copernicus Emergency Management Service information, 2026",
    );
    expect(horizonPoints(RIGA, null).slice(1).every((p) => p.state === "unknown")).toBe(true);
  });

  it("il bottone scarica il JSON della cella", async () => {
    const blobs: Blob[] = [];
    Object.assign(URL, {
      createObjectURL: vi.fn((b: Blob) => {
        blobs.push(b);
        return "blob:x";
      }),
      revokeObjectURL: vi.fn(),
    });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    vi.spyOn(defaultApiClient, "getCellForecastHorizons").mockResolvedValue(PREVISIONE);
    render(<CellHorizons data={RIGA} hazard="landslide" place="Bari" />);
    await waitFor(() => expect(screen.getByText("Alto")).toBeInTheDocument());
    fireEvent.click(
      screen.getByRole("button", { name: "Scarica i dati della cella it-puglia|3|4 in JSON" }),
    );
    expect(click).toHaveBeenCalled();
    const json = JSON.parse(await blobs[0]!.text()) as Record<string, unknown>;
    expect(json["comune"]).toBe("Bari");
    expect(json["hazard"]).toBe("landslide");
    expect((json["horizons"] as unknown[]).length).toBe(4);
  });
});
