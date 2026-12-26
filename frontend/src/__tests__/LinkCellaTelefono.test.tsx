// Sul telefono `App` chiude il foglio a ogni cambio di pagina: non deve farlo
// prima che il pericolo del link sia stato letto.

import { act, waitFor } from "@testing-library/react";
import * as maplibregl from "maplibre-gl";
import { flushSync } from "react-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import { MapStateProvider } from "../lib/map-state";
import { render } from "../test-utils";

Object.assign((maplibregl.NavigationControl as unknown as { prototype: object }).prototype, {
  onAdd: () => document.createElement("div"),
  onRemove: () => {},
});
Object.assign((maplibregl.Map as unknown as { prototype: object }).prototype, {
  resize: () => {},
  project: () => ({ x: 0, y: 0 }),
  getContainer: () => document.createElement("div"),
});

const matchMedia = window.matchMedia;
afterEach(() => {
  window.matchMedia = matchMedia;
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

describe("link a una cella, sul telefono", () => {
  it("il pericolo del link resta", async () => {
    window.matchMedia = ((q: string) => ({
      matches: q.includes("max-width"),
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia;
    const chiesti = vi.spyOn(defaultApiClient, "getHazards").mockResolvedValue({
      items: [
        { hazard: "landslide", label_it: "Frana" },
        { hazard: "wildfire", label_it: "Incendio" },
      ],
      default: "landslide",
    });
    // Il browser svuota React fra un ascoltatore di `hashchange` e il
    // successivo; jsdom no, e senza questo il difetto non si vede.
    const aggiungi = window.addEventListener.bind(window);
    vi.spyOn(window, "addEventListener").mockImplementation(((
      tipo: string,
      ascolta: (e: Event) => void,
      opzioni?: boolean,
    ) =>
      aggiungi(
        tipo,
        tipo === "hashchange" ? (e: Event) => flushSync(() => ascolta(e)) : ascolta,
        opzioni,
      )) as typeof window.addEventListener);
    window.history.replaceState(null, "", "/#/regioni");
    render(
      <HazardProvider>
        <MapStateProvider>
          <App />
        </MapStateProvider>
      </HazardProvider>,
    );
    await waitFor(() => expect(chiesti).toHaveBeenCalled());
    await act(() => new Promise((fatto) => setTimeout(fatto, 0)));
    window.history.replaceState(null, "", "/#/dashboard?hazard=wildfire&cella=c-9&lon=16&lat=40");
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    await act(() => new Promise((fatto) => setTimeout(fatto, 20)));
    await waitFor(() => expect(window.location.hash).toContain("hazard=wildfire"));
  });
});
