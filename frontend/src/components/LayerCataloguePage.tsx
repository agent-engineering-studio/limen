// «Catalogo dei livelli» (#844): ogni livello della mappa e ogni dato che
// entra nel punteggio, con fonte, licenza, cadenza, copertura e freschezza.
//
// Gli interruttori scrivono nello stesso stato condiviso della mappa
// (`useMapState`, `useHazard`): accendere qui un livello e aprire la mappa
// mostra la stessa cosa, e il link della mappa la ricorda.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { AVVISO_DI_PIENA, copernicusModificato } from "../lib/attribuzioni";
import {
  GRUPPI_CATALOGO,
  costruisciCatalogo,
  filtraCatalogo,
  type GruppoCatalogo,
  type StatoLivello,
  type VoceCatalogo,
} from "../lib/catalogo-livelli";
import { useHazard } from "../lib/hazard";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";
import { useMapState } from "../lib/map-state";
import { useMotivoSenzaRilievo } from "../lib/rilievo";
import type { HazardType, LayersCoverageResponse, SourceHealth } from "../types";
import { tempoFa } from "./SourceHealthPanel";
import { config } from "../lib/env";
import { motivoOverlayAssente, OVERLAYS } from "../lib/overlays";
import { InstallaLimen } from "./SoloInstallata";

const TUTTI_I_PERICOLI: readonly HazardType[] = ["landslide", "flood", "wildfire"];

const T = testi(
  {
    pagina: "Catalogo dei livelli",
    occhiello: "Monitoraggio · livelli",
    titolo: "Cosa c'è sulla mappa, e da dove viene",
    lede: "Ogni livello che la mappa sa disegnare e ogni dato che entra nel punteggio: fonte, licenza, ogni quanto cambia, quanta Italia copre e quando è stato aggiornato. Un dato che manca è scritto «non caricato», mai lasciato vuoto.",
    cerca: "Cerca un livello",
    cercaSegnaposto: "nome, fonte o licenza",
    apriMappa: "Apri la mappa",
    caricamento: "Lettura della copertura…",
    errore:
      "La copertura non si legge: l'API non risponde. I livelli restano elencati, con lo stato «non so».",
    riprova: "Riprova",
    generato: (q: string) => `Copertura letta ${q}; si rinnova ogni quarto d'ora.`,
    nessuno: "Nessun livello corrisponde alla ricerca.",
    gruppi: {
      rischio: "Rischio stimato, adesso",
      previsione: "Rischio previsto",
      predisposizione: "Predisposizione: dati statici per cella",
      contesto: "Contesto: fonti ufficiali, eventi osservati, sensori",
      rilievo: "Rilievo",
    } satisfies Record<GruppoCatalogo, string>,
    stato: {
      caricato: "caricato",
      parziale: "parziale",
      non_caricato: "non caricato",
      ignoto: "copertura non nota",
    } satisfies Record<StatoLivello, string>,
    punteggio: "entra nel punteggio",
    soloVista: "solo visualizzazione",
    fonte: "Fonte",
    licenza: "Licenza",
    cadenza: "Aggiornamento",
    scheda: "Unità · risoluzione · CRS",
    copertura: "Copertura",
    aggiornato: "Ultimo aggiornamento",
    mai: "mai",
    vecchio: "in ritardo sulla sua cadenza",
    sullaMappa: "Sulla mappa",
    mostra: "Mostra sulla mappa",
    mostrato: "È sulla mappa",
    senzaDisegno: "Entra nel calcolo, non ha un disegno proprio sulla mappa.",
    nonDisponibile: "Non disponibile su questo sito.",
  },
  {
    pagina: "Layer catalogue",
    occhiello: "Monitoring · layers",
    titolo: "What is on the map, and where it comes from",
    lede: "Every layer the map can draw and every input that feeds the score: source, licence, how often it changes, how much of Italy it covers and when it was last updated. A missing input is labelled «not loaded», never left blank.",
    cerca: "Search a layer",
    cercaSegnaposto: "name, source or licence",
    apriMappa: "Open the map",
    caricamento: "Reading the coverage…",
    errore:
      "The coverage cannot be read: the API does not answer. The layers stay listed, with the state «unknown».",
    riprova: "Retry",
    generato: (q: string) => `Coverage read ${q}; refreshed every fifteen minutes.`,
    nessuno: "No layer matches the search.",
    gruppi: {
      rischio: "Estimated risk, now",
      previsione: "Forecast risk",
      predisposizione: "Predisposition: static per-cell inputs",
      contesto: "Context: official sources, observed events, sensors",
      rilievo: "Relief",
    },
    stato: {
      caricato: "loaded",
      parziale: "partial",
      non_caricato: "not loaded",
      ignoto: "coverage unknown",
    },
    punteggio: "feeds the score",
    soloVista: "display only",
    fonte: "Source",
    licenza: "Licence",
    cadenza: "Update",
    scheda: "Unit · resolution · CRS",
    copertura: "Coverage",
    aggiornato: "Last update",
    mai: "never",
    vecchio: "late on its cadence",
    sullaMappa: "On the map",
    mostra: "Show on the map",
    mostrato: "On the map",
    senzaDisegno: "Feeds the computation, has no drawing of its own on the map.",
    nonDisponibile: "Not available on this site.",
  },
);

