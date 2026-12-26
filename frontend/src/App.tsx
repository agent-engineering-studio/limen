import { useCallback, useEffect, useRef, useState } from "react";
import type { JSX } from "react";
import type * as maplibregl from "maplibre-gl";
import { Popover, Switch, UnstyledButton } from "@mantine/core";

import CellPopup from "./components/CellPopup";
import CompareMaps from "./components/CompareMaps";
import ComuniBoard from "./components/ComuniBoard";
import ErroreLocale from "./components/ErroreLocale";
import GuidaPage from "./components/GuidaPage";
import AlgoritmiPage from "./components/AlgoritmiPage";
import CollegamentiPage from "./components/CollegamentiPage";
import InstallarePage from "./components/InstallarePage";
import WikiPage from "./components/WikiPage";
import RegioniPage from "./components/RegioniPage";
import { defaultApiClient } from "./lib/api-client";
import { RISK_TEXT_BY_LEVEL, useEtichetteRischio } from "./lib/risk-colors";
import { LINGUE, testi, useLingua, useLocale, useTesti } from "./lib/i18n";
import type { ComuneCell, ComuneRisk } from "./types";
import AppNav, { SelettoreTema } from "./components/AppNav";
import AvvisoAi from "./components/AvvisoAi";
import FreshnessBadge from "./components/FreshnessBadge";
import HomePage from "./components/HomePage";
import FontiPage from "./components/FontiPage";
import WeatherPage from "./components/WeatherPage";
import EventsAtlasPage from "./components/EventsAtlasPage";
import WorkspacePage from "./components/WorkspacePage";
import LayerCataloguePage from "./components/LayerCataloguePage";
import InstallazionePage from "./components/InstallazionePage";
import IntegrationsPage from "./components/IntegrationsPage";
import PartecipaPage from "./components/PartecipaPage";
import NotificationsPage from "./components/NotificationsPage";
import PrivacyPage from "./components/PrivacyPage";
import SensoriPage from "./components/SensoriPage";
import LegendPanel from "./components/LegendPanel";
import NationalStrip from "./components/NationalStrip";
import OverlayControl from "./components/OverlayControl";
import PrevisioneTesta from "./components/PrevisioneTesta";
import RicercaComune, { eCodiceIstat } from "./components/RicercaComune";
import MapSidePanel, { SIDE_PANEL_ID } from "./components/MapSidePanel";
import RiskMap from "./components/RiskMap";
import SelettoreVista from "./components/SelettoreVista";
import SituationBar from "./components/SituationBar";
import Timeline from "./components/Timeline";
import SciencePage from "./components/SciencePage";
import { LabDashboardPage } from "./components/lab/LabDashboardPage";
import { LabTodayPage } from "./components/lab/LabTodayPage";
import LaboratorioPage from "./components/LaboratorioPage";
import OsservatorioPage from "./components/OsservatorioPage";
import ShadowDiagnosticsPage from "./components/ShadowDiagnosticsPage";
import ShadowPanel from "./components/ShadowPanel";
import VerifichePage from "./components/VerifichePage";
import { useForecastSchedule } from "./lib/forecast-schedule";
import { useBuyMeACoffee } from "./lib/buymeacoffee";
import { useAttributionHeight, useTopStackHeight } from "./lib/map-stack";
import { MOBILE_PANEL_QUERY, statoDaHash, useMapState, type CellaPrevista } from "./lib/map-state";
import { defaultCompare } from "./lib/map-compare";
import { pageFromHash, redirectOf, type Page } from "./lib/navigation";
import { useHazard, useNomePericolo } from "./lib/hazard";
import { config } from "./lib/env";
import { OVERLAYS, overlayDisponibile, testoOverlay } from "./lib/overlays";
import { useLivelloAllerta } from "./lib/comune-alerts-layer";
import { riskTileSource } from "./lib/risk-tiles";
import FasciaDemo, { LinkDemo } from "./components/FasciaDemo";
import LegendaZen from "./components/zen/LegendaZen";
import PiePagina from "./components/zen/PiePagina";
import TestataZen from "./components/zen/TestataZen";

