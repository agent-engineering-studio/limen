// Verifica della SPA nel browser (G0/G1/G5 dell'epica #848, residuo in #884):
// screenshot per viewport × tema, giro della tastiera, scansione axe-core e
// tempi di caricamento. Legge l'istanza che gira (default https://localhost,
// certificato autofirmato) e non scrive niente: solo GET, come chi guarda.
//
// Gira nel container di Playwright, una sola istanza, fuori da `npm test`:
//   docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
//     --add-host host.docker.internal:host-gateway \
//     -e LIMEN_UI_BASE=https://host.docker.internal \
//     -v "$PWD":/repo -w /repo/frontend/e2e \
//     mcr.microsoft.com/playwright:v1.49.0-noble node verifica-ui.mjs
//
// Variabili: LIMEN_UI_BASE, LIMEN_UI_IMG (cartella delle immagini),
// LIMEN_UI_RESULTS (cartella dei JSON), LIMEN_UI_WAIT_MS (attesa dopo `load`,
// la mappa continua a chiedere tile e `networkidle` non arriva mai),
// LIMEN_UI_SOLO (screenshot,tastiera,axe,tempi: le parti da eseguire),
// LIMEN_UI_ROTTE (gli id delle rotte da fotografare, per rifarne solo alcune).

import { mkdir, writeFile } from "node:fs/promises";
import { AxeBuilder } from "@axe-core/playwright";
import { chromium } from "playwright";

const BASE = (process.env.LIMEN_UI_BASE ?? "https://localhost").replace(/\/+$/, "");
const DIR_IMG = process.env.LIMEN_UI_IMG ?? "../../docs/images/ui-verifica-2026-12";
const DIR_JSON = process.env.LIMEN_UI_RESULTS ?? "risultati";
// 15 s: con 7 s atlante, laboratorio e salute delle sorgenti erano ancora
// «Caricamento…» sull'istanza di produzione (2026-12-11).
const ATTESA = Number(process.env.LIMEN_UI_WAIT_MS ?? 15000);
const ROTTE_SCELTE = process.env.LIMEN_UI_ROTTE ? new Set(process.env.LIMEN_UI_ROTTE.split(",")) : null;
const SOLO = new Set((process.env.LIMEN_UI_SOLO ?? "screenshot,tastiera,axe,tempi").split(","));

const VIEWPORT = {
  desktop: { width: 1440, height: 900 },
  tablet: { width: 768, height: 1024 },
  mobile: { width: 390, height: 844 },
};
const TEMI = ["dark", "light"];
const BARI = "072006";
const FISSATI = [BARI, "076063", "010025"];

// `dove`: tutti = ogni viewport e tema; desktop = solo 1440×900 nei due temi;
// scuro = solo desktop scuro (i livelli: lo sfondo chiaro non cambia il dato).
const ROTTE = [
  { id: "home", hash: "#/", dove: "desktop" },
  { id: "dashboard", hash: "#/dashboard", dove: "tutti" },
  // `soglia=0`: con «solo sopra soglia» una giornata calma non ha celle da cliccare.
  { id: "cella", hash: "#/dashboard?hazard=landslide&soglia=0&centro=15.8050,40.6400&z=10.00", clic: true, attesa: 20000, dove: "tutti" },
  { id: "confronto", hash: "#/dashboard?confronta=landslide%40now%7Cflood%40%2B24", dove: "desktop" },
  // Le tile dei livelli per cella arrivano in secondi (2-8 s l'una, misurate
  // il 2026-12-11): queste rotte aspettano di più.
  { id: "livello-rarita", hash: "#/dashboard?hazard=flood&livelli=rarita&centro=16.0000,40.6000&z=8.50", attesa: 30000, dove: "scuro" },
  { id: "livello-fondo-valle", hash: "#/dashboard?hazard=flood&livelli=fondo-valle&centro=16.0000,40.6000&z=9.00", attesa: 30000, dove: "scuro" },
  { id: "livello-copertura", hash: "#/dashboard?livelli=copertura&centro=16.0000,40.6000&z=9.00", attesa: 30000, dove: "scuro" },
  { id: "fonti", hash: "#/fonti", dove: "desktop" },
  { id: "lab", hash: "#/lab", dove: "tutti" },
  { id: "atlante", hash: "#/atlante", dove: "desktop" },
  { id: "meteo", hash: "#/meteo", dove: "desktop" },
  { id: "workspace", hash: "#/workspace", dove: "scuro" },
  { id: "dossier", hash: `#/workspace/dossier/${BARI}`, dove: "tutti" },
];
// Le stesse rotte in inglese, per il controllo IT/EN.
const ROTTE_EN = ["dashboard", "lab"];
const ROTTE_TEMPI = ["home", "dashboard", "fonti", "lab", "atlante", "meteo", "dossier"];
const GIRI_TEMPI = 3;
const TAB_MAX = 30;

