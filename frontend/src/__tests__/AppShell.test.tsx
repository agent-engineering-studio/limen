// La shell Geo Intelligence (#840): rotte, barra della situazione, esito della
// ricerca. I menu stanno in `prodotti.test.tsx`.

import { fireEvent, render, screen, waitFor } from "../test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MantineProvider } from "@mantine/core";
import { render as renderNudo } from "@testing-library/react";

import { SelettoreTema } from "../components/AppNav";
import RicercaComune, { eCodiceIstat } from "../components/RicercaComune";
import { LinguaProvider } from "../lib/i18n";
import { CHIAVE_TEMA, GESTORE_TEMA, theme } from "../lib/theme";
import SituationBar, {
  hazardChipState,
  lastComputed,
  sourceStatus,
} from "../components/SituationBar";
import { defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import { pageFromHash } from "../lib/navigation";
import type {
  HazardsResponse,
  NationalHazardBlock,
  NationalReportResponse,
  SaluteStato,
} from "../types";

beforeEach(() => {
  vi.restoreAllMocks();
});

const THREE: HazardsResponse = {
  items: [
    { hazard: "landslide", label_it: "Frana" },
    { hazard: "flood", label_it: "Alluvione" },
    { hazard: "wildfire", label_it: "Incendio" },
  ],
  default: "landslide",
};

function blocco(
  hazard: NationalHazardBlock["hazard"],
  totals: { high_or_above: number; moderate: number },
  computed_at: string | null,
): NationalHazardBlock {
  return {
    hazard,
    label_it: hazard,
    regions: [],
    totals: { regions: 1, cells: 100, ...totals },
    computed_at,
    top_cells: [],
  };
}

function report(hazards: NationalHazardBlock[]): NationalReportResponse {
  return {
    generated_at: new Date().toISOString(),
    hazard: "landslide",
    regions: [],
    totals: { regions: 1, cells: 100, high_or_above: 0, moderate: 0 },
    top_cells: [],
    ml_top_cells: [],
    alerts_24h: 0,
    forecast_alerts_24h: 0,
    hazards,
    cascades: {},
    report_it: "",
  };
}

const SALUTE_OK: SaluteStato = {
  fonti: [
    {
      id: "openmeteo",
      nome: "Open-Meteo",
      pericoli: ["flood"],
      ultimo_ok: null,
      ultimo_errore: null,
      errore: null,
      in_errore: false,
    },
  ],
  openmeteo: "locale",
  glofas_in_pausa_fino: null,
  non_misurate: [],
  dischi: [],
  db_gb: null,
  battito: null,
  backup: null,
  notturno: [],
};

describe("le rotte restano quelle di prima", () => {
  it.each([
    ["#/dashboard?cella=abc", "dashboard"],
    ["#/italia", "dashboard"],
    ["#/mappa", "dashboard"],
    ["#/documentazione", "guida"],
    ["#/come-funziona/frane", "guida"],
    ["#/modello", "science"],
    ["#/diagnostica-ml", "shadow"],
    ["#/accedi", "home"],
    ["", "home"],
    ["#/installazione", "installazione"],
  ])("%s apre %s", (hash, page) => {
    expect(pageFromHash(hash)).toBe(page);
  });
});

describe("la barra della situazione", () => {
  it("calcolato ma senza nessun dato non è «sotto soglia»", () => {
    const totals = { regions: 1, cells: 10, high_or_above: 0, moderate: 0, not_measured: 10 };
    expect(hazardChipState({ totals, computed_at: "2026-10-07T10:00:00Z" })).toBe("unknown");
  });

  it("un pericolo mai calcolato è «non calcolato», non «sotto soglia»", () => {
    expect(hazardChipState({ totals: { regions: 0, cells: 0, high_or_above: 0, moderate: 0 }, computed_at: null })).toBe("unknown");
    expect(
      hazardChipState({
        totals: { regions: 1, cells: 1, high_or_above: 0, moderate: 0 },
        computed_at: "2026-12-07T10:00:00Z",
      }),
    ).toBe("quiet");
    expect(
      hazardChipState({
        totals: { regions: 1, cells: 1, high_or_above: 3, moderate: 9 },
        computed_at: "2026-12-07T10:00:00Z",
      }),
    ).toBe("alert");
  });

  it("l'ultimo calcolo è il più recente fra i pericoli", () => {
    expect(
      lastComputed([
        { computed_at: "2026-12-07T08:00:00Z" },
        { computed_at: null },
        { computed_at: "2026-12-07T10:00:00Z" },
      ]),
    ).toBe("2026-12-07T10:00:00Z");
    expect(lastComputed([{ computed_at: null }])).toBeNull();
  });

  it("una fonte in errore vince sui dati parziali", () => {
    const errore = { ...SALUTE_OK.fonti[0]!, in_errore: true };
    expect(
      sourceStatus({
        fonti: [errore],
        non_misurate: [{ pericolo: "flood", celle: 5, totali: 10, cause: [] }],
      }),
    ).toEqual({ tone: "error", failing: 1 });
    expect(
      sourceStatus({
        fonti: SALUTE_OK.fonti,
        non_misurate: [{ pericolo: "flood", celle: 5, totali: 10, cause: [] }],
      }).tone,
    ).toBe("partial");
    expect(sourceStatus(SALUTE_OK).tone).toBe("ok");
  });

  it("mostra la classe per pericolo, l'ora e le fonti, e sceglie il pericolo", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    const adesso = new Date().toISOString();
    vi.spyOn(defaultApiClient, "getNationalReport").mockResolvedValue(
      report([
        blocco("landslide", { high_or_above: 0, moderate: 4 }, adesso),
        blocco("flood", { high_or_above: 0, moderate: 0 }, null),
        blocco("wildfire", { high_or_above: 12, moderate: 40 }, adesso),
      ]),
    );
    vi.spyOn(defaultApiClient, "getSalute").mockResolvedValue(SALUTE_OK);
    render(
      <HazardProvider>
        <SituationBar />
      </HazardProvider>,
    );
    const incendio = await screen.findByRole("button", { name: /Incendio/ });
    await waitFor(() => expect(incendio.textContent).toContain("alta o superiore"));
    expect(screen.getByRole("button", { name: /Frana/ }).textContent).toContain("moderata");
    expect(screen.getByRole("button", { name: /Alluvione/ }).textContent).toContain(
      "non calcolato",
    );
    expect(screen.getByText("Ultimo calcolo")).toBeInTheDocument();
    expect(screen.getByText(/adesso|minut/)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /Stato fonti\s*in funzione/ })).toHaveAttribute(
      "href",
      "#/installazione",
    );
    expect(screen.getByText("Pericolo stimato, non allerta ufficiale")).toBeInTheDocument();

    fireEvent.click(incendio);
    await waitFor(() => expect(incendio).toHaveAttribute("aria-pressed", "true"));
  });

  it("finché il quadro non arriva dice «in caricamento», non «non calcolato»", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    vi.spyOn(defaultApiClient, "getSalute").mockReturnValue(new Promise(() => {}));
    vi.spyOn(defaultApiClient, "getNationalReport").mockReturnValue(new Promise(() => {}));
    render(
      <HazardProvider>
        <SituationBar />
      </HazardProvider>,
    );
    const frana = await screen.findByRole("button", { name: /Frana/ });
    expect(frana.textContent).toContain("in caricamento");
    expect(frana.textContent).not.toContain("non calcolato");
  });

  it("senza quadro lo dice e offre di riprovare", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    vi.spyOn(defaultApiClient, "getSalute").mockRejectedValue(new Error("down"));
    const quadro = vi
      .spyOn(defaultApiClient, "getNationalReport")
      .mockRejectedValueOnce(new Error("down"))
      .mockResolvedValue(report([blocco("landslide", { high_or_above: 0, moderate: 0 }, null)]));
    render(
      <HazardProvider>
        <SituationBar />
      </HazardProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Riprova" }));
    await waitFor(() => expect(quadro).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole("button", { name: /Frana/ })).toBeInTheDocument();
    // Le fonti che non rispondono restano «—», mai «in funzione».
    expect(screen.getByRole("link", { name: /Stato fonti/ }).textContent).toContain("—");
  });
});

