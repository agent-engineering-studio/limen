// «Copia link» su ogni sezione delle pagine di documentazione.

import { afterEach, describe, expect, it, vi } from "vitest";

import DocPage from "../components/DocPage";
import { fireEvent, render, screen } from "../test-utils";

const IT = "# Titolo\n\n## Prima parte\n\nTesto.\n\n### Un dettaglio\n\nAltro.";
const EN = "# Title\n\n## First part\n\nText.\n\n### A detail\n\nMore.";

const pagina = (lingua: "it" | "en" = "it") =>
  render(
    <DocPage
      markdown={{ it: IT, en: EN }}
      file={{ it: "a.md", en: "a.en.md" }}
      route="#/prova"
      indice="Indice"
      dopoTitolo={(a) => (a === "prima-parte" ? <p>dopo</p> : null)}
    />,
    { lingua },
  );

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

describe("copia il link a una sezione", () => {
  it("il pulsante sta accanto a h2 e h3, fuori dal loro nome", () => {
    pagina();
    const h2 = screen.getByRole("heading", { level: 2 });
    const h3 = screen.getByRole("heading", { level: 3 });
    expect(h2).toHaveAccessibleName("Prima parte");
    expect(h2.id).toBe("guida-prima-parte");
    expect(h3.id).toBe("guida-un-dettaglio");
    for (const nome of ["Prima parte", "Un dettaglio"]) {
      const b = screen.getByRole("button", { name: `Copia il link a «${nome}»` });
      expect(b.closest("h2, h3")).toBeNull();
    }
    expect(screen.getAllByRole("button")).toHaveLength(2);
    expect(screen.getByText("dopo")).toBeInTheDocument();
  });

  it("copia l'indirizzo con l'ancora italiana, anche in inglese", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    pagina("en");
    fireEvent.click(screen.getByRole("button", { name: 'Copy the link to "A detail"' }));
    const { origin, pathname, search } = window.location;
    expect(writeText).toHaveBeenCalledWith(`${origin}${pathname}${search}#/prova/un-dettaglio`);
    expect(await screen.findByText("Link copied")).toBeInTheDocument();
  });

  it("senza clipboard il link finisce nella barra", async () => {
    vi.stubGlobal("navigator", { ...navigator, clipboard: undefined });
    pagina();
    fireEvent.click(screen.getByRole("button", { name: "Copia il link a «Prima parte»" }));
    expect(await screen.findByText("Copia l'indirizzo dalla barra del browser")).toBeInTheDocument();
    expect(window.location.hash).toBe("#/prova/prima-parte");
  });
});
