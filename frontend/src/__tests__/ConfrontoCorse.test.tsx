// Il confronto fra corse previsionali (#843): stesso momento di validità,
// «non archiviato» non è Basso, «non misurato» non è un numero, e gli stati
// di caricamento, errore e vuoto.

import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import { describe, expect, it, vi } from "vitest";

const { getComuneForecastRuns, getHazards } = vi.hoisted(() => ({
  getComuneForecastRuns: vi.fn(),
  getHazards: vi.fn(),
}));
vi.mock("../lib/api-client", async (importActual) => {
  const vero = await importActual<typeof import("../lib/api-client")>();
  return { ...vero, defaultApiClient: { getComuneForecastRuns, getHazards } };
});

import ConfrontoCorse, {
  allinea,
  corsaDiConfronto,
  riuscite,
  variazione,
} from "../components/ConfrontoCorse";
import { HazardProvider } from "../lib/hazard";
import type { ForecastRun, ForecastRunState, ForecastRunStep } from "../types";

const ORA = Date.UTC(2026, 11, 7, 8, 20);
const H = 3600_000;

function passo(slot: number, h: number, resto: Partial<ForecastRunStep> = {}): ForecastRunStep {
  return {
    horizon_h: h,
    valid_at: new Date(slot + h * H).toISOString(),
    stored: false,
    measured: true,
    score: null,
    level: null,
    ...resto,
  };
}

function corsa(
  slot: number,
  passi: Record<number, Partial<ForecastRunStep>> = {},
  state: ForecastRunState = "rows",
): ForecastRun {
  const conScadenze = state === "rows" || state === "empty";
  return {
    slot: new Date(slot).toISOString(),
    issued_at: state === "missing" ? null : new Date(slot + 5 * 60_000).toISOString(),
    state,
    steps: conScadenze ? [24, 48, 72].map((h) => passo(slot, h, passi[h])) : [],
  };
}

const alto = { stored: true, score: 0.62, level: "High" as const };
const moderato = { stored: true, score: 0.5, level: "Moderate" as const };

describe("le regole del confronto", () => {
  it("allinea sullo stesso momento di validità, non sullo stesso anticipo", () => {
    const oggi = corsa(ORA);
    const ieri = corsa(ORA - 24 * H);
    const allineate = allinea(oggi, ieri);
    // +24 h di oggi è +48 h di ieri; +72 h di oggi ieri non c'era.
    expect(allineate.map((p) => p?.horizon_h)).toEqual([48, 72, undefined]);
  });

  it("sceglie come B la prima corsa con istanti in comune", () => {
    // Sei ore prima: nessun istante in comune con +24/48/72 h. Ventiquattro:
    // sì.
    const runs = [corsa(ORA), corsa(ORA - 6 * H), corsa(ORA - 24 * H)];
    expect(corsaDiConfronto(runs)).toBe(2);
    expect(corsaDiConfronto([corsa(ORA), corsa(ORA - 6 * H)])).toBeNull();
    expect(corsaDiConfronto([])).toBeNull();
  });

  it("si confrontano solo le corse riuscite, anche quelle senza celle", () => {
    const runs = [
      corsa(ORA, {}, "failed"),
      corsa(ORA - 6 * H, {}, "empty"),
      corsa(ORA - 12 * H, {}, "missing"),
      corsa(ORA - 30 * H),
    ];
    expect(riuscite(runs).map((r) => r.state)).toEqual(["empty", "rows"]);
  });

  it("delta solo dove i due numeri ci sono e sono misurati", () => {
    const a = passo(ORA, 24, alto);
    const b = passo(ORA - 24 * H, 48, moderato);
    const v = variazione(a, b);
    expect(v.tipo).toBe("delta");
    if (v.tipo === "delta") expect(v.delta).toBeCloseTo(0.12);
    expect(variazione(a, passo(ORA, 48))).toEqual({ tipo: "sale", a: "High" });
    expect(variazione(passo(ORA, 24), b)).toEqual({ tipo: "scende", da: "Moderate" });
    expect(variazione(passo(ORA, 24), passo(ORA, 48))).toEqual({ tipo: "entrambeSotto" });
    expect(variazione(a, passo(ORA, 48, { stored: true, measured: false }))).toEqual({
      tipo: "nonMisurato",
    });
    expect(variazione(a, undefined)).toEqual({ tipo: "nonCalcolata" });
  });
});

