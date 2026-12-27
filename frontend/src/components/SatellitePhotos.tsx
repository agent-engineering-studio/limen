import type { JSX } from "react";
import { SegmentedControl, UnstyledButton } from "@mantine/core";

import { NOMI_PERICOLO } from "../lib/hazard";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";
import { COLORI_ACQUA, fileDi, immagineDi } from "../lib/satellite";
import type { FotoSatellite } from "../lib/satellite-hooks";
import type {
  SatelliteImage,
  SatelliteKind,
  SatelliteMoment,
  SatelliteSet,
  SatelliteView,
  SatelliteWater,
} from "../types";

const T = testi(
  {
    titolo: "Foto satellitari",
    illeggibile: "L'archivio delle foto ora non si può leggere.",
    momento: "Prima o dopo l'evento",
    tipo: "Tipo di immagine",
    before: "Prima",
    after: "Dopo",
    optical: "Ottica",
    radar: "Radar",
    satellite: "Satellite",
    acquisita: "Acquisita il",
    nuvole: "Nuvole sull'area",
    nonMisurate: "non misurate",
    distanza: "Distanza dall'evento",
    prima: (h: string) => `${h} ore prima dell'evento`,
    dopo: (h: string) => `${h} ore dopo l'evento`,
    assente: (quale: string, motivo: string) => `${quale}: ${motivo}`,
    cloudy: "nessuna immagine con poche nuvole",
    no_pass: "il satellite non ha coperto l'area",
    not_yet: "non ancora scattata, riprova fra qualche giorno",
    failed: "download non riuscito",
    rotta: "L'immagine non si è caricata.",
    attenuati: "Mentre la foto è sulla mappa, i colori del rischio sono attenuati.",
    nota: "A 10 metri una piccola frana o un piccolo allagamento possono non vedersi. La foto non cambia la stima di Limen.",
    togli: "Togli la foto",
    water: "Acqua",
    visto: "Allagamento visto",
    almeno: (km2: string) => `almeno ${km2} km²`,
    nessuno: "nessuno, nella parte che il satellite ha potuto giudicare",
    ignoto: "non si sa",
    giudicabile: "Area giudicabile",
    abituale: "Acqua abituale",
    pocoVisibile: "Il satellite può giudicare meno di metà dell'area: il resto non si sa.",
    acqua_no_pass: "Acqua: nessun passaggio del satellite sull'area, quindi non si sa",
    acqua_not_yet: "Acqua: mappa non ancora disponibile, riprova fra qualche giorno",
    acqua_failed: "Acqua: download non riuscito",
    legenda: "Legenda dell'acqua",
    l_allagato: "Allagamento visto",
    l_abituale: "Acqua che c'è di solito",
    l_non_osservabile: "Non osservabile (non vuol dire asciutto)",
    l_asciutto: "Osservato, senza allagamento",
    nonAllerta: "Non è un'allerta ufficiale.",
    notaAcqua:
      "A 20 metri un allagamento piccolo, in città o sotto gli alberi può non vedersi. L'acqua vista non cambia la stima di Limen.",
  },
  {
    titolo: "Satellite photos",
    illeggibile: "The photo archive cannot be read now.",
    momento: "Before or after the event",
    tipo: "Image type",
    before: "Before",
    after: "After",
    optical: "Optical",
    radar: "Radar",
    satellite: "Satellite",
    acquisita: "Acquired on",
    nuvole: "Cloud over the area",
    nonMisurate: "not measured",
    distanza: "Distance from the event",
    prima: (h: string) => `${h} hours before the event`,
    dopo: (h: string) => `${h} hours after the event`,
    assente: (quale: string, motivo: string) => `${quale}: ${motivo}`,
    cloudy: "no image with few clouds",
    no_pass: "the satellite did not cover the area",
    not_yet: "not taken yet, try again in a few days",
    failed: "download failed",
    rotta: "The image did not load.",
    attenuati: "While the photo is on the map, the risk colours are faded.",
    nota: "At 10 metres a small landslide or flood may not be visible. The photo does not change Limen's estimate.",
    togli: "Remove the photo",
    water: "Water",
    visto: "Flooding seen",
    almeno: (km2: string) => `at least ${km2} km²`,
    nessuno: "none, in the part the satellite could judge",
    ignoto: "not known",
    giudicabile: "Area that can be judged",
    abituale: "Usual water",
    pocoVisibile: "The satellite can judge less than half of the area: the rest is not known.",
    acqua_no_pass: "Water: no satellite pass over the area, so it is not known",
    acqua_not_yet: "Water: map not available yet, try again in a few days",
    acqua_failed: "Water: download failed",
    legenda: "Water legend",
    l_allagato: "Flooding seen",
    l_abituale: "Water that is usually there",
    l_non_osservabile: "Not observable (does not mean dry)",
    l_asciutto: "Observed, no flooding",
    nonAllerta: "This is not an official warning.",
    notaAcqua:
      "At 20 metres a small flood, in a town or under trees, may not be visible. The water seen does not change Limen's estimate.",
  },
);

