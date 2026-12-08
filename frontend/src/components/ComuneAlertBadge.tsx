import { useEffect, useState } from "react";
import type { JSX } from "react";
import { Badge, Group, Text, Tooltip } from "@mantine/core";

import { defaultApiClient } from "../lib/api-client";
import { impostaLivelloAllerta, useLivelloAllerta } from "../lib/comune-alerts-layer";
import { locale, testi, useLingua, useTesti } from "../lib/i18n";
import {
  COLORE_IGNOTO,
  RISK_CLASSES,
  useEtichetteRischio,
} from "../lib/risk-colors";
import type { ComuneAlertItem, HazardType } from "../types";

// L'allerta pubblica per comune (#884): la calcola limen-core, qui si legge.
// Il grigio è «non misurato» — nessuna riga, valore o stato nulli — e non è mai
// «nessuna allerta»: il comune senza dato è l'unico errore che rassicura.
// «In allerta» solo con `ALERT__LEVEL=comune` (R34): con `cell` l'allerta
// pubblica è per cella, e la riga del comune dice solo se il valore è sopra
// o sotto la soglia di riferimento.
const T = testi(
  {
    allerta: "In allerta",
    nessuna: "Nessuna allerta",
    sopraSoglia: "Sopra la soglia di riferimento",
    sottoSoglia: "Sotto la soglia di riferimento",
    informativoTitolo:
      "Informativo: le allerte di Limen oggi partono per cella, non per comune. Il confronto del comune con la soglia di riferimento non è un'allerta.",
    nonMisurato: "Non misurato",
    nonMisuratoTitolo:
      "Oggi di questo comune non c'è una misura: non vuol dire che non ci sia pericolo.",
    nonMisuratoAdesso: "Non misurato adesso",
    nonMisuratoAdessoTitolo:
      "L'ultimo aggiornamento non ha misurato questo comune: il valore calmo di prima non dice com'è adesso.",
    dettaglio: (valore: string, soglia: string) => `valore ${valore}, soglia ${soglia}`,
    classe: (nome: string, da: string, a: string) => `${nome} (${da}–${a})`,
  },
  {
    allerta: "Alert",
    nessuna: "No alert",
    sopraSoglia: "Above the reference threshold",
    sottoSoglia: "Below the reference threshold",
    informativoTitolo:
      "For information: Limen's alerts are sent per cell today, not per municipality. The municipality compared with the reference threshold is not an alert.",
    nonMisurato: "Not measured",
    nonMisuratoTitolo: "There is no measurement for this municipality today: it does not mean there is no danger.",
    nonMisuratoAdesso: "Not measured now",
    nonMisuratoAdessoTitolo:
      "The latest update did not measure this municipality: the earlier calm value does not say how it is now.",
    dettaglio: (valore: string, soglia: string) => `value ${valore}, threshold ${soglia}`,
    classe: (nome: string, da: string, a: string) => `${nome} (${da}–${a})`,
  },
);

/** Gli elementi per codice ISTAT, o `null` finché non sono arrivati (o se la richiesta è fallita). */
export function useComuneAlerts(
  hazard: HazardType | undefined,
  horizon = 0,
): Map<string, ComuneAlertItem> | null {
  const [mappa, setMappa] = useState<Map<string, ComuneAlertItem> | null>(null);
  useEffect(() => {
    if (!hazard) {
      setMappa(null);
      return;
    }
    const ac = new AbortController();
    // `Promise.resolve().then`: un client senza il metodo (un test, un
    // backend vecchio) è un errore come un altro, non un'eccezione sincrona.
    Promise.resolve()
      .then(() => defaultApiClient.getComuneAlerts(hazard, horizon, ac.signal))
      .then((r) => {
        impostaLivelloAllerta(r.alert_level);
        setMappa(new Map(r.items.map((i) => [i.istat_code, i])));
      })
      .catch(() => setMappa(null));
    return () => ac.abort();
  }, [hazard, horizon]);
  return mappa;
}

/**
 * Il badge d'allerta di un comune. `item` `undefined` = il comune non ha
 * riga per il giorno: «non misurato», come `alert: null`.
 */
export function ComuneAlertBadge({
  item,
}: {
  item: ComuneAlertItem | undefined;
}): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const etichette = useEtichetteRischio();
  const pubblica = useLivelloAllerta() === "comune";
  const n = (x: number): string => x.toLocaleString(locale(lingua), { maximumFractionDigits: 2 });

  const valore = item?.value ?? null;
  // La classe la calcola il server coi tagli del pericolo: qui solo l'aspetto.
  // Senza classe il comune non ha una misura leggibile: resta «non misurato».
  const classe = RISK_CLASSES.find((c) => c.level === item?.level);
  // Calmo nelle ore misurate ma non all'ultimo sweep: il server manda già
  // `alert` nullo, e qui si tiene grigio anche un `false` di un server vecchio.
  if (item?.measured_now === false && item.alert !== true) {
    return (
      <Tooltip label={t.nonMisuratoAdessoTitolo} withArrow multiline w={240}>
        <Badge
          variant="outline"
          radius="sm"
          size="sm"
          data-testid="comune-alert-badge"
          data-stato="non-misurato-adesso"
          style={{ color: "var(--mantine-color-dimmed)", borderColor: COLORE_IGNOTO }}
        >
          <Text span size="xs" fs="italic">
            {t.nonMisuratoAdesso}
          </Text>
        </Badge>
      </Tooltip>
    );
  }
  if (item === undefined || item.alert === null || valore === null || item.cutoff === null || classe === undefined) {
    return (
      <Tooltip label={t.nonMisuratoTitolo} withArrow multiline w={240}>
        <Badge
          variant="outline"
          radius="sm"
          size="sm"
          data-testid="comune-alert-badge"
          data-stato="non-misurato"
          style={{ color: "var(--mantine-color-dimmed)", borderColor: COLORE_IGNOTO }}
        >
          <Text span size="xs" fs="italic">
            {t.nonMisurato}
          </Text>
        </Badge>
      </Tooltip>
    );
  }

  const stato = pubblica ? (item.alert ? "allerta" : "calmo") : item.alert ? "sopra-soglia" : "sotto-soglia";
  const etichetta = pubblica
    ? item.alert
      ? t.allerta
      : t.nessuna
    : item.alert
      ? t.sopraSoglia
      : t.sottoSoglia;
  const riga = (
    <Group gap={6} wrap="nowrap" data-testid="comune-alert-badge" data-stato={stato}>
      <span
        aria-hidden
        style={{
          width: 10,
          height: 10,
          borderRadius: 2,
          background: classe.color,
          border: "1px solid rgba(255,255,255,0.35)",
          display: "inline-block",
        }}
      />
      <Text size="xs" fw={item.alert && pubblica ? 700 : 400}>
        {etichetta}
      </Text>
      <Text size="xs" c="dimmed">
        {t.classe(etichette[classe.level], n(classe.range[0]), n(classe.range[1]))}
        {" · "}
        {t.dettaglio(n(valore), n(item.cutoff))}
      </Text>
    </Group>
  );
  if (pubblica) return riga;
  return (
    <Tooltip label={t.informativoTitolo} withArrow multiline w={260}>
      {riga}
    </Tooltip>
  );
}

export default ComuneAlertBadge;
