// Opacità e scheda dei livelli di contesto (residuo #844, epica #848): un
// cursore per livello acceso, che scrive la proprietà di opacità giusta per
// il tipo di livello, e una riga con unità, risoluzione e CRS — «—» dove non
// si sa, mai un numero inventato.

import { useState } from "react";
import type { JSX } from "react";
import { describe, expect, it, vi } from "vitest";

import OverlayControl from "../components/OverlayControl";
import { costruisciCatalogo } from "../lib/catalogo-livelli";
import { hashDaStato, riduci, STATO_INIZIALE, statoDaHash } from "../lib/map-state";
import {
  applicaOpacita,
  basiOpacita,
  conOpacita,
  type MappaOpacita,
} from "../lib/opacita-livelli";
import { OVERLAYS, schedaOverlay, SCONOSCIUTO } from "../lib/overlays";
import { fireEvent, render, screen } from "../test-utils";

/** Una mappa finta con i livelli di `ovl-idraulica` e uno raster. */
const STILE = [
  { id: "ovl-idraulica-fill", type: "fill", paint: { "fill-opacity": 0.45 } },
  { id: "ovl-idraulica-line", type: "line", paint: { "line-opacity": 0.6 } },
  { id: "wms-pai-layer", type: "raster", paint: { "raster-opacity": 0.6 } },
  {
    id: "ovl-stazioni",
    type: "circle",
    paint: { "circle-opacity": ["match", ["get", "stato"], "online", 1, 0.45] },
  },
];

function mappaFinta() {
  return {
    getLayer: (id: string) => STILE.find((l) => l.id === id),
    setPaintProperty: vi.fn<MappaOpacita["setPaintProperty"]>(),
  } satisfies MappaOpacita;
}

describe("applicaOpacita", () => {
  it("usa la proprietà del tipo di livello, scalando l'opacità dello stile", () => {
    const map = mappaFinta();
    const basi = basiOpacita(STILE);
    applicaOpacita(map, ["ovl-idraulica-fill", "ovl-idraulica-line"], 50, basi);
    expect(map.setPaintProperty).toHaveBeenCalledWith("ovl-idraulica-fill", "fill-opacity", 0.225);
    expect(map.setPaintProperty).toHaveBeenCalledWith("ovl-idraulica-line", "line-opacity", 0.3);
    applicaOpacita(map, ["wms-pai-layer"], 100, basi);
    expect(map.setPaintProperty).toHaveBeenCalledWith("wms-pai-layer", "raster-opacity", 0.6);
  });

  it("un'opacità per classe resta un'espressione, moltiplicata", () => {
    const map = mappaFinta();
    applicaOpacita(map, ["ovl-stazioni"], 40, basiOpacita(STILE));
    expect(map.setPaintProperty).toHaveBeenCalledWith("ovl-stazioni", "circle-opacity", [
      "*",
      0.4,
      ["match", ["get", "stato"], "online", 1, 0.45],
    ]);
    // Senza un valore nello stile vale il default di MapLibre, 1.
    expect(map.setPaintProperty).toHaveBeenCalledWith("ovl-stazioni", "circle-stroke-opacity", 0.4);
  });

  it("salta i livelli che la mappa non ha", () => {
    const map = mappaFinta();
    applicaOpacita(map, ["non-c-e"], 50, new Map());
    expect(map.setPaintProperty).not.toHaveBeenCalled();
  });

  it("la mappa ricostruita nasce con il cursore dove era", () => {
    expect(conOpacita(STILE[0]!, 0.5).paint).toEqual({ "fill-opacity": 0.225 });
    expect(conOpacita(STILE[0]!, 1)).toBe(STILE[0]);
  });
});

/** Il pannello collegato a una mappa finta, come in `App` + `RiskMap`. */
function Pannello({ map }: { map: MappaOpacita }): JSX.Element {
  const [opacita, setOpacita] = useState<ReadonlyMap<string, number>>(new Map());
  return (
    <OverlayControl
      attivi={new Set(["idraulica"])}
      onToggle={() => undefined}
      opacita={opacita}
      onOpacita={(id, v) => {
        setOpacita(new Map([[id, v]]));
        const o = OVERLAYS.find((x) => x.id === id)!;
        applicaOpacita(map, o.layerIds, v, basiOpacita(STILE));
      }}
    />
  );
}

