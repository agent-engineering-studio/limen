import { useEffect, useState } from "react";
import type { JSX } from "react";
import { Anchor, Skeleton, Stack, Text } from "@mantine/core";

import { defaultApiClient } from "../lib/api-client";
import { config } from "../lib/env";
import { testi, useTesti } from "../lib/i18n";
import type {
  EdificiSensibiliCaricati,
  EdificiSensibiliResponse,
  HazardType,
  TipoEdificio,
} from "../types";

// Scuole, ospedali e caserme nelle celle a rischio del comune (#1127).
//
// Accanto al punteggio, che non ne dipende. Tre silenzi diversi restano
// diversi: dato non caricato, nessun edificio in classe alta, cella non
// misurata. Il terzo non è una buona notizia e si conta a parte.

const TIPI: readonly TipoEdificio[] = ["school", "hospital", "fire_station"];
const ALTE: ReadonlySet<string> = new Set(["High", "VeryHigh"]);

export interface ConteggioEdifici {
  alte: Record<TipoEdificio, number>;
  nonMisurati: number;
}

/** Pure: per un pericolo, gli edifici in celle alte e quelli che non si sanno. */
export function contaEdifici(r: EdificiSensibiliCaricati, hazard: HazardType): ConteggioEdifici {
  const classe = new Map(r.classi.filter((c) => c.hazard === hazard).map((c) => [c.cell_id, c]));
  const out: ConteggioEdifici = {
    alte: { school: 0, hospital: 0, fire_station: 0 },
    nonMisurati: 0,
  };
  for (const e of r.edifici) {
    const c = e.cell_id === null ? undefined : classe.get(e.cell_id);
    if (!c?.measured) out.nonMisurati += 1;
    else if (ALTE.has(c.level)) out.alte[e.tipo] += 1;
  }
  return out;
}

const T = testi(
  {
    titolo: "Scuole, ospedali e caserme dei vigili del fuoco",
    pericoli: { landslide: "Frana", flood: "Allagamento", wildfire: "Incendio" } as Record<
      HazardType,
      string
    >,
    tipo: {
      school: (n: number) => `${n} ${n === 1 ? "scuola" : "scuole"}`,
      hospital: (n: number) => `${n} ${n === 1 ? "ospedale" : "ospedali"}`,
      fire_station: (n: number) => `${n} ${n === 1 ? "caserma" : "caserme"}`,
    } as Record<TipoEdificio, (n: number) => string>,
    e: " e ",
    inAlte: (cosa: string) => `${cosa} in celle di classe alta o molto alta`,
    nessunoInAlte: "nessuno di quelli in celle misurate è in celle di classe alta o molto alta",
    nonMisurati: (n: number) => `${n} in celle non misurate`,
    nessuno: "OpenStreetMap non ne segna in questo comune.",
    limiti:
      "OpenStreetMap può essere incompleta. La classe è della cella di 1 km, non dell'edificio.",
    nonDisponibile: "Scuole, ospedali e caserme: dato non disponibile.",
  },
  {
    titolo: "Schools, hospitals and fire stations",
    pericoli: { landslide: "Landslide", flood: "Flooding", wildfire: "Wildfire" },
    tipo: {
      school: (n) => `${n} ${n === 1 ? "school" : "schools"}`,
      hospital: (n) => `${n} ${n === 1 ? "hospital" : "hospitals"}`,
      fire_station: (n) => `${n} ${n === 1 ? "fire station" : "fire stations"}`,
    },
    e: " and ",
    inAlte: (cosa) => `${cosa} in cells of class high or very high`,
    nessunoInAlte: "none of those in measured cells is in cells of class high or very high",
    nonMisurati: (n) => `${n} in cells not measured`,
    nessuno: "OpenStreetMap shows none in this municipality.",
    limiti: "OpenStreetMap may be incomplete. The class describes the 1 km cell, not the building.",
    nonDisponibile: "Schools, hospitals and fire stations: data not available.",
  },
);

function elenco(parti: string[], e: string): string {
  return parti.length < 2 ? parti.join("") : `${parti.slice(0, -1).join(", ")}${e}${parti.at(-1)}`;
}

export default function EdificiSensibili({
  istatCode,
  pericoli,
}: {
  istatCode: string;
  pericoli: readonly HazardType[];
}): JSX.Element | null {
  const t = useTesti(T);
  const [dati, setDati] = useState<EdificiSensibiliResponse | null>(null);
  const [errore, setErrore] = useState(false);

  useEffect(() => {
    // Il sito pubblico non ha ancora questi dati nella sua fotografia.
    if (config.demo) return;
    const ctrl = new AbortController();
    defaultApiClient
      .getEdificiSensibili(istatCode, ctrl.signal)
      .then(setDati)
      .catch(() => {
        if (!ctrl.signal.aborted) setErrore(true);
      });
    return () => ctrl.abort();
  }, [istatCode]);

  if (config.demo) return null;
  if (errore || dati?.disponibile === false) {
    return (
      <Text size="xs" c="dimmed">
        {t.nonDisponibile}
      </Text>
    );
  }
  if (dati === null) return <Skeleton height={32} radius="sm" />;

  return (
    <Stack gap={2}>
      <Text size="xs" fw={600}>
        {t.titolo}
      </Text>
      {dati.edifici.length === 0 ? (
        <Text size="xs">{t.nessuno}</Text>
      ) : (
        pericoli.map((h) => {
          const { alte, nonMisurati } = contaEdifici(dati, h);
          const parti = TIPI.filter((k) => alte[k] > 0).map((k) => t.tipo[k](alte[k]));
          const frasi = [
            parti.length > 0
              ? t.inAlte(elenco(parti, t.e))
              : nonMisurati < dati.edifici.length
                ? t.nessunoInAlte
                : null,
            nonMisurati > 0 ? t.nonMisurati(nonMisurati) : null,
          ].filter((f) => f !== null);
          return (
            <Text size="xs" key={h}>
              <strong>{t.pericoli[h]}</strong>: {frasi.join("; ")}
            </Text>
          );
        })
      )}
      <Text size="xs" c="dimmed">
        {t.limiti}{" "}
        <Anchor
          href="https://www.openstreetmap.org/copyright"
          target="_blank"
          rel="noreferrer"
          size="xs"
        >
          {dati.attribuzione} ({dati.licenza})
        </Anchor>
      </Text>
    </Stack>
  );
}
