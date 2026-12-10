// I livelli di contesto per pericolo. C'erano solo quelli delle frane, mentre
// i dati di alluvione e incendio stavano già nel database e pg_tileserv li
// pubblicava già; e lo stato acceso/spento viveva nel pannello, così una
// mappa ricostruita al cambio di pericolo li spegneva lasciando la casella
// spuntata.

import { fireEvent, render, screen } from "../test-utils";
import { describe, expect, it, vi } from "vitest";

import OverlayControl from "../components/OverlayControl";
import { OVERLAYS } from "../lib/overlays";

describe("livelli di contesto", () => {
  it("ci sono per tutti e tre i pericoli, non solo per le frane", () => {
    render(<OverlayControl attivi={new Set()} onToggle={() => undefined} />);
    expect(screen.getByText("Frane")).toBeInTheDocument();
    expect(screen.getByText("Allagamenti")).toBeInTheDocument();
    expect(screen.getByText("Incendi")).toBeInTheDocument();
    expect(screen.getByText(/Pericolosità idraulica/)).toBeInTheDocument();
    expect(screen.getByText(/Aree bruciate/)).toBeInTheDocument();
  });

  it("è controllato: la casella dice ciò che App dice alla mappa", () => {
    // Nessuno stato proprio. È ciò che impedisce alla casella di restare
    // spuntata mentre la mappa, appena ricostruita, ha spento il livello.
    const onToggle = vi.fn();
    const { rerender } = render(<OverlayControl attivi={new Set()} onToggle={onToggle} />);
    const casella = screen.getByLabelText(/Aree bruciate/) as HTMLInputElement;
    expect(casella.checked).toBe(false);
    fireEvent.click(casella);
    expect(onToggle).toHaveBeenCalledWith("bruciate");
    rerender(<OverlayControl attivi={new Set(["bruciate"])} onToggle={onToggle} />);
    expect((screen.getByLabelText(/Aree bruciate/) as HTMLInputElement).checked).toBe(true);
  });

  it("dice da che zoom compare un livello pesante", () => {
    // Sotto zoom 10 la pericolosità idraulica non arriva: senza dirlo, una
    // casella accesa su una mappa che non cambia sembrerebbe rotta.
    render(<OverlayControl attivi={new Set()} onToggle={() => undefined} />);
    expect(screen.getByText(/da zoom 10/)).toBeInTheDocument();
  });

  it("la pericolosità idraulica, accesa, mostra le sue classi", () => {
    render(<OverlayControl attivi={new Set(["idraulica"])} onToggle={() => undefined} />);
    expect(screen.getByText(/P3 alta/)).toBeInTheDocument();
    expect(screen.getByText(/P1 bassa/)).toBeInTheDocument();
  });

  it("ogni livello accende almeno un livello della mappa", () => {
    for (const o of OVERLAYS) expect(o.layerIds.length).toBeGreaterThan(0);
  });
});

describe("pericolosità idraulica sulla mappa", () => {
  it("P3 sta sopra P2 sopra P1, qualunque sia l'ordine della tile", async () => {
    // Gli scenari PGRA sono annidati: senza ordine un P1 azzurro poteva
    // coprire un P3 blu scuro, la zona più pericolosa mostrata come la meno.
    const maplibre = await import("maplibre-gl");
    const { default: RiskMap } = await import("../components/RiskMap");
    render(<RiskMap />);
    const opzioni = (maplibre.Map as unknown as { ultimeOpzioni: { style: { layers: { id: string; layout?: Record<string, unknown> }[] } } }).ultimeOpzioni;
    const livello = opzioni.style.layers.find((l) => l.id === "ovl-idraulica-fill");
    const chiave = livello?.layout?.["fill-sort-key"] as unknown[];
    const valore = (classe: string): number => {
      const i = chiave.indexOf(classe);
      return (i >= 0 ? chiave[i + 1] : chiave[chiave.length - 1]) as number;
    };
    expect(valore("P3")).toBeGreaterThan(valore("P2"));
    expect(valore("P2")).toBeGreaterThan(valore("P1"));
  });
});

describe("zoom minimo dei livelli", () => {
  it("acceso sotto il suo zoom, il pannello dice di avvicinarsi", () => {
    // Una casella spuntata su una mappa che non cambia sembra un guasto: la
    // sorgente, sotto lo zoom minimo, non chiede nemmeno le tile.
    render(
      <OverlayControl attivi={new Set(["idraulica"])} onToggle={() => undefined} zoom={7} />,
    );
    expect(screen.getByTestId("avvicinati-idraulica")).toHaveTextContent(
      "Avvicinati per vedere questo livello (da zoom 10)",
    );
  });

  it("niente avviso da vicino, né per un livello spento o senza zoom minimo", () => {
    const { rerender } = render(
      <OverlayControl attivi={new Set(["idraulica", "dpc"])} onToggle={() => undefined} zoom={10} />,
    );
    expect(screen.queryByTestId("avvicinati-idraulica")).toBeNull();
    rerender(<OverlayControl attivi={new Set(["dpc"])} onToggle={() => undefined} zoom={5} />);
    expect(screen.queryByTestId("avvicinati-idraulica")).toBeNull();
    expect(screen.queryByTestId("avvicinati-dpc")).toBeNull();
  });

  it("i livelli pesanti hanno uno zoom minimo", () => {
    const zoom = (id: string): number | undefined => OVERLAYS.find((o) => o.id === id)?.minzoom;
    for (const id of ["pai", "iffi", "pai-pmtiles", "iffi-pmtiles", "alluvioni"]) {
      expect(zoom(id)).toBe(8);
    }
    expect(zoom("idraulica")).toBe(10);
  });

  it("la mappa applica gli zoom di OVERLAYS a sorgenti e livelli", async () => {
    const maplibre = await import("maplibre-gl");
    const { default: RiskMap } = await import("../components/RiskMap");
    render(<RiskMap />);
    const stile = (
      maplibre.Map as unknown as {
        ultimeOpzioni: {
          style: {
            sources: Record<string, { minzoom?: number; maxzoom?: number }>;
            layers: { id: string; minzoom?: number }[];
          };
        };
      }
    ).ultimeOpzioni.style;
    expect(stile.sources["ovl-idraulica"]).toMatchObject({ minzoom: 10, maxzoom: 14 });
    expect(stile.sources["ovl-alluvioni"]).toMatchObject({ minzoom: 8, maxzoom: 14 });
    expect(stile.sources["ovl-bruciate"]).toMatchObject({ minzoom: 6, maxzoom: 14 });
    expect(stile.sources["ovl-dpc"]).toMatchObject({ maxzoom: 10 });
    expect(stile.sources["ovl-dpc"]?.minzoom).toBeUndefined();
    expect(stile.sources["wms-pai"]).toMatchObject({ minzoom: 8 });
    expect(stile.sources["wms-iffi"]).toMatchObject({ minzoom: 8 });
    for (const o of OVERLAYS) {
      for (const id of o.layerIds) {
        const livello = stile.layers.find((l) => l.id === id);
        if (!livello || o.minzoom === undefined) continue;
        expect(livello.minzoom, id).toBe(o.minzoom);
      }
    }
  });
});
