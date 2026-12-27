import { useCallback, useEffect, useMemo, useState } from "react";

import type { SatelliteImagesResponse, SatelliteKind, SatelliteMoment, SatelliteSet } from "../types";
import { ApiClientError, defaultApiClient } from "./api-client";
import { angoliDi, immagineDi, primaImmagine, urlImmagine, type Angoli } from "./satellite";

const ILLEGGIBILE: SatelliteImagesResponse = { available: false, sets: [] };

export interface SceltaFoto {
  id: string;
  kind: SatelliteKind;
  moment: SatelliteMoment;
}

export interface FotoSatellite {
  /** Null finché non c'è risposta, e dove la funzione non c'è (404). */
  dati: SatelliteImagesResponse | null;
  scelta: SceltaFoto | null;
  insieme: SatelliteSet | null;
  /** Ciò che la mappa disegna. */
  foto: { url: string; coordinates: Angoli } | null;
  rotta: boolean;
  scegli: (set: SatelliteSet) => void;
  mostra: (kind: SatelliteKind, moment: SatelliteMoment) => void;
  togli: () => void;
  segnalaRotta: (url: string) => void;
}

export function useFotoSatellite(): FotoSatellite {
  const [dati, setDati] = useState<SatelliteImagesResponse | null>(null);
  const [scelta, setScelta] = useState<SceltaFoto | null>(null);
  const [urlRotto, setUrlRotto] = useState<string | null>(null);

  useEffect(() => {
    const controllo = new AbortController();
    defaultApiClient.getSatelliteImages(controllo.signal).then(
      (r) => {
        if (!controllo.signal.aborted) setDati(Array.isArray(r?.sets) ? r : ILLEGGIBILE);
      },
      (errore: unknown) => {
        if (controllo.signal.aborted) return;
        // 404: un'installazione o una fotografia senza questa funzione.
        setDati(errore instanceof ApiClientError && errore.status === 404 ? null : ILLEGGIBILE);
      },
    );
    return () => controllo.abort();
  }, []);

  const insieme = dati?.sets.find((s) => s.id === scelta?.id) ?? null;
  const file = insieme && scelta ? immagineDi(insieme, scelta.kind, scelta.moment)?.file : null;
  const url = insieme && file ? urlImmagine(insieme.id, file) : null;
  const rotta = url !== null && url === urlRotto;
  const foto = useMemo(
    () => (url && !rotta && insieme ? { url, coordinates: angoliDi(insieme.bounds) } : null),
    [url, rotta, insieme],
  );

  const scegli = useCallback((set: SatelliteSet) => {
    const prima = primaImmagine(set);
    setUrlRotto(null);
    setScelta({ id: set.id, kind: prima?.kind ?? "optical", moment: prima?.moment ?? "after" });
  }, []);
  const mostra = useCallback((kind: SatelliteKind, moment: SatelliteMoment) => {
    setUrlRotto(null);
    setScelta((s) => s && { ...s, kind, moment });
  }, []);
  const togli = useCallback(() => setScelta(null), []);

  return { dati, scelta, insieme, foto, rotta, scegli, mostra, togli, segnalaRotta: setUrlRotto };
}
