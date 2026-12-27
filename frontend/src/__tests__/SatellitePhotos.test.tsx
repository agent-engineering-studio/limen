import * as maplibregl from "maplibre-gl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import SatellitePhotos, { CreditoFoto } from "../components/SatellitePhotos";
import { ApiClientError, defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import { MapStateProvider } from "../lib/map-state";
import { COLORI_ACQUA } from "../lib/satellite";
import { useFotoSatellite } from "../lib/satellite-hooks";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { SatelliteImagesResponse, SatelliteSet, SatelliteWater } from "../types";
import { acqua, BARI, presente, RISPOSTA, SANGIANO, senzaFile } from "./fixtures-satellite";

const vola = vi.fn();

// Ciò che la mappa finta non ha e che `App` chiama aprendo la mappa.
Object.assign((maplibregl.NavigationControl as unknown as { prototype: object }).prototype, {
  onAdd: () => document.createElement("div"),
  onRemove: () => {},
});
Object.assign((maplibregl.Map as unknown as { prototype: object }).prototype, {
  resize: () => {},
});

function Prova() {
  const foto = useFotoSatellite();
  return (
    <>
      <SatellitePhotos stato={foto} onVola={vola} />
      <output data-testid="mappa">{foto.foto?.url ?? "niente"}</output>
      <button type="button" onClick={() => foto.foto && foto.segnalaRotta(foto.foto.url)}>
        rompi
      </button>
    </>
  );
}

const rispondi = (r: SatelliteImagesResponse) =>
  vi.spyOn(defaultApiClient, "getSatelliteImages").mockResolvedValue(r);

const sangiano = () => screen.findByRole("button", { name: /Sangiano/ });

beforeEach(() => {
  vi.restoreAllMocks();
  vola.mockClear();
});

describe("Foto satellitari", () => {
  it("elenca i comuni, dal più recente, con pericolo e data", async () => {
    rispondi(RISPOSTA);
    render(<Prova />);
    await sangiano();
    const voci = within(screen.getByRole("list")).getAllByRole("button");
    expect(voci.map((v) => v.textContent)).toEqual([
      "Sangiano · Incendio · 25 dicembre 2026",
      "Bari · Allagamento · 20 dicembre 2026",
    ]);
    expect(screen.getByTestId("mappa")).toHaveTextContent("niente");
  });

  it("scelta una zona, vola lì e mostra una immagine con i suoi dati", async () => {
    rispondi(RISPOSTA);
    render(<Prova />);
    fireEvent.click(await sangiano());

    expect(vola).toHaveBeenCalledWith(SANGIANO.bounds);
    expect(screen.getByTestId("mappa").textContent).toMatch(/radar_after\.webp$/);
    expect(screen.getByText("Sentinel-1A")).toBeInTheDocument();
    expect(screen.getByText("20 ore dopo l'evento")).toBeInTheDocument();
    expect(screen.getByText(SANGIANO.attribution)).toBeInTheDocument();
    expect(screen.getByText(/10 metri.*non cambia la stima di Limen/)).toBeInTheDocument();
    expect(screen.queryByText(/Nuvole sull'area/)).toBeNull();
    expect(document.body.innerHTML).not.toMatch(/nessun danno/i);
  });

  it("la scelta assente resta visibile, spenta, col motivo a parole", async () => {
    rispondi(RISPOSTA);
    render(<Prova />);
    fireEvent.click(await sangiano());

    expect(screen.getByRole("radio", { name: "Ottica" })).toBeDisabled();
    expect(
      screen.getByText("Ottica, dopo: non ancora scattata, riprova fra qualche giorno"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: "Prima" }));
    fireEvent.click(screen.getByRole("radio", { name: "Ottica" }));
    expect(screen.getByTestId("mappa").textContent).toMatch(/optical_before\.webp$/);
    expect(screen.getByText("Nuvole sull'area")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Dopo" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Togli la foto" }));
    expect(screen.getByTestId("mappa")).toHaveTextContent("niente");
  });

  it("due sole immagini in diagonale si raggiungono tutte e due", async () => {
    const [prima, , , dopo] = SANGIANO.images;
    const images = [
      prima!,
      { ...SANGIANO.images[1]! },
      { ...SANGIANO.images[2]!, file: null, missing_reason: "failed" as const },
      dopo!,
    ];
    rispondi({ available: true, sets: [{ ...SANGIANO, images }] });
    render(<Prova />);
    fireEvent.click(await sangiano());
    expect(screen.getByTestId("mappa").textContent).toMatch(/radar_after/);

    fireEvent.click(screen.getByRole("radio", { name: "Prima" }));
    expect(screen.getByTestId("mappa").textContent).toMatch(/optical_before/);
  });

  it("senza nessuna immagine dice i quattro motivi e non mette niente sulla mappa", async () => {
    rispondi(RISPOSTA);
    render(<Prova />);
    fireEvent.click(await screen.findByRole("button", { name: /Bari/ }));
    for (const motivo of [
      "Ottica, prima: nessuna immagine con poche nuvole",
      "Ottica, dopo: il satellite non ha coperto l'area",
      "Radar, prima: download non riuscito",
      "Radar, dopo: non ancora scattata, riprova fra qualche giorno",
    ]) {
      expect(screen.getByText(motivo)).toBeInTheDocument();
    }
    expect(screen.getByTestId("mappa")).toHaveTextContent("niente");
  });

  it("se l'immagine non si carica lo dice e la toglie dalla mappa", async () => {
    rispondi({ available: true, sets: [{ ...SANGIANO, images: [presente("optical", "after")] }] });
    render(<Prova />);
    fireEvent.click(await sangiano());
    fireEvent.click(screen.getByRole("button", { name: "rompi" }));
    expect(screen.getByRole("alert")).toHaveTextContent("L'immagine non si è caricata.");
    expect(screen.getByTestId("mappa")).toHaveTextContent("niente");
  });

  it("parla inglese", async () => {
    rispondi(RISPOSTA);
    render(<Prova />, { lingua: "en" });
    fireEvent.click(await sangiano());
    expect(screen.getByRole("button", { name: "Remove the photo" })).toBeInTheDocument();
    expect(
      screen.getByText("Optical, after: not taken yet, try again in a few days"),
    ).toBeInTheDocument();
  });

  it("archivio illeggibile: una riga, non «nessuna foto»", async () => {
    rispondi({ available: false, sets: [] });
    render(<Prova />);
    expect(
      await screen.findByText("L'archivio delle foto ora non si può leggere."),
    ).toBeInTheDocument();
  });

  it("anche un errore del server è «non si può leggere»", async () => {
    vi.spyOn(defaultApiClient, "getSatelliteImages").mockRejectedValue(
      new ApiClientError("rotto", 502, null),
    );
    render(<Prova />);
    expect(
      await screen.findByText("L'archivio delle foto ora non si può leggere."),
    ).toBeInTheDocument();
  });

  it.each([
    ["nessun insieme", () => rispondi({ available: true, sets: [] })],
    [
      "404 (fotografia vecchia)",
      () =>
        vi
          .spyOn(defaultApiClient, "getSatelliteImages")
          .mockRejectedValue(new ApiClientError("manca", 404, null)),
    ],
  ])("%s: non disegna niente", async (_nome, prepara) => {
    const spia = prepara();
    render(<Prova />);
    await waitFor(() => expect(spia).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r));
    expect(screen.queryByRole("group", { name: "Foto satellitari" })).toBeNull();
  });
});

