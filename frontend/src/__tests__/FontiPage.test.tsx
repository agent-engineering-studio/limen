// La pagina delle fonti (#277): tutte le fonti, per ruolo, e il logo solo
// dove il titolare lo concede.

import { describe, expect, it, vi } from "vitest";

import { defaultApiClient } from "../lib/api-client";
import { render, screen, within } from "../test-utils";
import FontiPage, { URL_PROPOSTA_DATO } from "../components/FontiPage";
import { FONTI, ORDINE_RUOLI } from "../lib/fonti";

describe("fonti dei dati", () => {
  // Per primo: la provenienza si chiede una volta per pagina, e un render
  // precedente la terrebbe già in volo senza la risposta di questo test.
  it("la scheda PAI dichiara licenza e citazione del mosaico in uso (#670)", async () => {
    vi.spyOn(defaultApiClient, "getProvenienza").mockResolvedValue({
      motore: "deterministic",
      sfidante: null,
      sfidante_ml_attivo: false,
      meteo_modello: "best_match",
      correttore_pioggia: { stato: "raccolta_dati", nodi_raccolti: 0, nodi_obiettivo: 150 },
      spiegazioni_modello: null,
      pai_frana: {
        licenza: "CC BY 4.0",
        attribuzione: "ISPRA - Mosaicatura PAI (v. 5.0 – 2024) – Piattaforma IdroGEO",
      },
    });
    render(<FontiPage />);
    const scheda = document.getElementById("fonte-ispra-pai");
    expect(scheda).not.toBeNull();
    expect(await within(scheda!).findByText("CC BY 4.0")).toBeInTheDocument();
    expect(within(scheda!).getByText(/v\. 5\.0 – 2024/)).toBeInTheDocument();
  });

  it("ogni fonte ha un id unico, un ruolo noto, licenza e link", () => {
    const ids = FONTI.map((f) => f.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const f of FONTI) {
      expect(ORDINE_RUOLI).toContain(f.ruolo);
      expect(f.licenza.length).toBeGreaterThan(0);
      expect(f.url).toMatch(/^(https:\/\/|#\/)/);
      expect(f.dataset.it.length).toBeGreaterThan(0);
      expect(f.dataset.en.length).toBeGreaterThan(0);
      // Ogni fonte dice come si legge e come Limen la usa, in entrambe le lingue.
      expect(f.accesso.it.length).toBeGreaterThan(10);
      expect(f.accesso.en.length).toBeGreaterThan(10);
      expect(f.interpretazione.it.length).toBeGreaterThan(10);
      expect(f.interpretazione.en.length).toBeGreaterThan(10);
    }
  });

  it("un logo porta sempre le regole che ne permettono l'uso e la nota richiesta", () => {
    for (const f of FONTI.filter((x) => x.logo)) {
      expect(f.logo?.regole).toMatch(/^https:\/\//);
      expect(f.logo?.nota.it).toMatch(/non è approvato/);
    }
  });

  it("i loghi vietati senza autorizzazione non ci sono", () => {
    // DPC per legge (art. 30 D.Lgs. 1/2018); ISTAT, NASA, ECMWF, EEA, EFFIS
    // per le loro regole. Aggiungerne uno richiede di cambiare questo test.
    const conLogo = FONTI.filter((f) => f.logo).map((f) => f.id);
    expect(conLogo).toEqual(["osm-mappa"]);
  });

  it("la dicitura Copernicus del GloFAS c'è", () => {
    const glofas = FONTI.find((f) => f.id === "glofas");
    expect(glofas?.attribuzione?.it).toMatch(
      /Copernicus Emergency Management Service/,
    );
  });

  it("mostra i gruppi e dice che Limen non è affiliato", () => {
    render(<FontiPage />);
    expect(
      screen.getByRole("heading", { name: "Entrano nel calcolo" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Servono a verificare" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/non vuol dire che l'ente approvi Limen/),
    ).toBeInTheDocument();
    expect(screen.getByAltText("OpenStreetMap")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(FONTI.length);
    expect(
      screen.getByRole("heading", {
        name: /Copernicus: i dati aperti europei/,
      }),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/Come la usa Limen/)).toHaveLength(FONTI.length);
  });

  it("le fonti Copernicus dicono da quale servizio vengono", () => {
    const copernicus = FONTI.filter((f) => f.copernicus);
    expect(copernicus.length).toBeGreaterThanOrEqual(8);
    expect(copernicus.map((f) => f.id)).toEqual(
      expect.arrayContaining([
        "glofas",
        "cems-fire",
        "effis-fwi",
        "cems-rapid-mapping",
        "corine",
      ]),
    );
  });

  it("i link della tabella Copernicus restano nella rotta #/fonti", () => {
    // Codex, PR #286: un `#fonte-…` nudo riportava alla home.
    render(<FontiPage />);
    const link = screen.getByRole("link", {
      name: /GloFAS, previsione di portata/,
    });
    expect(link.getAttribute("href")).toBe("#/fonti/glofas");
  });

  it("la pagina porta al modulo per proporre un dato (#502)", () => {
    render(<FontiPage />);
    const link = screen.getByRole("link", { name: "Proponi un dato" });
    expect(link).toHaveAttribute("href", URL_PROPOSTA_DATO);
    expect(URL_PROPOSTA_DATO).toMatch(/template=proposta-dato\.yml$/);
  });
});
