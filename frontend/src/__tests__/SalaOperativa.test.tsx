// La dashboard della sala operativa (#155, fase 2).

import { fireEvent, render, screen, waitFor } from "../test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { InterruttoreSoglia, posizioneIspettore } from "../App";
import HazardSelector from "../components/HazardSelector";
import RiskMap, { filtroSoglia } from "../components/RiskMap";
import Timeline from "../components/Timeline";
import { letturaIncendio } from "../components/CellPopup";
import { RigaAllerta } from "../components/ComuniBoard";
import { defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import type { ComuneHazard, ForecastSchedule, HazardsResponse } from "../types";

const THREE: HazardsResponse = {
  items: [
    { hazard: "landslide", label_it: "Frana" },
    { hazard: "flood", label_it: "Alluvione" },
    { hazard: "wildfire", label_it: "Incendio" },
  ],
  default: "landslide",
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("solo sopra soglia", () => {
  it("spento non filtra niente", () => {
    expect(filtroSoglia("risk_level", false)).toBeNull();
  });

  it("acceso tiene da Moderato in su, e le aree non misurate", () => {
    // Togliere le grigie insieme alle tranquille le farebbe passare per
    // tranquille: «non so» non è «niente» (#143).
    expect(filtroSoglia("risk_level", true)).toEqual([
      "any",
      ["==", ["get", "measured"], false],
      ["in", ["get", "risk_level"], ["literal", ["Moderate", "High", "VeryHigh"]]],
    ]);
  });

  it("acceso tiene anche i comuni con un pericolo non misurato", () => {
    const buchi = ["coalesce", ["get", "unmeasured_hazards"], ""];
    expect(filtroSoglia("worst_level", true)).toContainEqual(["!=", buchi, ""]);
    // Con un pericolo scelto conta solo il suo buco.
    expect(filtroSoglia("worst_class", true, "landslide")).toContainEqual(["in", "landslide", buchi]);
  });
});

describe("ispettore accanto alla cella", () => {
  const mappa = { width: 1000, height: 800 };

  it("si apre a destra quando c'è spazio", () => {
    expect(posizioneIspettore({ x: 300, y: 400 }, mappa)).toEqual({
      left: 328,
      top: 280,
      maxHeight: 504,
    });
  });

  it("passa a sinistra vicino al bordo destro, senza uscire dalla mappa", () => {
    const p = posizioneIspettore({ x: 900, y: 40 }, mappa);
    expect(p.left).toBe(900 - 28 - 360);
    expect(p.top).toBe(16);
  });
});

describe("il quadro nazionale come selettore", () => {
  it("ogni pericolo porta il suo conteggio e la sua classe", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    render(
      <HazardProvider>
        <HazardSelector
          righe={{
            wildfire: { cifra: "9.510", dettaglio: "aree in classe alta", tono: "alert" },
            flood: { cifra: "0", dettaglio: "nessuna area sopra la soglia", tono: "quiet" },
          }}
        />
      </HazardProvider>,
    );
    const incendio = await screen.findByRole("button", { name: "Incendio" });
    expect(incendio.textContent).toContain("9.510");
    expect(incendio.textContent).toContain("alta+");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Alluvione" }).textContent).toContain(
        "nessuna",
      ),
    );
  });
});

/** Una corsa notturna di frane e incendio, `ore` fa. */
function corsa(ore: number): ForecastSchedule {
  const t = new Date(Date.now() - ore * 3600_000).toISOString();
  return {
    cells: { next_run_at: null, last_run_by_hazard: { landslide: t, wildfire: t } },
    interval_hours: 6,
    horizon_hours: 72,
    next_run_at: null,
    running_since: null,
    last_run: null,
  } as unknown as ForecastSchedule;
}

