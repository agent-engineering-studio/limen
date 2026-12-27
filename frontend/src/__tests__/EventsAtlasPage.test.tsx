// «Atlante degli eventi» (#845): mancati con la causa, anticipo come intervallo
// sulle date incerte, allerte senza evento come candidati. Fixture solo qui.

import { afterEach, describe, expect, it, vi } from "vitest";

import EventsAtlasPage, { eventoDaHash } from "../components/EventsAtlasPage";
import { defaultApiClient } from "../lib/api-client";
import { MENU_PUBBLICO, pageFromHash, vociAttive } from "../lib/navigation";
import { fireEvent, render, screen, waitFor, within } from "../test-utils";
import type { AtlasDiagnosis, AtlasEvent, EventsAtlasResponse } from "../types";

function diagnosi(extra: Partial<AtlasDiagnosis>): AtlasDiagnosis {
  return {
    kind: "hit",
    cause: "trigger_driven",
    target: null,
    gap: null,
    trigger_name: "meteo",
    trigger: 0.7,
    trigger_needed: null,
    predisposition: 0.8,
    flags: [],
    ...extra,
  };
}

function evento(extra: Partial<AtlasEvent>): AtlasEvent {
  return {
    id: "frana-a",
    hazard: "landslide",
    outcome: "ahead",
    event_at: "2026-11-19T11:00:00Z",
    time_precision: "T1",
    place: "Monterosso",
    region: "Liguria",
    municipalities: ["011019"],
    lon: 9.65,
    lat: 44.15,
    place_precision: "P1",
    sources: [{ kind: "press", label: "Il Secolo XIX", title: "Frana", url: "https://x.it/a", licence: null }],
    background: "Low",
    forecast_max: "High",
    lead: { hours: 30, min_hours: 30, max_hours: 30, class: "High" },
    diagnosis: diagnosi({}),
    ...extra,
  };
}

function risposta(): EventsAtlasResponse {
  return {
    generated_at: "2026-12-07T12:00:00Z",
    events_from: "2025-12-07T12:00:00Z",
    alerts_from: "2026-11-07T12:00:00Z",
    alerts_to: "2026-12-07T12:00:00Z",
    counts: [
      { hazard: "landslide", events: 2, ahead: 1, same_time: 0, missed: 1, not_verifiable: 0, alerts_without_event: 0 },
      { hazard: "flood", events: 1, ahead: 1, same_time: 0, missed: 0, not_verifiable: 0, alerts_without_event: 1 },
      { hazard: "wildfire", events: 0, ahead: 0, same_time: 0, missed: 0, not_verifiable: 0, alerts_without_event: 0 },
    ],
    events: [
      evento({}),
      evento({
        id: "frana-b",
        outcome: "missed",
        place: "Barga",
        place_precision: "P10",
        lead: null,
        diagnosis: diagnosi({
          kind: "missed",
          cause: "trigger_below_threshold",
          target: "Moderate",
          gap: 0.12,
          trigger: 0.3,
          trigger_needed: 0.55,
          flags: ["neighbour_above"],
        }),
      }),
      evento({
        id: "alluvione-c",
        hazard: "flood",
        place: "Lodi",
        time_precision: "T3",
        lon: null,
        lat: null,
        lead: { hours: 30, min_hours: 18, max_hours: 42, class: "High" },
      }),
    ],
    alerts_without_event: [
      {
        id: "flood:098001:2026-12-01",
        hazard: "flood",
        istat: "098001",
        municipality: "Abbadia Cerreto",
        day: "2026-12-01",
        dispatched_at: "2026-12-01T06:00:00Z",
        level: "High",
        score: 0.72,
        lon: 9.6,
        lat: 45.31,
        diagnosis: diagnosi({ kind: "alert_without_event", trigger_name: "pluvial", flags: ["stale_factors"] }),
      },
    ],
  };
}

afterEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "#/");
});

