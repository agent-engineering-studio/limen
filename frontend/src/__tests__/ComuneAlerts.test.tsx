import { render, screen, waitFor } from "../test-utils";
import { describe, expect, it } from "vitest";

import { ComuneAlertBadge } from "../components/ComuneAlertBadge";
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
};

describe("ComuneAlertBadge", () => {
  it("alert null: grigio con l'etichetta «non misurato», mai «nessuna allerta»", () => {
    render(<ComuneAlertBadge item={{ ...base, value: null, alert: null }} />);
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
    render(<ComuneAlertBadge item={base} />);
    await waitFor(() => expect(screen.getByText("In allerta")).toBeInTheDocument());
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "allerta");
    expect(screen.getByText(/Alto \(0,55–0,75\)/)).toBeInTheDocument();
    expect(screen.getByText(/valore 0,62, soglia 0,55/)).toBeInTheDocument();
  });

  it("alert false: «nessuna allerta», diverso dal grigio", () => {
    render(<ComuneAlertBadge item={{ ...base, value: 0.2, alert: false }} />);
    expect(screen.getByText("Nessuna allerta")).toBeInTheDocument();
    expect(screen.getByTestId("comune-alert-badge")).toHaveAttribute("data-stato", "calmo");
  });
});
