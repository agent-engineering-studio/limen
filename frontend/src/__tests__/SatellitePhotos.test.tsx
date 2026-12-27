import * as maplibregl from "maplibre-gl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import SatellitePhotos from "../components/SatellitePhotos";
import { ApiClientError, defaultApiClient } from "../lib/api-client";
import { HazardProvider } from "../lib/hazard";
import { MapStateProvider } from "../lib/map-state";
import { useFotoSatellite } from "../lib/satellite-hooks";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { SatelliteImagesResponse } from "../types";
import { presente, RISPOSTA, SANGIANO } from "./fixtures-satellite";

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