describe("ConfrontoCorse", () => {
  const monta = (lingua: "it" | "en" = "it") => {
    getHazards.mockResolvedValue({
      default: "landslide",
      items: [
        { hazard: "landslide", label_it: "Frana" },
        { hazard: "wildfire", label_it: "Incendio" },
      ],
    });
    return render(
      <HazardProvider>
        <ConfrontoCorse istatCode="077014" hazard="landslide" />
      </HazardProvider>,
      { lingua },
    );
  };

  it("mostra A e B allineate, e dice che sotto Moderato non è Basso", async () => {
    getComuneForecastRuns.mockResolvedValue({
      hazard: "landslide",
      stored_from: "Moderate",
      horizons: [24, 48, 72],
      runs: [
        corsa(ORA, { 24: alto, 48: { stored: true, measured: false } }),
        corsa(ORA - 6 * H),
        corsa(ORA - 24 * H, { 48: moderato }),
      ],
    });
    monta();
    const tabella = await screen.findByRole("table");
    const righe = within(tabella).getAllByRole("row");
    expect(righe).toHaveLength(4);
    expect(righe[1]?.textContent).toContain("+24 h");
    expect(righe[1]?.textContent).toContain("+48 h");
    expect(righe[1]?.textContent).toContain("+0,12");
    expect(righe[2]?.textContent).toContain("non misurato");
    expect(righe[3]?.textContent).toContain("nessuna scadenza a quest'ora");
    expect(screen.getByText(/non vuol dire Basso/)).toBeInTheDocument();
    expect(getComuneForecastRuns).toHaveBeenLastCalledWith(
      "077014",
      "landslide",
      expect.any(AbortSignal),
    );
  });

  it("cambiando pericolo richiede le corse di quel pericolo", async () => {
    getComuneForecastRuns.mockResolvedValue({
      hazard: "landslide",
      stored_from: "Moderate",
      horizons: [24, 48, 72],
      runs: [],
    });
    const { rerender } = monta();
    await screen.findByText(/Nessuna corsa previsionale riuscita di frana/);
    rerender(
      <HazardProvider>
        <ConfrontoCorse istatCode="077014" hazard="wildfire" />
      </HazardProvider>,
    );
    await waitFor(() =>
      expect(getComuneForecastRuns).toHaveBeenLastCalledWith(
        "077014",
        "wildfire",
        expect.any(AbortSignal),
      ),
    );
    expect(await screen.findByText(/riuscita di incendio/)).toBeInTheDocument();
  });

  it("una corsa riuscita senza celle è «sotto Moderato ovunque», non «non archiviata»", async () => {
    // Frana v1.1 dal 5/12: la corsa delle 08:20 è fallita, quella prima è
    // riuscita senza nessuna cella da Moderato in su in Italia.
    getComuneForecastRuns.mockResolvedValue({
      hazard: "landslide",
      stored_from: "Moderate",
      horizons: [24, 48, 72],
      runs: [
        corsa(ORA, {}, "failed"),
        corsa(ORA - 6 * H, {}, "empty"),
        corsa(ORA - 12 * H, {}, "missing"),
        corsa(ORA - 30 * H, { 48: moderato }),
      ],
    });
    monta();
    const tabella = await screen.findByRole("table");
    const righe = within(tabella).getAllByRole("row");
    expect(righe[1]?.textContent).toContain("sotto Moderato ovunque");
    expect(righe[1]?.textContent).toContain("scende sotto Moderato");
    expect(screen.getByText(/nessuna cella da Moderato in su in Italia/)).toBeInTheDocument();
    // A è l'ultima riuscita, e la fallita più recente è detta.
    expect(screen.getByText(/Corse più recenti mancanti o fallite: .*\(fallita\)/)).toBeInTheDocument();
  });

  it("un errore si può riprovare", async () => {
    getComuneForecastRuns.mockRejectedValueOnce(new Error("down"));
    getComuneForecastRuns.mockResolvedValue({
      hazard: "landslide",
      stored_from: "Moderate",
      horizons: [24, 48, 72],
      runs: [corsa(ORA)],
    });
    monta("en");
    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/nothing to compare yet/)).toBeInTheDocument();
  });
});