const MOMENTI: readonly SatelliteMoment[] = ["before", "after"];
const TIPI: readonly SatelliteKind[] = ["optical", "radar"];

/** L'etichetta di un'immagine: «Ottica, dopo». */
export function useNomeImmagine(): (kind: SatelliteView, moment: SatelliteMoment) => string {
  const t = useTesti(T);
  return (kind, moment) => `${t[kind]}, ${t[moment].toLowerCase()}`;
}

interface Vista {
  kind: SatelliteView;
  moment: SatelliteMoment;
}

const ha = (set: SatelliteSet, kind: SatelliteView, moment: SatelliteMoment): boolean =>
  Boolean(fileDi(set, kind, moment));

/** Il momento che non ha la foto di questo tipo resta acceso se è l'unica
 *  strada per arrivare all'altra (due sole immagini in diagonale). Dall'acqua,
 *  che c'è solo «dopo», si torna a una foto che esiste. */
function momentoDisponibile(set: SatelliteSet, attuale: Vista, moment: SatelliteMoment): boolean {
  const { kind } = attuale;
  if (kind === "water") return moment === "after" || TIPI.some((k) => ha(set, k, moment));
  if (ha(set, kind, moment)) return true;
  const altro = TIPI.find((k) => k !== kind)!;
  return ha(set, altro, moment) && !ha(set, altro, attuale.moment);
}

/** Lo stesso per il tipo; l'acqua è accesa quando ha il suo file. */
function tipoDisponibile(set: SatelliteSet, attuale: Vista, kind: SatelliteView): boolean {
  if (kind === "water") return Boolean(set.water?.file);
  if (ha(set, kind, attuale.moment)) return true;
  const altro = MOMENTI.find((m) => m !== attuale.moment)!;
  return ha(set, kind, altro) && !ha(set, attuale.kind, altro);
}

function useData(): (iso: string) => string {
  const loc = useLocale();
  return (iso) =>
    new Date(iso).toLocaleString(loc, {
      day: "numeric",
      month: "long",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      timeZone: "Europe/Rome",
    });
}

function Passaggio({
  satellite,
  acquisita,
  ore,
}: {
  satellite: string | null;
  acquisita: string | null;
  ore: number | null;
}): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const data = useData();
  const numero = (n: number): string => n.toLocaleString(loc, { maximumFractionDigits: 1 });
  return (
    <>
      <dt>{t.satellite}</dt>
      <dd>{satellite}</dd>
      {acquisita ? (
        <>
          <dt>{t.acquisita}</dt>
          <dd>{data(acquisita)}</dd>
        </>
      ) : null}
      {ore !== null ? (
        <>
          <dt>{t.distanza}</dt>
          <dd>{(ore < 0 ? t.prima : t.dopo)(numero(Math.abs(ore)))}</dd>
        </>
      ) : null}
    </>
  );
}

