// Il libro contestuale (#846): le formule restano legate allo YAML, i link
// alle sezioni che esistono, il «?» si usa da tastiera.

import { describe, expect, it } from "vitest";

import { ANCORE_PERCORSO, ComeLeggereCella } from "../components/ComeLeggereCella";
import { ConceptHint } from "../components/ConceptHint";
import { COMPONENTI, PercheQuestoNumero } from "../components/SpiegazioneCella";
import { GUIDA_MARKDOWN } from "../content/guida";
import { bookHref, componentConcept, CONCEPTS } from "../lib/knowledge";
import type { Concept, HazardFile } from "../lib/knowledge";
import { parseMarkdown, slugify } from "../lib/markdown";
import { fireEvent, render, screen } from "../test-utils";
import type { CellBreakdownResponse, HazardType } from "../types";

import cascadesYaml from "../../../src/limen/config/hazards/cascades.yaml?raw";
import floodYaml from "../../../src/limen/config/hazards/flood.yaml?raw";
import landslideYaml from "../../../src/limen/config/hazards/landslide.yaml?raw";
import wildfireYaml from "../../../src/limen/config/hazards/wildfire.yaml?raw";

const YAML: Record<HazardFile, string> = {
  landslide: landslideYaml,
  flood: floodYaml,
  wildfire: wildfireYaml,
  cascades: cascadesYaml,
};

const LIBRO = import.meta.glob<string>("../../../docs/book/*.md", {
  query: "?raw",
  import: "default",
  eager: true,
});

const TUTTI: [string, Concept][] = Object.entries(CONCEPTS);

/**
 * C'è la chiave `a.b.c` nello YAML? Basta l'indentazione: ogni segmento va
 * cercato dentro il blocco del precedente, cioè fra le righe più indentate
 * del suo genitore e prima della riga che torna al suo livello.
 */
function hasYamlKey(source: string, path: string): boolean {
  const righe = source.split("\n").filter((r) => r.trim() !== "" && !r.trimStart().startsWith("#"));
  let da = 0;
  let a = righe.length;
  let rientroPadre = -1;
  for (const segmento of path.split(".")) {
    let trovata = -1;
    let rientroFigli = -1;
    for (let i = da; i < a; i += 1) {
      const riga = righe[i]!;
      const rientro = riga.length - riga.trimStart().length;
      if (rientro <= rientroPadre) break;
      if (rientroFigli < 0) rientroFigli = rientro;
      if (rientro === rientroFigli && riga.trimStart().startsWith(`${segmento}:`)) {
        trovata = i;
        rientroPadre = rientro;
        break;
      }
    }
    if (trovata < 0) return false;
    da = trovata + 1;
    a = righe.length;
    for (let i = da; i < righe.length; i += 1) {
      const riga = righe[i]!;
      if (riga.length - riga.trimStart().length <= rientroPadre) {
        a = i;
        break;
      }
    }
  }
  return true;
}

/** L'ancora di un titolo come la genera Python-Markdown (`toc`), che Zensical usa. */
function slugLibro(titolo: string): string {
  return titolo
    .normalize("NFKD")
    .replace(/[^\x00-\x7f]/g, "")
    .replace(/[^\w\s-]/g, "")
    .trim()
    .toLowerCase()
    .replace(/[-\s]+/g, "-");
}

