import "@testing-library/jest-dom/vitest";

// MapLibre GL JS requires WebGL + a DOM canvas; jsdom doesn't provide
// them. Tests that exercise <RiskMap /> mock the constructor explicitly,
// but a global stub keeps unrelated imports from crashing on load.
import { vi } from "vitest";

vi.mock("maplibre-gl", () => {
  class FakeMap {
    // L'ultimo stile passato al costruttore: i test che verificano i livelli
    // leggono lo stile vero, non una copia scritta a mano.
    static ultimeOpzioni: unknown = null;
    constructor(opzioni: unknown) {
      FakeMap.ultimeOpzioni = opzioni;
    }
    on() {
      return this;
    }
    off() {
      return this;
    }
    addSource() {}
    addLayer() {}
    addControl() {
      return this;
    }
    removeControl() {
      return this;
    }
    setStyle() {}
    fitBounds() {}
    flyTo() {}
    jumpTo() {}
    easeTo() {}
    setTerrain() {}
    getLayer() {
      return undefined;
    }
    getBearing() {
      return 0;
    }
    getCanvas() {
      return document.createElement("canvas");
    }
    remove() {}
    getCenter() {
      return { lng: 12.5, lat: 41.9 };
    }
    getZoom() {
      return 6;
    }
    getSource() {
      return undefined;
    }
    setLayoutProperty() {}
    setPaintProperty() {}
    setFilter() {}
    isStyleLoaded() {
      return false;
    }
    once() {
      return this;
    }
  }
  return {
    Map: FakeMap,
    NavigationControl: class {},
    Popup: class {},
    addProtocol: () => {},
  };
});

// jsdom non implementa `ResizeObserver` (e, nelle versioni vecchie, `matchMedia`), e Mantine li usa
// entrambi: il provider interroga lo schema di colori del sistema, e i
// componenti che misurano lo spazio osservano il proprio contenitore. Senza
// questi due, il provider non monta e ogni componente figlio riporta
// «MantineProvider was not found» — un messaggio che manda a cercare nel
// posto sbagliato.
if (!window.matchMedia) {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}

if (!("ResizeObserver" in window)) {
  class ResizeObserverStub {
    observe(): void {}
    unobserve(): void {}
    disconnect(): void {}
  }
  (window as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;
}

// jsdom non implementa lo scorrimento: le pagine con una sotto-rotta (guida,
// regioni) portano in vista la sezione chiesta.
Element.prototype.scrollIntoView = function scrollIntoView(): void {};

// jsdom non implementa `<dialog>.showModal()`: il cassetto della navigazione
// sul telefono (#840) lo usa. Bastano l'attributo `open` e l'evento `close`.
if (typeof HTMLDialogElement !== "undefined" && !HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement): void {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement): void {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
}
