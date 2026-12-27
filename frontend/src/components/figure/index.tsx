// I componenti che il Markdown della guida incorpora.

import { Suspense, lazy } from "react";
import type { ComponentType } from "react";

import type { Componenti } from "../DocPage";
import Simulatore from "../Simulatore";

// Le figure pesano: si scaricano solo quando la pagina le incontra.
const pigra = (importa: () => Promise<{ default: ComponentType }>): ComponentType => {
  const Figura = lazy(importa);
  return () => (
    <Suspense fallback={null}>
      <Figura />
    </Suspense>
  );
};

export const COMPONENTI_GUIDA: Componenti = {
  simulatore: Simulatore,
  "figura-alluvione": pigra(() => import("./alluvione")),
  "figura-frane": pigra(() => import("./frane")),
  "figura-non-misurato": pigra(() => import("./non-misurato")),
};
