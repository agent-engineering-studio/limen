// Lo stile zen del sito pubblico (`config.demo`): menu, riga dei dati, mappa.
// Con `config.demo` falso resta tutto com'era.

import { act, fireEvent, screen, within } from "@testing-library/react";
import * as maplibregl from "maplibre-gl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import AppNav from "../components/AppNav";
import HomePage from "../components/HomePage";
import { segnaSito } from "../components/zen/sito";
import { ApiClient, ApiClientError } from "../lib/api-client";
import { copernicusModificato, meteoEcmwf } from "../lib/attribuzioni";
import { BMC_PAGINA } from "../lib/buymeacoffee";
import { config } from "../lib/env";
import { HazardProvider } from "../lib/hazard";
import { MapStateProvider } from "../lib/map-state";
import { pageFromHash } from "../lib/navigation";
import { render } from "../test-utils";

vi.mock("../lib/demo", async (originale) => {
  const manifest = {
    istantanea: "2026-12-24T19:54:00Z",
    aoi: Array.from({ length: 20 }, (_, i) => `it-r${i}`),
    bollettino_dpc: true,
  };
  return {
    ...(await originale<typeof import("../lib/demo")>()),
    caricaManifest: () => Promise.resolve(manifest),
    useManifest: () => manifest,
  };
});

Object.assign((maplibregl.NavigationControl as unknown as { prototype: object }).prototype, {
  onAdd: () => document.createElement("div"),
  onRemove: () => {},
});
Object.assign((maplibregl.Map as unknown as { prototype: object }).prototype, {
  resize: () => {},
  project: () => ({ x: 0, y: 0 }),
  getContainer: () => document.createElement("div"),
});

const demo = (acceso: boolean): void => {
  (config as { demo: boolean }).demo = acceso;
};

const monta = () =>
  render(
    <HazardProvider>
      <MapStateProvider>
        <App />
      </MapStateProvider>
    </HazardProvider>,
  );

const attendi = (): Promise<void> =>
  act(async () => {
    await new Promise((r) => setTimeout(r, 30));
  });

const menu = () => within(screen.getByRole("navigation", { name: "Navigazione" }));

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(
    ApiClient.prototype as unknown as { request: (p: string) => Promise<unknown> },
    "request",
  ).mockImplementation(() => Promise.reject(new ApiClientError("404", 404, null)));
  demo(true);
  window.location.hash = "";
});

afterEach(() => {
  demo(false);
  delete document.documentElement.dataset.sito;
});

describe("l'attributo del sito pubblico", () => {
  it("c'è solo in demo", () => {
    segnaSito(false);
    expect(document.documentElement.hasAttribute("data-sito")).toBe(false);
    segnaSito(true);
    expect(document.documentElement.getAttribute("data-sito")).toBe("pubblico");
  });
});

