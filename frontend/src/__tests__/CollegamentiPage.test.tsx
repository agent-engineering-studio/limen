// La pagina dei collegamenti: ogni arco parte e arriva a un nodo vero, ogni
// fonte del calcolo arriva a un pericolo, e la pagina accende una sola catena.

import { afterEach, describe, expect, it } from "vitest";

import CollegamentiPage from "../components/CollegamentiPage";
import { ARCHI, NODI, catena } from "../lib/collegamenti";
import { FONTI } from "../lib/fonti";
import { fireEvent, render, screen, within } from "../test-utils";

// Fonti «di calcolo» che oggi non arrivano a nessun punteggio: l'arco non si
// inventa, si dichiara qui.
const SENZA_PERICOLO: readonly string[] = [
  // Strade e ferrovie alzano la priorità di un'allerta, non il punteggio.
  "osm-reti",
  // La deformazione del terreno la legge solo il modello in ombra.
  "egms",
  // Il blocco `water_wetness` di flood.yaml è commentato (#420).
  "water-wetness",
];

const ids = new Set(NODI.map((n) => n.id));
const colonne = new Map(NODI.map((n) => [n.id, n.colonna]));
const raggiunge = (id: string, colonna: string): boolean =>
  [...catena(id)].some((altro) => colonne.get(altro) === colonna);

afterEach(() => {
  window.location.hash = "";
});

describe("il grafo dei collegamenti", () => {
  it("ha id unici e nessun arco verso il nulla", () => {
    expect(ids.size).toBe(NODI.length);
    for (const arco of ARCHI) {
      expect(ids, `${arco.da} → ${arco.a}`).toContain(arco.da);
      expect(ids, `${arco.da} → ${arco.a}`).toContain(arco.a);
    }
  });

  it("ha un nodo per ogni fonte, con il link alla sua scheda", () => {
    for (const f of FONTI) {
      expect(NODI.find((n) => n.id === `fonte:${f.id}`)?.href).toBe(`#/fonti/${f.id}`);
    }
  });

  it("porta ogni fonte del calcolo ad almeno un pericolo, salvo le eccezioni dichiarate", () => {
    const orfane = FONTI.filter(
      (f) => f.ruolo === "calcolo" && !raggiunge(`fonte:${f.id}`, "pericolo"),
    ).map((f) => f.id);
    expect(orfane.sort()).toEqual([...SENZA_PERICOLO].sort());
  });

  it("non collega le fonti in valutazione, e collega tutte le altre", () => {
    for (const f of FONTI) {
      const collegata = ARCHI.some((a) => a.da === `fonte:${f.id}` || a.a === `fonte:${f.id}`);
      expect(collegata, f.id).toBe(f.ruolo !== "valutazione");
    }
  });

  it("porta le fonti di verifica alla verifica, mai a un punteggio", () => {
    for (const f of FONTI.filter((x) => x.ruolo === "verifica")) {
      expect([...catena(`fonte:${f.id}`)].sort()).toEqual(
        [`fonte:${f.id}`, "risultato:verifica"].sort(),
      );
    }
  });

  it("la catena tiene antenati e discendenti, non i fratelli", () => {
    const accesi = catena("fattore:litologia");
    expect(accesi).toContain("fonte:mase-geologia");
    expect(accesi).toContain("componente:landslide.s");
    expect(accesi).toContain("pericolo:landslide");
    expect(accesi).toContain("risultato:mappa");
    expect(accesi).not.toContain("fonte:ispra-pai");
    expect(accesi).not.toContain("componente:landslide.m");
  });
});

describe("la pagina dei collegamenti", () => {
  const bottone = (id: string): HTMLElement | null =>
    document.querySelector<HTMLElement>(`button[data-nodo="${id}"]`);

  it("accende la catena del nodo premuto e la spiega", () => {
    render(<CollegamentiPage />);
    fireEvent.click(bottone("fattore:litologia")!);
    expect(bottone("fattore:litologia")).toHaveAttribute("aria-pressed", "true");
    expect(bottone("componente:landslide.s")).toHaveAttribute("data-acceso", "true");
    expect(bottone("componente:landslide.m")).toHaveAttribute("data-acceso", "false");
  });

  it("non mostra le fonti in valutazione e cambia pericolo", () => {
    render(<CollegamentiPage />);
    expect(bottone("fonte:edo-cdi")).toBeNull();
    expect(bottone("componente:wildfire.fuel")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Incendi" }));
    expect(bottone("componente:wildfire.fuel")).not.toBeNull();
    expect(bottone("componente:landslide.s")).toBeNull();
  });

  it("apre #/collegamenti/<id> con la fonte accesa, nel suo pericolo", () => {
    window.location.hash = "#/collegamenti/cems-fire";
    render(<CollegamentiPage />);
    expect(bottone("fonte:cems-fire")).toHaveAttribute("aria-pressed", "true");
    const scelta = within(screen.getByRole("group", { name: "Pericolo" }));
    expect(scelta.getByRole("button", { name: "Incendi" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("link", { name: "Apri la scheda della fonte" })).toHaveAttribute(
      "href",
      "#/fonti/cems-fire",
    );
  });

  it("ripete tutto in una tabella, anche in inglese", () => {
    render(<CollegamentiPage />, { lingua: "en" });
    const tabella = screen.getByRole("table");
    expect(tabella).toHaveTextContent("Source");
    expect(tabella).toHaveTextContent("Hazard or result");
    expect(tabella).toHaveTextContent("Landslide");
  });
});
