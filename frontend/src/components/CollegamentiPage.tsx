// `#/collegamenti`: da un dato a un colore sulla mappa. Cinque colonne di
// bottoni, una catena accesa per volta; le linee sono solo un aiuto per gli
// occhi, la tabella sotto dice le stesse cose.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { JSX } from "react";

import "../collegamenti.css";
import { ARCHI, NODI, PERICOLI, catena, visibili } from "../lib/collegamenti";
import type { Arco, Colonna, Nodo } from "../lib/collegamenti";
import { FONTI } from "../lib/fonti";
import { testi, useLingua, useTesti } from "../lib/i18n";
import type { HazardType } from "../types";

const T = testi(
  {
    titolo: "Dal dato al colore sulla mappa",
    lede: "Scegli un pericolo, poi premi un nodo: resta accesa la strada che passa da lì.",
    scelta: "Pericolo",
    pericoli: { landslide: "Frane", flood: "Allagamenti", wildfire: "Incendi" },
    colonne: {
      fonte: "Fonte",
      fattore: "Dato per cella",
      componente: "Componente",
      pericolo: "Pericolo",
      risultato: "Risultato",
    },
    acceso: "nella catena",
    vuoto: "Premi un nodo per leggere cos'è e dove porta.",
    fonte: "Apri la scheda della fonte",
    leggi: "Leggi di più",
    tabella: "La stessa cosa in tabella",
    intestazioni: ["Fonte", "Dato per cella", "Componente", "Pericolo o risultato"],
    nessuno: "nessuno",
    nota: "Limen non è un'allerta ufficiale.",
  },
  {
    titolo: "From the data to the colour on the map",
    lede: "Choose a hazard, then press a node: the path through it stays lit.",
    scelta: "Hazard",
    pericoli: { landslide: "Landslides", flood: "Floods", wildfire: "Wildfires" },
    colonne: {
      fonte: "Source",
      fattore: "Per-cell input",
      componente: "Component",
      pericolo: "Hazard",
      risultato: "Result",
    },
    acceso: "in the chain",
    vuoto: "Press a node to read what it is and where it leads.",
    fonte: "Open the source card",
    leggi: "Read more",
    tabella: "The same as a table",
    intestazioni: ["Source", "Per-cell input", "Component", "Hazard or result"],
    nessuno: "none",
    nota: "Limen is not an official warning.",
  },
);

const COLONNE: readonly Colonna[] = ["fonte", "fattore", "componente", "pericolo", "risultato"];

interface Stato {
  pericolo: HazardType;
  scelto: string | null;
}

/** `#/collegamenti/<id-fonte>` apre con quella fonte accesa, nel suo pericolo. */
function dallHash(prima: Stato): Stato {
  const id = /^#\/collegamenti\/([^?]+)/.exec(window.location.hash)?.[1];
  const f = FONTI.find((x) => x.id === id && x.ruolo !== "valutazione");
  if (!f) return prima;
  const pericolo =
    f.pericoli.length === 0 || f.pericoli.includes(prima.pericolo)
      ? prima.pericolo
      : f.pericoli[0]!;
  return { pericolo, scelto: `fonte:${f.id}` };
}

interface Linea {
  chiave: string;
  d: string;
  accesa: boolean;
}

interface Riga {
  fonte: string | null;
  fattore: string | null;
  componente: string | null;
  fine: string;
}

/** Ogni strada dalla fonte al pericolo, o al risultato se non passa da un punteggio. */
function righe(archi: readonly Arco[], ids: ReadonlySet<string>): Riga[] {
  const figli = (id: string): string[] => archi.filter((a) => a.da === id).map((a) => a.a);
  const radici = [...ids].filter(
    (id) => /^(fonte|fattore):/.test(id) && !archi.some((a) => a.a === id),
  );
  const fuori: Riga[] = [];
  const segui = (id: string, strada: Riga): void => {
    if (id.startsWith("pericolo:") || id.startsWith("risultato:")) {
      fuori.push({ ...strada, fine: id });
      return;
    }
    if (id.startsWith("fattore:")) strada = { ...strada, fattore: id };
    if (id.startsWith("componente:")) strada = { ...strada, componente: id };
    const avanti = figli(id);
    if (avanti.length === 0) fuori.push(strada);
    for (const figlio of avanti) segui(figlio, strada);
  };
  for (const id of radici) {
    segui(id, {
      fonte: id.startsWith("fonte:") ? id : null,
      fattore: null,
      componente: null,
      fine: "",
    });
  }
  return fuori;
}