describe("l'esito della ricerca", () => {
  it("un Invio senza risultato lo dice accanto al campo", () => {
    render(
      <RicercaComune valore="Xyz" onCambia={() => {}} onInvio={() => {}} esito="Nessun comune trovato per «Xyz»" />,
    );
    const campo = screen.getByRole("searchbox", { name: "Cerca un comune per nome o codice ISTAT" });
    expect(campo).toHaveAccessibleDescription("Nessun comune trovato per «Xyz»");
    expect(screen.getByRole("search")).toBeInTheDocument();
  });
});

describe("la ricerca per codice ISTAT", () => {
  it("riconosce sei cifre, non un pezzo di codice né un nome", () => {
    expect(eCodiceIstat("063049")).toBe(true);
    expect(eCodiceIstat(" 001272 ")).toBe(true);
    expect(eCodiceIstat("63049")).toBe(false);
    expect(eCodiceIstat("Napoli")).toBe(false);
  });

  it("il campo dice che accetta anche il codice, e annuncia l'esito", () => {
    render(
      <RicercaComune
        valore="063049"
        onCambia={() => {}}
        onInvio={() => {}}
        esito="Mappa su Napoli (codice ISTAT 063049)"
      />,
    );
    const campo = screen.getByRole("searchbox", { name: /codice ISTAT/ });
    expect(campo).toHaveAttribute("placeholder", "Comune o codice ISTAT…");
    expect(screen.getByText("Mappa su Napoli (codice ISTAT 063049)", { selector: "[aria-live]" })).toBeInTheDocument();
  });
});

describe("il tema", () => {
  function monta() {
    return renderNudo(
      <LinguaProvider iniziale="it">
        <MantineProvider theme={theme} defaultColorScheme="dark" colorSchemeManager={GESTORE_TEMA}>
          <SelettoreTema />
        </MantineProvider>
      </LinguaProvider>,
    );
  }

  beforeEach(() => {
    window.localStorage.removeItem(CHIAVE_TEMA);
  });

  it("parte scuro e ricorda la scelta", () => {
    monta();
    expect(screen.getByRole("group", { name: "Tema" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Scuro" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Chiaro" }));
    expect(screen.getByRole("button", { name: "Chiaro" })).toHaveAttribute("aria-pressed", "true");
    expect(window.localStorage.getItem(CHIAVE_TEMA)).toBe("light");
    expect(document.documentElement).toHaveAttribute("data-mantine-color-scheme", "light");
  });

  it("si può tornare a seguire il sistema", () => {
    window.localStorage.setItem(CHIAVE_TEMA, "light");
    monta();
    expect(screen.getByRole("button", { name: "Chiaro" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Come il sistema" }));
    expect(window.localStorage.getItem(CHIAVE_TEMA)).toBe("auto");
  });
});