describe("la previsione sulla mappa", () => {
  it("legge la tile della previsione all'orizzonte scelto, per tutti i pericoli", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    render(
      <HazardProvider>
        <RiskMap tileservUrl="http://tiles.test" orizzonte={48} />
      </HazardProvider>,
    );
    await waitFor(() =>
      expect(screen.getByTestId("risk-map").dataset["tileUrl"]).toBe(
        "http://tiles.test/public.forecast_at/{z}/{x}/{y}.pbf?p_horizon=48",
      ),
    );
  });

  it("con un pericolo scelto lo passa alla tile", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    render(
      <HazardProvider>
        <HazardSelector />
        <RiskMap tileservUrl="http://tiles.test" orizzonte={24} />
      </HazardProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Incendio" }));
    await waitFor(() =>
      expect(screen.getByTestId("risk-map").dataset["tileUrl"]).toBe(
        "http://tiles.test/public.forecast_at/{z}/{x}/{y}.pbf?p_horizon=24&p_hazard=wildfire",
      ),
    );
  });

  it("una scadenza già passata lo dice, invece di presentarsi come futuro", async () => {
    // La corsa notturna saltata: +24 h da una corsa di 30 ore fa è ieri.
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue(corsa(30));
    render(
      <HazardProvider>
        <Timeline orizzonte={0} onCambia={() => {}} />
      </HazardProvider>,
    );
    const piu24 = await screen.findByRole("button", { name: /\+24 h/ });
    await waitFor(() => expect(piu24.textContent).toContain("passato"));
    expect(screen.getByRole("button", { name: /\+48 h/ }).textContent).not.toContain("passato");
  });

  it("un pericolo senza corsa previsionale non ha futuro da scegliere", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue(corsa(2));
    const scelte: number[] = [];
    render(
      <HazardProvider>
        <HazardSelector />
        <Timeline orizzonte={48} onCambia={(h) => scelte.push(h)} />
      </HazardProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Alluvione" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /\+48 h/ })).toBeDisabled());
    // E si torna all'adesso: «+48 h» su una mappa vuota sembrerebbe quiete.
    await waitFor(() => expect(scelte).toContain(0));
  });

  it("dice quale corsa mostra e, per pericolo, se la corsa c'è (#843)", async () => {
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue(corsa(2));
    render(
      <HazardProvider>
        <HazardSelector />
        <Timeline orizzonte={24} onCambia={() => {}} />
      </HazardProvider>,
    );
    // L'ora della corsa, non l'ora attuale, con il fuso.
    await waitFor(() => expect(screen.getByText(/^Corsa /)).toBeInTheDocument());
    fireEvent.click(await screen.findByRole("button", { name: "Alluvione" }));
    const corse = await screen.findByRole("list", { name: "Corse previsionali per pericolo" });
    await waitFor(() => expect(corse.textContent).toContain("Alluvione: corsa mancante"));
    // Ogni scadenza dice il momento di validità e l'anticipo dalla corsa.
    fireEvent.click(await screen.findByRole("button", { name: "Frana" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /\+24 h/ }).getAttribute("title")).toMatch(
        /^valida per .*, 24 h dopo la corsa$/,
      ),
    );
    expect(corse.textContent).toMatch(/Frana: corsa/);
  });

  it("una corsa riuscita senza celle non è «nessuna corsa», una fallita lo dice", async () => {
    // La frana v1.1 dal 5/12: corsa riuscita, nessuna cella da Moderato in su.
    const base = corsa(2);
    const partita = new Date(Date.now() - 2 * 3600_000).toISOString();
    const prima = new Date(Date.now() - 8 * 3600_000).toISOString();
    vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
    vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue({
      ...base,
      cells: {
        ...base.cells,
        last_run_by_hazard: { landslide: partita, wildfire: prima },
        runs_by_hazard: {
          landslide: { state: "empty", started_at: partita, finished_at: null, cells: 0, last_ok_at: partita },
          wildfire: { state: "failed", started_at: partita, finished_at: null, cells: null, last_ok_at: prima },
        },
      },
    });
    render(
      <HazardProvider>
        <Timeline orizzonte={0} onCambia={() => {}} />
      </HazardProvider>,
    );
    const corse = await screen.findByRole("list", { name: "Corse previsionali per pericolo" });
    await waitFor(() =>
      expect(corse.textContent).toMatch(/Frana: corsa .*, nessuna cella da Moderato in su/),
    );
    expect(corse.textContent).toMatch(/Incendio: corsa .* fallita, mostrata quella /);
    expect(corse.textContent).toContain("Alluvione: corsa mancante");
    expect(corse.textContent).not.toContain("Frana: corsa mancante");
    // Il sito pubblico mostra solo queste: una mappa vuota non deve sembrare calma.
    expect([...corse.querySelectorAll(".manca")].map((l) => l.textContent?.split(":")[0]).sort()).toEqual([
      "Alluvione",
      "Incendio",
    ]);
    // La frana ha una corsa: il futuro si può scegliere.
    expect(screen.getByRole("button", { name: /\+24 h/ })).not.toBeDisabled();
  });
});

describe("come leggere il numero dell'incendio", () => {
  it("dice che è un pericolo potenziale, con la classe EFFIS e la siccità", () => {
    // I valori di Montegiordano del 2 ottobre 2026: un ottobre mite ma
    // secco, che EFFIS metteva nella stessa classe.
    const righe = letturaIncendio({
      fire_weather: { fwi: 36.23, dc: 543.1, day: "2026-10-02" },
    });
    expect(righe).not.toBeNull();
    const testo = (righe ?? []).join(" ");
    expect(testo).toContain("potenziale");
    expect(testo).toContain("non la probabilità che parta");
    expect(testo).toContain("High (21,3–38)");
    expect(testo).toContain("DC 543");
    expect(testo).toContain("piogge abbondanti");
  });

  it("con la climatologia dice dove cade rispetto al solito del mese", () => {
    const righe = letturaIncendio(
      { fire_weather: { fwi: 36.23, dc: 543.1, day: "2026-10-02" } },
      { percentile: 97, mediana: 6.6, p90: 15.2, giorni: 310, anni: [2016, 2025] },
    );
    const testo = (righe ?? []).join(" ");
    expect(testo).toContain("Molto sopra il solito per ottobre");
    expect(testo).toContain("97 %");
    expect(testo).toContain("2016–2025");
  });

  it("senza meteo nel breakdown non inventa niente", () => {
    expect(letturaIncendio({ fwi_norm: 0.5 })).toBeNull();
  });
});

