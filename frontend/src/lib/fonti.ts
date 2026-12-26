// Le fonti dei dati di Limen (#277, #280): l'elenco unico da cui nasce `#/fonti`.
//
// Una riga per insieme di dati, raggruppate per ruolo: cosa entra nel calcolo
// delle tre probabilità, cosa serve a verificarle, cosa è solo contesto sulla
// mappa. Per ognuna **come si legge** (protocollo, cadenza, dove finisce) e
// **come la usa Limen** (la trasformazione e i numeri, dai YAML dei pericoli:
// cambiare un peso là senza cambiarlo qui rende la pagina falsa). Licenza e
// titolare dei dati del territorio ripetono `src/limen/config/dati.yaml`, il
// catalogo: `tests/unit/test_attribuzioni_spa.py` fallisce se divergono (#491).
//
// I loghi solo dove le regole del titolare li concedono a chi usa i dati: oggi
// OpenStreetMap, e solo come link al progetto. Copernicus li concede dopo una
// registrazione; la Protezione Civile li riserva per legge (art. 30 D.Lgs.
// 1/2018); ISTAT, EEA, ECMWF, NASA ed EFFIS li escludono dal riuso. Per tutti
// gli altri, il nome.

import type { HazardType } from "../types";
import { meteoDwd, meteoEcmwf } from "./attribuzioni";
import type { Lingua } from "./i18n";

export type RuoloFonte =
  "calcolo" | "verifica" | "contesto" | "base" | "valutazione";

/** Il servizio Copernicus da cui viene il dato, per il riquadro di provenienza. */
export type ServizioCopernicus = "CEMS" | "CLMS" | "C3S" | "EFFIS";

type Testo = Record<Lingua, string>;

export interface Logo {
  /** Sotto `public/`. */
  file: string;
  /** Le regole d'uso del titolare, che ne permettono l'uso qui. */
  regole: string;
  /** La nota che le regole chiedono accanto al logo. */
  nota: Testo;
}

/** Come ci si procura il dato: la scheda «Come ottenerla» della pagina Fonti. */
export interface Ottenere {
  /** `libero` senza iscrizione; `registrazione` iscrizione gratuita; `richiesta` serve un consenso. */
  accesso: "libero" | "registrazione" | "richiesta";
  /** In ordine, dal sito al dato in Limen. */
  passi: readonly Testo[];
  /** La pagina d'iscrizione: obbligatoria se `accesso` non è `libero`. */
  registrazione?: string;
  /** La variabile di Limen che porta la chiave o il file. */
  variabile?: string;
  /** Il comando di Limen che lo scarica. */
  comando?: string;
}

export interface Fonte {
  id: string;
  ente: string;
  dataset: Testo;
  ruolo: RuoloFonte;
  /** I pericoli a cui serve; vuoto per la geografia di base. */
  pericoli: readonly HazardType[];
  cosa: Testo;
  /** Protocollo, cadenza, dove finisce in Limen. */
  accesso: Testo;
  /** Come Limen trasforma il dato e quanto pesa. */
  interpretazione: Testo;
  licenza: string;
  /** La dicitura che la licenza chiede, quando ne chiede una precisa. */
  attribuzione?: Testo;
  url: string;
  ottenere: Ottenere;
  /** Cosa succede al calcolo o alla mappa se manca. */
  senza: Testo;
  /** Gira solo dove chi ospita Limen ha il file o la chiave. */
  facoltativa?: boolean;
  /** Dato aperto del programma europeo Copernicus. */
  copernicus?: ServizioCopernicus;
  logo?: Logo;
}

const t = (it: string, en: string): Testo => ({ it, en });

export const NOME_RUOLO: Record<RuoloFonte, Testo> = {
  calcolo: t("Entrano nel calcolo", "Used in the computation"),
  verifica: t("Servono a verificare", "Used to verify"),
  contesto: t("Contesto sulla mappa", "Context on the map"),
  base: t("Geografia di base", "Base geography"),
  valutazione: t("In valutazione", "Under evaluation"),
};

export const SPIEGAZIONE_RUOLO: Record<RuoloFonte, Testo> = {
  calcolo: t(
    "Questi dati diventano i numeri della mappa: senza, il punteggio di una cella cambia o diventa «non misurato».",
    'These data become the numbers on the map: without them, a cell\'s score changes or becomes "not measured".',
  ),
  verifica: t(
    "Gli eventi accaduti davvero e i calcoli ufficiali: servono a tarare le soglie e a misurare Limen, mai a calcolare il punteggio di oggi.",
    "Events that actually happened and official computations: they calibrate the thresholds and measure Limen, never today's score.",
  ),
  contesto: t(
    "Si accendono sulla mappa accanto ai punteggi, per confrontarli; non li cambiano.",
    "They can be switched on next to the scores, to compare; they do not change them.",
  ),
  base: t(
    "La geografia su cui tutto il resto si appoggia.",
    "The geography everything else rests on.",
  ),
  valutazione: t(
    "Fonti verificate ma non ancora acquisite: non entrano in nessun numero finché un backtest non dice che servono.",
    "Sources checked but not yet acquired: they are in no number until a backtest says they help.",
  ),
};

export const ORDINE_RUOLI: readonly RuoloFonte[] = [
  "calcolo",
  "verifica",
  "contesto",
  "base",
  "valutazione",
];

export const NOME_SERVIZIO: Record<ServizioCopernicus, Testo> = {
  CEMS: t("Emergency Management Service", "Emergency Management Service"),
  CLMS: t("Land Monitoring Service", "Land Monitoring Service"),
  C3S: t("Climate Change Service", "Climate Change Service"),
  EFFIS: t(
    "European Forest Fire Information System",
    "European Forest Fire Information System",
  ),
};

const COPERNICUS_CEMS = t(
  "Contiene informazioni modificate del Copernicus Emergency Management Service",
  "Contains modified Copernicus Emergency Management Service information",
);
const COPERNICUS_C3S = t(
  "Contiene informazioni modificate del Copernicus Climate Change Service",
  "Contains modified Copernicus Climate Change Service information",
);
const OPEN_METEO = t(
  "Weather data by Open-Meteo.com",
  "Weather data by Open-Meteo.com",
);
const COPERNICUS_CLMS = t(
  "Generated using European Union's Copernicus Land Monitoring Service information",
  "Generated using European Union's Copernicus Land Monitoring Service information",
);

