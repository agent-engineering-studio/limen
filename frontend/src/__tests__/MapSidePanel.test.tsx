// La colonna dei comuni che si chiude in una barra (#848).

import type { JSX } from "react";
import type * as maplibregl from "maplibre-gl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import MapSidePanel, { SIDE_PANEL_ID } from "../components/MapSidePanel";
import { STACK_HEIGHT_VAR, useTopStackHeight } from "../lib/map-stack";
import { defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import {
  hashDaStato,
  MapStateProvider,
  MOBILE_PANEL_QUERY,
  STATO_INIZIALE,
  statoDaHash,
} from "../lib/map-state";
import { act, fireEvent, render, screen, waitFor } from "../test-utils";
import type { HazardsResponse } from "../types";

const UNO: HazardsResponse = {
  items: [{ hazard: "landslide", label_it: "Frana" }],
  default: "landslide",
};

/** Il telefono o il desktop, per `matchMedia`. */
function schermo(telefono: boolean): void {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query: string) =>
      ({
        matches: telefono && query === MOBILE_PANEL_QUERY,
        media: query,
        onchange: null,
        addListener: () => {},
        removeListener: () => {},
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => false,
      }) as unknown as MediaQueryList,
  );
}

/** Monta la colonna e aspetta `/api/hazards` dentro `act`: la risposta
 *  aggiorna `HazardProvider`, e fuori da `act` React se ne lamenta. */
async function monta(): Promise<{ resize: ReturnType<typeof vi.fn> }> {
  const resize = vi.fn();
  const mapRef = { current: { resize } as unknown as maplibregl.Map };
  await act(async () => {
    render(
      <HazardProvider>
        <MapStateProvider>
          <MapSidePanel mapRef={mapRef}>
            <section>Comuni</section>
          </MapSidePanel>
        </MapStateProvider>
      </HazardProvider>,
    );
    await new Promise((fatto) => setTimeout(fatto, 0));
  });
  return { resize };
}

function maniglia(): HTMLElement {
  return screen.getByRole("button", { name: /pannello|comuni/i });
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue(UNO);
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

describe("pannello dei comuni", () => {
  it("sul desktop parte aperto, con aria-expanded e aria-controls sulla colonna", async () => {
    schermo(false);
    window.history.replaceState(null, "", "/#/dashboard");
    await monta();
    const b = maniglia();
    expect(b.tagName).toBe("BUTTON");
    expect(b).toHaveAttribute("type", "button");
    expect(b).toHaveAttribute("aria-expanded", "true");
    expect(b).toHaveAttribute("aria-controls", SIDE_PANEL_ID);
    const colonna = screen.getByRole("complementary", { name: "Pannello laterale" });
    expect(colonna).toHaveAttribute("id", SIDE_PANEL_ID);
    expect(colonna).toHaveClass("is-aperto");
    expect(b).toHaveTextContent("Nascondi il pannello");
    expect(window.location.hash).not.toContain("panel");
  });

  it("si chiude e si riapre, lo scrive nell'hash e ridimensiona la mappa", async () => {
    schermo(false);
    window.history.replaceState(null, "", "/#/dashboard?livelli=dpc");
    const { resize } = await monta();
    await waitFor(() => expect(resize).toHaveBeenCalled());
    resize.mockClear();

    fireEvent.click(maniglia());
    expect(maniglia()).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("complementary")).toHaveClass("is-chiuso");
    expect(maniglia()).toHaveTextContent("Mostra comuni e quadro nazionale");
    await waitFor(() => expect(statoDaHash(window.location.hash).panel).toBe(false));
    expect(window.location.hash).toContain("livelli=dpc");
    await waitFor(() => expect(resize).toHaveBeenCalled());

    // A transizione finita, di nuovo: la colonna ha cambiato larghezza.
    resize.mockClear();
    fireEvent.transitionEnd(screen.getByRole("complementary"));
    expect(resize).toHaveBeenCalledTimes(1);

    fireEvent.click(maniglia());
    expect(maniglia()).toHaveAttribute("aria-expanded", "true");
    // Aperto è il default del desktop: il link torna pulito.
    await waitFor(() => expect(window.location.hash).not.toContain("panel"));
    expect(window.location.hash).toContain("livelli=dpc");
  });

  it("un link con panel=0 apre la mappa con la colonna chiusa", async () => {
    schermo(false);
    window.history.replaceState(null, "", "/#/mappa?panel=0");
    await monta();
    expect(maniglia()).toHaveAttribute("aria-expanded", "false");
  });

  it("sul telefono parte chiuso, e aperto lo scrive nell'hash", async () => {
    schermo(true);
    window.history.replaceState(null, "", "/#/dashboard");
    await monta();
    expect(maniglia()).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("complementary")).not.toHaveClass("is-aperto");
    expect(window.location.hash).not.toContain("panel");

    fireEvent.click(maniglia());
    expect(maniglia()).toHaveAttribute("aria-expanded", "true");
    await waitFor(() => expect(statoDaHash(window.location.hash).panel).toBe(true));
  });

  it("si comanda da tastiera: è un bottone nell'ordine di tabulazione", async () => {
    schermo(false);
    window.history.replaceState(null, "", "/#/dashboard");
    await monta();
    const b = maniglia();
    b.focus();
    expect(document.activeElement).toBe(b);
    expect(b).not.toHaveAttribute("tabindex", "-1");
  });
});

