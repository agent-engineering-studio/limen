import { act } from "@testing-library/react";
import { render, screen, waitFor } from "../test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ComuneAlertBadge } from "../components/ComuneAlertBadge";
import { OverlayControl } from "../components/OverlayControl";
import {
  aggiornaComuneAllerte,
  COMUNE_ALERT_LAYER_ID,
  COMUNE_ALERT_SOURCE_ID,
  comuneAlertColorExpr,
  comuneAlertsGeoJson,
  impostaLivelloAllerta,
} from "../lib/comune-alerts-layer";
import { OVERLAYS, testoOverlay } from "../lib/overlays";
import { COLORE_IGNOTO } from "../lib/risk-colors";
import type { ComuneAlertItem } from "../types";

const base: ComuneAlertItem = {
  istat_code: "072006",
  name: "Bari",
  aoi_id: "it-puglia",
  lon: 16.8,
  lat: 41.1,
  value: 0.62,
  cutoff: 0.55,
  alert: true,
  measured_now: true,
  level: "High",
};

// Il livello d'allerta è uno stato del modulo: ogni test parte da `cell`, il default.
beforeEach(() => {
  impostaLivelloAllerta(undefined);
});

describe("ComuneAlertBadge", () => {
  it("alert null: grigio con l'etichetta «non misurato», mai «nessuna allerta»", () => {
    render(<ComuneAlertBadge item={{ ...base, value: null, alert: null, level: null }} />);
    const badge = screen.getByTestId("comune-alert-badge");
    expect(badge).toHaveAttribute("data-stato", "non-misurato");
    expect(screen.getByText("Non misurato")).toBeInTheDocument();
    expect(screen.queryByText("Nessuna allerta")).not.toBeInTheDocument();
  });

  it("senza riga per il giorno è lo stesso: non misurato", () => {
    render(<ComuneAlertBadge item={undefined} />);
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "non-misurato");
  });

  it("allerta vera: etichetta, classe con il suo intervallo, valore e soglia", async () => {
    impostaLivelloAllerta("comune");
    render(<ComuneAlertBadge item={base} />);
    await waitFor(() => expect(screen.getByText("In allerta")).toBeInTheDocument());
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "allerta");
    expect(screen.getByText(/Alto \(0,55–0,75\)/)).toBeInTheDocument();
    expect(screen.getByText(/valore 0,62, soglia 0,55/)).toBeInTheDocument();
  });

  it("calmo prima ma non misurato all'ultimo sweep: grigio «non misurato adesso», mai calmo", () => {
    render(
      <ComuneAlertBadge item={{ ...base, value: 0.1, alert: null, measured_now: false, level: null }} />,
    );
    const badge = screen.getByTestId("comune-alert-badge");
    expect(badge).toHaveAttribute("data-stato", "non-misurato-adesso");
    expect(screen.getByText("Non misurato adesso")).toBeInTheDocument();
    expect(screen.queryByText("Nessuna allerta")).not.toBeInTheDocument();
  });

  it("un `false` non misurato adesso (server vecchio) resta grigio", () => {
    render(
      <ComuneAlertBadge item={{ ...base, value: 0.1, alert: false, measured_now: false, level: "None" }} />,
    );
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "non-misurato-adesso");
    expect(screen.queryByText("Nessuna allerta")).not.toBeInTheDocument();
  });

  it("allerta vera resta allerta anche se l'ultimo sweep non l'ha misurata", async () => {
    impostaLivelloAllerta("comune");
    render(<ComuneAlertBadge item={{ ...base, measured_now: false }} />);
    await waitFor(() => expect(screen.getByText("In allerta")).toBeInTheDocument());
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "allerta");
  });

  it("alert false: «nessuna allerta», diverso dal grigio", () => {
    impostaLivelloAllerta("comune");
    render(<ComuneAlertBadge item={{ ...base, value: 0.2, alert: false, level: "None" }} />);
    expect(screen.getByText("Nessuna allerta")).toBeInTheDocument();
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "calmo");
  });

  it("con ALERT__LEVEL=cell non dice mai «In allerta»: sopra la soglia di riferimento", () => {
    render(<ComuneAlertBadge item={base} />);
    expect(screen.getByText("Sopra la soglia di riferimento")).toBeInTheDocument();
    expect(screen.queryByText("In allerta")).not.toBeInTheDocument();
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "sopra-soglia");
    expect(screen.getByText(/valore 0,62, soglia 0,55/)).toBeInTheDocument();
  });

  it("con ALERT__LEVEL=cell il calmo è «sotto la soglia», non «nessuna allerta»", () => {
    render(<ComuneAlertBadge item={{ ...base, value: 0.2, alert: false, level: "None" }} />);
    expect(screen.getByText("Sotto la soglia di riferimento")).toBeInTheDocument();
    expect(screen.queryByText("Nessuna allerta")).not.toBeInTheDocument();
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "sotto-soglia");
  });

  it("con ALERT__LEVEL=cell il grigio resta lo stesso", () => {
    render(<ComuneAlertBadge item={{ ...base, value: null, alert: null, level: null }} />);
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "non-misurato");
    expect(screen.getByText("Non misurato")).toBeInTheDocument();
  });
});