export const FONTI: readonly Fonte[] = [
  // --- calcolo: il tempo -----------------------------------------------------
  {
    id: "open-meteo",
    ente: "Open-Meteo",
    dataset: t(
      "Previsioni meteo dei modelli europei (ECMWF, DWD ICON) e, per la forbice fra modelli, Météo-France, NOAA GFS ed ECMWF AIFS",
      "Weather forecasts from European models (ECMWF, DWD ICON) and, for the spread between models, Météo-France, NOAA GFS and ECMWF AIFS",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide", "flood", "wildfire"],
    cosa: t(
      "Pioggia oraria, umidità del suolo, neve, temperatura, umidità dell'aria e vento.",
      "Hourly rain, soil moisture, snow, temperature, humidity and wind.",
    ),
    accesso: t(
      "API REST, da un'istanza propria sul server quando c'è. A ogni giro orario: 48 ore di pioggia per nodo e umidità del suolo; alle 11 UTC (mezzogiorno solare) temperatura, umidità, vento e la pioggia delle 24 ore prima per la catena dell'indice incendi (tabella fwi_state).",
      "REST API, from a self-hosted instance when there is one. Every hourly run: 48 hours of rain per node and soil moisture; at 11 UTC (solar noon) temperature, humidity, wind and the previous 24 hours of rain for the fire-index chain (fwi_state table).",
    ),
    interpretazione: t(
      "Frana, componente meteo M = 0,45 pioggia delle 24 ore rispetto a quella rara per quel punto (dove manca, la soglia di Caine) + 0,30 pioggia dei 30 giorni + 0,25 umidità del suolo, più la pioggia sulla neve (fino a +0,15). Alluvione: la pioggia delle 72 ore per nodo, da 40 mm (inizio) a 120 mm (pieno), smorzata se il suolo è asciutto. Incendio: gli ingressi della catena FWI canadese (Van Wagner 1987).",
      "Landslide, weather component M = 0.45 rain of the last 24 hours compared with what is rare at that point (where missing, the Caine threshold) + 0.30 rain of the last 30 days + 0.25 soil moisture, plus rain on snow (up to +0.15). Flood: 72-hour rain per node, from 40 mm (onset) to 120 mm (full), damped when the soil is dry. Wildfire: the inputs of the Canadian FWI chain (Van Wagner 1987).",
    ),
    licenza: "CC BY 4.0",
    attribuzione: t(
      `${meteoEcmwf(undefined, "it")} ${meteoDwd("it")}`,
      `${meteoEcmwf(undefined, "en")} ${meteoDwd("en")}`,
    ),
    url: "https://open-meteo.com",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Senza configurare niente Limen usa l'API pubblica, che ha un tetto di 10.000 chiamate al giorno: tutta l'Italia lo esaurisce.",
          "With nothing configured Limen uses the public API, capped at 10,000 calls a day: the whole of Italy uses it up.",
        ),
        t(
          "Per un'istanza propria avvia il profilo meteo: lo script la prova e la scrive nella configurazione.",
          "For your own instance start the weather profile: the script tests it and writes it into the configuration.",
        ),
        t(
          "In alternativa indica gli indirizzi nelle variabili OPENMETEO__*_URL.",
          "Otherwise set the addresses in the OPENMETEO__*_URL variables.",
        ),
      ],
      variabile: "OPENMETEO__FORECAST_URL",
      comando: "scripts/weather_profile.sh",
    },
    senza: t(
      "Senza pioggia la frana diventa «non misurata», e così l'alluvione se manca anche la portata e il radar non ha già visto almeno 40 mm in 24 ore. L'incendio diventa «non misurato» senza temperatura, umidità e vento; se manca solo la pioggia resta misurato e risulta più alto.",
      'Without rain the landslide becomes "not measured", and so does the flood if river discharge is missing too and the radar has not already seen at least 40 mm in 24 hours. Wildfire becomes "not measured" without temperature, humidity and wind; if only rain is missing it stays measured and reads higher.',
    ),
  },
  {
    id: "rianalisi",
    ente: "ECMWF / Copernicus Climate Change Service",
    dataset: t(
      "Rianalisi ERA5, ERA5-Land e CERRA (via Open-Meteo)",
      "ERA5, ERA5-Land and CERRA reanalyses (via Open-Meteo)",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide", "flood", "wildfire"],
    cosa: t(
      "Il tempo del passato, ricostruito.",
      "Past weather, reconstructed.",
    ),
    accesso: t(
      "Archivio di Open-Meteo. A ogni giro: la pioggia degli ultimi 30 giorni. Una tantum: l'avvio della catena incendi (limen fwi-backfill), le climatologie, i backtest.",
      "Open-Meteo archive. Every run: the rain of the last 30 days. One-off: the fire-chain start (limen fwi-backfill), the climatologies, the backtests.",
    ),
    interpretazione: t(
      "La pioggia dei 30 giorni entra nella componente M delle frane con una sigmoide centrata su 80 mm. Lo storico avvia la catena FWI dal 1° aprile e dà i percentili mensili per il «rispetto al solito»; nei backtest rigioca gli eventi del catalogo.",
      'The 30-day rain enters the landslide M component through a sigmoid centred on 80 mm. The archive starts the FWI chain on 1 April and gives the monthly percentiles for "compared with usual"; in the backtests it replays the catalogued events.',
    ),
    licenza: "Licenza Copernicus",
    attribuzione: COPERNICUS_C3S,
    url: "https://cds.climate.copernicus.eu",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve una chiave: la rianalisi arriva dall'archivio di Open-Meteo.",
          "No key is needed: the reanalysis comes from the Open-Meteo archive.",
        ),
        t(
          "Con un'istanza propria indica l'archivio nella variabile OPENMETEO__ARCHIVE_URL.",
          "With your own instance set the archive in OPENMETEO__ARCHIVE_URL.",
        ),
        t(
          "Avvia una volta la catena dell'indice incendi con il comando qui sotto.",
          "Start the fire-index chain once with the command below.",
        ),
      ],
      variabile: "OPENMETEO__ARCHIVE_URL",
      comando: "limen fwi-backfill",
    },
    senza: t(
      "Senza la pioggia dei 30 giorni le frane usano un valore neutro. Senza il riferimento storico l'innesco torna alla soglia di Caine e una cella può salire a «Moderato» anche senza pioggia forte. La catena incendi è più corta e resta segnata «in assestamento».",
      'Without the 30-day rain landslides use a neutral value. Without the historical reference the trigger goes back to the Caine threshold and a cell can reach "Moderate" even without heavy rain. The fire chain is shorter and stays marked as "settling".',
    ),
    copernicus: "C3S",
  },
  {
    id: "open-meteo-marine",
    ente: "Open-Meteo",
    dataset: t(
      "Previsione del moto ondoso (Marine API)",
      "Wave forecast (Marine API)",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide"],
    cosa: t(
      "L'altezza d'onda dei prossimi tre giorni.",
      "Wave height for the next three days.",
    ),
    accesso: t(
      "API REST, a ogni giro delle frane, al centro della regione.",
      "REST API, every landslide run, at the centre of the region.",
    ),
    interpretazione: t(
      "Mareggiata = altezza massima / 4 m. Entra solo nel termine idrologico H delle frane (peso 0,03), insieme a pioggia e fiumi; il motore dell'alluvione non la usa.",
      "Storm surge = maximum height / 4 m. It enters only the landslide hydrological term H (weight 0.03), together with rain and rivers; the flood engine does not use it.",
    ),
    licenza: "CC BY 4.0",
    attribuzione: OPEN_METEO,
    url: "https://open-meteo.com/en/docs/marine-weather-api",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Limen la chiede da sé a ogni giro delle frane.",
          "Limen asks for it by itself at every landslide run.",
        ),
        t(
          "Con un'istanza propria indica l'indirizzo nella variabile OPENMETEO__MARINE_URL.",
          "With your own instance set the address in OPENMETEO__MARINE_URL.",
        ),
      ],
      variabile: "OPENMETEO__MARINE_URL",
    },
    senza: t(
      "La mareggiata vale zero nel termine idrologico delle frane (peso 0,03): il punteggio cambia di poco.",
      "Storm surge counts zero in the landslide hydrological term (weight 0.03): the score changes a little.",
    ),
  },
  {
    id: "dpc-radar",
    ente: "Dipartimento della Protezione Civile",
    dataset: t(
      "Radar meteorologico nazionale: SRI e «Merging» (radar corretto con i pluviometri)",
      'National weather radar: SRI and "Merging" (radar corrected with rain gauges)',
    ),
    ruolo: "calcolo",
    pericoli: ["landslide", "flood", "wildfire"],
    cosa: t(
      "La pioggia che sta cadendo e quella già caduta.",
      "The rain falling now and the rain already fallen.",
    ),
    accesso: t(
      "API REST della Protezione Civile. L'intensità SRI ogni 15 minuti; la cumulata «Merging» delle 24 ore a ogni giro dell'alluvione e ogni notte per la catena incendi; un archivio locale per le verifiche.",
      'Civil Protection REST API. SRI intensity every 15 minutes; the 24-hour "Merging" accumulation every flood run and every night for the fire chain; a local archive for the checks.',
    ),
    interpretazione: t(
      "Oltre 30 mm/h su almeno tre pixel di una regione, Limen la ricalcola subito. Alluvione: pioggia = il massimo fra le 72 ore previste e le 24 ore osservate più le 48 previste (mediana 3×3 sul centro della cella; un salto oltre 150 mm diventa «non misurato»). Incendio: rifà gli ultimi tre giorni della catena con la pioggia misurata.",
      'Above 30 mm/h on at least three pixels of a region, Limen recomputes it at once. Flood: rain = the larger of the 72 forecast hours and the 24 observed hours plus the 48 forecast (3×3 median at the cell centre; a jump above 150 mm becomes "not measured"). Wildfire: it redoes the last three days of the chain with measured rain.',
    ),
    licenza: "CC BY-SA 4.0",
    url: "https://radar.protezionecivile.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il servizio di Limen lo legge da sé, ogni 15 minuti.",
          "The Limen worker reads it by itself, every 15 minutes.",
        ),
        t(
          "Per tenere uno storico locale, indica una cartella in RADAR_ARCHIVE__CARTELLA: il DPC conserva solo alcuni mesi.",
          "To keep a local archive, set a folder in RADAR_ARCHIVE__CARTELLA: the DPC only keeps a few months.",
        ),
      ],
      variabile: "RADAR_ARCHIVE__CARTELLA",
      comando: "limen radar-archive",
    },
    senza: t(
      "L'alluvione e la catena incendi usano solo la pioggia dei modelli: un nubifragio già caduto può non entrare nel conto, e la cella sembra calma. Un temporale non fa ricalcolare subito la regione.",
      "Floods and the fire chain use model rain only: a downpour that has already fallen may not be counted, and the cell looks calm. A storm does not trigger an immediate recomputation.",
    ),
  },
  {
    id: "glofas",
    ente: "Copernicus Emergency Management Service",
    dataset: t(
      "GloFAS, previsione di portata dei fiumi",
      "GloFAS, river discharge forecast",
    ),
    ruolo: "calcolo",
    pericoli: ["flood", "landslide"],
    cosa: t(
      "La portata dei fiumi prevista a sette giorni e quella ordinaria di ogni fiume.",
      "River discharge forecast at seven days and each river's ordinary flow.",
    ),
    accesso: t(
      "Due strade aperte: la Flood API di Open-Meteo, e l'Early Warning Data Store di Copernicus (API con chiave gratuita) che serve la stessa corsa a griglia: una corsa al giorno (00 UTC), che Limen cerca a ogni previsione per cella (02, 08, 14, 20 UTC). La piena ordinaria di ogni nodo (90° percentile di due anni) si costruisce di notte (tabella glofas_riferimento).",
      "Two open routes: the Open-Meteo Flood API, and the Copernicus Early Warning Data Store (API with a free key) that serves the same run as a grid: one run a day (00 UTC), which Limen looks for at every per-cell forecast (02, 08, 14, 20 UTC). Each node's ordinary high flow (90th percentile of two years) is built at night (glofas_riferimento table).",
    ),
    interpretazione: t(
      "Rapporto = picco previsto / piena ordinaria di quel nodo: da 1,6 il ramo fluviale si accende, a 10 è pieno. Un nodo senza riferimento non dà zero, dà «non so quanto è grande questo fiume». Alluvione = suscettibilità × il massimo fra pioggia e fiume.",
      "Ratio = forecast peak / that node's ordinary high flow: the fluvial branch starts at 1.6 and is full at 10. A node without a reference does not give zero, it gives \"I don't know how big this river is\". Flood = susceptibility × the larger of rain and river.",
    ),
    licenza: "Licenza CEMS-Floods",
    attribuzione: COPERNICUS_CEMS,
    url: "https://global-flood.emergency.copernicus.eu",
    ottenere: {
      accesso: "registrazione",
      passi: [
        t(
          "La chiave è facoltativa: senza, Limen legge GloFAS dalla Flood API di Open-Meteo.",
          "The key is optional: without it Limen reads GloFAS from the Open-Meteo Flood API.",
        ),
        t(
          "Per la via Copernicus crea un account ECMWF sull'Early Warning Data Store e copia il token dalla pagina qui sotto.",
          "For the Copernicus route create an ECMWF account on the Early Warning Data Store and copy the token from the page below.",
        ),
        t(
          "Accetta una volta la licenza CEMS-Floods in fondo al modulo di scarico del dataset cems-glofas-forecast.",
          "Accept the CEMS-Floods licence once, at the bottom of the download form of the cems-glofas-forecast dataset.",
        ),
        t(
          "Metti il token in COPERNICUS__EWDS_KEY nel file .env.",
          "Put the token in COPERNICUS__EWDS_KEY in the .env file.",
        ),
        t(
          "La piena ordinaria dei nodi si costruisce di notte, o con il comando qui sotto.",
          "Each node's ordinary high flow is built at night, or with the command below.",
        ),
      ],
      registrazione: "https://ewds.climate.copernicus.eu/how-to-api",
      variabile: "COPERNICUS__EWDS_KEY",
      comando: "limen glofas-references",
    },
    senza: t(
      "Senza chiave resta Open-Meteo. Senza nessuna portata l'alluvione si calcola solo sulla pioggia, e senza neanche la pioggia la cella è «non misurata».",
      'Without a key Open-Meteo remains. With no discharge at all floods are computed on rain only, and without rain too the cell is "not measured".',
    ),
    copernicus: "CEMS",
  },
  // --- calcolo: il terreno ---------------------------------------------------
  {
    id: "ispra-iffi",
    ente: "ISPRA",
    dataset: t(
      "IFFI, Inventario dei Fenomeni Franosi in Italia (IdroGEO)",
      "IFFI, Italian Landslide Inventory (IdroGEO)",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide"],
    cosa: t("Le frane già censite.", "The landslides already mapped."),
    accesso: t(
      "Servizio WFS di IdroGEO ogni lunedì, oppure il database nazionale caricato sul server; il valore per cella si ricalcola quando la fonte cambia.",
      "IdroGEO WFS service every Monday, or the national database loaded on the server; the per-cell value is recomputed when the source changes.",
    ),
    interpretazione: t(
      "Quante frane cadono entro 500 m dalla cella, saturando a 8. È il peso più grande della suscettibilità S delle frane: 0,375.",
      "How many landslides fall within 500 m of the cell, saturating at 8. It is the largest weight of the landslide susceptibility S: 0.375.",
    ),
    licenza: "CC BY-SA 4.0",
    attribuzione: t(
      "ISPRA – Regione, Inventario dei Fenomeni Franosi in Italia (IFFI), idrogeo.isprambiente.it",
      "ISPRA – Regione, Inventario dei Fenomeni Franosi in Italia (IFFI), idrogeo.isprambiente.it",
    ),
    url: "https://idrogeo.isprambiente.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Lancia lo script di carico: scarica l'inventario da IdroGEO e calcola il valore per cella.",
          "Run the loading script: it downloads the inventory from IdroGEO and computes the per-cell value.",
        ),
      ],
      comando: "scripts/load_static_data.sh",
    },
    senza: t(
      "Il punteggio cambia: il termine delle frane passate vale zero, la suscettibilità scende e la cella segnala il dato mancante.",
      "The score changes: the past-landslide term counts zero, susceptibility drops and the cell reports the missing input.",
    ),
  },
  {
    id: "ispra-pai",
    ente: "ISPRA",
    dataset: t(
      "Mosaicatura nazionale della pericolosità da frana PAI",
      "National mosaic of PAI landslide hazard",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide"],
    cosa: t(
      "La classe ufficiale di pericolosità delle Autorità di bacino.",
      "The official hazard class of the River Basin Authorities.",
    ),
    accesso: t(
      "Come l'IFFI: WFS di IdroGEO o database nazionale, valore per cella al bootstrap.",
      "As for IFFI: IdroGEO WFS or national database, per-cell value at bootstrap.",
    ),
    interpretazione: t(
      "La classe più alta che tocca la cella: aree di attenzione 0,20, P1 0,40, P2 0,60, P3 0,80, P4 1,00. Peso nella suscettibilità S: 0,225.",
      "The highest class touching the cell: attention areas 0.20, P1 0.40, P2 0.60, P3 0.80, P4 1.00. Weight in susceptibility S: 0.225.",
    ),
    licenza: "CC BY 4.0",
    attribuzione: t(
      "ISPRA - Mosaicatura nazionale delle aree a pericolosità da frana PAI (v. 5.0 – 2024) – Piattaforma IdroGEO",
      "ISPRA - Mosaicatura nazionale delle aree a pericolosità da frana PAI (v. 5.0 – 2024) – Piattaforma IdroGEO",
    ),
    url: "https://idrogeo.isprambiente.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Lancia lo script di carico: scarica il mosaico da IdroGEO e calcola la classe per cella.",
          "Run the loading script: it downloads the mosaic from IdroGEO and computes the per-cell class.",
        ),
      ],
      comando: "scripts/load_static_data.sh",
    },
    senza: t(
      "Il punteggio cambia: il termine PAI vale zero e la cella segnala il dato mancante.",
      "The score changes: the PAI term counts zero and the cell reports the missing input.",
    ),
  },
  {
    id: "ispra-idraulica",
    ente: "ISPRA",
    dataset: t(
      "Mosaicatura nazionale della pericolosità idraulica",
      "National mosaic of hydraulic hazard",
    ),
    ruolo: "calcolo",
    pericoli: ["flood", "landslide"],
    cosa: t(
      "Dove l'acqua è già stata studiata arrivare.",
      "Where water has been studied to reach.",
    ),
    accesso: t(
      "Dal database nazionale caricato sul server, valore per cella al bootstrap.",
      "From the national database loaded on the server, per-cell value at bootstrap.",
    ),
    interpretazione: t(
      "Suscettibilità all'allagamento: P3 0,80, P2 0,60, P1 0,40; una cella non studiata vale 0,15 (non studiata non vuol dire non allagabile), sotto 0,05 l'acqua non arriva e il punteggio è zero. Moltiplica la spinta di pioggia e fiume. Nelle frane pesa 0,03 nel termine H.",
      "Flood susceptibility: P3 0.80, P2 0.60, P1 0.40; an unstudied cell is 0.15 (unstudied does not mean it cannot flood), below 0.05 water does not reach and the score is zero. It multiplies the push of rain and river. In landslides it weighs 0.03 in term H.",
    ),
    licenza: "CC BY-SA 4.0",
    attribuzione: t(
      "ISPRA - Mosaicatura delle aree a pericolosità idraulica (v. 5.0 – 2020), https://idrogeo.isprambiente.it",
      "ISPRA - Mosaicatura delle aree a pericolosità idraulica (v. 5.0 – 2020), https://idrogeo.isprambiente.it",
    ),
    url: "https://idrogeo.isprambiente.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Lancia lo script di carico: scarica il mosaico da IdroGEO e calcola la classe per cella.",
          "Run the loading script: it downloads the mosaic from IdroGEO and computes the per-cell class.",
        ),
      ],
      comando: "scripts/load_static_data.sh",
    },
    senza: t(
      "Ogni cella vale 0,15 come non studiata: una piena di fiume non supera mai «Basso», anche se la cella risulta misurata. Solo la pioggia su terreno piatto e costruito può salire di più; il termine idrologico delle frane vale zero.",
      'Every cell counts 0.15 as unstudied: a river flood never goes above "Low", even though the cell reads as measured. Only rain on flat built-up ground can go higher; the landslide hydrological term is zero.',
    ),
    facoltativa: true,
  },
  {
    id: "mase-geologia",
    ente: "Ministero dell'Ambiente e della Sicurezza Energetica, Geoportale Nazionale",
    dataset: t(
      "Carta geolitologica d'Italia 1:500.000",
      "Geolithological map of Italy 1:500,000",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide"],
    cosa: t("La roccia sotto la cella.", "The rock under the cell."),
    accesso: t("File locale, al bootstrap.", "Local file, at bootstrap."),
    interpretazione: t(
      "La litologia che copre più area della cella, con un peso: argille 0,85, flysch 0,80, argilloscisti 0,75, marne 0,70, sabbie e conglomerati 0,65, alluvioni 0,55, calcari e dolomie 0,30. Le altre rocce, fra cui complessi caotici e graniti, valgono 0,5. Peso nella suscettibilità S: 0,10.",
      "The lithology covering most of the cell, with a weight: clays 0.85, flysch 0.80, argillites 0.75, marls 0.70, sands and conglomerates 0.65, alluvium 0.55, limestones and dolomites 0.30. The other rocks, chaotic complexes and granites among them, count 0.5. Weight in susceptibility S: 0.10.",
    ),
    licenza: "CC BY 4.0",
    attribuzione: t(
      "Ministero dell'Ambiente e della Sicurezza Energetica, Geoportale Nazionale",
      "Ministero dell'Ambiente e della Sicurezza Energetica, Geoportale Nazionale",
    ),
    url: "https://gn.mase.gov.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Lancia lo script di carico: scarica la carta e calcola la litologia per cella.",
          "Run the loading script: it downloads the map and computes the lithology per cell.",
        ),
        t(
          "Se hai già lo shapefile, indicalo in LIMEN_GEOLOGICAL_SHAPEFILE.",
          "If you already have the shapefile, point LIMEN_GEOLOGICAL_SHAPEFILE to it.",
        ),
      ],
      variabile: "LIMEN_GEOLOGICAL_SHAPEFILE",
      comando: "scripts/load_static_data.sh",
    },
    senza: t(
      "Il punteggio delle frane cambia: il termine della roccia vale zero e la cella segnala il dato mancante.",
      "The landslide score changes: the rock term counts zero and the cell reports the missing input.",
    ),
    facoltativa: true,
  },
  {
    id: "cnr-irpi-dtm",
    ente: "CNR-IRPI",
    dataset: t(
      "HR-DTM Italia 5 m, versione 1.3 (Panza et al.); in alternativa TINITALY 10 m (INGV)",
      "HR-DTM of Italy 5 m, version 1.3 (Panza et al.); TINITALY 10 m (INGV) as an alternative",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide", "wildfire", "flood"],
    cosa: t("La forma del terreno.", "The shape of the ground."),
    accesso: t(
      "File locale, al bootstrap: pendenza media, esposizione e curvatura per cella.",
      "Local file, at bootstrap: mean slope, aspect and curvature per cell.",
    ),
    interpretazione: t(
      "Frana: pendenza / 45°, peso 0,30 nella suscettibilità. Incendio: pendenza / 35°, peso 0,15 (il fuoco corre in salita). Alluvione: dove il terreno è piatto (sotto 15°) e costruito, una cella non studiata sale fino a 0,80.",
      "Landslide: slope / 45°, weight 0.30 in susceptibility. Wildfire: slope / 35°, weight 0.15 (fire runs uphill). Flood: where the ground is flat (below 15°) and built up, an unstudied cell rises up to 0.80.",
    ),
    licenza: "CC BY 4.0",
    attribuzione: t(
      "Panza et al., CNR-IRPI, HR-DTM of Italy 5 m v1.3, doi:10.5281/zenodo.24009736",
      "Panza et al., CNR-IRPI, HR-DTM of Italy 5 m v1.3, doi:10.5281/zenodo.24009736",
    ),
    url: "https://zenodo.org/records/24009736",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Lancia lo script di carico: se non indichi un file, scarica il DTM a 5 m da Zenodo (34 GB).",
          "Run the loading script: if you point to no file, it downloads the 5 m DTM from Zenodo (34 GB).",
        ),
        t(
          "Se hai già un DTM, anche TINITALY a 10 m, indicalo in LIMEN_DEM_RASTER.",
          "If you already have a DTM, TINITALY at 10 m too, point LIMEN_DEM_RASTER to it.",
        ),
      ],
      variabile: "LIMEN_DEM_RASTER",
      comando: "scripts/load_static_data.sh",
    },
    senza: t(
      "Il punteggio cambia: la pendenza vale zero per frane e incendi, e l'alluvione non riconosce il terreno piatto e costruito.",
      "The score changes: slope counts zero for landslides and wildfire, and floods do not recognise flat built-up ground.",
    ),
    facoltativa: true,
  },
  {
    id: "corine",
    ente: "Copernicus Land Monitoring Service / EEA",
    dataset: t("CORINE Land Cover 2018", "CORINE Land Cover 2018"),
    ruolo: "calcolo",
    pericoli: ["wildfire", "landslide", "flood"],
    cosa: t("L'uso del suolo.", "Land use."),
    accesso: t(
      "File locale, al bootstrap: la classe prevalente di ogni cella.",
      "Local file, at bootstrap: the prevailing class of each cell.",
    ),
    interpretazione: t(
      "Incendio, combustibile (peso 0,60): conifere 1,00, macchia e sclerofille 0,85-0,90, praterie 0,79, vegetazione rada 0,73, boschi di latifoglie 0,65, prati 0,64, coltivi 0,35, città 0,05, rocce nude 0,05, acque 0. Incendio = FWI normalizzato × (0,25 + 0,60 combustibile + 0,15 pendenza). Città e infrastrutture vicine alzano la priorità di un'allerta, non il punteggio.",
      "Wildfire, fuel (weight 0.60): conifers 1.00, scrub and sclerophyll 0.85-0.90, grassland 0.79, sparse vegetation 0.73, broadleaf woods 0.65, meadows 0.64, crops 0.35, towns 0.05, bare rock 0.05, water 0. Wildfire = normalised FWI × (0.25 + 0.60 fuel + 0.15 slope). Nearby towns and infrastructure raise an alert's priority, not the score.",
    ),
    licenza: "Copernicus, accesso libero (Reg. UE 1159/2013)",
    attribuzione: COPERNICUS_CLMS,
    url: "https://land.copernicus.eu/en/products/corine-land-cover",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Lancia lo script di carico: scarica CORINE 2018 e calcola la classe di ogni cella.",
          "Run the loading script: it downloads CORINE 2018 and computes each cell's class.",
        ),
        t(
          "Se hai già il raster, indicalo in LIMEN_CORINE_RASTER.",
          "If you already have the raster, point LIMEN_CORINE_RASTER to it.",
        ),
      ],
      variabile: "LIMEN_CORINE_RASTER",
      comando: "scripts/load_static_data.sh",
    },
    senza: t(
      "Il punteggio incendio cambia: ogni cella ha lo stesso combustibile di riserva (0,35). Si perde anche la vicinanza agli abitati per le allerte.",
      "The wildfire score changes: every cell gets the same fallback fuel (0.35). Nearness to towns for alerts is lost too.",
    ),
    facoltativa: true,
    copernicus: "CLMS",
  },
  {
    id: "imperviousness",
    ente: "Copernicus Land Monitoring Service",
    dataset: t(
      "HRL Imperviousness Density 2018",
      "HRL Imperviousness Density 2018",
    ),
    ruolo: "calcolo",
    pericoli: ["flood"],
    cosa: t(
      "Quanto suolo è asfaltato o costruito.",
      "How much soil is sealed.",
    ),
    accesso: t(
      "Servizio ImageServer dell'Agenzia europea dell'ambiente, aperto e senza account, a 100 m; poi il bootstrap fa la media per cella. A dicembre 2026 il servizio non risponde: chi installa ora resta senza questo dato.",
      "European Environment Agency ImageServer, open and without an account, at 100 m; then the bootstrap averages it per cell. In December 2026 the service does not answer: a new installation goes without this data.",
    ),
    interpretazione: t(
      "Solo il ramo pluviale dell'alluvione: la pioggia vale fino a 1,6 volte dove il suolo è tutto sigillato (1 + 0,6 × quota impermeabile); e una cella non studiata, piatta e costruita per almeno il 30 %, ha suscettibilità fino a 0,80.",
      "Only the pluvial branch of floods: rain counts up to 1.6 times where the soil is fully sealed (1 + 0.6 × sealed share); and an unstudied cell that is flat and at least 30% built up has susceptibility up to 0.80.",
    ),
    licenza: "Copernicus, accesso libero (Reg. UE 1159/2013)",
    attribuzione: COPERNICUS_CLMS,
    url: "https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Scarica il raster con il comando qui sotto (lo fa anche lo script di carico).",
          "Download the raster with the command below (the loading script does it too).",
        ),
        t(
          "Indica il file in LIMEN_IMPERVIOUSNESS_RASTER.",
          "Point LIMEN_IMPERVIOUSNESS_RASTER to the file.",
        ),
        t(
          "Lancia scripts/load_static_data.sh per calcolare la media per cella.",
          "Run scripts/load_static_data.sh to compute the per-cell average.",
        ),
      ],
      variabile: "LIMEN_IMPERVIOUSNESS_RASTER",
      comando: "limen imperviousness-fetch",
    },
    senza: t(
      "Il punteggio alluvione cambia: la pioggia non viene amplificata sul suolo costruito e le aree urbane non studiate restano basse.",
      "The flood score changes: rain is not amplified on sealed soil and unstudied urban areas stay low.",
    ),
    facoltativa: true,
    copernicus: "CLMS",
  },
  {
    id: "water-wetness",
    ente: "Copernicus Land Monitoring Service",
    dataset: t("HRL Water and Wetness 2018", "HRL Water and Wetness 2018"),
    ruolo: "calcolo",
    pericoli: ["flood"],
    cosa: t(
      "Dove il satellite ha visto acqua o terreno umido solo per una parte dell'anno (2009-2015).",
      "Where satellites saw water or wet ground for only part of the year (2009-2015).",
    ),
    accesso: t(
      "Servizio ImageServer dell'Agenzia europea dell'ambiente, aperto e senza account, a 50 m; poi il bootstrap conta la quota per cella.",
      "European Environment Agency ImageServer, open and without an account, at 50 m; then the bootstrap computes the share per cell.",
    ),
    interpretazione: t(
      "Per ora solo una misura: il fattore che ne nasce è spento (#420). Acceso, varrebbe solo dentro le aree a pericolo idraulico: la suscettibilità della classe ISPRA andrebbe da 0,925 volte, dove l'acqua temporanea non si è mai vista, a 1,25 volte, dove copre almeno il 15 % della cella.",
      "For now only a measurement: the factor built on it is switched off (#420). Switched on, it would act only inside hydraulic hazard areas: the ISPRA class susceptibility would range from 0.925 times, where temporary water was never seen, to 1.25 times, where it covers at least 15% of the cell.",
    ),
    licenza: "Copernicus, accesso libero (Reg. UE 1159/2013)",
    attribuzione: COPERNICUS_CLMS,
    url: "https://land.copernicus.eu/en/products/high-resolution-layer-water-and-wetness",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Scarica il raster con il comando qui sotto (lo fa anche lo script di carico).",
          "Download the raster with the command below (the loading script does it too).",
        ),
        t(
          "Indica il file in LIMEN_WATER_WETNESS_RASTER e lancia scripts/load_static_data.sh.",
          "Point LIMEN_WATER_WETNESS_RASTER to the file and run scripts/load_static_data.sh.",
        ),
      ],
      variabile: "LIMEN_WATER_WETNESS_RASTER",
      comando: "limen water-wetness-fetch",
    },
    senza: t(
      "Il punteggio non cambia: il fattore costruito su questo dato oggi è spento.",
      "The score does not change: the factor built on this data is switched off today.",
    ),
    facoltativa: true,
    copernicus: "CLMS",
  },
  {
    id: "egms",
    ente: "Copernicus Land Monitoring Service",
    dataset: t(
      "EGMS, European Ground Motion Service (interferometria radar)",
      "EGMS, European Ground Motion Service (radar interferometry)",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide"],
    cosa: t(
      "Di quanti millimetri all'anno si muove il suolo.",
      "How many millimetres a year the ground moves.",
    ),
    accesso: t(
      "API dell'archivio CLMS con chiave di servizio, una volta per release (oggi 2020-2025).",
      "CLMS archive API with a service key, once per release (today 2020-2025).",
    ),
    interpretazione: t(
      "Velocità per cella (90° percentile) e numero di punti misurati: solo per il modello di apprendimento automatico sfidante, non per la mappa.",
      "Velocity per cell (90th percentile) and number of measured points: only for the machine-learning challenger, not for the map.",
    ),
    licenza: "Copernicus, uso libero con attribuzione",
    attribuzione: COPERNICUS_CLMS,
    url: "https://egms.land.copernicus.eu",
    ottenere: {
      accesso: "registrazione",
      passi: [
        t(
          "Accedi a land.copernicus.eu con EU Login (l'account europeo, gratuito).",
          "Sign in to land.copernicus.eu with EU Login (the free European account).",
        ),
        t(
          "Nel profilo, sotto «API Tokens», crea una chiave di servizio e salva il file JSON: la guida è qui sotto.",
          'In your profile, under "API Tokens", create a service key and save the JSON file: the guide is below.',
        ),
        t(
          "Indica il file in EGMS_SERVICE_KEY_FILE.",
          "Point EGMS_SERVICE_KEY_FILE to the file.",
        ),
        t(
          "Scarica con il comando qui sotto: la prima volta servono alcuni GB.",
          "Download with the command below: the first time takes several GB.",
        ),
      ],
      registrazione:
        "https://land.copernicus.eu/en/how-to-guides/how-to-download-spatial-data/how-to-download-m2m",
      variabile: "EGMS_SERVICE_KEY_FILE",
      comando: "limen sync-egms",
    },
    senza: t(
      "La mappa non cambia: restano vuoti solo i dati di movimento del modello di apprendimento automatico.",
      "The map does not change: only the ground-motion inputs of the machine-learning model stay empty.",
    ),
    facoltativa: true,
    copernicus: "CLMS",
  },
  {
    id: "osm-reti",
    ente: "OpenStreetMap",
    dataset: t(
      "Strade principali e ferrovie (estratto Geofabrik)",
      "Main roads and railways (Geofabrik extract)",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide", "flood", "wildfire"],
    cosa: t("Strade e ferrovie.", "Roads and railways."),
    accesso: t(
      "File locale, al bootstrap: la distanza di ogni cella.",
      "Local file, at bootstrap: each cell's distance.",
    ),
    interpretazione: t(
      "Esposizione: una strada entro 250 m aggiunge 0,6, entro 1 km 0,3; una ferrovia 0,5 e 0,25. Alza la priorità di un'allerta, non il punteggio.",
      "Exposure: a road within 250 m adds 0.6, within 1 km 0.3; a railway 0.5 and 0.25. It raises an alert's priority, not the score.",
    ),
    licenza: "ODbL",
    attribuzione: t(
      "© OpenStreetMap contributors",
      "© OpenStreetMap contributors",
    ),
    url: "https://www.openstreetmap.org",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il comando qui sotto scarica l'estratto Italia di Geofabrik e ne ricava strade e ferrovie.",
          "The command below downloads the Geofabrik extract of Italy and derives roads and railways.",
        ),
        t(
          "Indica il file delle strade in LIMEN_OSM_ROADS e lancia scripts/load_static_data.sh.",
          "Point LIMEN_OSM_ROADS to the roads file and run scripts/load_static_data.sh.",
        ),
      ],
      variabile: "LIMEN_OSM_ROADS",
      comando: "limen fetch-static",
    },
    senza: t(
      "Il punteggio non cambia. Le allerte e la classifica dei comuni perdono la distanza da strade e ferrovie: resta solo l'indicazione più grossolana di CORINE.",
      "The score does not change. Alerts and the municipality ranking lose the distance from roads and railways: only CORINE's coarser indication remains.",
    ),
    facoltativa: true,
  },
  // --- calcolo: eventi in corso ---------------------------------------------
  {
    id: "ingv-terremoti",
    ente: "INGV",
    dataset: t(
      "Terremoti (servizio FDSN) e ShakeMap",
      "Earthquakes (FDSN service) and ShakeMap",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide"],
    cosa: t(
      "I terremoti dell'ultima settimana.",
      "Earthquakes of the last week.",
    ),
    accesso: t(
      "Servizio FDSN e ShakeMap dell'INGV. Oggi la sincronizzazione non è attiva (#284): la componente sismica vale zero.",
      "INGV FDSN service and ShakeMap. Today the synchronisation is not active (#284): the seismic component is zero.",
    ),
    interpretazione: t(
      "Componente E delle frane (peso 0,15): un terremoto di magnitudo almeno 3,5 nell'ultima settimana scuote il versante, e l'effetto cala in pochi giorni (costante di due giorni). Da correggere con lo scuotimento per cella e la distanza (#284).",
      "Landslide component E (weight 0.15): an earthquake of magnitude 3.5 or more in the last week shakes the slope, and the effect fades within days (two-day constant). To be fixed with per-cell shaking and distance (#284).",
    ),
    licenza: "CC BY 4.0",
    url: "https://terremoti.ingv.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "La sincronizzazione è spenta di serie: per accenderla imposta SCHEDULER__ENABLE_INGV_SYNC=true.",
          "Synchronisation is off by default: to switch it on set SCHEDULER__ENABLE_INGV_SYNC=true.",
        ),
        t(
          "Per scaricare subito usa il comando qui sotto.",
          "To download right away use the command below.",
        ),
      ],
      comando: "limen ingv-sync",
    },
    senza: t(
      "La componente sismica delle frane vale zero: dopo un terremoto il punteggio non sale.",
      "The landslide seismic component is zero: after an earthquake the score does not rise.",
    ),
  },
  {
    id: "effis",
    ente: "EFFIS (Copernicus, JRC)",
    dataset: t("Perimetri delle aree bruciate", "Burnt-area perimeters"),
    ruolo: "calcolo",
    pericoli: ["landslide", "flood", "wildfire"],
    cosa: t("Dove è bruciato e quando.", "Where it burnt and when."),
    accesso: t(
      "Servizio WFS (MapServer) di EFFIS, pubblico e senza credenziali, ogni notte con 90 giorni di ritorno (layer ms:modis.ba.poly, tabella fire_perimeters, vista v_fire_perimeters).",
      "EFFIS WFS (MapServer) service, public and without credentials, every night with a 90-day look-back (layer ms:modis.ba.poly, fire_perimeters table, v_fire_perimeters view).",
    ),
    interpretazione: t(
      "Frana, componente F (peso 0,07): un versante bruciato è più fragile, con un picco verso il sesto mese e per due anni, più forte se l'incendio è stato severo. Alluvione: per 18 mesi la pioggia su un bruciato vale fino a 1,6 volte. Incendio: la verità del backtest (alta allerta nelle 72 ore prima?).",
      "Landslide, component F (weight 0.07): a burnt slope is weaker, peaking around the sixth month and lasting two years, stronger after a severe fire. Flood: for 18 months rain on a burnt area counts up to 1.6 times. Wildfire: the truth of the backtest (high alert in the 72 hours before?).",
    ),
    licenza: "CC BY 4.0",
    attribuzione: t(
      "© European Union, European Forest Fire Information System (EFFIS), Copernicus EMS",
      "© European Union, European Forest Fire Information System (EFFIS), Copernicus EMS",
    ),
    url: "https://forest-fire.emergency.copernicus.eu",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il servizio di Limen scarica i perimetri ogni notte; per farlo subito usa il comando qui sotto.",
          "The Limen worker downloads the perimeters every night; to do it now use the command below.",
        ),
      ],
      comando: "limen effis-sync",
    },
    senza: t(
      "Il punteggio di frane e alluvioni cambia: un versante bruciato si riconosce solo dai punti caldi di FIRMS, senza la severità dell'incendio. Si perde anche la verifica degli incendi.",
      "The landslide and flood scores change: a burnt slope is recognised only from FIRMS hotspots, without the fire's severity. The wildfire check is lost too.",
    ),
    copernicus: "EFFIS",
  },
  {
    id: "firms",
    ente: "NASA FIRMS",
    dataset: t(
      "Punti caldi da satellite VIIRS e MODIS (LANCE)",
      "VIIRS and MODIS satellite hotspots (LANCE)",
    ),
    ruolo: "calcolo",
    pericoli: ["landslide", "flood"],
    cosa: t("Un incendio visto dal satellite.", "A fire seen from space."),
    accesso: t(
      "API REST con chiave gratuita, ogni 45 minuti; l'archivio storico per paese è aperto.",
      "REST API with a free key, every 45 minutes; the historical archive per country is open.",
    ),
    interpretazione: t(
      "Due punti caldi in 24 ore fanno ricalcolare la regione e aprono la finestra post-incendio prima del perimetro EFFIS. La potenza radiativa dentro il perimetro dà la severità dell'incendio. Non entra nel pericolo incendio, che guarda il tempo.",
      "Two hotspots in 24 hours trigger a recomputation and open the post-fire window before the EFFIS perimeter. The radiative power inside the perimeter gives the fire's severity. It does not enter the wildfire hazard, which looks at the weather.",
    ),
    licenza: "CC0 (dati NASA, salvo restrizioni indicate)",
    attribuzione: t(
      "We acknowledge the use of data from NASA LANCE FIRMS (https://earthdata.nasa.gov/firms), part of NASA ESDIS.",
      "We acknowledge the use of data from NASA LANCE FIRMS (https://earthdata.nasa.gov/firms), part of NASA ESDIS.",
    ),
    url: "https://firms.modaps.eosdis.nasa.gov",
    ottenere: {
      accesso: "registrazione",
      passi: [
        t(
          "Chiedi la MAP_KEY gratuita con la tua email, dalla pagina qui sotto: arriva per posta.",
          "Request the free MAP_KEY with your email, from the page below: it arrives by email.",
        ),
        t(
          "Mettila in FIRMS_MAP_KEY nel file .env.",
          "Put it in FIRMS_MAP_KEY in the .env file.",
        ),
        t(
          "Il servizio di Limen legge i punti caldi ogni 45 minuti; per farlo subito usa il comando qui sotto.",
          "The Limen worker reads hotspots every 45 minutes; to do it now use the command below.",
        ),
        t(
          "Lo storico per paese è aperto e non chiede la chiave.",
          "The historical archive per country is open and needs no key.",
        ),
      ],
      registrazione: "https://firms.modaps.eosdis.nasa.gov/api/map_key/",
      variabile: "FIRMS_MAP_KEY",
      comando: "limen firms-sync",
    },
    senza: t(
      "Nessun ricalcolo da punto caldo: un incendio entra in frane e alluvioni solo quando EFFIS ne pubblica il perimetro, e per le frane conta sempre come severo. Il pericolo incendio non cambia.",
      "No recomputation from hotspots: a fire enters landslides and floods only when EFFIS publishes its perimeter, and for landslides it always counts as severe. The wildfire hazard does not change.",
    ),
    facoltativa: true,
  },
  // --- verifica --------------------------------------------------------------
  {
    id: "cems-fire",
    ente: "Copernicus Emergency Management Service",
    dataset: t(
      "Indice di pericolo incendio ufficiale (CEMS Fire, storico)",
      "Official fire danger index (CEMS Fire, historical)",
    ),
    ruolo: "verifica",
    pericoli: ["wildfire"],
    cosa: t(
      "La stessa catena FWI che Limen calcola, calcolata da Copernicus su ERA5 dal 1940 a pochi giorni fa.",
      "The same FWI chain Limen computes, computed by Copernicus on ERA5 from 1940 to a few days ago.",
    ),
    accesso: t(
      "Early Warning Data Store di Copernicus, dataset cems-fire-historical-v1: API con la stessa chiave gratuita del GloFAS, NetCDF a 0,25° ritagliato sull'Italia; comando limen fwi-compare.",
      "Copernicus Early Warning Data Store, dataset cems-fire-historical-v1: API with the same free key as GloFAS, NetCDF at 0.25° clipped to Italy; command limen fwi-compare.",
    ),
    interpretazione: t(
      "Per ogni nodo e giorno fuori dall'avvio della catena: scarto medio, errore e correlazione per FWI, FFMC, DMC, DC, ISI, BUI, e quanti giorni cadono nella stessa classe di pericolo. Dice se la nostra catena deriva; non cambia il punteggio.",
      "For each node and day past the chain's start-up: mean difference, error and correlation for FWI, FFMC, DMC, DC, ISI, BUI, and how many days fall in the same danger class. It tells whether our chain drifts; it does not change the score.",
    ),
    licenza: "CC BY 4.0",
    attribuzione: COPERNICUS_CEMS,
    url: "https://ewds.climate.copernicus.eu/datasets/cems-fire-historical-v1",
    ottenere: {
      accesso: "registrazione",
      passi: [
        t(
          "Crea un account ECMWF sull'Early Warning Data Store e copia il token dalla pagina qui sotto.",
          "Create an ECMWF account on the Early Warning Data Store and copy the token from the page below.",
        ),
        t(
          "Accetta la licenza sulla pagina del dataset cems-fire-historical-v1.",
          "Accept the licence on the cems-fire-historical-v1 dataset page.",
        ),
        t(
          "Metti il token in COPERNICUS__EWDS_KEY (la stessa chiave di GloFAS).",
          "Put the token in COPERNICUS__EWDS_KEY (the same key as GloFAS).",
        ),
        t(
          "Lancia il confronto con il comando qui sotto.",
          "Run the comparison with the command below.",
        ),
      ],
      registrazione: "https://ewds.climate.copernicus.eu/how-to-api",
      variabile: "COPERNICUS__EWDS_KEY",
      comando: "limen fwi-compare",
    },
    senza: t(
      "Si perde solo la verifica della catena incendi contro il calcolo ufficiale. Il punteggio non cambia.",
      "Only the check of the fire chain against the official computation is lost. The score does not change.",
    ),
    copernicus: "CEMS",
  },
  {
    id: "effis-fwi",
    ente: "EFFIS (Copernicus, JRC)",
    dataset: t(
      "Previsione del pericolo incendio EFFIS (meteo Météo-France)",
      "EFFIS fire danger forecast (Météo-France weather)",
    ),
    ruolo: "verifica",
    pericoli: ["wildfire"],
    cosa: t(
      "FWI e componenti dei giorni passati, di oggi e dei due seguenti.",
      "FWI and components for past days, today and the next two.",
    ),
    accesso: t(
      "Servizio WMS pubblico di EFFIS (layer mf010.fwi e componenti), chiesto come GeoTIFF con i valori numerici a 0,05°; comando limen fwi-compare. Oltre dopodomani EFFIS risponde con un raster vuoto, che Limen legge come assenza del dato, non come giorno calmo.",
      "Public EFFIS WMS service (layer mf010.fwi and components), requested as a GeoTIFF with numeric values at 0.05°; command limen fwi-compare. Beyond the day after tomorrow EFFIS answers with an empty raster, which Limen reads as missing data, not as a calm day.",
    ),
    interpretazione: t(
      "Lo stesso confronto della riga sopra, con un secondo modello meteo: se due calcoli ufficiali concordano fra loro e non con Limen, lo scarto è nostro.",
      "The same comparison as the row above, with a second weather model: if two official computations agree with each other and not with Limen, the gap is ours.",
    ),
    licenza: "CC BY 4.0",
    url: "https://forest-fire.emergency.copernicus.eu/applications/data-and-services",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Lancia il confronto con il comando qui sotto.",
          "Run the comparison with the command below.",
        ),
      ],
      comando: "limen fwi-compare",
    },
    senza: t(
      "Si perde solo il secondo confronto della catena incendi. Il punteggio non cambia.",
      "Only the second comparison of the fire chain is lost. The score does not change.",
    ),
    copernicus: "EFFIS",
  },
  {
    id: "arpae-idrometri",
    ente: "Arpae Emilia-Romagna",
    dataset: t(
      "Idrometri della rete idro-meteorologica regionale, ogni 15 minuti",
      "River gauges of the regional hydro-meteorological network, every 15 minutes",
    ),
    ruolo: "verifica",
    pericoli: ["flood"],
    cosa: t(
      "Il livello dei fiumi in circa 270 stazioni, dal 2006.",
      "River level at about 270 stations, since 2006.",
    ),
    accesso: t(
      "Archivio mensile aperto di Arpae SIMC, senza credenziali; comando limen measure-river-gauges.",
      "Arpae SIMC open monthly archive, no credentials; command limen measure-river-gauges.",
    ),
    interpretazione: t(
      "Per ora solo una misura: se il livello di ogni stazione, letto rispetto alla sua stessa storia, distingue i giorni in cui il satellite ha visto l'acqua uscire. Non entra nel punteggio prima di un backtest.",
      "For now only a measurement: whether each station's level, read against its own history, tells apart the days when the satellite saw water spill out. It does not enter the score before a backtest.",
    ),
    licenza: "CC BY 4.0",
    url: "https://dati.arpae.it/explore/dataset/meteo-dati-osservati-recenti/",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il comando qui sotto scarica i mesi che servono dall'archivio aperto di Arpae.",
          "The command below downloads the months it needs from the Arpae open archive.",
        ),
      ],
      comando: "limen measure-river-gauges",
    },
    senza: t(
      "Si perde solo la misura sui livelli dei fiumi. Il punteggio non cambia.",
      "Only the measurement on river levels is lost. The score does not change.",
    ),
  },
  {
    id: "arpa-lombardia-pluviometri",
    ente: "ARPA Lombardia",
    dataset: t(
      "Pluviometri della rete idro-nivo-meteorologica, a 10 minuti",
      "Rain gauges of the hydro-snow-weather network, every 10 minutes",
    ),
    ruolo: "verifica",
    pericoli: ["landslide"],
    cosa: t(
      "La pioggia caduta in circa 250 pluviometri attivi, dal 1987.",
      "The rain that fell in about 250 active gauges, since 1987.",
    ),
    accesso: t(
      "Open data di Regione Lombardia (dati.lombardia.it), senza credenziali; archiviata ogni notte dal 2009 e interrogabile per zona franosa (API /api/pluviometri, MCP landslide_zone_rain); nel backtest frane con LIMEN_BACKTEST_PIOGGIA=pluviometri.",
      "Lombardy Region open data (dati.lombardia.it), no credentials; archived nightly since 2009 and queryable per landslide zone (API /api/pluviometri, MCP landslide_zone_rain); in the landslide backtest with LIMEN_BACKTEST_PIOGGIA=pluviometri.",
    ),
    interpretazione: t(
      "Al posto della pioggia del modello, ogni nodo prende il pluviometro più vicino entro 5 km: dice quanto di una frana mancata è colpa della pioggia stimata e quanto del motore. Un giorno in cui il pluviometro non ha misurato resta sul modello, non diventa asciutto.",
      "Instead of the model's rain, each node takes the nearest gauge within 5 km: it tells how much of a missed landslide is down to the estimated rain and how much to the engine. A day when the gauge did not measure stays on the model; it does not become dry.",
    ),
    licenza: "CC0 1.0",
    url: "https://www.dati.lombardia.it/Ambiente/Stazioni-Idro-Nivo-Meteorologiche/nf78-nj6b",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il passo notturno tiene aggiornato l'archivio; per caricarlo subito usa il comando qui sotto.",
          "The nightly step keeps the archive up to date; to load it now use the command below.",
        ),
      ],
      comando: "limen rain-gauges-sync",
    },
    senza: t(
      "Si perde solo la verifica con la pioggia misurata: le prove sul passato usano la pioggia del modello. Il punteggio non cambia.",
      "Only the check with measured rain is lost: tests on the past use model rain. The score does not change.",
    ),
  },
  {
    id: "meteotrentino-archivio",
    ente: "Provincia autonoma di Trento - Meteotrentino",
    dataset: t(
      "Archivio dati delle stazioni meteorologiche, pioggia a 5 minuti",
      "Weather station data archive, rain every 5 minutes",
    ),
    ruolo: "verifica",
    pericoli: ["landslide"],
    cosa: t(
      "La pioggia caduta in 106 pluviometri attivi del Trentino, dal 1985 (giornaliera dal 1920).",
      "The rain that fell in 106 active gauges in Trentino, since 1985 (daily since 1920).",
    ),
    accesso: t(
      "Archivio aperto della Provincia (Parquet mensili con un manifest, ora solare UTC+1), senza credenziali; archiviato ogni notte dal 2009 e interrogabile per zona franosa (API /api/pluviometri, MCP landslide_zone_rain); nel backtest frane su it-trentino-alto-adige con LIMEN_BACKTEST_PIOGGIA=pluviometri.",
      "The Province's open archive (monthly Parquet files with a manifest, solar time UTC+1), no credentials; archived nightly since 2009 and queryable per landslide zone (API /api/pluviometri, MCP landslide_zone_rain); in the landslide backtest on it-trentino-alto-adige with LIMEN_BACKTEST_PIOGGIA=pluviometri.",
    ),
    interpretazione: t(
      "Come i pluviometri lombardi: ogni nodo prende il pluviometro più vicino entro 5 km, e un giorno non misurato resta sul modello. Contano i dati validati e i teletrasmessi non ancora validati, perché la validazione arriva dopo più di un anno; mai i dubbi, la neve o le serie ricostruite con l'intelligenza artificiale, che sono stime. L'Alto Adige non è coperto e resta sul modello.",
      "Like the Lombardy gauges: each node takes the nearest gauge within 5 km, and a day not measured stays on the model. Validated values count, and so do telemetered ones not yet validated, because validation comes more than a year later; never the doubtful ones, snow, or the series reconstructed with artificial intelligence, which are estimates. South Tyrol is not covered and stays on the model.",
    ),
    licenza: "CC BY 4.0",
    attribuzione: t(
      "Provincia Autonoma di Trento - Meteotrentino",
      "Provincia Autonoma di Trento - Meteotrentino",
    ),
    url: "https://archivio.meteotrentino.it/share/",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il passo notturno tiene aggiornato l'archivio; per caricarlo subito usa il comando qui sotto.",
          "The nightly step keeps the archive up to date; to load it now use the command below.",
        ),
      ],
      comando: "limen rain-gauges-sync",
    },
    senza: t(
      "Si perde solo la verifica con la pioggia misurata: le prove sul passato usano la pioggia del modello. Il punteggio non cambia.",
      "Only the check with measured rain is lost: tests on the past use model rain. The score does not change.",
    ),
  },
  {
    id: "italica",
    ente: "CNR-IRPI",
    dataset: t(
      "ITALICA, catalogo delle frane innescate dalla pioggia (1996-2021)",
      "ITALICA, catalogue of rainfall-induced landslides (1996-2021)",
    ),
    ruolo: "verifica",
    pericoli: ["landslide"],
    cosa: t(
      "Oltre seimila frane con data e luogo.",
      "Over six thousand landslides with date and place.",
    ),
    accesso: t(
      "Zenodo, con limen ingest-events.",
      "Zenodo, with limen ingest-events.",
    ),
    interpretazione: t(
      "Ha tarato le soglie di pioggia di Caine su 5.974 eventi. Nel backtest una frana è «vista» se la sua cella era almeno in classe Alta nelle ore prima; si chiede almeno il 70 % di frane viste con 18 ore d'anticipo, e una capacità di distinguerle almeno doppia del caso.",
      'It calibrated the Caine rain thresholds on 5,974 events. In the backtest a landslide is "seen" if its cell was at least High in the hours before; the target is at least 70% seen with 18 hours\' lead, and a discrimination at least twice chance.',
    ),
    licenza: "CC BY 4.0",
    url: "https://zenodo.org/records/14204473",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il comando qui sotto scarica il catalogo e lo carica nel database (lo fa anche scripts/init_data.sh).",
          "The command below downloads the catalogue and loads it into the database (scripts/init_data.sh does it too).",
        ),
      ],
      comando: "limen ingest-events",
    },
    senza: t(
      "Si perdono gli eventi di questo catalogo per verificare le frane. Il punteggio non cambia.",
      "The events of this catalogue are lost for checking landslides. The score does not change.",
    ),
  },
  {
    id: "franeitalia",
    ente: "Università di Salerno",
    dataset: t(
      "FraneItalia, catalogo delle frane recenti dalla stampa online (2010-2024)",
      "FraneItalia, catalogue of recent landslides from online news (2010-2024)",
    ),
    ruolo: "verifica",
    pericoli: ["landslide"],
    cosa: t(
      "Quasi diecimila frane con giorno, luogo e accuratezza dichiarata.",
      "Almost ten thousand landslides with day, place and declared accuracy.",
    ),
    accesso: t(
      "Zenodo, con limen ingest-events dopo ITALICA (anche in scripts/init_data.sh).",
      "Zenodo, with limen ingest-events after ITALICA (also in scripts/init_data.sh).",
    ),
    interpretazione: t(
      "Porta il backtest frane oltre il 2021, dove ITALICA si ferma. Entrano le frane da pioggia o di causa non detta; fino al 2021 una frana già in ITALICA a meno di 5 km e un giorno non entra due volte. Nel backtest è la sorgente franeitalia.",
      "It takes the landslide backtest past 2021, where ITALICA stops. Rain-triggered landslides and those with no stated cause go in; up to 2021 a landslide already in ITALICA within 5 km and one day is not counted twice. In the backtest it is the franeitalia source.",
    ),
    licenza: "CC BY 4.0",
    url: "https://zenodo.org/records/15144334",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il comando qui sotto scarica il catalogo e lo carica nel database (lo fa anche scripts/init_data.sh).",
          "The command below downloads the catalogue and loads it into the database (scripts/init_data.sh does it too).",
        ),
      ],
      comando: "limen ingest-events",
    },
    senza: t(
      "Si perdono gli eventi di questo catalogo per verificare le frane. Il punteggio non cambia.",
      "The events of this catalogue are lost for checking landslides. The score does not change.",
    ),
  },
  {
    id: "marche-umbria-2022",
    ente: "CNR-IRPI",
    dataset: t(
      "Inventario delle frane del nubifragio Marche-Umbria del 15 settembre 2022",
      "Inventory of the landslides of the Marche-Umbria storm of 15 September 2022",
    ),
    ruolo: "verifica",
    pericoli: ["landslide"],
    cosa: t(
      "1.687 frane mappate sul terreno e da foto aeree a 1:15.000.",
      "1,687 landslides mapped in the field and from aerial photos at 1:15,000.",
    ),
    accesso: t(
      "figshare, con limen ingest-events dopo FraneItalia (anche in scripts/init_data.sh).",
      "figshare, with limen ingest-events after FraneItalia (also in scripts/init_data.sh).",
    ),
    interpretazione: t(
      "Entra una riga per cella da 1 km², con quante frane ci sono cadute: un solo pomeriggio non deve pesare più di un anno di catalogo. La data del file è quella del rilievo, quindi il giorno è quello del nubifragio, alle 20. Nel backtest è la sorgente marche_umbria_2022.",
      "One row per 1 km² cell goes in, with how many landslides fell in it: a single afternoon must not weigh more than a year of catalogue. The date in the file is the survey's, so the day is the storm's, at 8 pm. In the backtest it is the marche_umbria_2022 source.",
    ),
    licenza: "CC BY 4.0",
    url: "https://doi.org/10.6084/m9.figshare.21981842",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il comando qui sotto scarica il catalogo e lo carica nel database (lo fa anche scripts/init_data.sh).",
          "The command below downloads the catalogue and loads it into the database (scripts/init_data.sh does it too).",
        ),
      ],
      comando: "limen ingest-events",
    },
    senza: t(
      "Si perdono gli eventi di questo catalogo per verificare le frane. Il punteggio non cambia.",
      "The events of this catalogue are lost for checking landslides. The score does not change.",
    ),
  },
  {
    id: "rer2023",
    ente: "Regione Emilia-Romagna, Università di Bologna",
    dataset: t(
      "RER2023: inventario delle frane dell'evento di maggio 2023 in Emilia-Romagna",
      "RER2023: inventory of the landslides of the May 2023 event in Emilia-Romagna",
    ),
    ruolo: "verifica",
    pericoli: ["landslide"],
    cosa: t(
      "80.997 frane mappate dopo le alluvioni di maggio 2023 (Berti et al., ESSD 2025).",
      "80,997 landslides mapped after the May 2023 floods (Berti et al., ESSD 2025).",
    ),
    accesso: t(
      "Zenodo, con limen ingest-events dopo Marche-Umbria (anche in scripts/init_data.sh).",
      "Zenodo, with limen ingest-events after Marche-Umbria (also in scripts/init_data.sh).",
    ),
    interpretazione: t(
      "L'inventario non data le singole frane: entrano tutte la sera del 16 maggio 2023, il picco della seconda ondata, dichiarate con la precisione temporale più bassa (T3), perché una parte è dei primi di maggio. Una riga per cella da 1 km², con quante frane ci sono cadute. Nel backtest è la sorgente rer2023.",
      "The inventory does not date individual landslides: they all go in on the evening of 16 May 2023, the peak of the second wave, declared with the lowest time precision (T3), because some are from early May. One row per 1 km² cell, with how many landslides fell in it. In the backtest it is the rer2023 source.",
    ),
    licenza: "CC BY 4.0",
    url: "https://doi.org/10.5281/zenodo.13742643",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il comando qui sotto scarica il catalogo e lo carica nel database (lo fa anche scripts/init_data.sh).",
          "The command below downloads the catalogue and loads it into the database (scripts/init_data.sh does it too).",
        ),
      ],
      comando: "limen ingest-events",
    },
    senza: t(
      "Si perdono gli eventi di questo catalogo per verificare le frane. Il punteggio non cambia.",
      "The events of this catalogue are lost for checking landslides. The score does not change.",
    ),
  },
  {
    id: "catasti-incendi",
    ente: "Regione Basilicata, Regione Sardegna (CFVA), Regione Emilia-Romagna",
    dataset: t(
      "Catasti regionali delle aree percorse dal fuoco (L. 353/2000)",
      "Regional registers of burnt areas (Law 353/2000)",
    ),
    ruolo: "verifica",
    pericoli: ["wildfire"],
    cosa: t(
      "Le aree bruciate censite dalle Regioni, giorno per giorno, anche da un ettaro: Basilicata dal 2004, Sardegna dal 2005, Emilia-Romagna dal 2003.",
      "The burnt areas the Regions record, day by day, down to one hectare: Basilicata from 2004, Sardinia from 2005, Emilia-Romagna from 2003.",
    ),
    accesso: t(
      "WFS della Basilicata e file scaricabili di Sardegna ed Emilia-Romagna, con limen fire-registries (anche in scripts/load_static_data.sh).",
      "The Basilicata WFS and the downloadable files of Sardinia and Emilia-Romagna, with limen fire-registries (also in scripts/load_static_data.sh).",
    ),
    interpretazione: t(
      "EFFIS mappa gli incendi grandi; i catasti hanno anche quelli piccoli, in interfaccia urbano-bosco. Servono solo al backtest incendio, con la sorgente catasti: il punteggio legge solo EFFIS.",
      "EFFIS maps the large fires; the registers also hold the small ones, at the wildland-urban interface. They serve only the wildfire backtest, as the catasti source: the score reads only EFFIS.",
    ),
    licenza: "IODL 2.0 (Basilicata), CC BY 4.0 (Sardegna, Emilia-Romagna)",
    url: "https://www.sardegnageoportale.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il comando qui sotto scarica i registri delle tre Regioni (lo fa anche scripts/load_static_data.sh).",
          "The command below downloads the registers of the three Regions (scripts/load_static_data.sh does it too).",
        ),
      ],
      comando: "limen fire-registries",
    },
    senza: t(
      "Si perde solo la verifica sugli incendi piccoli. Il punteggio non cambia.",
      "Only the check on small fires is lost. The score does not change.",
    ),
  },
  {
    id: "cems-rapid-mapping",
    ente: "Copernicus Emergency Management Service",
    dataset: t(
      "Rapid Mapping: le aree allagate osservate",
      "Rapid Mapping: observed flooded areas",
    ),
    ruolo: "verifica",
    pericoli: ["flood"],
    cosa: t(
      "Le alluvioni mappate da satellite durante le emergenze.",
      "Floods mapped from satellite during emergencies.",
    ),
    accesso: t(
      "API pubblica del Rapid Mapping, senza credenziali: ogni notte il worker cerca attivazioni e prodotti nuovi (a mano, limen ingest-events --hazard flood).",
      "Public Rapid Mapping API, without credentials: every night the worker looks for new activations and products (by hand, limen ingest-events --hazard flood).",
    ),
    interpretazione: t(
      "La verità del backtest alluvione: almeno il 70 % di eventi visti con 12 ore d'anticipo e non più del 30 % di falsi allarmi, contati solo dove il satellite ha davvero guardato. Ha tarato le soglie 40/120 mm e 1,6/10. È anche il livello «Alluvioni osservate».",
      'The truth of the flood backtest: at least 70% of events seen with 12 hours\' lead and at most 30% false alarms, counted only where the satellite actually looked. It calibrated the 40/120 mm and 1.6/10 thresholds. It is also the "Observed floods" layer.',
    ),
    licenza: "Copernicus, uso libero con attribuzione",
    attribuzione: t(
      "© European Union, Copernicus EMS",
      "© European Union, Copernicus EMS",
    ),
    url: "https://rapidmapping.emergency.copernicus.eu",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il servizio di Limen cerca ogni notte le novità; per farlo subito usa il comando con --hazard flood.",
          "The Limen worker looks for news every night; to do it now use the command with --hazard flood.",
        ),
      ],
      comando: "limen ingest-events --hazard flood",
    },
    senza: t(
      "Si perdono la verifica delle alluvioni e il livello «Alluvioni osservate» sulla mappa. Il punteggio non cambia.",
      'The flood check and the "Observed floods" map layer are lost. The score does not change.',
    ),
    copernicus: "CEMS",
  },
  {
    id: "it-dpc-sri",
    ente: "FBK su dati del Dipartimento della Protezione Civile",
    dataset: t(
      "IT-DPC-SRI, archivio radar 2010-2025",
      "IT-DPC-SRI, radar archive 2010-2025",
    ),
    ruolo: "verifica",
    pericoli: ["landslide"],
    cosa: t(
      "Quindici anni di pioggia da radar.",
      "Fifteen years of radar rain.",
    ),
    accesso: t(
      "Copia locale dell'archivio Zenodo.",
      "Local copy of the Zenodo archive.",
    ),
    interpretazione: t(
      "Rigioca le frane del catalogo con la pioggia osservata invece di quella prevista, per sapere se un mancato allarme è colpa della pioggia in ingresso o del modello.",
      "It replays the catalogued landslides with observed instead of forecast rain, to tell whether a missed alarm is due to the input rain or to the model.",
    ),
    licenza: "CC BY-SA 4.0",
    url: "https://zenodo.org/records/18637608",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Scarica l'archivio da Zenodo, per esempio con «dpc-radar init --history» della libreria dpc-radar.",
          'Download the archive from Zenodo, for example with "dpc-radar init --history" of the dpc-radar library.',
        ),
        t(
          "Serve solo alle prove sul passato, con LIMEN_BACKTEST_PIOGGIA=radar.",
          "It is only used by tests on the past, with LIMEN_BACKTEST_PIOGGIA=radar.",
        ),
      ],
    },
    senza: t(
      "Si perde solo la prova con la pioggia osservata. Il punteggio non cambia.",
      "Only the test with observed rain is lost. The score does not change.",
    ),
    facoltativa: true,
  },
  // --- contesto --------------------------------------------------------------
  {
    id: "ispra-pir",
    ente: "ISPRA",
    dataset: t(
      "Indicatori di rischio frane e alluvioni per comune (IdroGEO)",
      "Landslide and flood risk indicators by municipality (IdroGEO)",
    ),
    ruolo: "contesto",
    pericoli: ["landslide", "flood"],
    cosa: t(
      "Residenti, edifici e imprese nelle aree a pericolosità frana P3-P4 e idraulica P2.",
      "Residents, buildings and businesses in landslide hazard areas P3-P4 and flood hazard P2.",
    ),
    accesso: t(
      "API di IdroGEO, una volta al mese, con le risposte salvate su disco.",
      "IdroGEO API, once a month, with the answers saved on disk.",
    ),
    interpretazione: t(
      "Non entra nel punteggio: si mostra nella scheda del comune, per dire quanto pesa un evento lì.",
      "It does not enter the score: it is shown on the municipality page, to say how much an event weighs there.",
    ),
    licenza: "CC BY 4.0",
    attribuzione: t(
      "ISPRA (2024) Pericolosità e indicatori di rischio frane; ISPRA (2020) Pericolosità e indicatori di rischio alluvioni – Piattaforma IdroGEO, https://idrogeo.isprambiente.it",
      "ISPRA (2024) Pericolosità e indicatori di rischio frane; ISPRA (2020) Pericolosità e indicatori di rischio alluvioni – Piattaforma IdroGEO, https://idrogeo.isprambiente.it",
    ),
    url: "https://idrogeo.isprambiente.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il comando qui sotto scarica gli indicatori per comune dall'API di IdroGEO.",
          "The command below downloads the municipal indicators from the IdroGEO API.",
        ),
      ],
      comando: "limen exposure-sync",
    },
    senza: t(
      "Il punteggio non cambia: la scheda del comune non mostra quanti residenti ed edifici sono esposti.",
      "The score does not change: the municipality page does not show how many residents and buildings are exposed.",
    ),
  },
  {
    id: "dpc-bollettini",
    ente: "Dipartimento della Protezione Civile",
    dataset: t(
      "Bollettino di criticità idrogeologica e idraulica nazionale",
      "National hydrogeological and hydraulic criticality bulletin",
    ),
    ruolo: "contesto",
    pericoli: ["landslide", "flood"],
    cosa: t("Le allerte ufficiali di oggi.", "Today's official warnings."),
    accesso: t(
      "Repository GitHub della Protezione Civile, ogni ora.",
      "Civil Protection GitHub repository, every hour.",
    ),
    interpretazione: t(
      "Non entra nel punteggio: si mostra accanto a quello di Limen (gialla, arancione, rossa). Sono le allerte che contano per la sicurezza.",
      "It does not enter the score: it is shown next to Limen's (yellow, orange, red). They are the warnings that count for safety.",
    ),
    licenza: "CC BY 4.0",
    url: "https://github.com/pcm-dpc/DPC-Bollettini-Criticita-Idrogeologica-Idraulica",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Il servizio di Limen li legge ogni ora; per farlo subito usa il comando qui sotto.",
          "The Limen worker reads them every hour; to do it now use the command below.",
        ),
      ],
      comando: "limen dpc-bulletins",
    },
    senza: t(
      "Il punteggio non cambia: manca il confronto con l'allerta ufficiale. Le allerte che contano restano quelle della Protezione Civile.",
      "The score does not change: the comparison with the official warning is missing. The warnings that count remain the Civil Protection ones.",
    ),
  },
  {
    id: "sensori-cittadini",
    ente: "Rete dei sensori di Limen",
    dataset: t(
      "Stazioni dei cittadini e degli enti",
      "Citizen and institutional stations",
    ),
    ruolo: "contesto",
    pericoli: ["landslide", "flood"],
    cosa: t(
      "Pluviometri e sonde costruiti da cittadini, scuole ed enti.",
      "Rain gauges and probes built by citizens, schools and institutions.",
    ),
    accesso: t(
      "MQTT con un certificato per dispositivo; aggregati ogni ora.",
      "MQTT with one certificate per device; aggregated every hour.",
    ),
    interpretazione: t(
      "Solo le stazioni degli enti (livello 2) entrano nel calcolo delle frane; quelle dei cittadini stanno sulla mappa e nelle verifiche, e non fanno mai scattare un'allerta.",
      "Only institutional stations (level 2) enter the landslide computation; citizen ones are on the map and in the checks, and never trigger an alert.",
    ),
    licenza: "CC BY 4.0",
    url: "#/sensori",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Le stazioni le ospita la tua installazione: non c'è niente da scaricare da terzi.",
          "Your installation hosts the stations: there is nothing to download from third parties.",
        ),
        t(
          "Accendi la rete dei sensori con IOT__CITTADINI__ENABLED=true.",
          "Switch on the sensor network with IOT__CITTADINI__ENABLED=true.",
        ),
        t(
          "Per usare le misure nel calcolo delle frane imposta ENABLE_INSITU=true: di serie è spento.",
          "To use the readings in the landslide computation set ENABLE_INSITU=true: it is off by default.",
        ),
        t(
          "Per aggiungere una stazione vai alla pagina Sensori.",
          "To add a station go to the Sensors page.",
        ),
      ],
    },
    senza: t(
      "Senza stazioni degli enti le frane usano pioggia e suolo del modello, e si perde l'allerta immediata per un versante che accelera. Le stazioni dei cittadini non cambiano il punteggio.",
      "Without institutional stations landslides use model rain and soil, and the immediate alert for an accelerating slope is lost. Citizen stations do not change the score.",
    ),
  },
  // --- base ------------------------------------------------------------------
  {
    id: "istat",
    ente: "ISTAT",
    dataset: t(
      "Confini amministrativi di regioni e comuni",
      "Administrative boundaries of regions and municipalities",
    ),
    ruolo: "base",
    pericoli: [],
    cosa: t(
      "Regioni, comuni e il contorno d'Italia.",
      "Regions, municipalities and the outline of Italy.",
    ),
    accesso: t(
      "Caricati una volta nel database.",
      "Loaded once into the database.",
    ),
    interpretazione: t(
      "Ogni cella appartiene a un comune; la lista dei comuni e il riepilogo per regione nascono da qui. Nessun peso nel punteggio.",
      "Each cell belongs to a municipality; the municipalities list and the regional summary come from here. No weight in the score.",
    ),
    licenza: "CC BY 4.0",
    attribuzione: t(
      "ISTAT, Confini delle unità amministrative a fini statistici",
      "ISTAT, Confini delle unità amministrative a fini statistici",
    ),
    url: "https://www.istat.it",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "Lancia lo script di carico: scarica i confini da ISTAT e li mette nel database.",
          "Run the loading script: it downloads the boundaries from ISTAT and puts them in the database.",
        ),
      ],
      comando: "scripts/load_static_data.sh",
    },
    senza: t(
      "I punteggi delle celle non cambiano, ma la classifica dei comuni resta vuota. Le allerte per cella arrivano senza il nome del comune; quelle per comune e per gli iscritti Telegram non partono.",
      "Cell scores do not change, but the municipality ranking stays empty. Cell alerts arrive without the municipality's name; those per municipality and for Telegram subscribers are not sent.",
    ),
  },
  {
    id: "osm-mappa",
    ente: "OpenStreetMap",
    dataset: t("La mappa di sfondo", "The background map"),
    ruolo: "base",
    pericoli: [],
    cosa: t("Strade, città e nomi.", "Roads, towns and names."),
    accesso: t(
      "Tile raster di openstreetmap.org.",
      "Raster tiles from openstreetmap.org.",
    ),
    interpretazione: t(
      "Solo lo sfondo, scurito perché i colori del rischio si leggano.",
      "Only the background, darkened so the risk colours can be read.",
    ),
    licenza: "ODbL",
    attribuzione: t(
      "© OpenStreetMap contributors",
      "© OpenStreetMap contributors",
    ),
    url: "https://www.openstreetmap.org",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Non serve iscriversi né avere una chiave.",
          "No sign-up and no key are needed.",
        ),
        t(
          "La mappa chiede le immagini di sfondo a openstreetmap.org mentre la guardi.",
          "The map asks openstreetmap.org for background images while you view it.",
        ),
      ],
    },
    senza: t(
      "Sparisce solo lo sfondo: i punteggi non cambiano.",
      "Only the background disappears: the scores do not change.",
    ),
    logo: {
      file: "fonti/openstreetmap.svg",
      regole: "https://osmfoundation.org/wiki/Trademark_Policy",
      nota: t(
        "OpenStreetMap è un marchio della OpenStreetMap Foundation, usato con il suo permesso. Limen non è approvato né affiliato alla OpenStreetMap Foundation.",
        "OpenStreetMap is a trademark of the OpenStreetMap Foundation, and is used with their permission. Limen is not endorsed by or affiliated with the OpenStreetMap Foundation.",
      ),
    },
  },
  // --- valutazione -----------------------------------------------------------
  {
    id: "edo-cdi",
    ente: "Copernicus Emergency Management Service",
    dataset: t(
      "European Drought Observatory: indicatore combinato di siccità",
      "European Drought Observatory: combined drought indicator",
    ),
    ruolo: "valutazione",
    pericoli: ["wildfire"],
    cosa: t(
      "Quanto è secca la stagione, tre volte al mese, a circa 5 km.",
      "How dry the season is, three times a month, at about 5 km.",
    ),
    accesso: t(
      "Cartella HTTP aperta dell'osservatorio, un NetCDF di pochi MB l'anno, senza account.",
      "Open HTTP folder of the observatory, a NetCDF of a few MB a year, without an account.",
    ),
    interpretazione: t(
      "Provato e scartato (#281): a parità di indice FWI e di zona non cambia la probabilità di incendio. Misura l'anomalia, e un'estate siciliana arida è normale, quindi lì segna «nessuna siccità» proprio dove gli incendi sono di più. Ogni modo di aggiungerlo peggiorava la capacità di distinguere i giorni pericolosi.",
      'Tried and discarded (#281): at equal FWI and area it does not change the probability of fire. It measures the anomaly, and an arid Sicilian summer is normal, so there it reads "no drought" exactly where fires are most frequent. Every way of adding it worsened how well dangerous days are told apart.',
    ),
    licenza: "CC BY 4.0",
    url: "https://drought.emergency.copernicus.eu",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Limen oggi non usa questo dato: non c'è niente da scaricare né da configurare.",
          "Limen does not use this data today: there is nothing to download or configure.",
        ),
      ],
    },
    senza: t(
      "Non manca niente: Limen oggi non la usa, quindi nessun numero cambia.",
      "Nothing is missing: Limen does not use it today, so no number changes.",
    ),
    copernicus: "CEMS",
  },
  {
    id: "edo-umidita",
    ente: "Copernicus Emergency Management Service",
    dataset: t(
      "European Drought Observatory: umidità del suolo e sua anomalia",
      "European Drought Observatory: soil moisture and its anomaly",
    ),
    ruolo: "valutazione",
    pericoli: ["landslide"],
    cosa: t(
      "Quanto è bagnato il terreno rispetto al solito, dal 1995.",
      "How wet the ground is compared with usual, since 1995.",
    ),
    accesso: t(
      "Stessa cartella aperta, un NetCDF di circa 500 MB l'anno.",
      "Same open folder, a NetCDF of about 500 MB a year.",
    ),
    interpretazione: t(
      "Provata e scartata (#282): su 1.117 frane, letta con il ritardo con cui arriva davvero, separa le frane dai giorni tranquilli peggio del caso, e accanto all'umidità di Open-Meteo non aggiunge niente.",
      "Tried and discarded (#282): on 1,117 landslides, read with the delay it really arrives with, it separates landslides from quiet days worse than chance, and next to the Open-Meteo soil moisture it adds nothing.",
    ),
    licenza: "CC BY 4.0",
    url: "https://drought.emergency.copernicus.eu",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Limen oggi non usa questo dato: non c'è niente da scaricare né da configurare.",
          "Limen does not use this data today: there is nothing to download or configure.",
        ),
      ],
    },
    senza: t(
      "Non manca niente: Limen oggi non la usa, quindi nessun numero cambia.",
      "Nothing is missing: Limen does not use it today, so no number changes.",
    ),
    copernicus: "CEMS",
  },
  {
    id: "wekeo-suolo",
    ente: "Copernicus Land Monitoring Service, via WEkEO",
    dataset: t(
      "HRL Imperviousness, anni recenti (obiettivo: 2024)",
      "HRL Imperviousness, recent years (target: 2024)",
    ),
    ruolo: "valutazione",
    pericoli: ["flood"],
    cosa: t(
      "Quanto suolo è asfaltato o costruito, più di recente della mappa 2018 prevista dal calcolo.",
      "How much soil is sealed, more recently than the 2018 map the computation is built for.",
    ),
    accesso: t(
      "WEkEO, il servizio Copernicus di EUMETSAT, ECMWF, Mercator Ocean e Agenzia europea dell'ambiente: dati gratuiti, con un account. Il dataset è EO:EEA:DAT:HRL:IMP.",
      "WEkEO, the Copernicus service run by EUMETSAT, ECMWF, Mercator Ocean and the European Environment Agency: free data, with an account. The dataset is EO:EEA:DAT:HRL:IMP.",
    ),
    interpretazione: t(
      "Provata su tre quadrati di 100 km attorno a Milano, Bologna e alla Daunia (#1060). Fra il 2021 e il 2024 il suolo sigillato cresce in media di 0,01-0,07 punti, ma il totale cala un po' per correzioni tecniche del prodotto. L'ordine dei comuni è quasi quello dei dati ISPRA. Il calcolo prevede ancora il 2018.",
      "Tried on three 100 km squares around Milan, Bologna and the Daunia area (#1060). Between 2021 and 2024 sealed soil grows by 0.01-0.07 points on average, but the total drops slightly because of technical corrections to the product. The order of the municipalities is almost that of the ISPRA data. The computation is still built for 2018.",
    ),
    licenza: "Copernicus, accesso libero (Reg. UE 1159/2013)",
    attribuzione: COPERNICUS_CLMS,
    url: "https://wekeo.copernicus.eu/data",
    ottenere: {
      accesso: "registrazione",
      passi: [
        t(
          "Limen oggi non usa questo dato: l'account serve solo a chi vuole provarlo. È gratuito: apri la pagina d'iscrizione qui sotto e scegli nome utente e password.",
          "Limen does not use this data today: the account is only for those who want to try it. It is free: open the sign-up page below and choose a username and password.",
        ),
        t(
          "Conferma con il link che arriva per email.",
          "Confirm with the link you receive by email.",
        ),
        t(
          "Metti WEKEO__USERNAME e WEKEO__PASSWORD nel file .env, la password tra apici singoli.",
          "Put WEKEO__USERNAME and WEKEO__PASSWORD in the .env file, the password in single quotes.",
        ),
      ],
      registrazione: "https://wekeo.copernicus.eu/register",
      variabile: "WEKEO__USERNAME",
    },
    senza: t(
      "Non manca niente: il calcolo prevede la mappa 2018, quindi nessun numero cambia.",
      "Nothing is missing: the computation is built for the 2018 map, so no number changes.",
    ),
    facoltativa: true,
    copernicus: "CLMS",
  },
  {
    id: "effis-combustibile",
    ente: "EFFIS (Copernicus, JRC)",
    dataset: t("Mappa europea del combustibile", "European fuel map"),
    ruolo: "valutazione",
    pericoli: ["wildfire"],
    cosa: t(
      "I tipi di vegetazione che bruciano.",
      "The kinds of vegetation that burn.",
    ),
    accesso: t(
      "GeoTIFF aperto a 250 m (LAEA) con i codici NFFL dei tipi di combustibile, scaricabile senza account.",
      "Open 250 m GeoTIFF (LAEA) with the NFFL fuel-type codes, downloadable without an account.",
    ),
    interpretazione: t(
      "Provata e scartata (#283): non copre seminativi, prati e città (un terzo d'Italia, dove sta il 38 % delle celle bruciate) e, a parità di regione e quota, non distingue gli incendi meglio di CORINE.",
      "Tried and discarded (#283): it does not cover cropland, grassland and towns (a third of Italy, holding 38% of burnt cells) and, at equal region and altitude, it does not tell fires apart better than CORINE.",
    ),
    licenza: "CC BY 4.0",
    url: "https://forest-fire.emergency.copernicus.eu/applications/data-and-services",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Limen oggi non usa questo dato: non c'è niente da scaricare né da configurare.",
          "Limen does not use this data today: there is nothing to download or configure.",
        ),
      ],
    },
    senza: t(
      "Non manca niente: Limen oggi non la usa, quindi nessun numero cambia.",
      "Nothing is missing: Limen does not use it today, so no number changes.",
    ),
    copernicus: "EFFIS",
  },
  {
    id: "meteonetwork",
    ente: "Associazione MeteoNetwork OdV",
    dataset: t("Stazioni meteo amatoriali", "Amateur weather stations"),
    ruolo: "valutazione",
    pericoli: ["landslide", "flood"],
    cosa: t(
      "L'unica rete cittadina italiana con pluviometri e licenza aperta.",
      "The only Italian citizen network with rain gauges and an open licence.",
    ),
    accesso: t(
      "API v3 con un token gratuito per le stazioni singole; per leggere una regione serve un accesso dedicato, da chiedere all'associazione (#248).",
      "API v3 with a free token for single stations; reading a region needs dedicated access, requested from the association (#248).",
    ),
    interpretazione: t(
      "Entrerebbe come osservatore (livello 0): sulla mappa e nel confronto con il radar, mai nel punteggio.",
      "It would enter as an observer (level 0): on the map and in the comparison with radar, never in the score.",
    ),
    licenza: "CC BY 4.0",
    url: "https://www.meteonetwork.it",
    ottenere: {
      accesso: "richiesta",
      passi: [
        t(
          "Limen oggi non usa questo dato: non c'è niente da scaricare né da configurare.",
          "Limen does not use this data today: there is nothing to download or configure.",
        ),
        t(
          "Per provarla: registrati e ottieni un token STANDARD per le stazioni singole.",
          "To try it: register and get a STANDARD token for single stations.",
        ),
        t(
          "Per leggere una regione va chiesto un token BULK all'associazione, con 30 giorni di prova.",
          "To read a region you must request a BULK token from the association, with a 30-day trial.",
        ),
      ],
      registrazione: "https://www.meteonetwork.it/supporto/meteonetwork-api/",
    },
    senza: t(
      "Non manca niente: Limen oggi non la usa, quindi nessun numero cambia.",
      "Nothing is missing: Limen does not use it today, so no number changes.",
    ),
  },
  {
    id: "sensor-community",
    ente: "Sensor.Community",
    dataset: t(
      "Sensori di temperatura e umidità",
      "Temperature and humidity sensors",
    ),
    ruolo: "valutazione",
    pericoli: ["wildfire"],
    cosa: t(
      "Molti sensori in Emilia-Romagna, pochissimi al Sud, nessun pluviometro.",
      "Many sensors in Emilia-Romagna, very few in the South, no rain gauges.",
    ),
    accesso: t(
      "API aperta, aggiornata ogni pochi minuti.",
      "Open API, updated every few minutes.",
    ),
    interpretazione: t(
      "Utile al più come temperatura e umidità per l'indice incendi, come osservatore.",
      "Useful at most as temperature and humidity for the fire index, as an observer.",
    ),
    licenza: "DbCL (da confermare)",
    url: "https://sensor.community",
    ottenere: {
      accesso: "libero",
      passi: [
        t(
          "Limen oggi non usa questo dato: non c'è niente da scaricare né da configurare.",
          "Limen does not use this data today: there is nothing to download or configure.",
        ),
      ],
    },
    senza: t(
      "Non manca niente: Limen oggi non la usa, quindi nessun numero cambia.",
      "Nothing is missing: Limen does not use it today, so no number changes.",
    ),
  },
];

/** Le fonti di un ruolo, nell'ordine dell'elenco. */
export function fontiDelRuolo(ruolo: RuoloFonte): readonly Fonte[] {
  return FONTI.filter((f) => f.ruolo === ruolo);
}

/** Le fonti aperte del programma Copernicus, per il riquadro di provenienza. */
export function fontiCopernicus(): readonly Fonte[] {
  return FONTI.filter((f) => f.copernicus !== undefined);
}
