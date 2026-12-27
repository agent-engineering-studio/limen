import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dichiarazione locale invece di @types/node: `types` in tsconfig.json e'
// esplicito e non include i tipi di node, e vite.config.ts sta dentro
// `include`, quindi `tsc -b` non compilerebbe. Serve solo process.env.
declare const process: { env: Record<string, string | undefined> };

// Vite 5.4.12+ rifiuta le richieste con un Host che non riconosce (fix per
// il DNS rebinding). Dietro un reverse proxy l'Host e' il dominio pubblico,
// quindi senza questo elenco il dev server risponde "Blocked request. This
// host is not allowed." a ogni richiesta. Separati da virgola e presi
// dall'ambiente: il dominio non appartiene a un file versionato.
const allowedHosts = (process.env.VITE_ALLOWED_HOSTS ?? "")
  .split(",")
  .map((host) => host.trim())
  .filter(Boolean);

// Dietro un reverse proxy che non inoltra le WebSocket, il client HMR non
// riesce a connettersi, resta in "server connection lost" e **ricarica la
// pagina** a ogni tentativo riuscito: ogni ricaricamento annulla le richieste
// in volo, che nel browser compaiono come `cancelled` e non arrivano mai a
// popolare la pagina. Misurato su nginx 1.28: l'upgrade a WebSocket torna 200
// con l'HTML invece di 101.
//
// `VITE_HMR=off` spegne solo il canale di aggiornamento: il resto del dev
// server continua a funzionare. La soluzione giusta resta servire la build
// statica, ma questa evita che un'esposizione dietro proxy diventi
// inutilizzabile senza che si capisca perche'.
const hmrDisabled = (process.env.VITE_HMR ?? "").trim().toLowerCase() === "off";

// L'anteprima dei link condivisi, solo nella demo pubblicata: Open Graph vuole
// un indirizzo assoluto.
const DEMO = "https://agentengineering.it/limen/";
const anteprima = {
  name: "limen-anteprima-demo",
  transformIndexHtml: () =>
    Object.entries({
      "og:type": "website",
      "og:url": DEMO,
      "og:title": "Limen — frane, allagamenti e incendi",
      "og:description": "Mappa pubblica del rischio sul territorio italiano. Non è un'allerta ufficiale.",
      "og:image": `${DEMO}social-preview.png`,
    }).map(([property, content]) => ({
      tag: "meta",
      attrs: { property, content },
      injectTo: "head" as const,
    })),
};
const demo = ["1", "true", "yes", "on"].includes((process.env.VITE_DEMO ?? "").toLowerCase());

// I due prodotti (#1066): il sito pubblico legge le pagine da `pubbliche.tsx`.
const sitoPubblico = {
  name: "limen-sito-pubblico",
  enforce: "pre" as const,
  resolveId(this: { resolve: (id: string, da?: string) => unknown }, id: string, da?: string) {
    return id.endsWith("/pagine/prodotto") ? this.resolve(id.replace(/prodotto$/, "pubbliche"), da) : null;
  },
};

// Ciò che l'immagine Docker non deve contenere, nemmeno per un import
// indiretto: la build si ferma.
const SOLO_PUBBLICHE =
  /src\/(pagine\/pubbliche|content\/(algoritmi|guida|installare|integrazioni|partecipare|verifiche)|lib\/(collegamenti|fonti|lab-dashboard|lab-today|ricerca-wiki)\.|components\/(figure\/|lab\/|Simulatore\.|zen\/HomeZen|(Algoritmi|Collegamenti|EventsAtlas|Fonti|Guida|Installare|Integrations|Laboratorio|LayerCatalogue|Notifications|Osservatorio|Partecipa|Science|ShadowDiagnostics|Verifiche|Wiki|Workspace)Page))/;
const soloOperativa = {
  name: "limen-solo-operativa",
  generateBundle(_: unknown, bundle: Record<string, { modules?: Record<string, { renderedLength: number }> }>) {
    const estranei = Object.values(bundle)
      .flatMap((c) => Object.entries(c.modules ?? {}))
      .filter(([id, m]) => m.renderedLength > 0 && SOLO_PUBBLICHE.test(id))
      .map(([id]) => id.replace(/^.*\/src\//, "src/"));
    if (estranei.length > 0) {
      throw new Error(`pagine del sito pubblico nell'installazione: ${estranei.join(", ")}`);
    }
  },
};

export default defineConfig({
  plugins: [react(), ...(demo ? [anteprima, sitoPubblico] : [soloOperativa])],
  server: {
    port: 5173,
    host: true,
    // Omesso quando la variabile e' vuota, per non cambiare il
    // comportamento dello sviluppo in locale.
    ...(allowedHosts.length > 0 ? { allowedHosts } : {}),
    ...(hmrDisabled ? { hmr: false as const } : {}),
  },
  build: {
    outDir: "dist",
    sourcemap: true,
  },
});