describe("menu del sito pubblico", () => {
  it("ha esattamente le quattro voci", () => {
    render(<AppNav page="home" />);

    expect(screen.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Mappa", "#/dashboard"],
      ["Wiki", "#/wiki"],
      ["Dati", "#/fonti"],
      ["Installa", "#/installare"],
    ]);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each([
    ["#/dashboard", "Mappa"],
    ["#/wiki", "Wiki"],
    ["#/come-funziona", "Wiki"],
    ["#/algoritmi", "Wiki"],
    ["#/collegamenti", "Wiki"],
    ["#/integrazioni", "Wiki"],
    ["#/modello", "Wiki"],
    ["#/verifiche", "Wiki"],
    ["#/atlante", "Wiki"],
    ["#/lab", "Wiki"],
    ["#/regioni", "Wiki"],
    ["#/fonti", "Dati"],
    ["#/installare", "Installa"],
  ])("%s accende «%s»", (rotta, voce) => {
    render(<AppNav page={pageFromHash(rotta)} />);

    const accese = screen.getAllByRole("link").filter((a) => a.hasAttribute("aria-current"));
    expect(accese.map((a) => a.textContent)).toEqual([voce]);
  });

  it("la home non accende niente", () => {
    render(<AppNav page="home" />);
    expect(screen.getAllByRole("link").some((a) => a.hasAttribute("aria-current"))).toBe(false);
  });

  it("senza demo restano le modalità di oggi", () => {
    demo(false);
    render(<AppNav page="dashboard" />);
    expect(screen.getByRole("button", { name: /Monitoraggio/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Installa" })).toBeNull();
  });
});

describe("il sito pubblico", () => {
  it("sotto la testata dice la data e che non è un'allerta ufficiale", async () => {
    const { container } = monta();
    await attendi();

    expect(
      screen.getByText("Dati del 24 dicembre 2026, 20:54 · non è un'allerta ufficiale"),
    ).toBeInTheDocument();
    expect(menu().getAllByRole("link")).toHaveLength(4);
    expect(screen.queryByRole("search")).toBeNull();
    expect(screen.queryByRole("group", { name: "Tema" })).toBeNull();
    expect(container.querySelector(".lingua-switch")).not.toBeNull();
  });

  it("la home ha il titolo, i due inviti e le attribuzioni, senza conteggi", async () => {
    render(<HomePage />);

    expect(
      screen.getByRole("heading", { level: 1, name: "Dove può franare, allagarsi o bruciare." }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Apri la mappa" })).toHaveAttribute("href", "#/dashboard");
    expect(screen.getByRole("link", { name: "Leggi come funziona" })).toHaveAttribute(
      "href",
      "#/wiki",
    );
    expect(document.body.textContent).toContain(copernicusModificato());
    expect(document.body.textContent).toContain(meteoEcmwf());
    expect(document.body.textContent).not.toMatch(/312|celle monitorate/);
  });

  it("il sostegno è un link nel piè di pagina, non il fumetto sopra il testo", async () => {
    monta();
    await attendi();
    expect(screen.getByRole("link", { name: "Sostieni Limen" })).toHaveAttribute("href", BMC_PAGINA);
    expect(document.querySelector('script[data-name="BMC-Widget"]')).toBeNull();
  });

  it.each([
    ["1", false],
    ["", true],
  ])("con VITE_DEMO=«%s» la mappa parte dalle sole aree sopra soglia: %s", async (valore, atteso) => {
    vi.resetModules();
    vi.stubEnv("VITE_DEMO", valore);
    const { STATO_INIZIALE } = await import("../lib/map-state");
    expect(STATO_INIZIALE.soloSoglia).toBe(atteso);
    vi.unstubAllEnvs();
  });

  it("il piè di pagina porta licenze e avviso d'emergenza", () => {
    render(<HomePage />);
    const pie = document.querySelector(".zen-pie")?.textContent ?? "";
    expect(pie).toContain("IFFI (CC BY-SA 4.0)");
    expect(pie).toContain("CNR-IRPI (CC BY 4.0)");
    expect(pie).toContain("chiama il 112");
  });

  it("la legenda dà le fasce del pericolo scelto, e non in vista «Tutti»", async () => {
    vi.spyOn(ApiClient.prototype, "getLegend").mockResolvedValue({
      classes: [{ level: "High", lo: 0.45, hi: 0.7 }],
    } as unknown as Awaited<ReturnType<ApiClient["getLegend"]>>);
    vi.spyOn(ApiClient.prototype, "getHazards").mockResolvedValue({
      items: [
        { hazard: "landslide", label_it: "Frana" },
        { hazard: "flood", label_it: "Alluvione" },
      ],
      default: "landslide",
    });
    window.location.hash = "#/dashboard";
    const { container } = monta();
    await attendi();
    const legenda = () => container.querySelector(".zen-legenda")?.textContent ?? "";
    const premi = async (nome: string) => {
      fireEvent.click(
        within(container.querySelector<HTMLElement>(".zen-pericoli")!).getByRole("button", { name: nome }),
      );
      await attendi();
    };
    await premi("Tutti");
    expect(legenda()).toContain("Non misurato non vuol dire calmo");
    expect(legenda()).not.toContain("0,45–0,70");
    await premi("Allagamenti");
    expect(legenda()).toContain("Alto 0,45–0,70");
  });

  it("le altre pagine hanno il piè di pagina con i link e le attribuzioni", async () => {
    window.location.hash = "#/wiki";
    monta();
    await attendi();

    expect(screen.getByRole("link", { name: "Installa Limen" })).toBeInTheDocument();
    expect(document.body.textContent).toContain(copernicusModificato());
  });

  it("la mappa ha la legenda completa, con «non misurato», e le attribuzioni", async () => {
    window.location.hash = "#/dashboard";
    const { container } = monta();
    await attendi();

    const legenda = within(screen.getByRole("list", { name: "Legenda classi di rischio" }));
    expect(legenda.getAllByRole("listitem").map((l) => l.textContent)).toEqual([
      "Molto alto",
      "Alto",
      "Moderato",
      "Basso",
      "Nessuno",
      "Non misurato non vuol dire calmo",
    ]);
    const stile = JSON.stringify(
      (maplibregl.Map as unknown as { ultimeOpzioni: { style?: unknown } | null }).ultimeOpzioni
        ?.style,
    );
    expect(stile).toContain("OpenStreetMap");
    expect(container.querySelector(".timeline")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Tutti" })).toBeInTheDocument();
  });

  it("gli altri comandi stanno dietro «Altro», il pannello dietro «Elenco»", async () => {
    window.location.hash = "#/dashboard";
    const { container } = monta();
    await attendi();

    expect(screen.queryByRole("button", { name: "Confronta" })).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();
    const elenco = screen.getByRole("button", { name: "Elenco" });
    expect(elenco).toHaveAttribute("aria-expanded", "false");
    expect(container.querySelector(".sidebar")).toHaveClass("is-chiuso");

    fireEvent.click(elenco);
    expect(elenco).toHaveAttribute("aria-expanded", "true");
    expect(container.querySelector(".sidebar")).toHaveClass("is-aperto");
    expect(screen.getByRole("search")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Altro" }));
    await attendi();
    // In jsdom Popover crede il bersaglio fuori vista (misure a zero) e nasconde
    // il riquadro: si cerca fra gli elementi nascosti.
    const altro = within(container.querySelector<HTMLElement>(".zen-altro")!);
    const nascosti = { hidden: true };
    expect(altro.getByRole("button", { ...nascosti, name: "Confronta" })).toBeInTheDocument();
    expect(altro.getByRole("switch", { ...nascosti, name: "Solo sopra soglia" })).toBeInTheDocument();
    expect(altro.getByRole("radiogroup", { ...nascosti, name: "Vista della mappa" })).toBeInTheDocument();
    expect(altro.getByRole("group", { ...nascosti, name: "Livelli di contesto" })).toBeInTheDocument();
  });

  it("senza demo la mappa resta quella di oggi", async () => {
    demo(false);
    window.location.hash = "#/dashboard";
    const { container } = monta();
    await attendi();

    expect(screen.getByRole("button", { name: "Confronta" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Elenco" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Altro" })).toBeNull();
    expect(screen.getByRole("search")).toBeInTheDocument();
    expect(container.querySelector(".zen-legenda")).toBeNull();
  });
});
