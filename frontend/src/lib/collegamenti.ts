// Il grafo «dal dato al colore sulla mappa»: fonte → fattore → componente →
// pericolo → risultato. Gli archi sono letti dal codice (assembler, i tre
// motori, gli `alerts`), non dalla memoria: cambiare un motore senza cambiare
// questo file rende la pagina falsa. I componenti sono quelli dei breakdown
// (`tests/unit/test_collegamenti_spa.py`); le fonti vengono da `FONTI`.

import type { HazardType } from "../types";
import { FONTI } from "./fonti";
import type { Lingua } from "./i18n";

export type Testo = Record<Lingua, string>;
export type Colonna = "fonte" | "fattore" | "componente" | "pericolo" | "risultato";

export interface Nodo {
  id: string;
  colonna: Colonna;
  nome: Testo;
  cosa: Testo;
  href?: string;
}

export interface Arco {
  da: string;
  a: string;
}

export const PERICOLI: readonly HazardType[] = ["landslide", "flood", "wildfire"];

const t = (it: string, en: string): Testo => ({ it, en });

const fattore = (id: string, nome: Testo, cosa: Testo): Nodo => ({
  id: `fattore:${id}`,
  colonna: "fattore",
  nome,
  cosa,
});

/** La sezione di `docs/guida/algoritmi.md` che spiega ogni componente. */
const SEZIONE: Record<string, string> = {
  "landslide.s": "s-il-posto",
  "landslide.m": "m-la-pioggia",
  "landslide.e": "e-f-h-e-k",
  "landslide.f": "e-f-h-e-k",
  "landslide.h": "e-f-h-e-k",
  "landslide.k": "e-f-h-e-k",
  "flood.susceptibility": "la-suscettibilita",
  "flood.pluvial": "la-spinta-della-pioggia",
  "flood.fluvial": "la-spinta-del-fiume",
  "wildfire.fwi_norm": "la-catena-fwi",
  "wildfire.fuel": "il-combustibile",
  "wildfire.slope": "incendi",
};

/** L'indirizzo di quella sezione, o `null` se il componente non ne ha una. */
export function sezioneComponente(hazard: HazardType, key: string): string | null {
  const chiave = `${hazard}.${key}`;
  return Object.hasOwn(SEZIONE, chiave) ? `#/algoritmi/${SEZIONE[chiave]}` : null;
}

export const SEZIONE_PERICOLO: Record<HazardType, string> = {
  landslide: "frane",
  flood: "allagamenti",
  wildfire: "incendi",
};

const componente = (id: string, nome: Testo, cosa: Testo): Nodo => {
  const [hazard, key] = id.replace("componente:", "").split(".") as [HazardType, string];
  return {
    id,
    colonna: "componente",
    nome,
    cosa,
    href: sezioneComponente(hazard, key)!,
  };
};

const enteRipetuto = (ente: string): boolean => FONTI.filter((f) => f.ente === ente).length > 1;

