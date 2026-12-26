// La shell Geo Intelligence (#840): modalità della testata, barra della
// situazione, esito della ricerca.

import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MantineProvider } from "@mantine/core";
import { render as renderNudo } from "@testing-library/react";

import AppNav, { SelettoreTema } from "../components/AppNav";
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
import { NAV_GROUPS, modeOfPage, pageFromHash } from "../lib/navigation";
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

  it("ogni rotta del menu sta in una sola modalità", () => {
    expect(modeOfPage("dashboard")).toBe("monitoring");
    expect(modeOfPage("verifiche")).toBe("analysis");
    expect(modeOfPage("shadow")).toBe("research");
    expect(modeOfPage("home")).toBeNull();
    const pagine = NAV_GROUPS.flatMap((g) => g.items.flatMap((i) => i.pages));
    expect(new Set(pagine).size).toBe(pagine.length);
  });

  it("ogni voce porta a un hash che riapre la sua pagina", () => {
    for (const g of NAV_GROUPS) {
      for (const i of g.items) {
        expect(i.pages).toContain(pageFromHash(i.href));
      }
    }
  });
});

describe("la testata in tre modalità", () => {
  it("segna la modalità e la voce aperta", () => {
    render(<AppNav page="fonti" />);
    const nav = screen.getAllByRole("navigation", { name: "Navigazione" })[0]!;
    const ricerca = within(nav).getByRole("button", { name: /Ricerca/ });
    expect(ricerca).toHaveClass("on");
    expect(ricerca.textContent).toContain("Fonti");
    expect(within(nav).getByRole("button", { name: /Monitoraggio/ })).not.toHaveClass("on");
  });

  it("il menu di una modalità porta alle rotte di sempre", async () => {
    render(<AppNav page="dashboard" />);
    const modo = screen.getByRole("button", { name: /Monitoraggio/ });
    expect(modo).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(modo);
    expect(modo).toHaveAttribute("aria-expanded", "true");
    const elenco = await waitFor(() => {
      const el = document.getElementById(modo.getAttribute("aria-controls") ?? "");
      expect(el).not.toBeNull();
      return el!;
    });
    const [mappa, laboratorio, regioni] = within(elenco).getAllByRole("link", { hidden: true });
    expect(mappa).toHaveTextContent("Mappa");
    // Il laboratorio sta accanto alla mappa: è una vista a tutta pagina come lei.
    expect(laboratorio).toHaveAttribute("href", "#/lab");
    expect(mappa).toHaveAttribute("href", "#/dashboard");
    expect(mappa).toHaveAttribute("aria-current", "page");
    expect(regioni).toHaveTextContent("Regioni da monitorare");
    expect(regioni).toHaveAttribute("href", "#/regioni");
    expect(regioni).not.toHaveAttribute("aria-current");

    // Una voce scelta chiude l'elenco.
    fireEvent.click(regioni!);
    await waitFor(() => expect(modo).toHaveAttribute("aria-expanded", "false"));
  });

  it("Esc sul bottone chiude l'elenco", () => {
    render(<AppNav page="dashboard" />);
    const modo = screen.getByRole("button", { name: /Analisi/ });
    fireEvent.click(modo);
    expect(modo).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(modo, { key: "Escape" });
    expect(modo).toHaveAttribute("aria-expanded", "false");
  });

  it("sul telefono un bottone apre il cassetto con tutte le voci", async () => {
    render(<AppNav page="verifiche" />);
    const burger = screen.getByRole("button", { name: "Apri il menu" });
    expect(burger).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(burger);
    const dialogo = await screen.findByRole("dialog", { name: "Menu" });
    expect(burger).toHaveAttribute("aria-expanded", "true");
    expect(within(dialogo).getByRole("heading", { name: "Analisi" })).toBeInTheDocument();
    const verifiche = within(dialogo).getByRole("link", { name: "Verifiche" });
    expect(verifiche).toHaveAttribute("aria-current", "page");
    expect(within(dialogo).getByRole("link", { name: "Home" })).toHaveAttribute("href", "#/");

    // Scegliere una voce chiude il cassetto.
    fireEvent.click(verifiche);
    await waitFor(() => expect(burger).toHaveAttribute("aria-expanded", "false"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("parla inglese", () => {
    render(<AppNav page="guida" />, { lingua: "en" });
    expect(screen.getByRole("button", { name: /Research/ }).textContent).toContain(
      "How it works",
    );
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