describe("il livello dei comuni in allerta", () => {
  it("disegna le allerte e i non misurati, mai i calmi", () => {
    const fc = comuneAlertsGeoJson([
      base,
      { ...base, istat_code: "072007", value: 0.2, alert: false, level: "None" },
      { ...base, istat_code: "072008", value: null, alert: null, level: null },
      { ...base, istat_code: "072009", lon: null, lat: null },
      { ...base, istat_code: "072010", value: 0.1, alert: false, measured_now: false, level: "None" },
    ]);
    expect(fc.features.map((f) => [f.properties.istat_code, f.properties.stato])).toEqual([
      ["072006", "sopra-soglia"],
      ["072008", "non-misurato"],
      ["072010", "non-misurato"],
    ]);
    expect(fc.features[0]?.geometry.coordinates).toEqual([16.8, 41.1]);
    expect(fc.features[1]?.properties.level).toBeNull();
  });

  it("colora con la rampa e usa il grigio per il resto", () => {
    const expr = comuneAlertColorExpr() as unknown[];
    expect(expr.slice(0, 2)).toEqual(["match", ["get", "level"]]);
    expect(expr).toContain("#f58a30");
    expect(expr[expr.length - 1]).toBe(COLORE_IGNOTO);
  });

  it("ha un interruttore e una legenda con etichette e il grigio «non misurato»", () => {
    const o = OVERLAYS.find((x) => x.id === "comuni-allerta");
    expect(o?.layerIds).toEqual([COMUNE_ALERT_LAYER_ID]);
    const classi = o?.classi ?? [];
    expect(classi).toHaveLength(6);
    expect(classi[2]?.label).toBe("Moderato (0,35–0,55)");
    expect(classi[5]).toEqual({ colore: COLORE_IGNOTO, label: "non misurato" });
  });

  it("si chiama «in allerta» solo con ALERT__LEVEL=comune", () => {
    const o = OVERLAYS.find((x) => x.id === "comuni-allerta");
    if (!o) throw new Error("manca il livello dei comuni");
    expect(testoOverlay(o, "it").label).toBe("Comuni sopra la soglia di riferimento (Limen, oggi)");
    expect(testoOverlay(o, "it", "cell").label).not.toMatch(/allerta/i);
    expect(testoOverlay(o, "it", "comune").label).toBe("Comuni in allerta (Limen, oggi)");
    expect(testoOverlay(o, "en", "cell").label).not.toMatch(/alert/i);
    expect(testoOverlay(o, "en", "comune").label).toBe("Municipalities in alert (Limen, today)");
    // La legenda delle classi, grigio compreso, non cambia col livello.
    expect(testoOverlay(o, "it", "comune").classi).toEqual(testoOverlay(o, "it", "cell").classi);
  });

  it("la legenda segue l'alert_level dell'ultima risposta", async () => {
    const map = { getSource: () => ({ setData: vi.fn() }) } as never;
    render(<OverlayControl attivi={new Set(["comuni-allerta"])} onToggle={() => undefined} />);
    expect(screen.getByText(/Comuni sopra la soglia di riferimento/)).toBeInTheDocument();
    expect(screen.queryByText(/Comuni in allerta/)).not.toBeInTheDocument();
    await act(async () => {
      await aggiornaComuneAllerte(map, "landslide", {
        getComuneAlerts: () =>
          Promise.resolve({
            hazard: "landslide",
            horizon_h: 0,
            alert_level: "comune",
            day: "2026-12-08",
            items: [base],
          }),
      });
    });
    expect(screen.getByText(/Comuni in allerta/)).toBeInTheDocument();
    expect(screen.getByText("non misurato")).toBeInTheDocument();
  });
});

describe("quando l'API delle allerte per comune non risponde", () => {
  function mappaFinta(): { setData: ReturnType<typeof vi.fn>; map: never } {
    const setData = vi.fn();
    const map = {
      getSource: (id: string) => (id === COMUNE_ALERT_SOURCE_ID ? { setData } : undefined),
    } as never;
    return { setData, map };
  }

  it("svuota la sorgente e la legenda dice «Dati per comune non disponibili»", async () => {
    const { setData, map } = mappaFinta();
    render(<OverlayControl attivi={new Set(["comuni-allerta"])} onToggle={() => undefined} />);
    expect(screen.queryByTestId("comuni-allerta-errore")).not.toBeInTheDocument();
    await act(async () => {
      await aggiornaComuneAllerte(map, "landslide", {
        getComuneAlerts: () => Promise.reject(new Error("503")),
      });
    });
    expect(setData).toHaveBeenCalledWith({ type: "FeatureCollection", features: [] });
    expect(screen.getByTestId("comuni-allerta-errore")).toHaveTextContent(
      "Dati per comune non disponibili",
    );
    // La legenda delle classi non si mostra: il livello non finge di avere dati.
    expect(screen.queryByText("non misurato")).not.toBeInTheDocument();
  });

  it("alla lettura successiva riuscita l'errore sparisce", async () => {
    const { setData, map } = mappaFinta();
    render(<OverlayControl attivi={new Set(["comuni-allerta"])} onToggle={() => undefined} />);
    await act(async () => {
      await aggiornaComuneAllerte(map, "landslide", {
        getComuneAlerts: () => Promise.reject(new Error("503")),
      });
    });
    await act(async () => {
      await aggiornaComuneAllerte(map, "landslide", {
        getComuneAlerts: () =>
          Promise.resolve({ hazard: "landslide", horizon_h: 0, day: "2026-12-08", items: [base] }),
      });
    });
    expect(screen.queryByTestId("comuni-allerta-errore")).not.toBeInTheDocument();
    expect(setData).toHaveBeenLastCalledWith(comuneAlertsGeoJson([base]));
  });
});
