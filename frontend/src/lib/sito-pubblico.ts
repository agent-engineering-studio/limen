// Una rotta che l'installazione non ha si apre sul sito pubblico (#1066): i
// link vecchi e quelli dentro le schede restano validi.

import type { Pagine } from "../pagine/tipi";
import { config } from "./env";
import { pageFromHash } from "./navigation";

export const indirizzoPubblico = (hash = ""): string => `${config.publicSiteUrl}${hash}`;

/** L'indirizzo pubblico di `hash`, o `null` se la pagina è di questo prodotto. */
export function fuoriDaQui(pagine: Pagine, hash: string): string | null {
  const pagina = pageFromHash(hash);
  // `home` è anche ogni hash sconosciuto: qui vuol dire la mappa.
  if (pagina === "dashboard" || pagina === "home" || pagine[pagina]) return null;
  return indirizzoPubblico(hash);
}

/** Un clic che resterebbe nella SPA su una pagina che non c'è. */
export function linkFuori(pagine: Pagine, e: MouseEvent): string | null {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
    return null;
  }
  const hash = (e.target as Element | null)?.closest?.('a[href^="#/"]')?.getAttribute("href");
  return hash ? fuoriDaQui(pagine, hash) : null;
}
