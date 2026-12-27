// I due prodotti (#1066): i menu, le pagine di ognuno e i passaggi al sito
// pubblico.

import * as maplibregl from "maplibre-gl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import AppNav from "../components/AppNav";
import SulSitoPubblico from "../components/SulSitoPubblico";
import { ApiClient, ApiClientError } from "../lib/api-client";
import { config } from "../lib/env";
import { HazardProvider } from "../lib/hazard";
import { MapStateProvider } from "../lib/map-state";
import { MENU_PUBBLICO, pageFromHash, vociAttive, type NavEntry } from "../lib/navigation";
import { fuoriDaQui } from "../lib/sito-pubblico";
import * as operative from "../pagine/operative";
import * as prodotto from "../pagine/prodotto";
import * as pubbliche from "../pagine/pubbliche";
import { act, fireEvent, render, screen, waitFor, within } from "../test-utils";

Object.assign((maplibregl.NavigationControl as unknown as { prototype: object }).prototype, {
  onAdd: () => document.createElement("div"),
  onRemove: () => {},
});
Object.assign((maplibregl.Map as unknown as { prototype: object }).prototype, {
  resize: () => {},
  project: () => ({ x: 0, y: 0 }),
  getContainer: () => document.createElement("div"),
});

const SITO = "https://agentengineering.it/limen/";

const demo = (acceso: boolean): void => {
  (config as { demo: boolean }).demo = acceso;
};

beforeEach(() => {
  vi.restoreAllMocks();
  window.location.hash = "";
});
afterEach(() => demo(false));

const piatte = (menu: readonly NavEntry[]) => menu.flatMap((v) => ("items" in v ? v.items : [v]));

describe("il menu del sito pubblico", () => {
  beforeEach(() => demo(true));

  it.each([
    ["it", ["Mappa", "Analisi", "Laboratorio", "Wiki", "Dati", "Installa"]],
    ["en", ["Map", "Analysis", "Laboratory", "Wiki", "Data", "Install"]],
  ] as const)("in %s ha le sei voci, in ordine", (lingua, attese) => {
    render(<AppNav page="home" />, { lingua });
    const nav = screen.getByRole("navigation");
    expect([...nav.children].map((e) => e.textContent)).toEqual(attese);
    expect(nav.querySelector("[aria-current], .on")).toBeNull();
  });

  it.each([
    [
      "Analisi",
      ["#/regioni", "#/livelli", "#/notifiche", "#/verifiche", "#/atlante", "#/workspace"],
    ],
    ["Laboratorio", ["#/lab", "#/osservatorio"]],
  ])("«%s» apre le sue pagine, ed Esc la chiude", async (nome, rotte) => {
    render(<AppNav page="dashboard" />);
    const bottone = screen.getByRole("button", { name: nome });
    fireEvent.click(bottone);
    const elenco = await waitFor(() => {
      const el = document.getElementById(bottone.getAttribute("aria-controls") ?? "");
      expect(el).not.toBeNull();
      return el!;
    });
    const link = within(elenco).getAllByRole("link", { hidden: true });
    expect(link.map((a) => a.getAttribute("href"))).toEqual(rotte);
    fireEvent.keyDown(bottone, { key: "Escape" });
    expect(bottone).toHaveAttribute("aria-expanded", "false");
  });

  it("scegliere una voce chiude l'elenco", async () => {
    render(<AppNav page="verifiche" />);
    const bottone = screen.getByRole("button", { name: "Analisi" });
    expect(bottone).toHaveClass("on");
    fireEvent.click(bottone);
    const voce = await screen.findByRole("link", { name: "Verifiche", hidden: true });
    expect(voce).toHaveAttribute("aria-current", "page");
    fireEvent.click(voce);
    expect(bottone).toHaveAttribute("aria-expanded", "false");
    // jsdom cambia l'hash dopo: senza attesa finirebbe nel test seguente.
    await waitFor(() => expect(window.location.hash).toBe("#/verifiche"));
  });

  it("ogni voce riapre la sua pagina, e la pagina c'è", () => {
    for (const v of piatte(MENU_PUBBLICO)) {
      const pagina = pageFromHash(v.href);
      expect(v.pages).toContain(pagina);
      for (const p of v.pages) {
        if (p !== "dashboard") expect(pubbliche.PAGINE[p], p).toBeDefined();
      }
    }
  });

  it.each([
    ["#/come-funziona", "wiki"],
    ["#/integrazioni", "wiki"],
    ["#/fonti", "data"],
    ["#/lab/tecnico", "laboratory"],
    ["#/installare", "install"],
  ])("%s accende %s", (rotta, voce) => {
    expect(vociAttive(MENU_PUBBLICO, pageFromHash(rotta))[0]).toBe(voce);
  });
});

