import type { JSX } from "react";
import { SegmentedControl, UnstyledButton } from "@mantine/core";

import { NOMI_PERICOLO } from "../lib/hazard";
import { testi, useLingua, useLocale, useTesti } from "../lib/i18n";
import { immagineDi } from "../lib/satellite";
import type { FotoSatellite } from "../lib/satellite-hooks";
import type { SatelliteImage, SatelliteKind, SatelliteMoment, SatelliteSet } from "../types";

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
  },
);

const MOMENTI: readonly SatelliteMoment[] = ["before", "after"];
const TIPI: readonly SatelliteKind[] = ["optical", "radar"];

/** L'etichetta di un'immagine: «Ottica, dopo». */
export function useNomeImmagine(): (kind: SatelliteKind, moment: SatelliteMoment) => string {
  const t = useTesti(T);
  return (kind, moment) => `${t[kind]}, ${t[moment].toLowerCase()}`;
}

/** Si spegne la scelta che non ha immagine con l'altra com'è; resta accesa se
 *  è l'unica strada per arrivarci (due sole immagini in diagonale). */
function disponibile(
  set: SatelliteSet,
  attuale: { kind: SatelliteKind; moment: SatelliteMoment },
  kind: SatelliteKind,
  moment: SatelliteMoment,
): boolean {
  const c = (k: SatelliteKind, m: SatelliteMoment): boolean => Boolean(immagineDi(set, k, m)?.file);
  if (c(kind, moment)) return true;
  if (kind === attuale.kind) {
    const altro = TIPI.find((k) => k !== kind)!;
    return c(altro, moment) && !c(altro, attuale.moment);
  }
  const altro = MOMENTI.find((m) => m !== moment)!;
  return c(kind, altro) && !c(attuale.kind, altro);
}

function Dati({ immagine }: { immagine: SatelliteImage }): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const numero = (n: number): string => n.toLocaleString(loc, { maximumFractionDigits: 1 });
  const ore = immagine.hours_from_event;
  return (
    <dl className="satellite-dati">
      <dt>{t.satellite}</dt>
      <dd>{immagine.satellite}</dd>
      {immagine.acquired_at ? (
        <>
          <dt>{t.acquisita}</dt>
          <dd>
            {new Date(immagine.acquired_at).toLocaleString(loc, {
              day: "numeric",
              month: "long",
              year: "numeric",
              hour: "2-digit",
              minute: "2-digit",
              timeZone: "Europe/Rome",
            })}
          </dd>
        </>
      ) : null}
      {ore !== null ? (
        <>
          <dt>{t.distanza}</dt>
          <dd>{(ore < 0 ? t.prima : t.dopo)(numero(Math.abs(ore)))}</dd>
        </>
      ) : null}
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
  const immagine = insieme && scelta ? immagineDi(insieme, scelta.kind, scelta.moment) : undefined;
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
              disabled: !disponibile(insieme, scelta, scelta.kind, m),
            }))}
            onChange={(v) => {
              const m = v as SatelliteMoment;
              const k = immagineDi(insieme, scelta.kind, m)?.file
                ? scelta.kind
                : TIPI.find((x) => x !== scelta.kind)!;
              stato.mostra(k, m);
            }}
          />
          <SegmentedControl
            fullWidth
            size="xs"
            aria-label={t.tipo}
            value={scelta.kind}
            data={TIPI.map((k) => ({
              value: k,
              label: t[k],
              disabled: !disponibile(insieme, scelta, k, scelta.moment),
            }))}
            onChange={(v) => {
              const k = v as SatelliteKind;
              const m = immagineDi(insieme, k, scelta.moment)?.file
                ? scelta.moment
                : MOMENTI.find((x) => x !== scelta.moment)!;
              stato.mostra(k, m);
            }}
          />
          <div aria-live="polite">
            {immagine?.file ? <Dati immagine={immagine} /> : null}
            {insieme.images
              .filter((i) => !i.file)
              .map((i) => (
                <p key={`${i.kind}-${i.moment}`} className="satellite-assente">
                  {t.assente(nome(i.kind, i.moment), t[i.missing_reason ?? "failed"])}
                </p>
              ))}
          </div>
          {stato.rotta ? <p role="alert">{t.rotta}</p> : null}
          <p className="satellite-credito">{insieme.attribution}</p>
          <p>{t.nota}</p>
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
  const quando = immagineDi(insieme, scelta.kind, scelta.moment)?.acquired_at;
  return (
    <div className="satellite-credito-mappa" data-testid="foto-credito">
      <strong>
        {insieme.name} · {nome(scelta.kind, scelta.moment)}
      </strong>
      {quando
        ? ` · ${new Date(quando).toLocaleDateString(loc, { timeZone: "Europe/Rome" })}`
        : ""}
      <span> · {insieme.attribution}</span>
      <p>{t.attenuati}</p>
    </div>
  );
}
