// La ricerca della wiki: tutta nel browser, su guide e fonti.

import { describe, expect, it } from "vitest";

import { pageFromHash } from "../lib/navigation";
import { cerca } from "../lib/ricerca-wiki";

describe("ricerca nella wiki", () => {
  it("trova con e senza accenti e maiuscole", () => {
    const con = cerca("Suscettibilità", "it");
    expect(con.length).toBeGreaterThan(0);
    expect(cerca("SUSCETTIBILITA", "it")).toEqual(con);
  });

  it("cerca nella lingua attiva", () => {
    expect(cerca("rainfall", "en").length).toBeGreaterThan(0);
    expect(cerca("pioggia", "en")).not.toEqual(cerca("pioggia", "it"));
  });

  it("non inventa risultati e chiede almeno due lettere", () => {
    expect(cerca("zzzqqq", "it")).toEqual([]);
    expect(cerca("a", "it")).toEqual([]);
    expect(cerca("  ", "it")).toEqual([]);
  });

  it("dà al massimo 20 risultati, i titoli prima del testo", () => {
    expect(cerca("di", "it")).toHaveLength(20);
    const [primo] = cerca("glossario", "it");
    expect(primo?.titolo).toBe("Glossario");
    expect(primo?.href).toBe("#/come-funziona/glossario");
  });

  it("usa le ancore italiane anche in inglese", () => {
    expect(cerca("glossary", "en")[0]?.href).toBe("#/come-funziona/glossario");
  });

  it("dà a ogni risultato un indirizzo riconosciuto e un estratto senza markdown", () => {
    for (const lingua of ["it", "en"] as const) {
      for (const termine of ["ispra", "api", "rain", "limen", "claude"]) {
        for (const r of cerca(termine, lingua)) {
          expect(pageFromHash(r.href), r.href).not.toBe("home");
          expect(r.estratto).not.toMatch(/\]\(|\*\*|<!--|`/);
        }
      }
    }
  });
});