function Interruttore({ voce }: { voce: VoceCatalogo }): JSX.Element {
  const t = useTesti(T);
  const { overlayAttivi, commutaOverlay, vista, impostaVista, orizzonte, impostaOrizzonte } =
    useMapState();
  const { view, select } = useHazard();
  const { lingua } = useLingua();
  const a = voce.azione;
  if (a === null) {
    if (config.demo) {
      const overlay = OVERLAYS.find((o) => voce.id === `overlay-${o.id}`);
      const motivo = overlay ? motivoOverlayAssente(overlay, lingua) : null;
      // Il rilievo ha già il motivo nella descrizione: resta il collegamento.
      if (motivo || voce.id === "rilievo") {
        return (
          <p className="liv-nota">
            {motivo} <InstallaLimen />
          </p>
        );
      }
    }
    return (
      <p className="liv-nota">
        {voce.stato === "non_caricato" && !voce.nelPunteggio ? t.nonDisponibile : t.senzaDisegno}
      </p>
    );
  }
  if (a.tipo === "overlay" || a.tipo === "rilievo") {
    const acceso = a.tipo === "overlay" ? overlayAttivi.has(a.id) : vista === "rilievo";
    return (
      <label className="liv-interruttore">
        <input
          type="checkbox"
          checked={acceso}
          onChange={() =>
            a.tipo === "overlay" ? commutaOverlay(a.id) : impostaVista(acceso ? "2d" : "rilievo")
          }
        />{" "}
        {t.sullaMappa}
      </label>
    );
  }
  const mostrato = view === a.hazard && orizzonte === a.orizzonte;
  return (
    <button
      type="button"
      className="liv-mostra"
      aria-pressed={mostrato}
      onClick={() => {
        select(a.hazard);
        impostaOrizzonte(a.orizzonte);
        window.location.hash = "#/dashboard";
      }}
    >
      {mostrato ? t.mostrato : t.mostra}
    </button>
  );
}

function Voce({ voce }: { voce: VoceCatalogo }): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const idTitolo = `liv-${voce.id}`;
  return (
    <li className={`liv-voce is-${voce.stato}`} aria-labelledby={idTitolo}>
      <div className="liv-testa">
        <h4 id={idTitolo}>{voce.nome}</h4>
        {/* Lo stato a parole e con un segno, non solo col colore. */}
        <span className={`liv-stato is-${voce.stato}`}>
          <span aria-hidden>{SEGNO[voce.stato]} </span>
          {t.stato[voce.stato]}
        </span>
        <span className="liv-uso">{voce.nelPunteggio ? t.punteggio : t.soloVista}</span>
      </div>
      {voce.descrizione ? <p className="liv-descrizione">{voce.descrizione}</p> : null}
      <dl className="liv-meta">
        <dt>{t.fonte}</dt>
        <dd>
          {voce.url ? (
            <a href={voce.url} target="_blank" rel="noreferrer">
              {voce.fonte}
            </a>
          ) : (
            voce.fonte
          )}
        </dd>
        {voce.licenza ? (
          <>
            <dt>{t.licenza}</dt>
            <dd>{voce.licenza}</dd>
          </>
        ) : null}
        <dt>{t.cadenza}</dt>
        <dd>{voce.cadenza}</dd>
        {voce.scheda ? (
          <>
            <dt>{t.scheda}</dt>
            <dd>
              {voce.scheda.unita} · {voce.scheda.risoluzione} ·{" "}
              <span className="mono">{voce.scheda.crs}</span>
            </dd>
          </>
        ) : null}
        {voce.copertura ? (
          <>
            <dt>{t.copertura}</dt>
            <dd className="mono">{voce.copertura}</dd>
          </>
        ) : null}
        {voce.aggiornatoIl !== undefined ? (
          <>
            <dt>{t.aggiornato}</dt>
            <dd>
              {voce.aggiornatoIl === null ? t.mai : tempoFa(voce.aggiornatoIl, loc)}
              {voce.vecchio ? <strong className="liv-vecchio"> · {t.vecchio}</strong> : null}
            </dd>
          </>
        ) : null}
      </dl>
      {voce.attribuzione ? <p className="liv-attribuzione">{voce.attribuzione}</p> : null}
      <Interruttore voce={voce} />
    </li>
  );
}

