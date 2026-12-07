// Il «?» accanto a un concetto (#846): apre, nel flusso della pagina, la
// spiegazione breve, la formula e i link alla guida e al libro.
//
// È una disclosure e non un popover sospeso: si apre sotto il concetto,
// dentro la scheda o la legenda che lo contiene, quindi non può coprire i
// controlli della mappa né uscire dallo schermo di un telefono. Tastiera:
// il bottone si raggiunge con Tab, Invio/Spazio apre e chiude, Esc chiude e
// riporta il fuoco sul bottone.

import { useCallback, useId, useRef, useState } from "react";
import type { JSX, KeyboardEvent } from "react";

import { testi, useLingua } from "../lib/i18n";
import { bookHref, CONCEPTS, guideHref } from "../lib/knowledge";
import type { Concept, ConceptId } from "../lib/knowledge";

const T = testi(
  {
    apri: (titolo: string) => `Che cos'è: ${titolo}`,
    formula: "Formula",
    valori: "I numeri sono in",
    guida: "Come funziona",
    libro: (cap: string) => `Il libro, capitolo ${cap}`,
    soloItaliano: "",
  },
  {
    apri: (titolo: string) => `What is it: ${titolo}`,
    formula: "Formula",
    valori: "The numbers live in",
    guida: "How it works",
    libro: (cap: string) => `The book, chapter ${cap}`,
    soloItaliano: " (in Italian)",
  },
);

/** Il numero del capitolo dal nome del file: `04-i-motori` → `4`. */
function numeroCapitolo(chapter: string): string {
  const m = /^0*(\d+)-/.exec(chapter);
  return m?.[1] ?? chapter;
}

export interface ConceptDisclosure {
  readonly button: JSX.Element;
  /** null finché è chiuso. */
  readonly panel: JSX.Element | null;
}

/**
 * Bottone e pannello separati, per chi deve metterli in due punti diversi —
 * una tabella mette il bottone nella cella del nome e il pannello in una riga
 * sotto, che occupa tutta la larghezza.
 */
export function useConceptDisclosure(id: ConceptId): ConceptDisclosure {
  const { lingua } = useLingua();
  const t = T[lingua];
  const c: Concept = CONCEPTS[id];
  const [aperto, setAperto] = useState(false);
  const bottone = useRef<HTMLButtonElement>(null);
  const panelId = useId();

  const chiudi = useCallback(() => {
    setAperto(false);
    bottone.current?.focus();
  }, []);
  const suEsc = useCallback(
    (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      chiudi();
    },
    [chiudi],
  );

  const button = (
    <button
      ref={bottone}
      type="button"
      className="kh-bottone"
      aria-expanded={aperto}
      aria-controls={panelId}
      aria-label={t.apri(c.title[lingua])}
      title={t.apri(c.title[lingua])}
      onClick={() => setAperto((v) => !v)}
      onKeyDown={aperto ? suEsc : undefined}
    >
      ?
    </button>
  );

  const { formula, yaml, book } = c;
  const panel = aperto ? (
    <div className="kh-pannello" id={panelId} role="note" onKeyDown={suEsc}>
      <strong className="kh-titolo">{c.title[lingua]}</strong>
      <p>{c.short[lingua]}</p>
      {formula ? (
        <p className="kh-formula">
          <span className="kh-etichetta">{t.formula}</span>
          <code>{formula[lingua]}</code>
        </p>
      ) : null}
      {yaml && yaml.length > 0 ? (
        <p className="kh-yaml">
          {t.valori}{" "}
          {[...new Set(yaml.map((k) => k.file))].map((f, i) => (
            <span key={f}>
              {i > 0 ? ", " : null}
              <code>config/hazards/{f}.yaml</code>
            </span>
          ))}
        </p>
      ) : null}
      <p className="kh-link">
        <a href={guideHref(c)}>{t.guida}</a>
        {book ? (
          <>
            {" · "}
            <a href={bookHref(book)} target="_blank" rel="noreferrer">
              {t.libro(numeroCapitolo(book.chapter))}
              {t.soloItaliano}
            </a>
          </>
        ) : null}
      </p>
    </div>
  ) : null;

  return { button, panel };
}

/** Bottone e pannello insieme, per un contenitore a blocchi. */
export function ConceptHint({ id }: { readonly id: ConceptId }): JSX.Element {
  const { button, panel } = useConceptDisclosure(id);
  return (
    <>
      {button}
      {panel}
    </>
  );
}

export default ConceptHint;