describe("cursore dell'opacità nel pannello", () => {
  it("compare solo per un livello acceso, con un nome accessibile", () => {
    render(
      <OverlayControl
        attivi={new Set(["idraulica"])}
        onToggle={() => undefined}
        onOpacita={() => undefined}
      />,
    );
    const cursori = screen.getAllByRole("slider");
    expect(cursori).toHaveLength(1);
    expect(cursori[0]).toHaveAccessibleName("Opacità di Pericolosità idraulica");
    expect(cursori[0]).toHaveValue("100");
    expect(cursori[0]).toHaveAttribute("aria-valuetext", "100 %");
  });

  it("spostarlo chiama setPaintProperty sulla proprietà giusta di ogni livello", () => {
    const map = mappaFinta();
    render(<Pannello map={map} />);
    const cursore = screen.getByRole("slider", { name: /Opacità di Pericolosità idraulica/ });
    fireEvent.change(cursore, { target: { value: "40" } });
    expect(map.setPaintProperty).toHaveBeenCalledWith("ovl-idraulica-fill", "fill-opacity", 0.18);
    expect(map.setPaintProperty).toHaveBeenCalledWith("ovl-idraulica-line", "line-opacity", 0.24);
    expect(cursore).toHaveValue("40");
    expect(screen.getByText("40 %")).toBeInTheDocument();
  });

  it("senza onOpacita il cursore non c'è", () => {
    render(<OverlayControl attivi={new Set(["idraulica"])} onToggle={() => undefined} />);
    expect(screen.queryByRole("slider")).toBeNull();
  });
});

describe("scheda del livello", () => {
  it("dice unità, risoluzione e CRS del livello acceso, «—» dove non si sa", () => {
    render(<OverlayControl attivi={new Set(["idraulica", "stazioni"])} onToggle={() => undefined} />);
    expect(screen.getByTestId("scheda-idraulica")).toHaveTextContent(
      "Unità: classe P1–P3 · Risoluzione: — · CRS: EPSG:3857",
    );
    expect(screen.getByTestId("scheda-stazioni")).toHaveTextContent(
      "Unità: — · Risoluzione: puntuale; di terzi arrotondata a 0,01° · CRS: EPSG:4326",
    );
    expect(screen.queryByTestId("scheda-dpc")).toBeNull();
  });

  it("ogni livello dice il suo CRS, e un campo mancante è «—»", () => {
    for (const o of OVERLAYS) expect(schedaOverlay(o, "it").crs).toMatch(/^EPSG:\d+$/);
    const alluvioni = OVERLAYS.find((o) => o.id === "alluvioni")!;
    expect(schedaOverlay(alluvioni, "en")).toEqual({
      unita: SCONOSCIUTO,
      risoluzione: SCONOSCIUTO,
      crs: "EPSG:3857",
    });
  });

  it("il catalogo porta la stessa scheda", () => {
    const voci = costruisciCatalogo({
      copertura: null,
      salute: [],
      pericoli: [],
      motivoSenzaRilievo: null,
      lingua: "en",
    });
    expect(voci.find((v) => v.id === "overlay-temporali")?.scheda).toEqual({
      unita: "km² (core area)",
      risoluzione: "radar 1 km",
      crs: "EPSG:4326",
    });
  });
});

describe("opacità nel link", () => {
  it("fa il giro dell'URL, e il 100 non si scrive", () => {
    let stato = riduci(STATO_INIZIALE, { tipo: "opacita", id: "idraulica", valore: 40 });
    stato = riduci(stato, { tipo: "opacita", id: "dpc", valore: 0 });
    const hash = hashDaStato("#/mappa", stato, "multi");
    expect(hash).toBe("#/mappa?opacita=dpc:0,idraulica:40");
    expect(statoDaHash(hash).opacitaOverlay).toEqual(
      new Map([
        ["dpc", 0],
        ["idraulica", 40],
      ]),
    );
    const pieno = riduci(stato, { tipo: "opacita", id: "idraulica", valore: 100 });
    expect(hashDaStato("#/mappa", pieno, "multi")).toBe("#/mappa?opacita=dpc:0");
  });

  it("scarta livelli ignoti e valori fuori scala", () => {
    expect(statoDaHash("#/mappa?opacita=boh:10,dpc:150,idraulica:x,bruciate:30").opacitaOverlay).toEqual(
      new Map([["bruciate", 30]]),
    );
  });
});
