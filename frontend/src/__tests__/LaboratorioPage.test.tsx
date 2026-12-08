import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import LaboratorioPage, {
  coltiACarico,
  obiettivoRaggiunto,
  quotaFatta,
  regione,
  statoIssue,
} from "../components/LaboratorioPage";
import { defaultApiClient } from "../lib/api-client";
import { render as renderLingua } from "../test-utils";
import type { Esperimento, IssueProgramma, MetrichePerComune } from "../types";

const COMUNI: MetrichePerComune = {
  eventi: 9,
  finestra_ore: 72,
  colti_classe: 5,
  carico_classe: 0.121,
  carico_massimo: 0.1,
  obiettivo: 0.9,
  soglia_carico: 0.34,
  colti_carico: 4,
  carico_effettivo: 0.0958,
  mancati: 4,
};

function esperimento(over: Partial<Esperimento>): Esperimento {
  return {
    id: 1,
    nome: "C9 Liguria +24 h",
    descrizione: "",
    hazard_type: "landslide",
    comando: "backtest",
    argomenti: [],
    issue: 712,
    parametri: {
      LIMEN_BACKTEST_AOI: "it-liguria",
      LIMEN_BACKTEST_START: "2024-02-03T00:00Z",
      LIMEN_BACKTEST_END: "2024-12-31T23:00Z",
    },
    stato: "finito",
    priorita: 0,
    creato_at: "2026-12-05T12:00:00Z",
    iniziato_at: "2026-12-05T12:01:00Z",
    finito_at: "2026-12-05T14:00:00Z",
    avanzamento: null,
    metriche: null,
    provenienza: { commit: "462a715abcdef" },
    errore: null,
    decisione: null,
    decisione_nota: null,
    decisione_at: null,
    report: null,
    ...over,
  };
}

const PROGRAMMA: IssueProgramma[] = [
  {
    numero: 712,
    titolo: "Frana",
    pericolo: "landslide",
    bloccata: null,
    corse: ["C9 Liguria +24 h", "C9 Liguria +48 h", "mai partita"].map(
      (nome) => ({
        nome,
        comando: "backtest",
        parametri: {},
        argomenti: [],
        pericolo: "landslide",
        priorita: 0,
        descrizione: "",
      }),
    ),
  },
  {
    numero: 826,
    titolo: "Benchmark",
    pericolo: null,
    bloccata: "manca il protocollo",
    corse: [],
  },
];

