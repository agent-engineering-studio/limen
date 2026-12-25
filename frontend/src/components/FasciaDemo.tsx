// La riga dei dati del sito pubblico: di quando è la fotografia, che non è
// un'allerta, e cosa la fotografia non copre. Montata solo con `config.demo`.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { caricaManifest, LINK_CLAUDE, LINK_INSTALLA } from "../lib/demo";
import type { ManifestDemo } from "../lib/demo";
import { useNomiAoi } from "../lib/aoi-nomi";
import { testi, useLocale, useTesti } from "../lib/i18n";

const NON_UFFICIALE = {
  it: "non è un'allerta ufficiale",
  en: "not an official warning",
};

const T = testi(
  {
    dati: (quando: string) => `Dati del ${quando} · ${NON_UFFICIALE.it}`,
    nonUfficiale: NON_UFFICIALE.it,
    vecchia:
      "Questa fotografia ha più di 24 ore: la situazione può essere cambiata",
    mancante: "Dati della demo non disponibili",
    solo: (regioni: string) =>
      `Solo ${regioni}: altrove la mappa vuota non vuol dire assenza di pericolo`,
    senzaBollettino:
      "Manca il bollettino di oggi della Protezione Civile: non vuol dire nessuna allerta",
    installa: "Installa Limen",
    claude: "Parla con Limen da Claude",
  },
  {
    dati: (quando: string) => `Data from ${quando} · ${NON_UFFICIALE.en}`,
    nonUfficiale: NON_UFFICIALE.en,
    vecchia: "This snapshot is over 24 hours old: the situation may have changed",
    mancante: "Demo data not available",
    solo: (regioni: string) =>
      `Only ${regioni}: elsewhere an empty map does not mean there is no hazard`,
    senzaBollettino:
      "Today's Civil Protection bulletin is missing: this does not mean there are no warnings",
    installa: "Install Limen",
    claude: "Talk to Limen from Claude",
  },
);

const REGIONI_ITALIANE = 20;

export function eVecchia(istantanea: string, adesso: number): boolean {
  return adesso - Date.parse(istantanea) > 24 * 3600_000;
}

/** La data della fotografia in ora di Roma; senza l'ora se è nel futuro. */
export function dataIstantanea(istantanea: string, adesso: number, loc: string): string {
  const d = new Date(istantanea);
  const giorno: Intl.DateTimeFormatOptions = {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    timeZone: "Europe/Rome",
  };
  return d.getTime() > adesso
    ? d.toLocaleDateString(loc, giorno)
    : d.toLocaleString(loc, { ...giorno, hour: "2-digit", minute: "2-digit" });
}

/** «24 dicembre 2026, 20:54» in ora di Roma; senza l'ora se è nel futuro. */
function dataEstesa(istantanea: string, adesso: number, loc: string): string {
  const d = new Date(istantanea);
  const fuso = { timeZone: "Europe/Rome" };
  const giorno = d.toLocaleDateString(loc, { ...fuso, day: "numeric", month: "long", year: "numeric" });
  return d.getTime() > adesso
    ? giorno
    : `${giorno}, ${d.toLocaleTimeString(loc, { ...fuso, hour: "2-digit", minute: "2-digit" })}`;
}

/** I due collegamenti a GitHub, nel piè di pagina e dietro «Altro». */
export function LinkDemo(): JSX.Element {
  const t = useTesti(T);
  return (
    <span className="link-demo">
      <a href={LINK_INSTALLA} target="_blank" rel="noreferrer">
        {t.installa}
      </a>
      <a href={LINK_CLAUDE} target="_blank" rel="noreferrer">
        {t.claude}
      </a>
    </span>
  );
}

export default function FasciaDemo(): JSX.Element {
  const t = useTesti(T);
  const loc = useLocale();
  const nome = useNomiAoi();
  // `undefined` = in lettura, `null` = non si legge.
  const [manifest, setManifest] = useState<ManifestDemo | null | undefined>(undefined);
  const [adesso, setAdesso] = useState(() => Date.now());

  useEffect(() => {
    let vivo = true;
    caricaManifest().then(
      (m) => vivo && setManifest(m),
      () => vivo && setManifest(null),
    );
    const id = window.setInterval(() => setAdesso(Date.now()), 60_000);
    return () => {
      vivo = false;
      window.clearInterval(id);
    };
  }, []);

  return (
    <div className="fascia-demo" role="status">
      {manifest ? (
        <span>{t.dati(dataEstesa(manifest.istantanea, adesso, loc))}</span>
      ) : (
        <>
          {manifest === null ? <span>{t.mancante}</span> : null}
          <span>{t.nonUfficiale}</span>
        </>
      )}
      {manifest && eVecchia(manifest.istantanea, adesso) ? (
        <strong className="fascia-vecchia">{t.vecchia}</strong>
      ) : null}
      {manifest && manifest.aoi.length < REGIONI_ITALIANE ? (
        <span>{t.solo(manifest.aoi.map(nome).join(", "))}</span>
      ) : null}
      {manifest && !manifest.bollettino_dpc ? <span>{t.senzaBollettino}</span> : null}
    </div>
  );
}
