// La timeline da tastiera, con meno movimento e come link (#848, da #843).

import { useState } from "react";
import type { JSX } from "react";
import * as maplibregl from "maplibre-gl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import RiskMap from "../components/RiskMap";
import Timeline from "../components/Timeline";
import { defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import { MapStateProvider, useMapState } from "../lib/map-state";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { ForecastSchedule, HazardsResponse } from "../types";

const THREE: HazardsResponse = {
  items: [
    { hazard: "landslide", label_it: "Frana" },
    { hazard: "flood", label_it: "Alluvione" },
    { hazard: "wildfire", label_it: "Incendio" },
  ],
  default: "landslide",
};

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

const matchMediaOriginale = window.matchMedia;

/** Il sistema chiede (o no) meno movimento; il resto delle media query no. */
function movimentoRidotto(ridotto: boolean): void {
  window.matchMedia = ((query: string) => ({
    matches: ridotto && query.includes("prefers-reduced-motion: reduce"),
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(THREE);
  vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue(corsa(2));
});

afterEach(() => {
  window.matchMedia = matchMediaOriginale;
  window.history.replaceState(null, "", "/");
  Reflect.deleteProperty(navigator, "clipboard");
});

/** L'esito della copia: dentro la timeline, la pagina ha altri `status`. */
function esito(nome = "Momento mostrato sulla mappa"): string {
  return within(screen.getByRole("group", { name: nome })).getByRole("status").textContent ?? "";
}

/** L'area della mappa: un canvas che prende il fuoco, un campo, la timeline. */
function Area({ iniziale = 0 }: { iniziale?: number }): JSX.Element {
  const [h, setH] = useState(iniziale);
  return (
    <div className="map-area">
      <div data-testid="canvas" tabIndex={0} />
      <input aria-label="cerca" />
      <output data-testid="orizzonte">{h}</output>
      <Timeline orizzonte={h} onCambia={setH} />
    </div>
  );
}

async function pronta(): Promise<void> {
  await waitFor(() => expect(screen.getByRole("button", { name: /\+24 h/ })).not.toBeDisabled());
}

describe("scorciatoie da tastiera", () => {
  it("← → scorrono le scadenze, Home torna all'adesso, End va a +72 h", async () => {
    render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
    );
    await pronta();
    const canvas = screen.getByTestId("canvas");
    const h = (): string => screen.getByTestId("orizzonte").textContent ?? "";
    fireEvent.keyDown(canvas, { key: "ArrowRight" });
    expect(h()).toBe("24");
    fireEvent.keyDown(canvas, { key: "ArrowRight" });
    expect(h()).toBe("48");
    fireEvent.keyDown(canvas, { key: "ArrowLeft" });
    expect(h()).toBe("24");
    fireEvent.keyDown(canvas, { key: "End" });
    expect(h()).toBe("72");
    // Al bordo il tasto non fa niente, e resta a MapLibre.
    expect(fireEvent.keyDown(canvas, { key: "ArrowRight" })).toBe(true);
    expect(h()).toBe("72");
    fireEvent.keyDown(canvas, { key: "Home" });
    expect(h()).toBe("0");
  });

  it("il tasto vale dal momento in cui le scadenze si accendono", async () => {
    render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
    );
    const pulsante = screen.getByRole("button", { name: /\+24 h/ });
    expect(pulsante).toBeDisabled();
    // Il tasto parte appena il DOM cambia, prima degli effetti passivi di React.
    await new Promise<void>((fatto) => {
      const o = new MutationObserver(() => {
        if (pulsante.hasAttribute("disabled")) return;
        o.disconnect();
        fireEvent.keyDown(screen.getByTestId("canvas"), { key: "ArrowRight" });
        fatto();
      });
      o.observe(pulsante, { attributes: true });
    });
    await waitFor(() => expect(screen.getByTestId("orizzonte").textContent).toBe("24"));
  });

  it("dentro un campo, o con un modificatore, i tasti non sono della timeline", async () => {
    render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
    );
    await pronta();
    fireEvent.keyDown(screen.getByLabelText("cerca"), { key: "ArrowRight" });
    fireEvent.keyDown(screen.getByTestId("canvas"), { key: "ArrowRight", shiftKey: true });
    expect(screen.getByTestId("orizzonte").textContent).toBe("0");
  });

  it("lo spazio avvia e ferma lo scorrimento", async () => {
    render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
    );
    await pronta();
    const canvas = screen.getByTestId("canvas");
    fireEvent.keyDown(canvas, { key: " " });
    expect(screen.getByRole("button", { name: "Ferma" })).toBeInTheDocument();
    fireEvent.keyDown(canvas, { key: " " });
    expect(screen.getByRole("button", { name: "Fai scorrere le scadenze" })).toBeInTheDocument();
  });

  it("le scorciatoie sono dichiarate e spiegate, anche in inglese", async () => {
    const { unmount } = render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
    );
    expect(screen.getByRole("group", { name: "Momento mostrato sulla mappa" })).toHaveAttribute(
      "aria-keyshortcuts",
      "ArrowLeft ArrowRight Home End Space",
    );
    expect(screen.getByRole("button", { name: /^Scorciatoie da tastiera: .*Home adesso/ })).toBeInTheDocument();
    unmount();
    render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
      { lingua: "en" },
    );
    expect(screen.getByRole("button", { name: /^Keyboard shortcuts: .*End \+72 h/ })).toBeInTheDocument();
  });

  it("senza previsione per il pericolo ← → restano alla mappa", async () => {
    vi.spyOn(defaultApiClient, "getForecastSchedule").mockResolvedValue({
      ...corsa(2),
      cells: { next_run_at: null, last_run_by_hazard: {} },
    } as unknown as ForecastSchedule);
    render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
    );
    await waitFor(() => expect(screen.getByRole("button", { name: /\+24 h/ })).toBeDisabled());
    expect(fireEvent.keyDown(screen.getByTestId("canvas"), { key: "ArrowRight" })).toBe(true);
    expect(screen.getByTestId("orizzonte").textContent).toBe("0");
  });
});