const T = testi(
  {
    livelloAttivo: "Livello attivo",
    tutti: "Tutti i pericoli",
    rischio: (nome: string) => `Rischio ${nome.toLowerCase()}`,
    fra: (h: number) => `fra ${h} h`,
    prossime72: "prossime 72 h",
    adesso: "adesso",
    notaFuturo:
      "pericolo stimato, non allerta · previsione per cella, solo sopra soglia, da zoom 7 · grigio = non misurato, non «sotto soglia»",
    notaLettera: " · la lettera dice quale pericolo (A, F, I)",
    nonCalcolata: (nomi: string) => ` · ${nomi}: previsione non calcolata`,
    notaMulti:
      "pericolo stimato, non allerta · il peggiore in ogni cella, la lettera dice quale (A allagamento, F frana, I incendio) · gli allagamenti guardano la pioggia delle prossime 72 h",
    notaFlood: "calcolata sulla pioggia prevista e su quella già caduta",
    notaNeve: "frane in montagna: la neve che cade è contata come pioggia (punteggio troppo alto), quella che si scioglie no (troppo basso)",
    troppoLontano:
      "Da questa distanza la previsione non si vede: avvicina la mappa, o scegli la scadenza nell'elenco dei comuni. Vuota non vuol dire calma.",
    soloFrane:
      "Da questa distanza i colori sono delle sole frane, la cella peggiore di ogni regione. Allagamenti e incendi si vedono avvicinando la mappa.",
    comuniVuoti:
      "I comuni dove un altro pericolo è più alto prendono il colore della regione: avvicina la mappa per vedere il loro.",
    previsto: (h: number, quando: string) => `Previsto a +${h} h · ${quando}`,
    valoriAdesso: "Qui sotto i valori di adesso.",
    soloSoglia: "Solo sopra soglia",
    confronta: "Confronta",
    confrontaSpiega: "Due mappe affiancate, ognuna con il suo pericolo e il suo momento",
    livelliContesto: "Livelli di contesto",
    livelli: "Livelli",
    nessuno: "nessuno",
    evidenziato: "evidenziato",
    togliEvidenziazione: "Togli l'evidenziazione del comune",
    tag: "soglia",
    lingua: "Lingua",
    nomeLingua: { it: "Italiano", en: "English" },
    soloItaliano: "",
    saltaAlContenuto: "Salta al contenuto",
    altro: "Altro",
    elenco: "Elenco",
    trovato: (nome: string) => `Mappa su ${nome}`,
    trovatoCodice: (nome: string, codice: string) => `Mappa su ${nome} (codice ISTAT ${codice})`,
    nessunComune: (q: string) => `Nessun comune trovato per «${q}»`,
    nessunCodice: (q: string) => `Nessun comune con codice ISTAT ${q}`,
    ricercaFallita: "Ricerca non riuscita: riprova fra poco",
  },
  {
    livelloAttivo: "Active layer",
    tutti: "All hazards",
    rischio: (nome: string) => `${nome} risk`,
    fra: (h: number) => `in ${h} h`,
    prossime72: "next 72 h",
    adesso: "now",
    notaFuturo:
      "estimated hazard, not a warning · per-cell forecast, above threshold only, from zoom 7 · grey = not measured, not «below threshold»",
    notaLettera: " · the letter tells which hazard (F, L, W)",
    nonCalcolata: (nomi: string) => ` · ${nomi}: forecast not computed`,
    notaMulti:
      "estimated hazard, not a warning · the worst in each cell, the letter tells which (F flood, L landslide, W wildfire) · floods look at the rain of the next 72 h",
    notaFlood: "computed on the forecast rain and the rain already fallen",
    notaNeve: "landslides in the mountains: falling snow is counted as rain (score too high), melting snow is not (too low)",
    troppoLontano:
      "The forecast is not visible from this far: zoom in, or pick the lead time in the list of municipalities. Empty does not mean calm.",
    soloFrane:
      "From this far the colours are for landslides only, the worst cell of each region. Floods and wildfires show when you zoom in.",
    comuniVuoti:
      "Municipalities where another hazard is higher take the colour of their region: zoom in to see their own.",
    previsto: (h: number, quando: string) => `Forecast at +${h} h · ${quando}`,
    valoriAdesso: "Below, the values for now.",
    soloSoglia: "Above threshold only",
    confronta: "Compare",
    confrontaSpiega: "Two side-by-side maps, each with its own hazard and time",
    livelliContesto: "Context layers",
    livelli: "Layers",
    nessuno: "none",
    evidenziato: "highlighted",
    togliEvidenziazione: "Remove the municipality highlight",
    tag: "threshold",
    lingua: "Language",
    nomeLingua: { it: "Italiano", en: "English" },
    soloItaliano:
      "This page is available in Italian only for now. The English version is on its way.",
    saltaAlContenuto: "Skip to content",
    altro: "More",
    elenco: "List",
    trovato: (nome: string) => `Map on ${nome}`,
    trovatoCodice: (nome: string, codice: string) => `Map on ${nome} (ISTAT code ${codice})`,
    nessunComune: (q: string) => `No municipality found for “${q}”`,
    nessunCodice: (q: string) => `No municipality with ISTAT code ${q}`,
    ricercaFallita: "Search failed: try again shortly",
  },
);