function DatiAcqua({ acqua }: { acqua: SatelliteWater }): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const numero = (n: number, cifre: number): string =>
    n.toLocaleString(loc, { maximumFractionDigits: cifre });
  const { flood_km2: allagati, permanent_km2: abituali, observable_pct: quota } = acqua;
  return (
    <>
      <dl className="satellite-dati">
        <Passaggio
          satellite={acqua.satellite}
          acquisita={acqua.acquired_at}
          ore={acqua.hours_from_event}
        />
        <dt>{t.visto}</dt>
        <dd>
          {allagati !== null && allagati > 0
            ? t.almeno(numero(allagati, 2))
            : allagati === 0 && acqua.status === "observed"
              ? t.nessuno
              : t.ignoto}
        </dd>
        <dt>{t.giudicabile}</dt>
        <dd>{quota === null ? t.ignoto : `${numero(quota, 1)} %`}</dd>
        <dt>{t.abituale}</dt>
        <dd>{abituali === null ? t.ignoto : `${numero(abituali, 2)} km²`}</dd>
      </dl>
      {acqua.status === "not_observable" ? (
        <p className="satellite-avviso">{t.pocoVisibile}</p>
      ) : null}
    </>
  );
}

function LegendaAcqua({ compatta = false }: { compatta?: boolean }): JSX.Element {
  const t = useTesti(T);
  return (
    <ul
      className={compatta ? "satellite-legenda satellite-legenda-compatta" : "satellite-legenda"}
      aria-label={t.legenda}
    >
      {(Object.keys(COLORI_ACQUA) as (keyof typeof COLORI_ACQUA)[]).map((classe) => (
        <li key={classe}>
          <span className="satellite-quadratino" aria-hidden>
            <span
              style={{
                background: COLORI_ACQUA[classe].colore,
                opacity: COLORI_ACQUA[classe].opacita,
              }}
            />
          </span>
          {t[`l_${classe}`]}
        </li>
      ))}
    </ul>
  );
}

function Dati({ immagine }: { immagine: SatelliteImage }): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const numero = (n: number): string => n.toLocaleString(loc, { maximumFractionDigits: 1 });
  return (
    <dl className="satellite-dati">
      <Passaggio
        satellite={immagine.satellite}
        acquisita={immagine.acquired_at}
        ore={immagine.hours_from_event}
      />
      {immagine.kind === "optical" ? (
        <>
          <dt>{t.nuvole}</dt>
          <dd>{immagine.cloud_pct === null ? t.nonMisurate : `${numero(immagine.cloud_pct)} %`}</dd>
        </>
      ) : null}
    </dl>
  );
}