const ALLUVIONE: SatelliteSet = { ...SANGIANO, hazard: "flood", water: acqua() };
const LEGENDA = [
  "Allagamento visto",
  "Acqua che c'è di solito",
  "Non osservabile (non vuol dire asciutto)",
  "Osservato, senza allagamento",
];

function Acqua() {
  const foto = useFotoSatellite();
  return (
    <>
      <SatellitePhotos stato={foto} onVola={vola} />
      <CreditoFoto stato={foto} />
      <output data-testid="mappa">
        {foto.foto ? `${foto.foto.url} ${foto.foto.resampling}` : "niente"}
      </output>
    </>
  );
}

async function apri(set: SatelliteSet, lingua: "it" | "en" = "it") {
  rispondi({ available: true, sets: [set] });
  render(<Acqua />, { lingua });
  fireEvent.click(await sangiano());
}

const mappa = () => screen.getByTestId("mappa").textContent;
const radio = (name: string) => screen.getByRole("radio", { name });
const voce = (dt: string) => screen.getByText(dt, { selector: "dt" }).nextElementSibling;

describe("L'acqua vista dal satellite", () => {
  it("senza acqua cercata non se ne dice niente", async () => {
    await apri({ ...SANGIANO, water: null });
    expect(screen.queryByRole("radio", { name: "Acqua" })).toBeNull();
    expect(document.body.textContent).not.toMatch(/Acqua|allagamento visto|allerta ufficiale/);
  });

  it("per un'alluvione si apre sull'acqua, con i suoi dati, attribuzione e avviso", async () => {
    await apri(ALLUVIONE);
    expect(mappa()).toMatch(/water_after_20261221T051946\.webp nearest$/);
    expect(radio("Acqua")).toBeChecked();
    expect(radio("Dopo")).toBeChecked();
    expect(voce("Satellite")).toHaveTextContent("Sentinel-1");
    expect(voce("Acquisita il")).toHaveTextContent("21 dicembre 2026 alle ore 06:19");
    expect(voce("Distanza dall'evento")).toHaveTextContent("23,3 ore dopo l'evento");
    expect(voce("Allagamento visto")).toHaveTextContent("almeno 0,38 km²");
    expect(voce("Area giudicabile")).toHaveTextContent("72,1 %");
    expect(voce("Acqua abituale")).toHaveTextContent("0,5 km²");
    expect(screen.queryByText(/meno di metà/)).toBeNull();
    expect(screen.queryByText(SANGIANO.attribution, { exact: false })).toBeNull();
    const credito = screen.getByTestId("foto-credito");
    expect(screen.getAllByText(/Emergency Management Service information, 2026/)).toHaveLength(2);
    expect(screen.getAllByText(/Non è un'allerta ufficiale\./)).toHaveLength(2);
    expect(credito).toHaveTextContent("Sangiano · Acqua, dopo · 21/12/2026");
    expect(
      screen.getByText(/A 20 metri un allagamento piccolo.*non cambia la stima di Limen/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/10 metri/)).toBeNull();
  });

  it("la legenda ha quattro voci con colore e testo, nel pannello e sulla mappa", async () => {
    await apri(ALLUVIONE);
    for (const testo of LEGENDA) {
      expect(screen.getAllByText(testo, { selector: "li" })).toHaveLength(2);
    }
    const colori = Object.values(COLORI_ACQUA);
    const campioni = screen.getByTestId("foto-credito").querySelectorAll("li [aria-hidden] > span");
    expect([...campioni].map((c) => (c as HTMLElement).style.opacity)).toEqual(
      colori.map((c) => String(c.opacita)),
    );
    expect(COLORI_ACQUA).toEqual({
      allagato: { colore: "#6fd3ee", opacita: 1 },
      abituale: { colore: "#2f62c4", opacita: 1 },
      non_osservabile: { colore: "#4f5965", opacita: 0.85 },
      asciutto: { colore: "#f3ead2", opacita: 0.25 },
    });
  });

  it("«Prima» torna a una foto che esiste, e le foto restano lineari", async () => {
    await apri(ALLUVIONE);
    fireEvent.click(radio("Prima"));
    expect(mappa()).toMatch(/optical_before\.webp linear$/);
    expect(screen.queryByText("Allagamento visto")).toBeNull();
    expect(screen.getAllByText(SANGIANO.attribution, { exact: false })).toHaveLength(2);
    expect(screen.queryByText(/Non è un'allerta/)).toBeNull();
    fireEvent.click(radio("Acqua"));
    expect(mappa()).toMatch(/water_after.* nearest$/);
    expect(radio("Dopo")).toBeChecked();
    fireEvent.click(radio("Radar"));
    expect(mappa()).toMatch(/radar_after\.webp linear$/);
  });

  it.each([
    [{ flood_km2: 0 }, "nessuno, nella parte che il satellite ha potuto giudicare"],
    [{ flood_km2: null }, "non si sa"],
    [{ flood_km2: 0, status: "not_observable" }, "non si sa"],
    [{ flood_km2: 1.2, status: "not_observable" }, "almeno 1,2 km²"],
  ] as [Partial<SatelliteWater>, string][])("allagamento %o: %s", async (extra, atteso) => {
    await apri({ ...ALLUVIONE, water: acqua(extra) });
    expect(voce("Allagamento visto")?.textContent).toBe(atteso);
  });

  it("sotto la metà giudicabile lo dice in evidenza", async () => {
    await apri({
      ...ALLUVIONE,
      water: acqua({ status: "not_observable", flood_km2: null, observable_pct: 31 }),
    });
    expect(
      screen.getByText(
        "Il satellite può giudicare meno di metà dell'area: il resto non si sa.",
      ),
    ).toHaveClass("satellite-avviso");
  });

  it.each([
    ["no_pass", "Acqua: nessun passaggio del satellite sull'area, quindi non si sa"],
    ["not_yet", "Acqua: mappa non ancora disponibile, riprova fra qualche giorno"],
    ["failed", "Acqua: download non riuscito"],
  ] as const)("stato %s: voce spenta e motivo a parole", async (status, motivo) => {
    await apri({ ...ALLUVIONE, water: senzaFile(status) });
    expect(radio("Acqua")).toBeDisabled();
    expect(screen.getByText(motivo)).toBeInTheDocument();
    expect(mappa()).toMatch(/radar_after\.webp linear$/);
    expect(screen.queryByText(/nessuna alluvione|nessun allagamento/i)).toBeNull();
    expect(screen.queryByText(/Non è un'allerta/)).toBeNull();
  });

  it("una serie senza foto ma con l'acqua si guarda", async () => {
    rispondi({ available: true, sets: [{ ...BARI, water: acqua() }] });
    render(<Acqua />);
    fireEvent.click(await screen.findByRole("button", { name: /Bari/ }));
    expect(mappa()).toMatch(/water_after.* nearest$/);
    expect(radio("Prima")).toBeDisabled();
    expect(radio("Ottica")).toBeDisabled();
    expect(radio("Radar")).toBeDisabled();
  });

  it("parla inglese", async () => {
    await apri(
      { ...ALLUVIONE, water: acqua({ status: "not_observable", flood_km2: null }) },
      "en",
    );
    expect(radio("Water")).toBeChecked();
    expect(voce("Flooding seen")).toHaveTextContent("not known");
    expect(screen.getAllByText("Not observable (does not mean dry)")).toHaveLength(2);
    expect(screen.getAllByText(/This is not an official warning\./)).toHaveLength(2);
    expect(screen.getByText(/can judge less than half/)).toBeInTheDocument();
  });
});

describe("Foto satellitari nella pagina della mappa", () => {
  it("si sceglie dal pannello dei livelli, e sulla mappa resta scritto cosa si guarda", async () => {
    rispondi(RISPOSTA);
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("senza rete"));
    window.location.hash = "#/dashboard";
    render(
      <HazardProvider>
        <MapStateProvider>
          <App />
        </MapStateProvider>
      </HazardProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Livelli di contesto" }));
    fireEvent.click(await sangiano());
    const credito = await screen.findByTestId("foto-credito");
    expect(credito).toHaveTextContent("Sangiano · Radar, dopo");
    expect(credito).toHaveTextContent(SANGIANO.attribution);
    expect(credito).toHaveTextContent("i colori del rischio sono attenuati");
    window.location.hash = "";
  });
});