describe("panel nell'hash", () => {
  it("fa il giro, e il default non si scrive", () => {
    expect(statoDaHash("#/mappa?panel=0").panel).toBe(false);
    expect(statoDaHash("#/mappa?panel=1").panel).toBe(true);
    expect(statoDaHash("#/mappa?panel=x").panel).toBeUndefined();
    expect(hashDaStato("#/mappa", { ...STATO_INIZIALE, panel: false }, "multi")).toBe("#/mappa?panel=0");
    expect(hashDaStato("#/mappa?panel=0", STATO_INIZIALE, "multi")).toBe("#/mappa");
  });
});

/** La mappa con la pila in alto e l'ispettore nell'angolo, come in `App`. */
function MappaConIspettore(): JSX.Element {
  const pila = useTopStackHeight();
  return (
    <div className="map-area" data-testid="mappa" style={pila.style}>
      <div ref={pila.ref} className="map-pila map-pila-alto" data-testid="pila" />
      <div className="ispettore is-angolo" />
    </div>
  );
}

describe("ispettore sotto la pila degli strumenti", () => {
  it("la mappa porta l'altezza misurata della pila, e la segue", () => {
    let altezza = 104;
    let avvisa: () => void = () => {};
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      () => ({ height: altezza }) as DOMRect,
    );
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(cb: () => void) {
          avvisa = cb;
        }
        observe(): void {}
        disconnect(): void {}
      },
    );
    try {
      render(<MappaConIspettore />);
      const mappa = screen.getByTestId("mappa");
      expect(mappa.style.getPropertyValue(STACK_HEIGHT_VAR)).toBe("104px");
      // Sul telefono gli strumenti vanno a capo: la pila cresce.
      altezza = 151.5;
      act(() => avvisa());
      expect(mappa.style.getPropertyValue(STACK_HEIGHT_VAR)).toBe("152px");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("l'ispettore nell'angolo parte sotto la pila, sul desktop e sul telefono", async () => {
    type Fs = { readFileSync: (path: string, encoding: "utf8") => string };
    const modulo = "node:fs";
    const fs = (await import(/* @vite-ignore */ modulo)) as Fs;
    const foglio = fs.readFileSync("src/styles.css", "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const offset = /--ispettore-top:\s*calc\(([^;]+)\);/.exec(foglio)?.[1] ?? "";
    expect(offset).toContain("var(--map-margine)");
    expect(offset).toContain(`var(${STACK_HEIGHT_VAR}`);
    expect(offset).toContain("var(--map-spazio)");
    // L'ultima regola dell'angolo vince: deve usare l'offset, non un numero.
    const regole = [...foglio.matchAll(/\.ispettore\.is-angolo\s*\{([^}]*)\}/g)].map((m) => m[1] ?? "");
    const ultima = regole.at(-1) ?? "";
    expect(ultima).toMatch(/top:\s*var\(--ispettore-top\)/);
    expect(ultima).not.toMatch(/top:\s*\d+px/);
  });
});
