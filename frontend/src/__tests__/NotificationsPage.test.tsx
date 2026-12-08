// «Notifiche» (#838): il bot attivo spiega l'iscrizione, quello spento i passi
// per chi installa, e un errore non dichiara mai il bot attivo.

import { afterEach, describe, expect, it, vi } from "vitest";

import NotificationsPage from "../components/NotificationsPage";
import { defaultApiClient } from "../lib/api-client";
import { modeOfPage, pageFromHash } from "../lib/navigation";
import { render, screen, waitFor } from "../test-utils";
import type { TelegramNotificationsResponse } from "../types";

function risposta(extra: Partial<TelegramNotificationsResponse>): TelegramNotificationsResponse {
  return {
    configured: true,
    bot_username: "limen_allerte_bot",
    bot_url: "https://t.me/limen_allerte_bot",
    max_municipalities: 10,
    commands: [
      {
        command: "/comune",
        usage: "/comune <nome>",
        description_it: "Iscrive al comune.",
        description_en: "Subscribes to a municipality.",
      },
      {
        command: "/stop",
        usage: "/stop",
        description_it: "Cancella la chat.",
        description_en: "Deletes the chat.",
      },
    ],
    messages: [
      { kind: "alert", command: null, description_it: "Le allerte.", description_en: "Alerts." },
      {
        kind: "forecast",
        command: "/previsioni",
        description_it: "Le previsioni.",
        description_en: "Forecasts.",
      },
    ],
    ...extra,
  };
}

afterEach(() => vi.restoreAllMocks());

describe("NotificationsPage", () => {
  it("ha la sua rotta nel menu del monitoraggio", () => {
    expect(pageFromHash("#/notifiche")).toBe("notifiche");
    expect(modeOfPage("notifiche")).toBe("monitoring");
  });

  it("con il bot attivo dà il link, i comandi e la privacy", async () => {
    vi.spyOn(defaultApiClient, "getTelegramNotifications").mockResolvedValue(risposta({}));
    render(<NotificationsPage />);
    const link = await screen.findByRole("link", { name: /@limen_allerte_bot/ });
    expect(link).toHaveAttribute("href", "https://t.me/limen_allerte_bot");
    expect(screen.getByText("Notifiche Telegram attive")).toBeInTheDocument();
    expect(screen.getByText("/comune <nome>")).toBeInTheDocument();
    expect(screen.getByText(/Le previsioni\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Dati personali" })).toHaveAttribute(
      "href",
      "#/privacy",
    );
    expect(screen.queryByText(/non ancora attive/)).not.toBeInTheDocument();
  });

  it("in inglese usa le descrizioni inglesi", async () => {
    vi.spyOn(defaultApiClient, "getTelegramNotifications").mockResolvedValue(risposta({}));
    render(<NotificationsPage />, { lingua: "en" });
    expect(await screen.findByText(/Subscribes to a municipality\./)).toBeInTheDocument();
  });

  it("senza bot dice che non è attivo e dà i passi per crearlo", async () => {
    vi.spyOn(defaultApiClient, "getTelegramNotifications").mockResolvedValue(
      risposta({ configured: false, bot_username: null, bot_url: null }),
    );
    render(<NotificationsPage />);
    expect(
      await screen.findByText("Notifiche Telegram non ancora attive su questa installazione"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "@BotFather" })).toBeInTheDocument();
    expect(screen.getByText(/NOTIFICATIONS__TELEGRAM__SUBSCRIPTIONS__ENABLED=true/)).toBeInTheDocument();
    expect(screen.getByText(/docker compose up -d --no-deps api core/)).toBeInTheDocument();
    expect(screen.queryByText("Notifiche Telegram attive")).not.toBeInTheDocument();
  });

  it("se la lettura fallisce non dichiara il bot attivo", async () => {
    vi.spyOn(defaultApiClient, "getTelegramNotifications").mockRejectedValue(new Error("rete"));
    render(<NotificationsPage />);
    await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
    expect(screen.getByText(/Non riesco a sapere/)).toBeInTheDocument();
    expect(screen.queryByText("Notifiche Telegram attive")).not.toBeInTheDocument();
    expect(screen.queryByText(/non ancora attive/)).not.toBeInTheDocument();
  });
});