function url(hash, lingua) {
  const sep = hash.includes("?") ? "&" : "?";
  return `${BASE}/${hash}${sep}lang=${lingua}`;
}

async function contesto(browser, { viewport, tema, lingua }) {
  const ctx = await browser.newContext({
    viewport,
    ignoreHTTPSErrors: true,
    locale: lingua === "en" ? "en-GB" : "it-IT",
    colorScheme: tema,
    deviceScaleFactor: 1,
    isMobile: viewport.width < 500,
    hasTouch: viewport.width < 800,
  });
  await ctx.addInitScript(
    ([t, l, pins]) => {
      try {
        window.localStorage.setItem("limen-tema", t);
        window.localStorage.setItem("limen.lingua", l);
        window.localStorage.setItem("limen.workspace", pins);
      } catch {
        /* storage bloccato: vale il default */
      }
    },
    [tema, lingua, FISSATI.join(",")],
  );
  return ctx;
}

async function apri(page, rotta, lingua) {
  const errori = [];
  page.on("console", (m) => {
    if (m.type() === "error") errori.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => errori.push(`pageerror: ${String(e).slice(0, 300)}`));
  const risposta = await page.goto(url(rotta.hash, lingua), { waitUntil: "load", timeout: 60_000 });
  await page.waitForTimeout(rotta.attesa ?? ATTESA);
  let clic = null;
  if (rotta.clic) clic = await clicCella(page);
  return { status: risposta?.status() ?? null, errori, clic };
}

// La scheda di una cella si apre cliccando la mappa: si clicca il centro
// della tela e si legge cosa è cambiato, senza presumere che ci sia una cella.
async function clicCella(page) {
  const tela = page.locator("canvas.maplibregl-canvas").first();
  if ((await tela.count()) === 0) return { esito: "nessuna mappa" };
  const box = await tela.boundingBox();
  if (!box) return { esito: "mappa senza riquadro" };
  const prima = await page.evaluate(() => document.body.innerText.length);
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await page.waitForTimeout(4000);
  const dopo = await page.evaluate(() => document.body.innerText.length);
  return { esito: "cliccata", testoPrima: prima, testoDopo: dopo, hash: await page.evaluate(() => location.hash) };
}

async function screenshot(browser, risultati) {
  await mkdir(DIR_IMG, { recursive: true });
  const giri = [];
  for (const [vp, viewport] of Object.entries(VIEWPORT)) {
    for (const tema of TEMI) {
      for (const rotta of ROTTE) {
        const ok =
          rotta.dove === "tutti" ||
          (rotta.dove === "desktop" && vp === "desktop") ||
          (rotta.dove === "scuro" && vp === "desktop" && tema === "dark");
        if (ok && (!ROTTE_SCELTE || ROTTE_SCELTE.has(rotta.id))) giri.push({ vp, viewport, tema, rotta, lingua: "it" });
      }
    }
  }
  for (const id of ROTTE_EN) {
    if (ROTTE_SCELTE && !ROTTE_SCELTE.has(id)) continue;
    const rotta = ROTTE.find((r) => r.id === id);
    giri.push({ vp: "desktop", viewport: VIEWPORT.desktop, tema: "dark", rotta, lingua: "en" });
  }
  for (const g of giri) {
    const nome = `${g.rotta.id}-${g.vp}-${g.tema === "dark" ? "scuro" : "chiaro"}${g.lingua === "en" ? "-en" : ""}.jpg`;
    const ctx = await contesto(browser, g);
    const page = await ctx.newPage();
    try {
      const esito = await apri(page, g.rotta, g.lingua);
      await page.screenshot({ path: `${DIR_IMG}/${nome}`, type: "jpeg", quality: 72 });
      const lang = await page.evaluate(() => document.documentElement.lang);
      const temaDom = await page.evaluate(() => document.documentElement.getAttribute("data-mantine-color-scheme"));
      risultati.push({ file: nome, rotta: g.rotta.hash, viewport: g.vp, tema: g.tema, lingua: g.lingua, lang, temaDom, ...esito });
      console.log(`screenshot ${nome}`);
    } catch (e) {
      risultati.push({ file: nome, rotta: g.rotta.hash, viewport: g.vp, tema: g.tema, errore: String(e).slice(0, 300) });
      console.log(`screenshot ${nome} FALLITO ${e}`);
    } finally {
      await ctx.close();
    }
  }
}

// Il giro con Tab: chi riceve il fuoco, con che nome, e se si vede.
async function tastiera(browser, risultati) {
  const casi = [
    { vp: "desktop", rotta: "dashboard" },
    { vp: "desktop", rotta: "lab" },
    { vp: "desktop", rotta: "fonti" },
    { vp: "desktop", rotta: "dossier" },
    { vp: "mobile", rotta: "dashboard" },
  ];
  for (const c of casi) {
    const rotta = ROTTE.find((r) => r.id === c.rotta);
    const ctx = await contesto(browser, { viewport: VIEWPORT[c.vp], tema: "dark", lingua: "it" });
    const page = await ctx.newPage();
    try {
      await apri(page, rotta, "it");
      // Niente clic prima del primo Tab: sposterebbe il punto di partenza del
      // fuoco oltre il link «Salta al contenuto», che è il primo della pagina.
      const passi = [];
      for (let i = 0; i < TAB_MAX; i++) {
        await page.keyboard.press("Tab");
        await page.waitForTimeout(120);
        passi.push(
          await page.evaluate(() => {
            const el = document.activeElement;
            if (!el || el === document.body) return { tag: "body" };
            const cs = getComputedStyle(el);
            const r = el.getBoundingClientRect();
            const nome = (
              el.getAttribute("aria-label") ||
              el.getAttribute("title") ||
              (el.textContent ?? "").trim() ||
              el.getAttribute("placeholder") ||
              ""
            )
              .replace(/\s+/g, " ")
              .slice(0, 60);
            const contorno = cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0;
            const ombra = cs.boxShadow !== "none";
            // Un campo può mostrare il fuoco sul contenitore (`:focus-within`).
            const g = el.parentElement ? getComputedStyle(el.parentElement) : null;
            const genitore = g
              ? `outline ${g.outlineStyle} ${g.outlineWidth}; shadow ${g.boxShadow === "none" ? "no" : "sì"}; bordo ${g.borderColor}`
              : null;
            return {
              genitore,
              tag: el.tagName.toLowerCase(),
              ruolo: el.getAttribute("role"),
              nome,
              focusVisible: el.matches(":focus-visible"),
              indicatore: contorno ? `outline ${cs.outlineWidth} ${cs.outlineStyle}` : ombra ? "box-shadow" : "nessuno",
              inVista: r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight,
            };
          }),
        );
      }
      // Il campo di ricerca non ha contorno proprio: si fotografa la testata
      // con il fuoco lì, per vedere se il contenitore lo mostra.
      if (c.rotta === "dashboard") {
        await page.keyboard.press("Escape");
        await page.locator("header input").first().focus();
        await page.screenshot({
          path: `${DIR_IMG}/fuoco-ricerca-${c.vp}-scuro.jpg`,
          type: "jpeg",
          quality: 80,
          clip: { x: 0, y: 0, width: VIEWPORT[c.vp].width, height: 110 },
        });
      }
      risultati.push({ viewport: c.vp, rotta: rotta.hash, passi });
      console.log(`tastiera ${c.vp} ${rotta.id}`);
    } catch (e) {
      risultati.push({ viewport: c.vp, rotta: rotta.hash, errore: String(e).slice(0, 300) });
    } finally {
      await ctx.close();
    }
  }
}

async function axe(browser, risultati) {
  const casi = [];
  for (const tema of TEMI) {
    for (const r of ROTTE) casi.push({ vp: "desktop", tema, rotta: r });
  }
  for (const id of ["dashboard", "lab", "dossier"]) casi.push({ vp: "mobile", tema: "dark", rotta: ROTTE.find((r) => r.id === id) });
  for (const c of casi) {
    const ctx = await contesto(browser, { viewport: VIEWPORT[c.vp], tema: c.tema, lingua: "it" });
    const page = await ctx.newPage();
    try {
      await apri(page, c.rotta, "it");
      const esito = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
        .analyze();
      risultati.push({
        viewport: c.vp,
        tema: c.tema,
        rotta: c.rotta.hash,
        id: c.rotta.id,
        violazioni: esito.violations.map((v) => ({
          regola: v.id,
          impatto: v.impact,
          aiuto: v.help,
          nodi: v.nodes.length,
          esempi: v.nodes.slice(0, 3).map((n) => ({ target: n.target.join(" "), sintesi: (n.failureSummary ?? "").slice(0, 240) })),
        })),
        incomplete: esito.incomplete.length,
        superate: esito.passes.length,
      });
      console.log(`axe ${c.vp} ${c.tema} ${c.rotta.id}: ${esito.violations.length} regole violate`);
    } catch (e) {
      risultati.push({ viewport: c.vp, tema: c.tema, rotta: c.rotta.hash, errore: String(e).slice(0, 300) });
    } finally {
      await ctx.close();
    }
  }
}

// Tempi a cache fredda (contesto nuovo a ogni giro), desktop scuro: Navigation
// Timing, LCP dal PerformanceObserver bufferizzato, byte trasferiti da CDP.
async function tempi(browser, risultati) {
  for (const id of ROTTE_TEMPI) {
    const rotta = ROTTE.find((r) => r.id === id);
    const giri = [];
    for (let i = 0; i < GIRI_TEMPI; i++) {
      const ctx = await contesto(browser, { viewport: VIEWPORT.desktop, tema: "dark", lingua: "it" });
      const page = await ctx.newPage();
      const cdp = await ctx.newCDPSession(page);
      await cdp.send("Network.enable");
      await cdp.send("Network.setCacheDisabled", { cacheDisabled: true });
      let byte = 0;
      let richieste = 0;
      cdp.on("Network.loadingFinished", (e) => {
        byte += e.encodedDataLength;
        richieste += 1;
      });
      try {
        await page.addInitScript(() => {
          window.__lcp = null;
          new PerformanceObserver((l) => {
            const e = l.getEntries().at(-1);
            if (e) window.__lcp = { t: e.startTime, el: e.element ? e.element.tagName.toLowerCase() : null, size: e.size };
          }).observe({ type: "largest-contentful-paint", buffered: true });
        });
        await page.goto(url(rotta.hash, "it"), { waitUntil: "load", timeout: 60_000 });
        await page.waitForTimeout(ATTESA);
        const misura = await page.evaluate(() => {
          const n = performance.getEntriesByType("navigation")[0];
          return {
            ttfb: n ? n.responseStart : null,
            dcl: n ? n.domContentLoadedEventEnd : null,
            load: n ? n.loadEventEnd : null,
            lcp: window.__lcp,
          };
        });
        giri.push({ ...misura, byte, richieste });
      } catch (e) {
        giri.push({ errore: String(e).slice(0, 300) });
      } finally {
        await ctx.close();
      }
    }
    risultati.push({ rotta: rotta.hash, id, attesaMs: ATTESA, giri });
    console.log(`tempi ${id}`);
  }
}

async function main() {
  await mkdir(DIR_JSON, { recursive: true });
  const browser = await chromium.launch();
  const meta = { base: BASE, quando: new Date().toISOString(), playwright: browser.version(), attesaMs: ATTESA };
  try {
    const parti = { screenshot, tastiera, axe, tempi };
    for (const [nome, fn] of Object.entries(parti)) {
      if (!SOLO.has(nome)) continue;
      const risultati = [];
      await fn(browser, risultati);
      await writeFile(`${DIR_JSON}/${nome}.json`, JSON.stringify({ meta, risultati }, null, 2));
    }
  } finally {
    await browser.close();
  }
}

await main();