describe("il menu dell'installazione", () => {
  it.each([
    ["it", ["Mappa", "Stato dell'installazione", "Sito pubblico ↗"]],
    ["en", ["Map", "State of the installation", "Public site ↗"]],
  ] as const)("in %s ha mappa, stato e il link al sito pubblico", (lingua, attese) => {
    render(<AppNav page="meteo" />, { lingua });
    const link = screen.getAllByRole("link");
    expect(link.map((a) => a.textContent)).toEqual(attese);
    expect(link[1]).toHaveAttribute("aria-current", "page");
    expect(link[2]).toHaveAttribute("href", SITO);
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("le pagine che l'installazione non ha", () => {
  it("la build normale è l'installazione", () => {
    expect(prodotto.PAGINE).toBe(operative.PAGINE);
    expect(Object.keys(operative.PAGINE).sort()).toEqual([
      "installazione",
      "meteo",
      "privacy",
      "regioni",
      "sensori",
    ]);
  });

  it.each([
    "#/come-funziona/in-breve",
    "#/laboratorio?x=1",
    "#/verifiche",
    "#/notifiche",
    "#/fonti",
    "#/workspace?comuni=072006",
  ])("%s va alla stessa rotta del sito pubblico", (hash) => {
    expect(fuoriDaQui(operative.PAGINE, hash)).toBe(SITO + hash);
    expect(fuoriDaQui(pubbliche.PAGINE, hash)).toBeNull();
  });

  it.each(["", "#/", "#/dashboard?cella=a", "#/regioni", "#/sensori", "#/installazione?token=abc"])(
    "«%s» resta qui",
    (hash) => {
      expect(fuoriDaQui(operative.PAGINE, hash)).toBeNull();
    },
  );

  it("passa da solo all'indirizzo, e lascia il link", () => {
    const vai = vi.fn();
    render(<SulSitoPubblico indirizzo={`${SITO}#/wiki`} vai={vai} />);
    expect(vai).toHaveBeenCalledExactlyOnceWith(`${SITO}#/wiki`);
    expect(screen.getByRole("link", { name: "Apri il sito pubblico" })).toHaveAttribute(
      "href",
      `${SITO}#/wiki`,
    );
  });
});

describe("l'installazione", () => {
  const monta = async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.spyOn(
      ApiClient.prototype as unknown as { request: (p: string) => Promise<unknown> },
      "request",
    ).mockImplementation(() => Promise.reject(new ApiClientError("404", 404, null)));
    const esito = render(
      <HazardProvider>
        <MapStateProvider>
          <App />
        </MapStateProvider>
      </HazardProvider>,
    );
    await act(async () => {
      await new Promise((r) => setTimeout(r, 20));
    });
    return esito;
  };

  it("si apre sulla mappa, con le regioni a un clic", async () => {
    const { container } = await monta();
    expect(container.querySelector(".map-area")).not.toBeNull();
    expect(screen.getByRole("link", { name: /Regioni da monitorare/ })).toHaveAttribute(
      "href",
      "#/regioni",
    );
  });

  it("un clic su una pagina che non ha la apre accanto, senza muovere la mappa", async () => {
    const apri = vi.spyOn(window, "open").mockReturnValue(null);
    await monta();
    const prima = window.location.hash;
    const link = document.createElement("a");
    link.setAttribute("href", "#/come-funziona/frane");
    document.body.append(link);
    fireEvent.click(link);
    expect(apri).toHaveBeenCalledExactlyOnceWith(`${SITO}#/come-funziona/frane`, "_blank", "noopener");
    expect(window.location.hash).toBe(prima);

    link.setAttribute("href", "#/privacy");
    fireEvent.click(link);
    expect(apri).toHaveBeenCalledTimes(1);
    link.remove();
  });
});