// Sul bottone basta il nome breve: il resto è nella scheda della fonte.
const breve = (dataset: string): string => dataset.split(/ \(|, |; /)[0]!;

const NODI_FONTE: readonly Nodo[] = FONTI.map((f) => ({
  id: `fonte:${f.id}`,
  colonna: "fonte",
  nome: enteRipetuto(f.ente)
    ? t(`${f.ente}: ${breve(f.dataset.it)}`, `${f.ente}: ${breve(f.dataset.en)}`)
    : t(f.ente, f.ente),
  cosa: f.cosa,
  href: `#/fonti/${f.id}`,
}));

const FATTORI: readonly Nodo[] = [
  fattore(
    "pioggia",
    t("Pioggia recente e prevista", "Recent and forecast rain"),
    t(
      "Le ore di pioggia di ogni nodo. Per le frane si confrontano con la pioggia rara per quel punto, per gli allagamenti con le soglie sulle 72 ore.",
      "The hours of rain at each node. Landslides compare them with the rain that is rare at that point, floods with the 72-hour thresholds.",
    ),
  ),
  fattore(
    "pioggia30",
    t("Pioggia degli ultimi 30 giorni", "Rain of the last 30 days"),
    t("Quanto il versante è già carico d'acqua.", "How much water the slope already holds."),
  ),
  fattore(
    "pioggia-riferimento",
    t("Pioggia rara per quel punto", "Rain that is rare at that point"),
    t(
      "Il metro dell'innesco delle frane, ricavato dalla storia. Dove manca si usa la soglia di Caine.",
      "The yardstick of the landslide trigger, taken from the past. Where it is missing the Caine threshold is used.",
    ),
  ),
  fattore(
    "umidita",
    t("Umidità del suolo", "Soil moisture"),
    t(
      "Un suolo bagnato favorisce la frana; un suolo asciutto smorza l'allagamento da pioggia.",
      "Wet soil favours a landslide; dry soil damps rain flooding.",
    ),
  ),
  fattore(
    "neve",
    t("Neve al suolo", "Snow on the ground"),
    t("Pioggia sulla neve: aggiunge acqua che si scioglie.", "Rain on snow: it adds meltwater."),
  ),
  fattore(
    "radar",
    t("Pioggia misurata dal radar", "Rain measured by radar"),
    t(
      "La pioggia già caduta. Entra negli allagamenti e nella catena dell'indice incendi.",
      "Rain that has already fallen. It enters floods and the fire-index chain.",
    ),
  ),
  fattore(
    "meteo-incendio",
    t("Tempo di mezzogiorno per gli incendi", "Noon weather for fires"),
    t(
      "Temperatura, umidità, vento e pioggia da cui nasce, giorno dopo giorno, l'indice FWI.",
      "Temperature, humidity, wind and rain from which the FWI index is built day after day.",
    ),
  ),
  fattore(
    "portata",
    t("Portata dei fiumi", "River discharge"),
    t(
      "Il picco previsto rispetto alla piena ordinaria di quel punto. Nelle frane entra solo col segnale idrologico attivo, che lo è di serie.",
      "The forecast peak compared with the ordinary flood at that point. For landslides it enters only with the hydrology signal on, which is the default.",
    ),
  ),
  fattore(
    "mare",
    t("Mareggiata", "Sea surge"),
    t("L'altezza delle onde, solo lungo la costa.", "Wave height, along the coast only."),
  ),
  fattore(
    "terremoti",
    t("Terremoti recenti", "Recent earthquakes"),
    t(
      "Una scossa recente conta di per sé e abbassa la soglia di pioggia. Di serie lo scaricamento è spento e vale 0.",
      "A recent shock counts on its own and lowers the rain threshold. The download is off by default, so it is 0.",
    ),
  ),
  fattore(
    "incendi-passati",
    t("Incendi passati", "Past fires"),
    t(
      "Un terreno bruciato è più fragile e fa scorrere più acqua.",
      "Burnt ground is weaker and sheds more water.",
    ),
  ),
  fattore(
    "frane-passate",
    t("Frane già avvenute vicino", "Past landslides nearby"),
    t("Quante frane note ci sono entro 500 m.", "How many known landslides lie within 500 m."),
  ),
  fattore(
    "pai",
    t("Pericolosità da frana (PAI)", "Landslide hazard class (PAI)"),
    t("La classe ufficiale più alta che tocca la cella.", "The highest official class touching the cell."),
  ),
  fattore("litologia", t("Tipo di roccia", "Rock type"), t(
    "Alcune rocce franano più di altre.",
    "Some rocks slide more than others.",
  )),
  fattore(
    "pendenza",
    t("Pendenza del terreno", "Terrain slope"),
    t(
      "Frane e incendi crescono con la pendenza. Negli allagamenti conta la pianura, dove la zona non è studiata.",
      "Landslides and fires grow with slope. For floods it is flatness that counts, where the area is not studied.",
    ),
  ),
  fattore(
    "idraulica",
    t("Pericolosità idraulica", "Flood hazard class"),
    t(
      "Dove l'acqua può arrivare. Una cella non studiata non è una cella sicura.",
      "Where water can reach. A cell that was not studied is not a safe cell.",
    ),
  ),
  fattore(
    "combustibile",
    t("Combustibile (uso del suolo)", "Fuel (land cover)"),
    t("Che vegetazione c'è e quanto brucia.", "What vegetation is there and how well it burns."),
  ),
  fattore(
    "impermeabile",
    t("Suolo sigillato", "Sealed soil"),
    t("Cemento e asfalto fanno scorrere la pioggia.", "Concrete and asphalt make rain run off."),
  ),
  fattore(
    "sensori",
    t("Strumenti sul versante", "Instruments on the slope"),
    t(
      "Misure da sensori installati sul posto. Di serie è spento: senza, il componente K non esiste.",
      "Readings from sensors installed on site. Off by default: without them there is no K component.",
    ),
  ),
  fattore(
    "velocita-terreno",
    t("Movimento del terreno da satellite", "Ground motion from satellite"),
    t(
      "Lo legge solo il modello di apprendimento automatico in ombra, non la mappa.",
      "Only the shadow machine-learning model reads it, not the map.",
    ),
  ),
  fattore(
    "esposizione",
    t("Abitato, strade, ferrovie vicine", "Nearby buildings, roads, railways"),
    t(
      "Alza la priorità di un'allerta. Non cambia il punteggio.",
      "It raises the priority of an alert. It does not change the score.",
    ),
  ),
  fattore(
    "acqua-temporanea",
    t("Acqua temporanea (spento)", "Temporary water (off)"),
    t(
      "Scaricabile, ma il blocco che lo userebbe è spento: non arriva a nessun numero.",
      "It can be downloaded, but the block that would use it is off: it reaches no number.",
    ),
  ),
];

const COMPONENTI: readonly Nodo[] = [
  componente(
    "componente:landslide.s",
    t("S · versante", "S · slope proneness"),
    t("Quanto il posto è predisposto a franare. Peso 0,35.", "How prone the place is to slide. Weight 0.35."),
  ),
  componente(
    "componente:landslide.m",
    t("M · meteo", "M · weather"),
    t("Pioggia, suolo bagnato e neve. Peso 0,40.", "Rain, wet soil and snow. Weight 0.40."),
  ),
  componente(
    "componente:landslide.e",
    t("E · terremoti", "E · earthquakes"),
    t("Lo scuotimento recente. Peso 0,15; di serie è spento e vale 0.", "Recent shaking. Weight 0.15; off by default, so it is 0."),
  ),
  componente(
    "componente:landslide.f",
    t("F · incendi", "F · fires"),
    t("L'effetto di un incendio passato. Peso 0,07.", "The effect of a past fire. Weight 0.07."),
  ),
  componente(
    "componente:landslide.h",
    t("H · acqua", "H · water"),
    t(
      "Pericolosità idraulica più pioggia, fiume e mare previsti. Peso 0,03.",
      "Flood hazard plus forecast rain, river and sea. Weight 0.03.",
    ),
  ),
  componente(
    "componente:landslide.k",
    t("K · movimento misurato", "K · measured movement"),
    t(
      "Solo dove ci sono strumenti: allora vale il 20 % del punteggio.",
      "Only where there are instruments: then it is 20 % of the score.",
    ),
  ),
  componente(
    "componente:flood.susceptibility",
    t("Suscettibilità", "Susceptibility"),
    t(
      "Quanto il posto si può allagare. Moltiplica la spinta di pioggia o fiume.",
      "How floodable the place is. It multiplies the push from rain or river.",
    ),
  ),
  componente(
    "componente:flood.pluvial",
    t("Pioggia", "Rain"),
    t("La spinta della pioggia. Si prende la maggiore fra pioggia e fiume.", "The push from rain. The larger of rain and river is taken."),
  ),
  componente(
    "componente:flood.fluvial",
    t("Fiume", "River"),
    t("La spinta del fiume. Si prende la maggiore fra pioggia e fiume.", "The push from the river. The larger of rain and river is taken."),
  ),
  componente(
    "componente:wildfire.fwi_norm",
    t("FWI · tempo da incendio", "FWI · fire weather"),
    t("Se il tempo non è da incendio, il punteggio resta basso su qualsiasi terreno.", "If the weather is not fire weather, the score stays low on any ground."),
  ),
  componente(
    "componente:wildfire.fuel",
    t("Combustibile", "Fuel"),
    t("Modula l'indice del tempo, con peso 0,60.", "It modulates the weather index, with weight 0.60."),
  ),
  componente(
    "componente:wildfire.slope",
    t("Pendenza", "Slope"),
    t("Il fuoco corre in salita. Peso 0,15.", "Fire runs uphill. Weight 0.15."),
  ),
];

const NOMI: Record<HazardType, { nome: Testo; cosa: Testo }> = {
  landslide: {
    nome: t("Frane", "Landslides"),
    cosa: t("Somma pesata dei componenti S, M, E, F, H (e K).", "Weighted sum of the components S, M, E, F, H (and K)."),
  },
  flood: {
    nome: t("Allagamenti", "Floods"),
    cosa: t(
      "Suscettibilità per la maggiore fra la spinta della pioggia e quella del fiume.",
      "Susceptibility times the larger of the rain push and the river push.",
    ),
  },
  wildfire: {
    nome: t("Incendi", "Wildfires"),
    cosa: t(
      "FWI × (0,25 + 0,60 combustibile + 0,15 pendenza).",
      "FWI × (0.25 + 0.60 fuel + 0.15 slope).",
    ),
  },
};

const NODI_PERICOLO: readonly Nodo[] = PERICOLI.map((p) => ({
  id: `pericolo:${p}`,
  colonna: "pericolo",
  nome: NOMI[p].nome,
  cosa: NOMI[p].cosa,
  href: `#/algoritmi/${SEZIONE_PERICOLO[p]}`,
}));

const risultato = (id: string, nome: Testo, cosa: Testo, href: string): Nodo => ({
  id: `risultato:${id}`,
  colonna: "risultato",
  nome,
  cosa,
  href,
});

const RISULTATI: readonly Nodo[] = [
  risultato(
    "mappa",
    t("Colore sulla mappa", "Colour on the map"),
    t("La classe di ogni cella di 1 km. Grigio vuol dire non misurato.", "The class of each 1 km cell. Grey means not measured."),
    "#/dashboard",
  ),
  risultato(
    "previsione",
    t("Previsione a 24-72 ore", "24-72 hour forecast"),
    t("Lo stesso calcolo sul tempo previsto.", "The same computation on forecast weather."),
    "#/come-funziona/la-previsione",
  ),
  risultato(
    "comune",
    t("Scheda e allerta del comune", "Municipality card and alert"),
    t("Le celle riunite per comune. Non è un'allerta ufficiale.", "Cells gathered by municipality. It is not an official warning."),
    "#/come-funziona/l-allerta-per-comune",
  ),
  risultato(
    "allerta",
    t("Notifiche", "Notifications"),
    t("I messaggi a chi si è iscritto. Non è un'allerta ufficiale.", "Messages to subscribers. It is not an official warning."),
    "#/integrazioni/notifiche-push",
  ),
  risultato(
    "verifica",
    t("Verifica", "Verification"),
    t(
      "Il confronto con ciò che è successo davvero. Non cambia il punteggio di oggi.",
      "The comparison with what actually happened. It does not change today's score.",
    ),
    "#/verifiche",
  ),
  risultato(
    "ombra",
    t("Modello in ombra", "Shadow model"),
    t("Un modello che si misura accanto a quello vero, senza cambiarlo.", "A model measured next to the real one, without changing it."),
    "#/come-funziona/il-layer-machine-learning",
  ),
];

export const NODI: readonly Nodo[] = [
  ...NODI_FONTE,
  ...FATTORI,
  ...COMPONENTI,
  ...NODI_PERICOLO,
  ...RISULTATI,
];

/** Ogni voce: da un nodo ai nodi che alimenta. */
const DA: Record<string, readonly string[]> = {
  "fonte:open-meteo": ["fattore:pioggia", "fattore:umidita", "fattore:neve", "fattore:meteo-incendio"],
  "fonte:rianalisi": ["fattore:pioggia30", "fattore:pioggia-riferimento", "fattore:meteo-incendio"],
  "fonte:open-meteo-marine": ["fattore:mare"],
  "fonte:dpc-radar": ["fattore:radar"],
  "fonte:glofas": ["fattore:portata"],
  "fonte:ispra-iffi": ["fattore:frane-passate"],
  "fonte:ispra-pai": ["fattore:pai"],
  "fonte:ispra-idraulica": ["fattore:idraulica"],
  "fonte:mase-geologia": ["fattore:litologia"],
  "fonte:cnr-irpi-dtm": ["fattore:pendenza"],
  "fonte:corine": ["fattore:combustibile", "fattore:esposizione"],
  "fonte:imperviousness": ["fattore:impermeabile"],
  "fonte:water-wetness": ["fattore:acqua-temporanea"],
  "fonte:egms": ["fattore:velocita-terreno"],
  "fonte:osm-reti": ["fattore:esposizione"],
  "fonte:ingv-terremoti": ["fattore:terremoti"],
  "fonte:effis": ["fattore:incendi-passati", "risultato:verifica"],
  "fonte:firms": ["fattore:incendi-passati"],
  "fonte:ispra-pir": ["risultato:comune"],
  "fonte:dpc-bollettini": ["risultato:comune"],
  "fonte:sensori-cittadini": ["fattore:sensori", "risultato:mappa"],
  "fonte:istat": ["risultato:comune"],
  "fonte:osm-mappa": ["risultato:mappa"],
  "fattore:pioggia": ["componente:landslide.m", "componente:landslide.h", "componente:flood.pluvial"],
  "fattore:pioggia30": ["componente:landslide.m"],
  "fattore:pioggia-riferimento": ["componente:landslide.m"],
  "fattore:umidita": ["componente:landslide.m", "componente:flood.pluvial"],
  "fattore:neve": ["componente:landslide.m"],
  "fattore:radar": ["componente:flood.pluvial", "componente:wildfire.fwi_norm"],
  "fattore:meteo-incendio": ["componente:wildfire.fwi_norm"],
  "fattore:portata": ["componente:flood.fluvial", "componente:landslide.h"],
  "fattore:mare": ["componente:landslide.h"],
  "fattore:terremoti": ["componente:landslide.e", "componente:landslide.m"],
  "fattore:incendi-passati": ["componente:landslide.f", "componente:flood.pluvial"],
  "fattore:frane-passate": ["componente:landslide.s"],
  "fattore:pai": ["componente:landslide.s"],
  "fattore:litologia": ["componente:landslide.s"],
  "fattore:pendenza": ["componente:landslide.s", "componente:flood.pluvial", "componente:wildfire.slope"],
  "fattore:idraulica": ["componente:flood.susceptibility", "componente:landslide.h"],
  "fattore:combustibile": ["componente:wildfire.fuel"],
  "fattore:impermeabile": ["componente:flood.pluvial"],
  "fattore:sensori": ["componente:landslide.k", "componente:landslide.m"],
  "fattore:velocita-terreno": ["risultato:ombra"],
  "fattore:esposizione": ["risultato:allerta"],
};

export const ARCHI: readonly Arco[] = [
  ...Object.entries(DA).flatMap(([da, verso]) => verso.map((a) => ({ da, a }))),
  ...FONTI.filter((f) => f.ruolo === "verifica").map((f) => ({
    da: `fonte:${f.id}`,
    a: "risultato:verifica",
  })),
  ...COMPONENTI.map((c) => ({
    da: c.id,
    a: `pericolo:${c.id.slice("componente:".length).split(".")[0]}`,
  })),
  ...PERICOLI.flatMap((p) =>
    ["mappa", "previsione", "comune", "allerta"].map((r) => ({
      da: `pericolo:${p}`,
      a: `risultato:${r}`,
    })),
  ),
];

/** Antenati e discendenti di un nodo, più il nodo. */
export function catena(id: string, archi: readonly Arco[] = ARCHI): ReadonlySet<string> {
  const trovati = new Set([id]);
  for (const [partenza, arrivo] of [
    ["da", "a"],
    ["a", "da"],
  ] as const) {
    const coda = [id];
    while (coda.length > 0) {
      const nodo = coda.pop();
      for (const arco of archi) {
        if (arco[partenza] !== nodo || trovati.has(arco[arrivo])) continue;
        trovati.add(arco[arrivo]);
        coda.push(arco[arrivo]);
      }
    }
  }
  return trovati;
}

/** I nodi della vista di un pericolo. Le fonti in valutazione non hanno archi e
 *  non compaiono. */
export function visibili(pericolo: HazardType): ReadonlySet<string> {
  const verso = catena(`pericolo:${pericolo}`);
  const fonteDi = (id: string) => FONTI.find((f) => `fonte:${f.id}` === id);
  const delPericolo = (id: string): boolean => {
    const f = fonteDi(id);
    return !!f && (f.pericoli.length === 0 || f.pericoli.includes(pericolo));
  };
  const ids = new Set<string>();

  for (const n of NODI) {
    if (n.colonna === "componente" && n.id.startsWith(`componente:${pericolo}.`)) ids.add(n.id);
    if (n.id === `pericolo:${pericolo}`) ids.add(n.id);
    if (n.colonna !== "fattore") continue;
    const senzaComponente = !ARCHI.some((a) => a.da === n.id && a.a.startsWith("componente:"));
    if (
      verso.has(n.id) ||
      (senzaComponente && ARCHI.some((a) => a.a === n.id && delPericolo(a.da)))
    ) {
      ids.add(n.id);
    }
  }
  for (const arco of ARCHI) {
    if (!arco.da.startsWith("fonte:")) continue;
    if (ids.has(arco.a) || (arco.a.startsWith("risultato:") && delPericolo(arco.da))) {
      ids.add(arco.da);
    }
  }
  for (const arco of ARCHI) {
    if (arco.a.startsWith("risultato:") && ids.has(arco.da)) ids.add(arco.a);
  }
  return ids;
}
