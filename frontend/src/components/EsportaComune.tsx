// CSV, GeoJSON e PDF di un comune aperto nella lista della mappa (#1066): nella
// SPA dell'installazione prendono il posto del workspace, che sta sul sito
// pubblico. Le letture partono solo quando si apre.

import { UnstyledButton } from "@mantine/core";
import { useState } from "react";
import type { JSX } from "react";

import { config } from "../lib/env";
import { testi, useTesti } from "../lib/i18n";
import { dossierPdfUrl, eventsFor } from "../lib/workspace";
import { boundaryOf, esporta, useAtlas, useBoundaries, useProvenance } from "../lib/workspace-hooks";
import type { ComuneRisk } from "../types";

const T = testi(
  {
    apri: "Esporta i dati del comune",
    csv: "Scarica CSV",
    geojson: "Scarica GeoJSON",
    pdf: "Scarica PDF",
    lettura: "Preparo i dati…",
    senzaEventi: "Gli eventi non si leggono adesso: CSV e GeoJSON escono senza, e non vuol dire che non ce ne siano.",
    senzaConfine: "Il confine non si legge adesso: il GeoJSON ha il punto centrale del comune.",
    parziale: "Le versioni dei modelli non si leggono tutte: nell'export mancano.",
  },
  {
    apri: "Export the municipality's data",
    csv: "Download CSV",
    geojson: "Download GeoJSON",
    pdf: "Download PDF",
    lettura: "Preparing the data…",
    senzaEventi: "Events cannot be read right now: CSV and GeoJSON come without them, which does not mean there are none.",
    senzaConfine: "The boundary cannot be read right now: the GeoJSON has the municipality's central point.",
    parziale: "Not all model versions can be read: they are missing from the export.",
  },
);

export default function EsportaComune({ comune }: { comune: ComuneRisk }): JSX.Element {
  const t = useTesti(T);
  const [aperto, setAperto] = useState(false);
  return (
    <div className="ws-fissa">
      <UnstyledButton
        className="map-bottone"
        aria-expanded={aperto}
        onClick={() => setAperto((a) => !a)}
      >
        {t.apri}
      </UnstyledButton>
      {aperto ? <Formati comune={comune} /> : null}
    </div>
  );
}

function Formati({ comune }: { comune: ComuneRisk }): JSX.Element {
  const t = useTesti(T);
  const istat = comune.istat_code;
  const atlas = useAtlas();
  const confini = useBoundaries([istat]);
  const { provenance, partial, loading } = useProvenance();
  const inLettura = atlas.stato === "loading" || confini.stato === "loading" || loading;
  const voce = {
    comune,
    events: atlas.stato === "ok" ? eventsFor(istat, atlas.dato.events) : null,
    boundary: boundaryOf(confini, istat),
  };
  return (
    <>
      <div className="ws-azioni">
        <button type="button" disabled={inLettura} onClick={() => esporta("csv", [voce], provenance)}>
          {t.csv}
        </button>
        <button type="button" disabled={inLettura} onClick={() => esporta("geojson", [voce], provenance)}>
          {t.geojson}
        </button>
        <a href={dossierPdfUrl(config.apiUrl, [istat])} download>
          {t.pdf}
        </a>
      </div>
      {inLettura ? <p role="status">{t.lettura}</p> : null}
      {atlas.stato === "error" ? <p className="ws-muto">{t.senzaEventi}</p> : null}
      {!inLettura && !voce.boundary ? <p className="ws-muto">{t.senzaConfine}</p> : null}
      {partial ? <p className="ws-muto">{t.parziale}</p> : null}
    </>
  );
}