/** Le pagine lunghe non ancora tradotte: in inglese lo si dice in testa,
 *  invece di lasciare il lettore davanti a un muro d'italiano senza ragione. */
function SoloItaliano(): JSX.Element | null {
  const t = useTesti(T);
  return t.soloItaliano ? (
    <p className="nota-lingua" role="note" lang="en">
      {t.soloItaliano}
    </p>
  ) : null;
}

/** Il selettore della lingua in testata: due bottoni, la lingua attiva
 *  segnata. Due sole lingue non meritano un menu a tendina. */
function SelettoreLingua(): JSX.Element {
  const { lingua, imposta } = useLingua();
  const t = useTesti(T);
  return (
    <div className="lingua-switch" role="group" aria-label={t.lingua}>
      {LINGUE.map((l) => (
        <button
          key={l}
          type="button"
          lang={l}
          className={l === lingua ? "on" : ""}
          aria-pressed={l === lingua}
          aria-label={t.nomeLingua[l]}
          onClick={() => imposta(l)}
        >
          {l.toUpperCase()}
        </button>
      ))}
    </div>
  );
}

/** Sotto questo zoom le celle non si disegnano (`risk-tiles.ts`): restano le
 *  regioni, e per la previsione niente. */
const ZOOM_CELLE = 7;

/** Il riquadro «Livello attivo»: cosa colora la mappa, detto a parole. Con
 *  la vista d'insieme come default, senza questa riga non si saprebbe se il
 *  rosso di una cella è un incendio o una frana. */
function LivelloAttivo({ orizzonte, zoom }: { orizzonte: number; zoom: number }): JSX.Element {
  const { multi, selected, available } = useHazard();
  const t = useTesti(T);
  const nomePericolo = useNomePericolo();
  const corse = useForecastSchedule()?.cells.last_run_by_hazard ?? {};
  const nome = nomePericolo(selected);
  // Nella vista d'insieme al futuro mancano i pericoli senza una corsa
  // previsionale: va detto, o il loro silenzio si leggerebbe come «sotto
  // soglia».
  const senza = available
    .filter((h) => !(h.hazard in corse))
    .map((h) => nomePericolo(h.hazard).toLowerCase());
  const lontano = zoom < ZOOM_CELLE;
  return (
    <div className="map-testa" aria-live="polite">
      <span className="map-testa-occhiello">{t.livelloAttivo}</span>
      <span className="map-testa-titolo">
        {multi ? t.tutti : t.rischio(nome)} ·{" "}
        {orizzonte > 0
          ? t.fra(orizzonte)
          : !multi && selected === "flood"
            ? t.prossime72
            : t.adesso}
      </span>
      {orizzonte > 0 ? (
        <span className="map-testa-nota">
          {t.notaFuturo}
          {multi ? t.notaLettera : ""}
          {multi && senza.length > 0 ? t.nonCalcolata(senza.join(", ")) : ""}
        </span>
      ) : lontano ? (
        // Le regioni (`v_region_tiles`) hanno solo le frane, qualunque sia
        // il pericolo scelto: senza dirlo, un'alluvione sembrerebbe «basso».
        <strong className="map-testa-nota">{t.soloFrane}</strong>
      ) : multi ? (
        <span className="map-testa-nota">{t.notaMulti}</span>
      ) : selected === "flood" ? (
        // L'alluvione guarda le prossime ore: «adesso» faceva leggere 0,80
        // su Trieste sotto il sole.
        <span className="map-testa-nota">{t.notaFlood}</span>
      ) : null}
      {orizzonte > 0 && lontano ? (
        <strong className="map-testa-nota">{t.troppoLontano}</strong>
      ) : null}
      {orizzonte === 0 &&
      !multi &&
      !lontano &&
      zoom < riskTileSource(selected, false, 0).cellMinZoom ? (
        <strong className="map-testa-nota">{t.comuniVuoti}</strong>
      ) : null}
      {multi || selected === "landslide" ? (
        <span className="map-testa-nota">{t.notaNeve}</span>
      ) : null}
    </div>
  );
}

