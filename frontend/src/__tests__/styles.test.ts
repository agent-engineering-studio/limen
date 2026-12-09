import { beforeAll, describe, expect, it } from "vitest";

// Letto dal disco: con `css: false` in vitest un import `?raw` di un CSS è
// vuoto. Niente @types/node nel progetto, quindi la firma è dichiarata qui.
type Fs = { readFileSync: (path: string, encoding: "utf8") => string };
let foglio = "";
beforeAll(async () => {
  const modulo = "node:fs";
  const fs = (await import(/* @vite-ignore */ modulo)) as Fs;
  // vitest gira dalla cartella `frontend/` (lì sta vitest.config.ts).
  foglio = fs.readFileSync("src/styles.css", "utf8");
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