const SEGNO: Record<StatoLivello, string> = {
  caricato: "●",
  parziale: "◐",
  non_caricato: "○",
  ignoto: "?",
};

export default function LayerCataloguePage(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = useLocale();
  const { available } = useHazard();
  const motivoRilievo = useMotivoSenzaRilievo();
  const [copertura, setCopertura] = useState<LayersCoverageResponse | null>(null);
  const [salute, setSalute] = useState<SourceHealth[]>([]);
  const [errore, setErrore] = useState(false);
  const [caricando, setCaricando] = useState(true);
  const [tentativo, setTentativo] = useState(0);
  const [cerca, setCerca] = useState("");
  const riprova = useCallback(() => setTentativo((n) => n + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    setErrore(false);
    setCaricando(true);
    defaultApiClient
      .getLayersCoverage(ctrl.signal)
      .then(setCopertura)
      .catch(() => {
        if (!ctrl.signal.aborted) setErrore(true);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setCaricando(false);
      });
    // La freschezza dei livelli di contesto: se non arriva, resta «non so».
    defaultApiClient
      .getSourcesHealth(ctrl.signal)
      .then((r) => setSalute(r.sources))
      .catch(() => {});
    return () => ctrl.abort();
  }, [tentativo]);

  const pericoli = available.length > 0 ? available.map((h) => h.hazard) : TUTTI_I_PERICOLI;
  const voci = useMemo(
    () =>
      filtraCatalogo(
        costruisciCatalogo({
          copertura,
          salute,
          pericoli,
          motivoSenzaRilievo: motivoRilievo,
          lingua,
        }),
        cerca,
      ),
    // `pericoli` cambia identità a ogni render quando viene dal ripiego.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [copertura, salute, pericoli.join(","), motivoRilievo, lingua, cerca],
  );
  const conAlluvione = pericoli.includes("flood");

  return (
    <div className="explainer sci livelli" aria-label={t.pagina}>
      <header>
        <p className="exp-eyebrow">{t.occhiello}</p>
        <h2>{t.titolo}</h2>
        <p className="exp-lede">{t.lede}</p>
      </header>

      <div className="liv-controlli">
        <label>
          {t.cerca}{" "}
          <input
            type="search"
            value={cerca}
            placeholder={t.cercaSegnaposto}
            onChange={(e) => setCerca(e.target.value)}
          />
        </label>
        <a className="liv-apri" href="#/dashboard">
          {t.apriMappa}
        </a>
      </div>

      {errore ? (
        <p role="alert" className="installazione-errore">
          {t.errore}{" "}
          <button type="button" onClick={riprova}>
            {t.riprova}
          </button>
        </p>
      ) : caricando ? (
        <p role="status">{t.caricamento}</p>
      ) : copertura ? (
        <p className="installazione-nota">{t.generato(tempoFa(copertura.generated_at, loc))}</p>
      ) : null}

      {voci.length === 0 ? <p className="installazione-nota">{t.nessuno}</p> : null}
      {GRUPPI_CATALOGO.map((g) => {
        const delGruppo = voci.filter((v) => v.gruppo === g);
        if (delGruppo.length === 0) return null;
        return (
          <section key={g} className="liv-gruppo" aria-labelledby={`liv-gruppo-${g}`}>
            <h3 id={`liv-gruppo-${g}`}>{t.gruppi[g]}</h3>
            <ul className="liv-elenco">
              {delGruppo.map((v) => (
                <Voce key={v.id} voce={v} />
              ))}
            </ul>
          </section>
        );
      })}

      {conAlluvione ? (
        <footer className="liv-piede">
          <p>{copernicusModificato(new Date().getFullYear(), lingua)}</p>
          <p>{AVVISO_DI_PIENA[lingua]}</p>
        </footer>
      ) : null}
    </div>
  );
}
