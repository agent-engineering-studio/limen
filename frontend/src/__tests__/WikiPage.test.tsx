// L'indice della wiki: domande, percorsi, ricerca. Nessuna chiamata all'API.

import { act } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import WikiPage from "../components/WikiPage";
import {
  GUIDA_MARKDOWN,
} from "../content/guida";
import { INSTALLARE_MARKDOWN } from "../content/installare";
import { INTEGRAZIONI_MARKDOWN } from "../content/integrazioni";
import { PARTECIPARE_MARKDOWN } from "../content/partecipare";
import { parseMarkdown, slugify } from "../lib/markdown";
import { pageFromHash } from "../lib/navigation";
import { fireEvent, render, screen } from "../test-utils";

const SEZIONI: Record<string, string> = {
  "#/come-funziona": GUIDA_MARKDOWN,
  "#/installare": INSTALLARE_MARKDOWN,
  "#/integrazioni": INTEGRAZIONI_MARKDOWN,
  "#/partecipare": PARTECIPARE_MARKDOWN,
};

afterEach(() => {
  window.location.hash = "";
  vi.restoreAllMocks();
});

describe("la wiki", () => {
  it("ha sette domande, tre percorsi e l'avvertenza, senza chiamare l'API", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<WikiPage />);
    for (const domanda of [
      "Cos'è Limen",
      "Come calcola il rischio",
      "Con quali dati e come ottenerli",
      "Come si collegano",
      "Quanto ci azzecca",
      "Come si installa e si gestisce",
      "Come si usa da un programma o da Claude",
    ]) {
      expect(screen.getByRole("heading", { level: 2, name: domanda })).toBeInTheDocument();
    }
    for (const percorso of ["Cittadino", "Tecnico comunale", "Sviluppatore"]) {
      expect(screen.getByRole("heading", { name: percorso })).toBeInTheDocument();
    }
    expect(document.body).toHaveTextContent("non è un'allerta ufficiale");
    expect(screen.getByRole("link", { name: /Il libro/ })).toHaveAttribute(
      "href",
      expect.stringMatching(/^https:/),
    );
    expect(screen.getByRole("link", { name: "Tutta la documentazione" })).toHaveAttribute(
      "href",
      "https://github.com/agent-engineering-studio/limen/tree/main/docs#readme",
    );
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("ha da 2 a 5 link per domanda, tutti verso rotte e sezioni vere", () => {
    render(<WikiPage />);
    for (const sezione of document.querySelectorAll("section[data-domanda]")) {
      const n = sezione.querySelectorAll("a").length;
      expect(n).toBeGreaterThanOrEqual(2);
      expect(n).toBeLessThanOrEqual(5);
    }
    for (const a of document.querySelectorAll<HTMLAnchorElement>('a[href^="#"]')) {
      const href = a.getAttribute("href")!;
      expect(pageFromHash(href), href).not.toBe("home");
      const [, pagina, ancora] = /^(#\/[^/?]+)\/([^?]+)$/.exec(href) ?? [];
      if (!pagina || !ancora) continue;
      const ancore = parseMarkdown(SEZIONI[pagina]!).flatMap((b) =>
        b.kind === "heading" ? [slugify(b.text)] : [],
      );
      expect(ancore, href).toContain(ancora);
    }
  });

  it("riapre la ricerca da #/wiki?q=, annuncia i risultati e riscrive l'indirizzo", () => {
    window.location.hash = "#/wiki?q=pioggia";
    render(<WikiPage />);
    const campo = screen.getByRole("searchbox");
    expect(campo).toHaveValue("pioggia");
    expect(screen.getByRole("status")).toHaveTextContent("20 risultati");
    fireEvent.change(campo, { target: { value: "zzzqqq" } });
    expect(screen.getByRole("status")).toHaveTextContent("Nessun risultato");
    expect(window.location.hash).toBe("#/wiki?q=zzzqqq");
    fireEvent.change(campo, { target: { value: "" } });
    expect(window.location.hash).toBe("#/wiki");
    act(() => {
      window.location.hash = "#/wiki?q=glossario";
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    expect(campo).toHaveValue("glossario");
  });

  it("parla inglese", () => {
    render(<WikiPage />, { lingua: "en" });
    expect(screen.getByRole("heading", { name: "What Limen is" })).toBeInTheDocument();
    expect(document.body).toHaveTextContent("not an official warning");
  });
});