describe("l'allerta ufficiale accanto al nostro numero", () => {
  const nessuna = { valido: "2026-10-06", livello: 0, idrogeologico: 0, idraulico: 0, temporali: 0 };
  const emesso = "2026-10-06T14:17:00+02:00";
  const pericolo = (h: Partial<ComuneHazard>): ComuneHazard => ({
    class: "None",
    score: 0,
    priority: 0,
    n_cells: 40,
    n_alert: 0,
    measured: true,
    ...h,
  });

  it("quando Limen vede prima, dice cosa, dove e quando", () => {
    // Gorizia, 6 ottobre 2026: alluvione alta su 18 celle con 105 mm
    // previsti in 72 ore, nessuna allerta nel bollettino.
    const { container } = render(
      <RigaAllerta
        allerta={{ zona: "Bacino dell'Isonzo", emesso, oggi: nessuna, domani: nessuna }}
        comune={{
          hazards: { flood: pericolo({ class: "High", score: 0.58, n_alert: 18, rain_mm: 105 }) },
          forecast: {
            flood: {
              class: "High",
              score: 0.6,
              horizon_h: 72,
              target_at: "2026-10-09T04:26:00+02:00",
              priority: 0.6,
            },
          },
        }}
      />,
    );
    const testo = container.textContent ?? "";
    expect(testo).toContain("Limen vede prima: allagamento in classe alta su 18 celle (105 mm previsti in 72 h)");
    expect(testo).toContain("oltre i due giorni del bollettino");
    expect(testo).not.toContain("vale il bollettino");
  });

  it.each([
    ["senza il bollettino di oggi è grigio", null, true],
    ["con «nessuna allerta» oggi non è grigio", nessuna, false],
  ])("il pallino %s", (_, oggi, grigio) => {
    const { container } = render(
      <RigaAllerta
        allerta={{ zona: "Zona A", emesso, oggi, domani: nessuna }}
        comune={{ hazards: {}, forecast: {} }}
      />,
    );
    const punto = container.querySelector<HTMLElement>(".cb-allerta-punto");
    expect(punto!.style.background.includes("--muted")).toBe(grigio);
  });

  it("un incendio alto non contraddice un bollettino idrogeologico verde", () => {
    const { container } = render(
      <RigaAllerta
        allerta={{ zona: "Zona A", emesso, oggi: nessuna, domani: nessuna }}
        comune={{ hazards: { wildfire: pericolo({ class: "High", score: 0.5 }) }, forecast: {} }}
      />,
    );
    expect(container.textContent).toContain("il bollettino idrogeologico non copre gli incendi");
    expect(container.textContent).not.toContain("Limen vede prima");
  });

  it("quando il bollettino è più severo, si segue il bollettino", () => {
    const { container } = render(
      <RigaAllerta
        allerta={{
          zona: "Zona B",
          emesso,
          oggi: { ...nessuna, livello: 2, idrogeologico: 2 },
          domani: nessuna,
        }}
        comune={{ hazards: { landslide: pericolo({ class: "Low", score: 0.2 }) }, forecast: {} }}
      />,
    );
    expect(container.textContent).toContain("oggi arancione (idrogeologico)");
    expect(container.textContent).toContain("Il bollettino è più severo di Limen per frana");
  });

  it("quando concordano, Limen dice dove", () => {
    const { container } = render(
      <RigaAllerta
        allerta={{ zona: "Zona C", emesso, oggi: { ...nessuna, livello: 1, temporali: 1 }, domani: nessuna }}
        comune={{
          hazards: { landslide: pericolo({ class: "Moderate", score: 0.4, n_alert: 3 }) },
          forecast: {},
        }}
      />,
    );
    expect(container.textContent).toContain("oggi gialla (temporali)");
    expect(container.textContent).toContain("Limen conferma il bollettino e dice dove — frana: 3 celle sopra soglia");
  });
});

describe("«Solo sopra soglia»", () => {
  it("è un solo controllo, raggiungibile, con la sua etichetta", () => {
    const onCambia = vi.fn();
    const { container } = render(
      <InterruttoreSoglia attivo={false} onCambia={onCambia} etichetta="Solo sopra soglia" />,
    );
    const interruttore = screen.getByRole("switch", { name: "Solo sopra soglia" });
    expect(interruttore).not.toBeChecked();
    expect(interruttore).not.toHaveAttribute("tabindex", "-1");
    expect(interruttore).not.toHaveAttribute("aria-hidden");
    // Niente bottone intorno: axe `nested-interactive`.
    expect(container.querySelectorAll("button, [role=button]")).toHaveLength(0);
    expect(container.querySelectorAll("input, button, a[href], [tabindex]")).toHaveLength(1);
    fireEvent.click(interruttore);
    expect(onCambia).toHaveBeenCalledWith(true);
  });

  it("acceso, lo dice", () => {
    render(<InterruttoreSoglia attivo onCambia={() => undefined} etichetta="Solo sopra soglia" />);
    expect(screen.getByRole("switch", { name: "Solo sopra soglia" })).toBeChecked();
  });
});