describe("meno movimento", () => {
  it("niente scorrimento automatico, né da pulsante né da spazio", async () => {
    movimentoRidotto(true);
    render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
    );
    await pronta();
    const play = screen.getByRole("button", { name: "Fai scorrere le scadenze" });
    await waitFor(() => expect(play).toBeDisabled());
    expect(play).toHaveAttribute("title", expect.stringContaining("meno movimento"));
    fireEvent.keyDown(screen.getByTestId("canvas"), { key: " " });
    expect(screen.queryByRole("button", { name: "Ferma" })).toBeNull();
    // Le frecce restano: si sceglie a mano.
    fireEvent.keyDown(screen.getByTestId("canvas"), { key: "ArrowRight" });
    expect(screen.getByTestId("orizzonte").textContent).toBe("24");
  });

  it("la mappa cambia senza dissolvenze", async () => {
    movimentoRidotto(true);
    render(
      <HazardProvider>
        <RiskMap tileservUrl="http://tiles.test" orizzonte={24} />
      </HazardProvider>,
    );
    const opzioni = (): { fadeDuration: number; style: { transition: { duration: number } } } =>
      (maplibregl.Map as unknown as {
        ultimeOpzioni: { fadeDuration: number; style: { transition: { duration: number } } };
      }).ultimeOpzioni;
    await waitFor(() => expect(opzioni()).not.toBeNull());
    expect(opzioni().fadeDuration).toBe(0);
    expect(opzioni().style.transition.duration).toBe(0);
  });

  it("senza la richiesta, la mappa tiene le dissolvenze di MapLibre", async () => {
    movimentoRidotto(false);
    render(
      <HazardProvider>
        <RiskMap tileservUrl="http://tiles.test" orizzonte={48} />
      </HazardProvider>,
    );
    await waitFor(() =>
      expect(
        (maplibregl.Map as unknown as { ultimeOpzioni: { fadeDuration: number } }).ultimeOpzioni
          .fadeDuration,
      ).toBe(300),
    );
  });
});

/** La timeline collegata allo stato condiviso, come in `App`. */
function Collegata(): JSX.Element {
  const { orizzonte, impostaOrizzonte } = useMapState();
  return <Timeline orizzonte={orizzonte} onCambia={impostaOrizzonte} />;
}

describe("link condivisibile", () => {
  it("l'orizzonte scelto va nel link, e «Copia link» copia quell'indirizzo", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    window.history.replaceState(null, "", "/#/mappa");
    render(
      <HazardProvider>
        <MapStateProvider>
          <Collegata />
        </MapStateProvider>
      </HazardProvider>,
    );
    await pronta();
    fireEvent.click(screen.getByRole("button", { name: /\+48 h/ }));
    await waitFor(() => expect(window.location.hash).toContain("h=48"));
    fireEvent.click(screen.getByRole("button", { name: "Copia link" }));
    await waitFor(() => expect(esito()).toBe("Link copiato"));
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining("#/mappa?"));
    expect(writeText.mock.calls[0]?.[0]).toContain("h=48");
  });

  it("un link con l'orizzonte apre la timeline lì", async () => {
    window.history.replaceState(null, "", "/#/mappa?h=72");
    render(
      <HazardProvider>
        <MapStateProvider>
          <Collegata />
        </MapStateProvider>
      </HazardProvider>,
    );
    await pronta();
    expect(screen.getByRole("button", { name: /^\+72 h/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("senza appunti, o se la copia fallisce, lo dice", async () => {
    const { unmount } = render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Copia link" }));
    await waitFor(() => expect(esito()).toMatch(/^Copia non riuscita/));
    unmount();

    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: vi.fn().mockRejectedValue(new Error("negato")) },
      configurable: true,
    });
    render(
      <HazardProvider>
        <Area />
      </HazardProvider>,
      { lingua: "en" },
    );
    fireEvent.click(screen.getByRole("button", { name: "Copy link" }));
    await waitFor(() => expect(esito("Time shown on the map")).toMatch(/^Copy failed/));
  });
});