beforeEach(() => {
  vi.spyOn(defaultApiClient, "getProgrammaLab").mockResolvedValue({
    issue: PROGRAMMA,
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("laboratorio (pure)", () => {
  it("dice quanto è avanti una corsa solo se lo sa", () => {
    expect(
      quotaFatta(
        esperimento({ avanzamento: { ore_fatte: 1200, ore_totali: 8000 } }),
      ),
    ).toBe(0.15);
    expect(
      quotaFatta(esperimento({ avanzamento: { fase: "backtest.aoi.loaded" } })),
    ).toBeNull();
  });

  it("non dà una quota colta senza eventi", () => {
    expect(coltiACarico({ ...COMUNI, eventi: 0 })).toBeNull();
    expect(coltiACarico(COMUNI)).toBeCloseTo(4 / 9);
  });

  it("l'obiettivo vuole il 90 % colto e il carico sotto il tetto", () => {
    expect(obiettivoRaggiunto(COMUNI)).toBe(false);
    expect(obiettivoRaggiunto({ ...COMUNI, colti_carico: 9 })).toBe(true);
    expect(
      obiettivoRaggiunto({
        ...COMUNI,
        colti_carico: 9,
        carico_effettivo: 0.12,
      }),
    ).toBe(false);
  });
});

describe("programma (pure)", () => {
  it("trova la regione in qualunque comando", () => {
    expect(regione(esperimento({}))).toBe("it-liguria");
    expect(
      regione(
        esperimento({
          comando: "backtest-flood",
          parametri: { LIMEN_BACKTEST_FLOOD_AOI: "it-lombardia" },
        }),
      ),
    ).toBe("it-lombardia");
    expect(
      regione(esperimento({ comando: "verifications-report", parametri: {} })),
    ).toBeNull();
  });

  it("conta le corse di un'issue per stato, e quelle mai partite", () => {
    const corse = [
      esperimento({ id: 1, nome: "C9 Liguria +24 h", stato: "finito" }),
      esperimento({ id: 2, nome: "C9 Liguria +48 h", stato: "in_corso" }),
    ];
    expect(statoIssue(PROGRAMMA[0]!, corse)).toEqual({
      finito: 1,
      in_corso: 1,
      in_coda: 0,
      fallito: 0,
      assente: 1,
    });
  });
});

describe("LaboratorioPage", () => {
  it("mostra la corsa in corso, la coda e i risultati con i numeri del report", async () => {
    vi.spyOn(defaultApiClient, "getEsperimenti").mockResolvedValue({
      esperimenti: [
        esperimento({
          id: 3,
          nome: "C9 Liguria +48 h",
          stato: "in_corso",
          avanzamento: { fase: "replay", ore_fatte: 4000, ore_totali: 8000 },
        }),
        esperimento({ id: 4, nome: "C9 Lombardia +24 h", stato: "in_coda" }),
        esperimento({
          id: 1,
          metriche: {
            aoi: "it-liguria",
            inizio: "2024-02-03T00:00:00+00:00",
            fine: "2024-12-31T23:00:00+00:00",
            motore: "V1",
            configurazione: "",
            celle: 5884,
            per_cella: {
              eventi: 12,
              colti: 6,
              hit_rate: 0.5,
              far: 0.99,
              anticipo_medio_ore: 30,
              quota_celle_in_allerta: 0.1,
            },
            per_comune: COMUNI,
          },
          decisione: "NO-GO",
          decisione_nota: "sotto il 90 %",
        }),
      ],
    });
    render(<LaboratorioPage />);
    await waitFor(() =>
      expect(screen.getByText("C9 Liguria +48 h")).toBeInTheDocument(),
    );
    expect(
      screen.getByText(/50 % · 4000 di 8000 ore rigiocate/),
    ).toBeInTheDocument();
    expect(screen.getByText("C9 Lombardia +24 h")).toBeInTheDocument();
    expect(screen.getByText(/44 % \(4\) · 9\.6 %/)).toBeInTheDocument();
    expect(screen.getByText("NO-GO")).toBeInTheDocument();
    expect(screen.getByText(/obiettivo di ricerca/)).toBeInTheDocument();
  });

  it("mostra il programma: corse per issue e il motivo di quelle bloccate", async () => {
    vi.spyOn(defaultApiClient, "getEsperimenti").mockResolvedValue({
      esperimenti: [
        esperimento({ id: 1, nome: "C9 Liguria +24 h", stato: "finito" }),
      ],
    });
    render(<LaboratorioPage />);
    await waitFor(() =>
      expect(screen.getByText("Programma per issue")).toBeInTheDocument(),
    );
    expect(
      screen.getByText("1 finite · 2 da mettere in coda"),
    ).toBeInTheDocument();
    expect(screen.getByText(/manca il protocollo/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "#826" })).toHaveAttribute(
      "href",
      "https://github.com/agent-engineering-studio/limen/issues/826",
    );
  });

  it("dice che non ci sono esperimenti invece di una tabella vuota", async () => {
    vi.spyOn(defaultApiClient, "getEsperimenti").mockResolvedValue({
      esperimenti: [],
    });
    render(<LaboratorioPage />);
    await waitFor(() =>
      expect(
        screen.getByText("Nessun esperimento in coda né eseguito."),
      ).toBeInTheDocument(),
    );
  });

  it("in inglese", async () => {
    vi.spyOn(defaultApiClient, "getEsperimenti").mockResolvedValue({
      esperimenti: [],
    });
    renderLingua(<LaboratorioPage />, { lingua: "en" });
    expect(screen.getByText("Experiments on the engine")).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByText("No experiment queued or run."),
      ).toBeInTheDocument(),
    );
  });
});
