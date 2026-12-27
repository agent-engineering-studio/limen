import type { JSX } from "react";

import type { Page } from "../lib/navigation";
import type { ComuneRisk } from "../types";

/** Le pagine di un prodotto, oltre alla mappa. */
export type Pagine = Partial<Record<Page, () => JSX.Element | null>>;

/** Ciò che si può fare con un comune aperto nella lista. */
export type AzioniComune = (props: { comune: ComuneRisk }) => JSX.Element | null;