describe("l'atlante degli eventi", () => {
  it("ha la sua rotta in Analisi, e il deep link sceglie l'evento", () => {
    expect(pageFromHash("#/atlante")).toBe("atlante");
    expect(pageFromHash("#/atlante/frana-b")).toBe("atlante");
    expect(vociAttive(MENU_PUBBLICO, "atlante")[0]).toBe("analysis");
    expect(eventoDaHash("#/atlante/frana-b")).toBe("frana-b");
    expect(eventoDaHash("#/atlante")).toBeNull();
  });

  it("mostra i mancati con la causa e i conteggi col denominatore", async () => {
    vi.spyOn(defaultApiClient, "getEventsAtlas").mockResolvedValue(risposta());
    render(<EventsAtlasPage />);
    await screen.findByRole("heading", { name: "Quanti, su quanti" });
    const frane = document.querySelector('tr[data-pericolo="landslide"]') as HTMLElement;
    expect(within(frane).getAllByText("1 / 2")).toHaveLength(2);
    expect(screen.getByText(/cronaca dei quotidiani e i perimetri delle aree bruciate EFFIS/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Mancati" }));
    const elenco = screen.getByRole("region", { name: "Elenco" });
    expect(within(elenco).queryByText("Monterosso")).toBeNull();
    fireEvent.click(within(elenco).getByRole("button", { name: /Barga/ }));
    const dossier = screen.getByRole("region", { name: /Dossier: Barga/ });
    expect(within(dossier).getByText("innesco sotto soglia")).toBeInTheDocument();
    expect(within(dossier).getByText(/mancava 0.12 alla soglia/)).toBeInTheDocument();
    expect(within(dossier).getByText(/errore di localizzazione/)).toBeInTheDocument();
    expect(within(dossier).getByText(/il comune/)).toBeInTheDocument();
    expect(window.location.hash).toBe("#/atlante/frana-b");
  });

  it("su una data incerta l'anticipo è un intervallo, e un evento senza punto non va sulla mappa", async () => {
    vi.spyOn(defaultApiClient, "getEventsAtlas").mockResolvedValue(risposta());
    render(<EventsAtlasPage />);
    const elenco = await screen.findByRole("region", { name: "Elenco" });
    expect(within(elenco).getByText(/fra 18 ore e 42 ore/)).toBeInTheDocument();
    const mappa = screen.getByRole("group", { name: /Mappa degli eventi/ });
    expect(within(mappa).queryByRole("button", { name: /Lodi/ })).toBeNull();
    expect(screen.getByText("1 senza un punto registrato: solo nell'elenco.")).toBeInTheDocument();
    // Un segno della mappa si apre anche da tastiera.
    fireEvent.keyDown(within(mappa).getByRole("button", { name: /Monterosso/ }), { key: "Enter" });
    expect(screen.getByRole("region", { name: /Dossier: Monterosso/ })).toBeInTheDocument();
  });

  it("le allerte senza evento sono candidati, non falsi allarmi", async () => {
    vi.spyOn(defaultApiClient, "getEventsAtlas").mockResolvedValue(risposta());
    render(<EventsAtlasPage />);
    await screen.findByRole("region", { name: "Elenco" });
    fireEvent.click(screen.getByRole("button", { name: "Allerte senza evento" }));
    const elenco = screen.getByRole("region", { name: "Elenco" });
    const riga = within(elenco).getByRole("button", { name: /Abbadia Cerreto/ });
    expect(riga.textContent).toContain("Candidato falso allarme");
    expect(riga.textContent).toContain("spinto dall'innesco");
  });

  it("porta l'attribuzione Copernicus e parla inglese", async () => {
    vi.spyOn(defaultApiClient, "getEventsAtlas").mockResolvedValue(risposta());
    render(<EventsAtlasPage />, { lingua: "en" });
    await screen.findByRole("heading", { name: "How many, out of how many" });
    expect(screen.getByText(/Contains modified Copernicus Emergency Management Service information/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Missed" })).toBeInTheDocument();
  });

  it("un errore si dice e si riprova", async () => {
    const spia = vi
      .spyOn(defaultApiClient, "getEventsAtlas")
      .mockRejectedValueOnce(new Error("giù"))
      .mockResolvedValue(risposta());
    render(<EventsAtlasPage />);
    const avviso = await screen.findByRole("alert");
    fireEvent.click(within(avviso).getByRole("button", { name: "Riprova" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(spia).toHaveBeenCalledTimes(2);
  });

  it("il periodo rilegge l'atlante", async () => {
    const spia = vi.spyOn(defaultApiClient, "getEventsAtlas").mockResolvedValue(risposta());
    render(<EventsAtlasPage />);
    await screen.findByRole("region", { name: "Elenco" });
    fireEvent.change(screen.getByLabelText(/Periodo/), { target: { value: "30" } });
    await waitFor(() => expect(spia).toHaveBeenLastCalledWith(30, expect.anything()));
  });

  it("il «?» del titolo apre il capitolo del libro sui casi", async () => {
    vi.spyOn(defaultApiClient, "getEventsAtlas").mockResolvedValue(risposta());
    render(<EventsAtlasPage />);
    fireEvent.click(screen.getByRole("button", { name: "Che cos'è: Atlante degli eventi" }));
    const nota = screen.getByRole("note");
    expect(within(nota).getByRole("link", { name: "Il libro, capitolo 18" })).toHaveAttribute(
      "href",
      expect.stringMatching(/18-atlante-eventi\/#come-si-legge-un-caso$/),
    );
    await screen.findByRole("heading", { name: "Quanti, su quanti" });
  });
});