function ancoreLibro(capitolo: string): Set<string> {
  const testo = LIBRO[`../../../docs/book/${capitolo}.md`];
  if (testo === undefined) return new Set();
  const titoli = testo
    .split("\n")
    .filter((r) => /^#{1,6} /.test(r))
    .map((r) => slugLibro(r.replace(/^#+ /, "").replace(/\s*\{.*\}\s*$/, "")));
  return new Set(titoli);
}

const ANCORE_GUIDA = new Set(
  parseMarkdown(GUIDA_MARKDOWN).flatMap((b) =>
    b.kind === "heading" && b.level >= 2 ? [slugify(b.text)] : [],
  ),
);

describe("il lettore di chiavi YAML", () => {
  const esempio = "a:\n  b:\n    c: 1\n  d: 2\ne:\n  c: 3\n";

  it("trova una chiave annidata solo sotto il suo genitore", () => {
    expect(hasYamlKey("x:\n  y: 1\ny:\n  z: 2\n", "y.z")).toBe(true);
    expect(hasYamlKey(esempio, "a.b.c")).toBe(true);
    expect(hasYamlKey(esempio, "a.d")).toBe(true);
    expect(hasYamlKey(esempio, "e.c")).toBe(true);
    expect(hasYamlKey(esempio, "a.c")).toBe(false);
    expect(hasYamlKey(esempio, "e.b")).toBe(false);
  });

  it("dice che manca una chiave tolta dallo YAML vero", () => {
    expect(hasYamlKey(landslideYaml, "cancello_innesco.tetto")).toBe(true);
    const senza = landslideYaml.replace(/^ {2}tetto:.*$/m, "");
    expect(hasYamlKey(senza, "cancello_innesco.tetto")).toBe(false);
  });
});

describe("il registro dei concetti", () => {
  it.each(TUTTI)("%s: ogni chiave YAML della formula esiste", (_id, c) => {
    for (const k of c.yaml ?? []) {
      expect(hasYamlKey(YAML[k.file], k.path), `${k.file}.yaml › ${k.path}`).toBe(true);
    }
  });

  it.each(TUTTI)("%s: la sezione di «Come funziona» esiste", (_id, c) => {
    expect(ANCORE_GUIDA.has(c.guide), c.guide).toBe(true);
  });

  it.each(TUTTI)("%s: il capitolo e l'ancora del libro esistono", (_id, c) => {
    if (!c.book) return;
    expect(
      ancoreLibro(c.book.chapter).has(c.book.anchor),
      `${c.book.chapter}#${c.book.anchor}`,
    ).toBe(true);
  });

  it("le ancore del percorso esistono nella guida", () => {
    for (const a of ANCORE_PERCORSO) expect(ANCORE_GUIDA.has(a), a).toBe(true);
  });

  it("ogni componente della scheda ha la sua spiegazione", () => {
    for (const [hazard, voci] of Object.entries(COMPONENTI)) {
      for (const v of voci)
        expect(componentConcept(hazard, v.key), `${hazard}.${v.key}`).not.toBeNull();
    }
  });

  it("ogni pericolo ha la formula del punteggio", () => {
    for (const h of ["landslide", "flood", "wildfire"] as HazardType[]) {
      expect(CONCEPTS[`${h}.score`].formula).toBeDefined();
    }
  });

  it("le formule non scrivono pesi né soglie: i numeri stanno nello YAML", () => {
    for (const [id, c] of TUTTI) {
      for (const testo of Object.values(c.formula ?? {})) {
        expect(/\d[.,]\d/.test(testo), `${id}: ${testo}`).toBe(false);
      }
    }
  });

  it("il link al libro usa la base configurata", () => {
    expect(bookHref({ chapter: "04-i-motori", anchor: "x" }, "https://libro.example/")).toBe(
      "https://libro.example/04-i-motori/#x",
    );
  });
});

describe("il «?» accanto a un concetto", () => {
  it("si apre e si chiude da tastiera, e Esc riporta il fuoco sul bottone", () => {
    render(<ConceptHint id="wildfire.score" />);
    const bottone = screen.getByRole("button", {
      name: "Che cos'è: Punteggio incendio",
    });
    expect(bottone).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(bottone);
    expect(bottone).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/FWI_norm × \(w_base/)).toBeInTheDocument();
    expect(screen.getByText("config/hazards/wildfire.yaml")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Come funziona" })).toHaveAttribute(
      "href",
      "#/come-funziona/incendio-il-tempo-modulato-dal-terreno",
    );
    fireEvent.keyDown(screen.getByRole("note"), { key: "Escape" });
    expect(bottone).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(bottone).toHaveFocus();
  });

  it("in inglese dice che il libro è in italiano", () => {
    render(<ConceptHint id="unmeasured" />, { lingua: "en" });
    fireEvent.click(screen.getByRole("button", { name: "What is it: Not measured" }));
    expect(screen.getByRole("link", { name: "The book, chapter 4 (in Italian)" })).toHaveAttribute(
      "target",
      "_blank",
    );
  });
});

describe("come leggere una cella", () => {
  it("elenca i passi con i link alla guida", () => {
    render(<ComeLeggereCella hazard="flood" />);
    expect(screen.getByText("Come leggere una cella")).toBeInTheDocument();
    const link = screen.getAllByRole("link", { hidden: true });
    expect(link.map((l) => l.getAttribute("href"))).toContain(
      "#/come-funziona/allagamenti-il-posto-per-la-spinta-piu-forte",
    );
  });
});

describe("il «?» nella scheda della cella", () => {
  const ALLUVIONE: CellBreakdownResponse = {
    cell_id: "it-puglia|1|1",
    hazard_type: "flood",
    computed_at: "2026-12-07T10:00:00Z",
    score: 0.3,
    level: "Moderate",
    horizon: "72h",
    pipeline_version: "flood-v1.4.0",
    factors: { susceptibility: 0.8, pluvial: 0.1, fluvial: 0.4 },
    explanation: {},
    measured: true,
    contributions: null,
  };

  it("apre la spiegazione del componente in una riga larga quanto la tabella", () => {
    render(<PercheQuestoNumero data={ALLUVIONE} hazard="flood" />);
    expect(
      screen.getByRole("button", { name: "Che cos'è: Punteggio allagamento" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Che cos'è: Fiume" }));
    const nota = screen.getByRole("note");
    expect(nota.closest("td")).toHaveAttribute("colspan", "3");
    expect(nota).toHaveTextContent("Q / Q_riferimento");
  });
});