export default function CollegamentiPage(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const [stato, setStato] = useState<Stato>(() =>
    dallHash({ pericolo: "landslide", scelto: null }),
  );
  const { pericolo, scelto } = stato;

  useEffect(() => {
    const vai = (): void => setStato(dallHash);
    window.addEventListener("hashchange", vai);
    return () => window.removeEventListener("hashchange", vai);
  }, []);

  const ids = useMemo(() => visibili(pericolo), [pericolo]);
  const archi = useMemo(() => ARCHI.filter((a) => ids.has(a.da) && ids.has(a.a)), [ids]);
  const nodi = useMemo(() => NODI.filter((n) => ids.has(n.id)), [ids]);
  const accesi = useMemo(
    () => (scelto && ids.has(scelto) ? catena(scelto, archi) : null),
    [scelto, ids, archi],
  );
  const nodo = accesi ? NODI.find((n) => n.id === scelto) : undefined;
  const nome = (id: string | null): string =>
    NODI.find((n) => n.id === id)?.nome[lingua] ?? t.nessuno;

  const grafo = useRef<HTMLDivElement>(null);
  const [linee, setLinee] = useState<Linea[]>([]);
  useLayoutEffect(() => {
    const radice = grafo.current;
    if (!radice) return;
    const disegna = (): void => {
      const origine = radice.getBoundingClientRect();
      const rett = (id: string) =>
        radice.querySelector(`[data-nodo="${id}"]`)?.getBoundingClientRect();
      setLinee(
        archi.flatMap(({ da, a }) => {
          const r1 = rett(da);
          const r2 = rett(a);
          if (!r1 || !r2) return [];
          const x1 = r1.right - origine.left;
          const y1 = r1.top + r1.height / 2 - origine.top;
          const x2 = r2.left - origine.left;
          const y2 = r2.top + r2.height / 2 - origine.top;
          const m = (x1 + x2) / 2;
          return [
            {
              chiave: `${da}>${a}`,
              d: `M${x1} ${y1}C${m} ${y1} ${m} ${y2} ${x2} ${y2}`,
              accesa: !!accesi && accesi.has(da) && accesi.has(a),
            },
          ];
        }),
      );
    };
    disegna();
    if (typeof ResizeObserver === "undefined") return;
    const osserva = new ResizeObserver(disegna);
    osserva.observe(radice);
    return () => osserva.disconnect();
  }, [archi, accesi, lingua]);

  const bottone = (n: Nodo): JSX.Element => {
    const acceso = accesi?.has(n.id) ?? false;
    return (
      <li key={n.id}>
        <button
          type="button"
          data-nodo={n.id}
          data-acceso={acceso}
          aria-pressed={n.id === scelto}
          onClick={() =>
            setStato({ pericolo, scelto: n.id === scelto ? null : n.id })
          }
        >
          {acceso ? <span aria-hidden="true">● </span> : null}
          {n.nome[lingua]}
          {acceso ? <span className="coll-solo-lettori"> ({t.acceso})</span> : null}
        </button>
      </li>
    );
  };

  return (
    <article className="explainer coll">
      <h1>{t.titolo}</h1>
      <p>{t.lede}</p>

      <div className="coll-pericoli" role="group" aria-label={t.scelta}>
        {PERICOLI.map((p) => (
          <button
            key={p}
            type="button"
            aria-pressed={p === pericolo}
            onClick={() => setStato({ pericolo: p, scelto: null })}
          >
            {t.pericoli[p]}
          </button>
        ))}
      </div>

      <div className={`coll-grafo${accesi ? " coll-scelta" : ""}`} ref={grafo}>
        <svg className="coll-linee" aria-hidden="true">
          {linee.map((l) => (
            <path key={l.chiave} d={l.d} className={l.accesa ? "accesa" : undefined} />
          ))}
        </svg>
        {COLONNE.map((colonna) => (
          <section key={colonna} aria-label={t.colonne[colonna]}>
            <h2>{t.colonne[colonna]}</h2>
            <ul>{nodi.filter((n) => n.colonna === colonna).map(bottone)}</ul>
          </section>
        ))}
      </div>

      <div className={`coll-scheda${nodo ? " piena" : ""}`} aria-live="polite">
        {nodo ? (
          <>
            <p>
              <strong>{nodo.nome[lingua]}</strong>
            </p>
            <p>{nodo.cosa[lingua]}</p>
            {nodo.href ? (
              <p>
                <a href={nodo.href}>{nodo.colonna === "fonte" ? t.fonte : t.leggi}</a>
              </p>
            ) : null}
          </>
        ) : (
          <p>{t.vuoto}</p>
        )}
      </div>

      <h2>{t.tabella}</h2>
      <div className="coll-tabella" tabIndex={0} role="region" aria-label={t.tabella}>
        <table>
          <thead>
            <tr>
              {t.intestazioni.map((h) => (
                <th key={h} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {righe(archi, ids).map((r) => (
              <tr key={`${r.fonte}|${r.fattore}|${r.componente}|${r.fine}`}>
                <td>{nome(r.fonte)}</td>
                <td>{nome(r.fattore)}</td>
                <td>{nome(r.componente)}</td>
                <td>{nome(r.fine || null)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="coll-nota">{t.nota}</p>
    </article>
  );
}