/** Larghezza dell'ispettore: serve a decidere se aprirlo a destra o a
 *  sinistra della cella. Lo stesso valore sta in styles.css. */
const LARGHEZZA_ISPETTORE = 360;

/** Dove aprire l'ispettore, accanto alla cella e dentro la mappa. */
export function posizioneIspettore(
  punto: { x: number; y: number },
  mappa: { width: number; height: number },
): { left: number; top: number; maxHeight: number } {
  const margine = 16;
  const scarto = 28;
  // Almeno questo spazio sotto: il popup è lungo, e aprirlo a filo del
  // fondo lasciava fuori proprio le barre delle componenti.
  const spazioMinimo = 480;
  const aDestra =
    punto.x + scarto + LARGHEZZA_ISPETTORE + margine <= mappa.width;
  const left = aDestra
    ? punto.x + scarto
    : Math.max(margine, punto.x - scarto - LARGHEZZA_ISPETTORE);
  const top = Math.min(
    Math.max(margine, punto.y - 120),
    Math.max(margine, mappa.height - margine - spazioMinimo),
  );
  return { left, top, maxHeight: mappa.height - top - margine };
}

/** In testa all'ispettore quando si guarda il futuro: il valore previsto
 *  della cella, e la dichiarazione che il resto sotto è di adesso. Senza,
 *  una cella alta a +48 h apriva i numeri bassi di oggi senza dirlo. */
function TestaPrevista({ p }: { p: CellaPrevista }): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const etichette = useEtichetteRischio();
  const nome = useNomePericolo()(p.hazard).toLowerCase();
  const quando = p.target
    ? new Date(p.target).toLocaleString(loc, {
        weekday: "short",
        hour: "2-digit",
        minute: "2-digit",
      })
    : `+${p.orizzonte} h`;
  return (
    <div className="ispettore-previsto" role="note">
      <span className="eyebrow">{t.previsto(p.orizzonte, quando)}</span>
      <span>
        <strong className="mono" style={{ color: RISK_TEXT_BY_LEVEL[p.level] }}>
          {p.score.toLocaleString(loc, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          })}
        </strong>{" "}
        {etichette[p.level].toLowerCase()} · {nome}
      </span>
      <span className="ispettore-previsto-nota">{t.valoriAdesso}</span>
    </div>
  );
}

/** «Solo sopra soglia»: un solo controllo, l'interruttore con la sua
 *  etichetta. Era un bottone con dentro uno `Switch` nascosto agli ausili,
 *  cioè un controllo dentro un controllo (axe `nested-interactive`). */
export function InterruttoreSoglia({
  attivo,
  onCambia,
  etichetta,
}: {
  attivo: boolean;
  onCambia: (v: boolean) => void;
  etichetta: string;
}): JSX.Element {
  return (
    <Switch
      className="map-bottone map-interruttore"
      size="xs"
      checked={attivo}
      onChange={(e) => onCambia(e.currentTarget.checked)}
      label={etichetta}
    />
  );
}

