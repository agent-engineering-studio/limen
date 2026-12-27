// Le rotte della SPA e i menu dei due prodotti (#1066). Ogni voce porta
// all'hash di sempre, quindi i link condivisi e lo stato della mappa nell'URL
// restano validi.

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

export type NavItemId =
  | "map"
  | "analysis"
  | "regions"
  | "layers"
  | "notifications"
  | "checks"
  | "atlas"
  | "workspace"
  | "laboratory"
  | "experiments"
  | "observatory"
  | "wiki"
  | "data"
  | "install"
  | "status";

export interface NavItem {
  id: NavItemId;
  href: string;
  /** Le pagine per cui la voce è quella attiva. */
  pages: readonly Page[];
}

/** Una voce del menu che ne apre altre. */
export interface NavGroup {
  id: NavItemId;
  items: readonly NavItem[];
}

export type NavEntry = NavItem | NavGroup;

/** Il menu del sito pubblico (#1066): tutto ciò che spiega, analizza e studia. */
export const MENU_PUBBLICO: readonly NavEntry[] = [
  { id: "map", href: "#/dashboard", pages: ["dashboard"] },
  {
    id: "analysis",
    items: [
      { id: "regions", href: "#/regioni", pages: ["regioni"] },
      { id: "layers", href: "#/livelli", pages: ["livelli"] },
      { id: "notifications", href: "#/notifiche", pages: ["notifiche"] },
      { id: "checks", href: "#/verifiche", pages: ["verifiche"] },
      { id: "atlas", href: "#/atlante", pages: ["atlante"] },
      { id: "workspace", href: "#/workspace", pages: ["workspace"] },
    ],
  },
  {
    id: "laboratory",
    items: [
      { id: "experiments", href: "#/lab", pages: ["lab", "labTechnical", "laboratorio"] },
      { id: "observatory", href: "#/osservatorio", pages: ["osservatorio"] },
    ],
  },
  {
    id: "wiki",
    href: "#/wiki",
    pages: ["wiki", "guida", "algoritmi", "collegamenti", "science", "shadow", "integrations", "sensori"],
  },
  { id: "data", href: "#/fonti", pages: ["fonti", "meteo"] },
  { id: "install", href: "#/installare", pages: ["installare", "installazione"] },
];

/** Il menu dell'installazione Docker; il link al sito pubblico lo aggiunge `AppNav`. */
export const MENU_INSTALLAZIONE: readonly NavEntry[] = [
  { id: "map", href: "#/dashboard", pages: ["dashboard", "regioni"] },
  { id: "status", href: "#/installazione", pages: ["installazione", "meteo", "sensori"] },
];

/** Le voci accese per `page`: quella in testata e, in un gruppo, la sua. */
export function vociAttive(menu: readonly NavEntry[], page: Page): NavItemId[] {
  for (const voce of menu) {
    if (!("items" in voce)) {
      if (voce.pages.includes(page)) return [voce.id];
      continue;
    }
    const dentro = voce.items.find((i) => i.pages.includes(page));
    if (dentro) return [voce.id, dentro.id];
  }
  return [];
}
