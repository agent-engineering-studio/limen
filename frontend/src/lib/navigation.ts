// Le rotte della SPA e le tre modalità della testata (#840).
//
// Le modalità — Monitoraggio, Analisi, Ricerca — sono un modo di raggruppare
// le rotte che esistono già, non tre applicazioni: ogni voce porta all'hash
// di sempre, quindi i link condivisi e lo stato della mappa nell'URL restano
// validi.

import { rottaMappa } from "./map-state";

export type Page =
  | "home"
  | "dashboard"
  | "guida"
  | "wiki"
  | "algoritmi"
  | "collegamenti"
  | "installare"
  | "regioni"
  | "science"
  | "shadow"
  | "integrations"
  | "sensori"
  | "privacy"
  | "partecipare"
  | "fonti"
  | "meteo"
  | "installazione"
  | "lab"
  | "labTechnical"
  | "laboratorio"
  | "verifiche"
  | "atlante"
  | "workspace"
  | "livelli"
  | "osservatorio"
  | "notifiche";

export function pageFromHash(hash: string = window.location.hash): Page {
  // La guida ha una sotto-rotta per sezione, quindi il confronto esatto non
  // basta. La vecchia documentazione in sei pagine è confluita nella guida:
  // i suoi link condivisi aprono quella.
  // La query dopo la rotta (`#/dashboard?cella=…`) non cambia la pagina.
  const rotta = hash.split("?")[0] ?? "";
  if (rotta.startsWith("#/come-funziona") || rotta.startsWith("#/documentazione")) {
    return "guida";
  }
  if (rotta.startsWith("#/wiki")) return "wiki";
  if (rotta.startsWith("#/algoritmi")) return "algoritmi";
  if (rotta.startsWith("#/collegamenti")) return "collegamenti";
  if (rotta.startsWith("#/regioni")) return "regioni";
  if (rotta.startsWith("#/verifiche")) return "verifiche";
  if (rotta.startsWith("#/atlante")) return "atlante";
  if (rotta.startsWith("#/workspace")) return "workspace";
  if (rotta.startsWith("#/livelli")) return "livelli";
  // `#/lab` è la dashboard del laboratorio e dell'AI; `#/laboratorio` da solo
  // ci rimanda (`redirectOf`), le sue schede di dettaglio restano dove sono.
  // `#/lab` si apre sulla vista «Oggi» (#993); la dashboard tecnica è a parte.
  if (rotta === "#/lab/tecnico") return "labTechnical";
  if (rotta === "#/lab" || rotta === "#/laboratorio" || rotta === "#/laboratorio/") return "lab";
  if (rotta.startsWith("#/laboratorio")) return "laboratorio";
  if (rotta.startsWith("#/osservatorio")) return "osservatorio";
  if (rotta.startsWith("#/integrazioni")) return "integrations";
  if (rotta.startsWith("#/sensori")) return "sensori";
  if (rotta.startsWith("#/fonti")) return "fonti";
  if (rotta.startsWith("#/meteo")) return "meteo";
  if (rotta.startsWith("#/notifiche")) return "notifiche";
  // Fuori dal menu: la linkano il piè di pagina e i moduli che chiedono dati.
  if (rotta.startsWith("#/privacy")) return "privacy";
  if (rotta.startsWith("#/partecipare")) return "partecipare";
  // Fuori dal menu: ci si arriva dal link che stampa lo script d'installazione.
  if (rotta.startsWith("#/installazione")) return "installazione";
  if (rotta.startsWith("#/installare")) return "installare";
  // `#/italia` è un vecchio deep-link: il quadro nazionale vive in dashboard.
  if (rottaMappa(rotta)) return "dashboard";
  switch (rotta) {
    case "#/modello":
      return "science";
    case "#/diagnostica-ml":
      return "shadow";
    // Un hash sconosciuto — compresi i vecchi #/accedi, #/registrati,
    // #/verifica e #/admin — va sulla home: la mappa è pubblica e non c'è
    // più niente dietro cui mettere una porta.
    default:
      return "home";
  }
}

/** L'hash canonico di un vecchio indirizzo, o `null` se è già quello giusto. */
export function redirectOf(hash: string = window.location.hash): string | null {
  const [rotta, query] = hash.split("?");
  if (rotta === "#/laboratorio" || rotta === "#/laboratorio/") {
    return query ? `#/lab?${query}` : "#/lab";
  }
  return null;
}

export type NavMode = "monitoring" | "analysis" | "research";

export type NavItemId =
  | "map"
  | "regions"
  | "layers"
  | "notifications"
  | "checks"
  | "atlas"
  | "workspace"
  | "laboratory"
  | "observatory"
  | "guide"
  | "integrations"
  | "sensors"
  | "sources"
  | "weather";

export interface NavItem {
  id: NavItemId;
  href: string;
  /** Le pagine per cui la voce è quella attiva. */
  pages: readonly Page[];
}

export interface NavGroup {
  mode: NavMode;
  items: readonly NavItem[];
}

export const NAV_GROUPS: readonly NavGroup[] = [
  {
    mode: "monitoring",
    items: [
      { id: "map", href: "#/dashboard", pages: ["dashboard"] },
      { id: "laboratory", href: "#/lab", pages: ["lab", "labTechnical", "laboratorio"] },
      { id: "regions", href: "#/regioni", pages: ["regioni"] },
      { id: "layers", href: "#/livelli", pages: ["livelli"] },
      { id: "notifications", href: "#/notifiche", pages: ["notifiche"] },
    ],
  },
  {
    mode: "analysis",
    items: [
      { id: "checks", href: "#/verifiche", pages: ["verifiche"] },
      { id: "atlas", href: "#/atlante", pages: ["atlante"] },
      { id: "workspace", href: "#/workspace", pages: ["workspace"] },
    ],
  },
  {
    mode: "research",
    items: [
      { id: "observatory", href: "#/osservatorio", pages: ["osservatorio"] },
      { id: "guide", href: "#/come-funziona", pages: ["guida", "wiki", "algoritmi", "collegamenti", "installare", "science", "shadow"] },
      { id: "integrations", href: "#/integrazioni", pages: ["integrations"] },
      { id: "sensors", href: "#/sensori", pages: ["sensori"] },
      { id: "sources", href: "#/fonti", pages: ["fonti"] },
      { id: "weather", href: "#/meteo", pages: ["meteo"] },
    ],
  },
];

/** La modalità della pagina, o `null` per quelle fuori dal menu (home,
 *  privacy, installazione…). */
export function modeOfPage(page: Page): NavMode | null {
  for (const g of NAV_GROUPS) {
    if (g.items.some((i) => i.pages.includes(page))) return g.mode;
  }
  return null;
}

export function itemOfPage(page: Page): NavItem | null {
  for (const g of NAV_GROUPS) {
    const item = g.items.find((i) => i.pages.includes(page));
    if (item) return item;
  }
  return null;
}