export function App(): JSX.Element {
  const { view } = useHazard();
  const t = useTesti(T);
  const { lingua } = useLingua();
  const livelloAllerta = useLivelloAllerta();
  const mapRef = useRef<maplibregl.Map | null>(null);
  const zoomSlotRef = useRef<HTMLDivElement | null>(null);
  const pilaAlta = useTopStackHeight();
  const attribuzione = useAttributionHeight();
  // Nello stato condiviso e non qui (#317): la mappa si ricostruisce a ogni
  // cambio di pericolo, e una seconda vista deve leggere le stesse scelte.
  const {
    cella: selected,
    selezionaCella: setSelected,
    comune: evidenziato,
    evidenziaComune: setEvidenziato,
    overlayAttivi,
    commutaOverlay: toggleOverlay,
    opacitaOverlay,
    impostaOpacita,
    soloSoglia,
    impostaSoloSoglia,
    orizzonte,
    impostaOrizzonte: setOrizzonte,
    link,
    area,
    panelOpen,
    setPanelOpen,
    confronta,
    impostaConfronta,
  } = useMapState();
  const [page, setPage] = useState<Page>(() => pageFromHash());
  const [cerca, setCerca] = useState("");
  const [esitoRicerca, setEsitoRicerca] = useState<string | null>(null);
  const [puntoIspettore, setPuntoIspettore] = useState<{
    left: number;
    top: number;
    maxHeight: number;
  } | null>(null);

  // Sul sito pubblico il fumetto coprirebbe il testo: il link sta nel piè di pagina.
  useBuyMeACoffee(page !== "dashboard" && !config.demo);

  // Sul sito pubblico il pannello parte chiuso, salvo un link che lo chiede.
  const pannelloChiuso = useRef(false);
  useEffect(() => {
    if (!config.demo || pannelloChiuso.current) return;
    pannelloChiuso.current = true;
    if (statoDaHash(window.location.hash).panel === undefined) setPanelOpen(false);
  }, [setPanelOpen]);

  const cellaLink = link.cella;

  useEffect(() => {
    const onHash = (): void => {
      const nuovo = redirectOf();
      if (nuovo) window.location.replace(nuovo);
      setPage(pageFromHash());
      // Sul telefono il foglio si richiude a ogni cambio di pagina, salvo un
      // link che dice come lo vuole. Dopo, e non subito: la mappa riscriverebbe
      // l'URL prima che MapStateProvider lo legga, e il link perdeva `hazard`.
      if (
        window.matchMedia(MOBILE_PANEL_QUERY).matches &&
        statoDaHash(window.location.hash).panel === undefined
      ) {
        window.setTimeout(() => setPanelOpen(false));
      }
    };
    const iniziale = redirectOf();
    if (iniziale) window.location.replace(iniziale);
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [setPanelOpen]);

  // L'ispettore segue la cella mentre la mappa si muove: aperto in un
  // angolo fisso, il numero restava lontano dal posto di cui parlava.
  useEffect(() => {
    const map = mapRef.current;
    const lon = selected?.lon;
    const lat = selected?.lat;
    if (!map || lon == null || lat == null) {
      setPuntoIspettore(null);
      return;
    }
    const aggiorna = (): void => {
      const p = map.project([lon, lat]);
      const c = map.getContainer();
      setPuntoIspettore(
        posizioneIspettore(p, { width: c.clientWidth, height: c.clientHeight }),
      );
    };
    aggiorna();
    map.on("move", aggiorna);
    return () => {
      map.off("move", aggiorna);
    };
    // `view`: la mappa si ricostruisce a ogni cambio di pericolo, e
    // l'ascoltatore resterebbe attaccato a quella vecchia. L'effetto della
    // mappa, che è un figlio, gira prima di questo: mapRef è già la nuova.
  }, [selected?.lon, selected?.lat, view, orizzonte]);

  // Dalla colonna alla mappa. Una classifica geografica su cui si clicca e
  // non succede niente è una lista di nomi: il posto è metà dell'informazione.
  const vaiAlComune = useCallback(
    (c: ComuneRisk) => {
      // La cella aperta prima resta di un altro posto: con il popup di una
      // cella del Friuli aperto su Montegiordano, il numero non era di qui.
      setSelected(null);
      // Subito verso il centro, poi il confine vero quando arriva: senza, il
      // clic aspetterebbe la rete prima di muovere la mappa.
      mapRef.current?.flyTo({
        center: [c.lon, c.lat],
        zoom: 11,
        duration: 700,
      });
      defaultApiClient
        .getComuneGeometry(c.istat_code)
        .then((g) => {
          setEvidenziato(g);
          // Il comune intero, non uno zoom fisso: a 11 Roma non ci stava e
          // Atrani era un puntino. Il bordo con la griglia a 1 km è ciò che
          // dice dove finisce un comune e comincia il vicino.
          mapRef.current?.fitBounds(
            [
              [g.bbox[0], g.bbox[1]],
              [g.bbox[2], g.bbox[3]],
            ],
            { padding: 60, maxZoom: 14, duration: 900 },
          );
        })
        .catch(() => {
          // Senza confine resta il volo verso il centro: meno chiaro, non rotto.
        });
    },
    [setSelected, setEvidenziato],
  );

  // Invio nella ricerca: la mappa va sul primo comune trovato.
  const cercaEVai = useCallback(
    (termine: string) => {
      if (page !== "dashboard") window.location.hash = "#/dashboard";
      defaultApiClient
        .getTopComuni(undefined, 1, undefined, termine)
        .then((r) => {
          const primo = r.comuni[0];
          if (primo) vaiAlComune(primo);
          const codice = eCodiceIstat(termine);
          setEsitoRicerca(
            primo
              ? codice
                ? t.trovatoCodice(primo.name, termine)
                : t.trovato(primo.name)
              : codice
                ? t.nessunCodice(termine)
                : t.nessunComune(termine),
          );
        })
        .catch(() => {
          // Senza risposta resta la lista filtrata: si sceglie a mano.
          setEsitoRicerca(t.ricercaFallita);
        });
    },
    [page, vaiAlComune, t],
  );

  const vaiAllaCella = useCallback(
    (c: ComuneCell) => {
      mapRef.current?.flyTo({
        center: [c.lon, c.lat],
        zoom: 13,
        duration: 700,
      });
      setSelected({ cellId: c.cell_id, lon: c.lon, lat: c.lat });
    },
    [setSelected],
  );

  useEffect(() => {
    if (page !== "dashboard" || !cellaLink) return;
    mapRef.current?.flyTo({
      center: [cellaLink.lon, cellaLink.lat],
      zoom: 13,
      duration: 700,
    });
    setSelected({
      cellId: cellaLink.cellId,
      lon: cellaLink.lon,
      lat: cellaLink.lat,
    });
  }, [page, cellaLink, setSelected]);

  // In demo un link può chiedere un livello che non c'è: non si elenca.
  const attiviNomi = OVERLAYS.filter(
    (o) => overlayAttivi.has(o.id) && (!config.demo || overlayDisponibile(o)),
  ).map(
    (o) => testoOverlay(o, lingua, livelloAllerta).label,
  );

  const selettoreVista = confronta ? null : <SelettoreVista />;
  const bottoni = (
    <>
      <UnstyledButton
        className="map-bottone"
        onClick={() =>
          impostaConfronta(confronta ? null : defaultCompare(view === "multi" ? null : view))
        }
        aria-pressed={confronta !== null}
        title={t.confrontaSpiega}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
          <rect x="3" y="4" width="8" height="16" rx="1" stroke="currentColor" strokeWidth="2" />
          <rect x="13" y="4" width="8" height="16" rx="1" stroke="currentColor" strokeWidth="2" />
        </svg>
        {t.confronta}
      </UnstyledButton>
      <InterruttoreSoglia
        attivo={soloSoglia}
        onCambia={impostaSoloSoglia}
        etichetta={t.soloSoglia}
      />
    </>
  );
  const controlloLivelli = (
    <OverlayControl
      attivi={overlayAttivi}
      onToggle={toggleOverlay}
      opacita={opacitaOverlay}
      onOpacita={impostaOpacita}
      zoom={area?.zoom ?? config.defaultZoom}
    />
  );

  const cercaComune = (
    <RicercaComune
      valore={cerca}
      onCambia={(v) => {
        setCerca(v);
        setEsitoRicerca(null);
        // Si cerca un comune per vederlo: la lista è sulla dashboard.
        if (v && page !== "dashboard") window.location.hash = "#/dashboard";
      }}
      onInvio={cercaEVai}
      esito={esitoRicerca}
    />
  );

  // Sul sito pubblico i comandi oltre a pericolo e momento stanno qui.
  const comandiZen = (
    <>
      <Popover position="bottom-end" width={300} withinPortal={false}>
        <Popover.Target>
          <UnstyledButton className="map-bottone">
            {t.altro}
            {attiviNomi.length > 0 ? (
              <span className="map-conta mono">{attiviNomi.length}</span>
            ) : null}
          </UnstyledButton>
        </Popover.Target>
        <Popover.Dropdown className="map-livelli zen-altro">
          {selettoreVista}
          {bottoni}
          {confronta ? null : (
            <>
              {controlloLivelli}
              <LegendPanel />
            </>
          )}
          <LinkDemo />
        </Popover.Dropdown>
      </Popover>
      <UnstyledButton
        className="map-bottone"
        aria-expanded={panelOpen}
        aria-controls={SIDE_PANEL_ID}
        onClick={() => setPanelOpen(!panelOpen)}
      >
        {t.elenco}
      </UnstyledButton>
    </>
  );

  const dashboard = (
    <>
      <MapSidePanel mapRef={mapRef}>
        {config.demo ? cercaComune : null}
        <NationalStrip />
        <PrevisioneTesta />
        <ComuniBoard
          onComune={vaiAlComune}
          onCella={vaiAllaCella}
          cerca={cerca}
        />
        <ShadowPanel />
      </MapSidePanel>
      <div className="map-area" style={{ ...pilaAlta.style, ...attribuzione.style }}>
        {confronta ? (
          <CompareMaps confronto={confronta} mapRef={mapRef} />
        ) : (
          <>
            <RiskMap mapRef={mapRef} zoomSlotRef={zoomSlotRef} attribuzioneRef={attribuzione.ref} />
            {config.demo ? null : (
              <LivelloAttivo orizzonte={orizzonte} zoom={area?.zoom ?? config.defaultZoom} />
            )}
          </>
        )}
        {/* In alto a destra la navigazione: vista, soglia, livelli, zoom. */}
        <div ref={pilaAlta.ref} className="map-pila map-pila-alto">
          {config.demo && !confronta ? (
            <Timeline orizzonte={orizzonte} onCambia={setOrizzonte} />
          ) : null}
          <div className="map-strumenti">
            {config.demo ? (
              comandiZen
            ) : (
              <>
                {selettoreVista}
                {bottoni}
                {confronta ? null : (
                  <Popover position="bottom-end" width={300} shadow="md" withinPortal={false}>
                    <Popover.Target>
                      <UnstyledButton className="map-bottone" aria-label={t.livelliContesto}>
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
                          <path d="M12 3l9 5-9 5-9-5 9-5z" stroke="currentColor" strokeWidth="2" />
                          <path d="M3 13l9 5 9-5" stroke="currentColor" strokeWidth="2" />
                        </svg>
                        {t.livelli}
                        <span className="map-conta mono">
                          {attiviNomi.length === 0 ? t.nessuno : attiviNomi.length}
                        </span>
                      </UnstyledButton>
                    </Popover.Target>
                    <Popover.Dropdown className="map-livelli">{controlloLivelli}</Popover.Dropdown>
                  </Popover>
                )}
              </>
            )}
          </div>
          <div ref={zoomSlotRef} className="map-zoom" />
        </div>
        {evidenziato && !confronta ? (
          <div className="comune-chip" role="status">
            <span>
              <strong>{String(evidenziato.properties?.["name"] ?? "")}</strong>{" "}
              {t.evidenziato}
            </span>
            <button
              type="button"
              aria-label={t.togliEvidenziazione}
              onClick={() => setEvidenziato(null)}
            >
              ✕
            </button>
          </div>
        ) : null}
        {/* In basso ciò che si legge: la legenda a sinistra, il tempo a destra. */}
        {confronta ? null : (
        <div className="map-pila map-pila-basso">
          <div className="map-legenda">
            {config.demo ? (
              <>
                <LivelloAttivo orizzonte={orizzonte} zoom={area?.zoom ?? config.defaultZoom} />
                <LegendaZen />
              </>
            ) : (
              <LegendPanel />
            )}
          </div>
          {config.demo ? null : <Timeline orizzonte={orizzonte} onCambia={setOrizzonte} />}
        </div>
        )}
        {selected && !confronta ? (
          <div
            className={`ispettore ${puntoIspettore ? "" : "is-angolo"}`}
            style={puntoIspettore ?? undefined}
          >
            {selected.previsto ? <TestaPrevista p={selected.previsto} /> : null}
            <CellPopup
              cellId={selected.cellId}
              lon={selected.lon}
              lat={selected.lat}
              priority={selected.priority}
              exposure={selected.exposure}
              place={selected.place}
              apriSu={link.cella?.cellId === selected.cellId ? link.pericolo : undefined}
              onDismiss={() => setSelected(null)}
            />
          </div>
        ) : null}
      </div>
    </>
  );

  return (
    <div
      className={`app-shell ${page === "home" ? "is-home" : ""} ${
        page === "dashboard" ? "is-dashboard" : ""
      }`}
    >
      <a
        className="skip-link"
        href="#contenuto"
        onClick={(e) => {
          // L'hash è la rotta: un'ancora vera porterebbe alla home.
          e.preventDefault();
          document.getElementById("contenuto")?.focus();
        }}
      >
        {t.saltaAlContenuto}
      </a>
      {config.demo ? (
        <TestataZen>
          <header className="app-header">
            <a className="brand" href="#/">
              <span className="brand-name">Limen</span>
            </a>
            <AppNav page={page} />
            <SelettoreLingua />
          </header>
          <FasciaDemo />
          {page === "dashboard" ? <SituationBar /> : null}
        </TestataZen>
      ) : (
        <>
          <header className="app-header">
            <a className="brand" href="#/">
              <img src={`${import.meta.env.BASE_URL}logo.png`} alt="" className="app-logo" height={36} />
              <span className="brand-name">Limen</span>
              <span className="brand-tag">{t.tag}</span>
            </a>
            <AppNav page={page} />
            <div className="header-spazio" />
            {cercaComune}
            <FreshnessBadge />
            <AvvisoAi />
            <SelettoreLingua />
            <SelettoreTema />
          </header>
          {page === "dashboard" ? <SituationBar /> : null}
        </>
      )}

      <main
        id="contenuto"
        tabIndex={-1}
        className={`app-main ${page === "dashboard" ? "is-dashboard" : ""}`}
      >
      <ErroreLocale chiave={page}>
        {page === "home" ? (
          <HomePage />
        ) : page === "regioni" ? (
          <div className="explainer-area">
            <RegioniPage />
          </div>
        ) : page === "verifiche" ? (
          <div className="explainer-area">
            <VerifichePage />
          </div>
        ) : page === "atlante" ? (
          <div className="explainer-area">
            <EventsAtlasPage />
          </div>
        ) : page === "workspace" ? (
          <div className="explainer-area">
            <WorkspacePage />
          </div>
        ) : page === "livelli" ? (
          <div className="explainer-area">
            <LayerCataloguePage />
          </div>
        ) : page === "guida" ? (
          <div className="explainer-area">
            <SoloItaliano />
            <GuidaPage />
          </div>
        ) : page === "wiki" ? (
          <div className="explainer-area">
            <WikiPage />
          </div>
        ) : page === "algoritmi" ? (
          <div className="explainer-area">
            <AlgoritmiPage />
          </div>
        ) : page === "collegamenti" ? (
          <div className="explainer-area">
            <CollegamentiPage />
          </div>
        ) : page === "installare" ? (
          <div className="explainer-area">
            <InstallarePage />
          </div>
        ) : page === "science" ? (
          <div className="explainer-area">
            <SoloItaliano />
            <SciencePage />
          </div>
        ) : page === "lab" ? (
          <LabTodayPage />
        ) : page === "labTechnical" ? (
          <LabDashboardPage />
        ) : page === "laboratorio" ? (
          <div className="explainer-area">
            <LaboratorioPage />
          </div>
        ) : page === "osservatorio" ? (
          <div className="explainer-area">
            <OsservatorioPage />
          </div>
        ) : page === "shadow" ? (
          <div className="explainer-area">
            <ShadowDiagnosticsPage />
          </div>
        ) : page === "integrations" ? (
          <div className="explainer-area">
            <SoloItaliano />
            <IntegrationsPage />
          </div>
        ) : page === "sensori" ? (
          <div className="explainer-area">
            <SensoriPage />
          </div>
        ) : page === "partecipare" ? (
          <div className="explainer-area">
            <PartecipaPage />
          </div>
        ) : page === "privacy" ? (
          <div className="explainer-area">
            <PrivacyPage />
          </div>
        ) : page === "fonti" ? (
          <div className="explainer-area">
            <FontiPage />
          </div>
        ) : page === "notifiche" ? (
          <div className="explainer-area">
            <NotificationsPage />
          </div>
        ) : page === "meteo" ? (
          <div className="explainer-area">
            <WeatherPage />
          </div>
        ) : page === "installazione" ? (
          <div className="explainer-area">
            <InstallazionePage />
          </div>
        ) : (
          dashboard
        )}
      </ErroreLocale>
      {config.demo && page !== "home" && page !== "dashboard" ? <PiePagina /> : null}
      </main>
    </div>
  );
}

export default App;