export default function SatellitePhotos({
  stato,
  onVola,
}: {
  stato: FotoSatellite;
  onVola: (bounds: SatelliteSet["bounds"]) => void;
}): JSX.Element | null {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const loc = useLocale();
  const nome = useNomeImmagine();
  const { dati, scelta, insieme } = stato;
  if (!dati || (dati.available && dati.sets.length === 0)) return null;
  const recenti = [...dati.sets].sort((a, b) => Date.parse(b.event_at) - Date.parse(a.event_at));
  const immagine =
    insieme && scelta && scelta.kind !== "water"
      ? immagineDi(insieme, scelta.kind, scelta.moment)
      : undefined;
  const acqua = insieme?.water;
  const acquaVista = scelta?.kind === "water" && acqua?.file ? acqua : null;
  return (
    <div className="satellite-foto" role="group" aria-label={t.titolo}>
      <span className="eyebrow">{t.titolo}</span>
      {!dati.available ? <p>{t.illeggibile}</p> : null}
      <ul className="satellite-elenco">
        {recenti.map((s) => (
          <li key={s.id}>
            <UnstyledButton
              className="satellite-voce"
              aria-pressed={s.id === scelta?.id}
              onClick={() => {
                stato.scegli(s);
                onVola(s.bounds);
              }}
            >
              {s.name} · {NOMI_PERICOLO[lingua][s.hazard]} ·{" "}
              {new Date(s.event_at).toLocaleDateString(loc, {
                day: "numeric",
                month: "long",
                year: "numeric",
                timeZone: "Europe/Rome",
              })}
            </UnstyledButton>
          </li>
        ))}
      </ul>
      {insieme && scelta ? (
        <div className="satellite-scelta">
          <SegmentedControl
            fullWidth
            size="xs"
            aria-label={t.momento}
            value={scelta.moment}
            data={MOMENTI.map((m) => ({
              value: m,
              label: t[m],
              disabled: !momentoDisponibile(insieme, scelta, m),
            }))}
            onChange={(v) => {
              const m = v as SatelliteMoment;
              const k = ha(insieme, scelta.kind, m)
                ? scelta.kind
                : TIPI.find((x) => x !== scelta.kind && ha(insieme, x, m));
              if (k) stato.mostra(k, m);
            }}
          />
          <SegmentedControl
            fullWidth
            size="xs"
            aria-label={t.tipo}
            value={scelta.kind}
            data={(acqua ? [...TIPI, "water" as const] : TIPI).map((k) => ({
              value: k,
              label: t[k],
              disabled: !tipoDisponibile(insieme, scelta, k),
            }))}
            onChange={(v) => {
              const k = v as SatelliteView;
              if (k === "water") return stato.mostra(k, "after");
              const m = ha(insieme, k, scelta.moment)
                ? scelta.moment
                : MOMENTI.find((x) => x !== scelta.moment)!;
              stato.mostra(k, m);
            }}
          />
          <div aria-live="polite">
            {immagine?.file ? <Dati immagine={immagine} /> : null}
            {acquaVista ? <DatiAcqua acqua={acquaVista} /> : null}
            {insieme.images
              .filter((i) => !i.file)
              .map((i) => (
                <p key={`${i.kind}-${i.moment}`} className="satellite-assente">
                  {t.assente(nome(i.kind, i.moment), t[i.missing_reason ?? "failed"])}
                </p>
              ))}
            {acqua && !acqua.file ? (
              <p className="satellite-assente">
                {acqua.status === "no_pass" || acqua.status === "not_yet"
                  ? t[`acqua_${acqua.status}`]
                  : t.acqua_failed}
              </p>
            ) : null}
          </div>
          {stato.rotta ? <p role="alert">{t.rotta}</p> : null}
          {acquaVista ? <LegendaAcqua /> : null}
          <p className="satellite-credito">
            {acquaVista ? acquaVista.attribution : insieme.attribution}
          </p>
          {acquaVista ? <p>{t.nonAllerta}</p> : null}
          <p>{acquaVista ? t.notaAcqua : t.nota}</p>
          {stato.foto ? <p>{t.attenuati}</p> : null}
          <UnstyledButton className="map-bottone" onClick={stato.togli}>
            {t.togli}
          </UnstyledButton>
        </div>
      ) : null}
    </div>
  );
}

/** Sulla mappa, a pannello chiuso: di chi è la foto, di quando, e la licenza. */
export function CreditoFoto({ stato }: { stato: FotoSatellite }): JSX.Element | null {
  const t = useTesti(T);
  const loc = useLocale();
  const nome = useNomeImmagine();
  const { insieme, scelta, foto } = stato;
  if (!insieme || !scelta || !foto) return null;
  const acqua = scelta.kind === "water" ? insieme.water : null;
  const quando =
    scelta.kind === "water"
      ? acqua?.acquired_at
      : immagineDi(insieme, scelta.kind, scelta.moment)?.acquired_at;
  return (
    <div className="satellite-credito-mappa" data-testid="foto-credito">
      <strong>
        {insieme.name} · {nome(scelta.kind, scelta.moment)}
      </strong>
      {quando
        ? ` · ${new Date(quando).toLocaleDateString(loc, { timeZone: "Europe/Rome" })}`
        : ""}
      <span> · {acqua ? acqua.attribution : insieme.attribution}</span>
      {acqua ? (
        <>
          <LegendaAcqua compatta />
          <p>{t.nonAllerta}</p>
        </>
      ) : null}
      <p>{t.attenuati}</p>
    </div>
  );
}
