import { beforeAll, describe, expect, it } from "vitest";

import { RISK_TEXT_BY_LEVEL, RISK_TEXT_TOKEN } from "../lib/risk-colors";
import { VARIABILI_CSS } from "../lib/theme";

// Letto dal disco: con `css: false` in vitest un import `?raw` di un CSS è
// vuoto. Niente @types/node nel progetto, quindi la firma è dichiarata qui.
type Fs = { readFileSync: (path: string, encoding: "utf8") => string };
let foglio = "";
let main = "";
beforeAll(async () => {
  const modulo = "node:fs";
  const fs = (await import(/* @vite-ignore */ modulo)) as Fs;
  // vitest gira dalla cartella `frontend/` (lì sta vitest.config.ts).
  foglio = fs.readFileSync("src/styles.css", "utf8");
  main = fs.readFileSync("src/main.tsx", "utf8");
});

/** I corpi di tutte le regole il cui elenco di selettori contiene `selettore`,
 *  dentro o fuori da un @media, nell'ordine del foglio. */
function regole(selettore: string): string[] {
  const senzaCommenti = foglio.replace(/\/\*[\s\S]*?\*\//g, "");
  const corpi: string[] = [];
  for (const m of senzaCommenti.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selettori = (m[1] ?? "").split(",").map((s) => s.trim());
    if (selettori.includes(selettore)) corpi.push(m[2] ?? "");
  }
  return corpi;
}

/** Il valore di un token nel blocco del tema chiaro. */
function tokenChiaro(nome: string): string {
  const blocco = regole(':root[data-mantine-color-scheme="light"]').join("");
  const m = new RegExp(`${nome}:\\s*(#[0-9a-f]{6})`, "i").exec(blocco);
  if (!m?.[1]) throw new Error(`${nome} non trovato`);
  return m[1];
}

function luminanza(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrasto(a: string, b: string): number {
  const [l1, l2] = [luminanza(a), luminanza(b)].sort((x, y) => y - x) as [number, number];
  return (l1 + 0.05) / (l2 + 0.05);
}

// Verifica UI di dicembre 2026 (axe-core, WCAG 2.2 AA): i difetti che jsdom
// non sa disegnare si controllano sul foglio.
describe("accessibilità nel foglio e nel tema", () => {
  it("il testo «dimmed» del tema chiaro è --muted, sopra 4,5:1 su bianco e sui riquadri ambrati", () => {
    const vars = VARIABILI_CSS({} as Parameters<typeof VARIABILI_CSS>[0]);
    expect(vars.light["--mantine-color-dimmed"]).toBe("var(--muted)");
    expect(main).toContain("cssVariablesResolver={VARIABILI_CSS}");
    const muted = tokenChiaro("--muted");
    // #f6ede6 è il riquadro degli avvisi previsionali come lo misura axe.
    for (const fondo of ["#ffffff", tokenChiaro("--panel"), tokenChiaro("--accent-box"), "#f6ede6"]) {
      expect(contrasto(muted, fondo)).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("le cifre colorate per classe restano sopra 4,5:1 nel tema chiaro", () => {
    for (const [livello, token] of Object.entries(RISK_TEXT_TOKEN)) {
      expect(RISK_TEXT_BY_LEVEL[livello as keyof typeof RISK_TEXT_TOKEN]).toContain(`var(${token},`);
      const colore = tokenChiaro(token);
      for (const fondo of ["#ffffff", tokenChiaro("--panel"), tokenChiaro("--panel-raised"), tokenChiaro("--bg")]) {
        expect(contrasto(colore, fondo)).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("il campo di ricerca mostra il fuoco", () => {
    const campo = regole(".header-cerca input").join("");
    expect(campo).not.toMatch(/(^|[;\s])border-color:/);
    expect(regole(".header-cerca input:focus-visible").join("")).toMatch(/outline:\s*2px solid/);
  });

  it("il segmented control mostra il fuoco sull'etichetta", () => {
    expect(
      regole(".mantine-SegmentedControl-input:focus-visible + .mantine-SegmentedControl-label").join(""),
    ).toMatch(/outline:\s*2px solid var\(--accent\)/);
  });

  it("le tabelle che scorrono e l'iframe del widget mostrano il fuoco", () => {
    expect(regole(".salute-tabella:focus-visible").join("")).toMatch(/outline:/);
    expect(regole("#bmc-iframe:focus-visible").join("")).toMatch(/outline:/);
    expect(regole('#bmc-iframe[style*="opacity: 0"]').join("")).toMatch(/visibility:\s*hidden/);
  });

  it("i bersagli piccoli arrivano a 24×24 px", () => {
    const attrib = regole(".maplibregl-ctrl-attrib-button").join("");
    expect(attrib).toMatch(/min-width:\s*24px/);
    expect(attrib).toMatch(/min-height:\s*24px/);
    const aiuto = regole(".timeline-aiuto").join("");
    expect(aiuto).toMatch(/width:\s*24px/);
    expect(regole(".timeline-play").join("")).toMatch(/flex:\s*none/);
  });

  it("legenda e timeline salgono sopra le attribuzioni, l'avviso sotto la pila", () => {
    expect(regole(".map-pila-basso").join("")).toContain("var(--map-attrib-h");
    expect(regole(".map-pila-basso > .timeline").join("")).toContain("var(--map-fondo)");
    expect(regole(".map-area").join("")).toMatch(/--map-fondo:[^;]*var\(--map-attrib-h/);
    expect(regole(".map-banner").join("")).toContain("var(--ispettore-top");
    expect(regole(".confronto-lato:last-child .confronto-testa").join("")).toContain("var(--ispettore-top)");
  });

  it("la ricerca cede spazio prima che la testata esca dallo schermo", () => {
    expect(regole(".app-header > .cerca-comune").join("")).toMatch(/flex:\s*0 1/);
    expect(regole(".app-header > *").join("")).toMatch(/flex-shrink:\s*0/);
  });

  it("i select dell'atlante seguono il tema", () => {
    const select = regole(".atl-controlli select").join("");
    expect(select).toContain("var(--panel-raised)");
    expect(select).toContain("var(--ink)");
  });
});

// Un `@media print {` rimasto aperto (#847) ha portato dentro la stampa tutte
// le regole scritte dopo: la dashboard `#/lab` e il catalogo dei livelli
// uscivano senza stile, e né il build né lint se ne accorgevano.
describe("styles.css", () => {
  it("chiude ogni graffa che apre", () => {
    const senzaCommenti = foglio.replace(/\/\*[\s\S]*?\*\//g, "");
    let profondita = 0;
    let minima = 0;
    for (const c of senzaCommenti) {
      if (c === "{") profondita += 1;
      if (c === "}") profondita -= 1;
      minima = Math.min(minima, profondita);
    }
    expect(foglio.length).toBeGreaterThan(1000);
    expect(minima).toBe(0);
    expect(profondita).toBe(0);
  });

  it("le regole della dashboard #/lab stanno fuori da ogni @media", () => {
    const senzaCommenti = foglio.replace(/\/\*[\s\S]*?\*\//g, "");
    const i = senzaCommenti.indexOf(".lab-page {");
    expect(i).toBeGreaterThan(0);
    const prima = senzaCommenti.slice(0, i);
    const aperte = (prima.match(/{/g) ?? []).length - (prima.match(/}/g) ?? []).length;
    expect(aperte).toBe(0);
  });
});
