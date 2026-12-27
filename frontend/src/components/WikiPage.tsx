// `#/wiki`: l'indice per domande e la ricerca. Non chiama l'API: si apre anche
// quando i dati della mappa mancano.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { config } from "../lib/env";
import { testi, useLingua, useTesti } from "../lib/i18n";
import { cerca } from "../lib/ricerca-wiki";
import "../wiki.css";

type Voce = readonly [href: string, nome: string, spiegazione: string];
type Passo = readonly [href: string, nome: string];

const T = testi(
  {
    titolo: "Wiki",
    lede: "Tutto quello che serve per capire Limen, a partire dalla domanda che hai.",
    avvertenza:
      "Limen non è un'allerta ufficiale. Per le allerte valgono i bollettini della Protezione Civile e del tuo Comune.",
    cerca: "Cerca nella wiki",
    risultati: "Risultati",
    uno: "1 risultato",
    molti: (n: number) => `${n} risultati`,
    nessuno: "Nessun risultato",
    percorsiTitolo: "Da dove cominciare",
    percorsi: [
      [
        "Cittadino",
        [
          ["#/come-funziona/in-breve", "Cos'è in breve"],
          ["#/dashboard", "La mappa"],
          ["#/come-funziona/come-leggere-la-mappa", "Come leggerla"],
        ],
      ],
      [
        "Tecnico comunale",
        [
          ["#/come-funziona/l-allerta-per-comune", "L'allerta per comune"],
          ["#/verifiche", "Quanto ci azzecca"],
          ["#/installare", "Installarlo"],
        ],
      ],
      [
        "Sviluppatore",
        [
          ["#/algoritmi", "Gli algoritmi"],
          ["#/collegamenti", "I collegamenti"],
          ["#/integrazioni", "API e MCP"],
          ["#/partecipare/chi-sviluppa", "Contribuire"],
        ],
      ],
    ] as readonly (readonly [string, readonly Passo[]])[],
    domande: [
      [
        "Cos'è Limen",
        [
          ["#/come-funziona/in-breve", "In breve", "Cosa fa, in poche righe."],
          [
            "#/come-funziona/cosa-aggiunge-al-bollettino",
            "Cosa aggiunge al bollettino",
            "Che rapporto ha con le allerte ufficiali.",
          ],
          ["#/come-funziona/limiti-dichiarati", "Limiti dichiarati", "Cosa non sa fare."],
        ],
      ],
      [
        "Come calcola il rischio",
        [
          ["#/algoritmi", "Gli algoritmi", "Le formule, una per una."],
          ["#/come-funziona/i-tre-motori", "I tre motori", "Frane, allagamenti, incendi."],
          ["#/modello", "Il modello delle frane", "I parametri in uso."],
          ["#/come-funziona/la-previsione", "La previsione", "Come guarda avanti."],
        ],
      ],
      [
        "Con quali dati e come ottenerli",
        [
          ["#/fonti", "Le fonti", "Dove si prendono, con quale licenza e chiave."],
          ["#/come-funziona/il-layer-dati-gli-open-data", "I dati aperti", "Lenti, veloci e di verità."],
          ["#/installare/caricare-i-dati", "Caricare i dati", "I comandi dell'installazione."],
        ],
      ],
      [
        "Come si collegano",
        [
          ["#/collegamenti", "Dal dato al colore", "La strada di ogni dato, fino alla mappa."],
          ["#/come-funziona/il-territorio-in-celle", "Il territorio in celle", "Perché 1 km."],
        ],
      ],
      [
        "Quanto ci azzecca",
        [
          ["#/verifiche", "Le verifiche", "Eventi veri a confronto con ciò che diceva prima."],
          [
            "#/come-funziona/come-si-misura-una-previsione-di-disastri",
            "Come si misura",
            "Perché conta anche quanto spesso si allerta.",
          ],
          ["#/come-funziona/limiti-dichiarati", "I limiti", "Cosa resta scoperto."],
        ],
      ],
      [
        "Come si installa e si gestisce",
        [
          ["#/installare", "Installare", "Sul Mac o su un server."],
          ["#/installare/il-file-di-configurazione", "La configurazione", "Il file delle impostazioni."],
          ["#/installare/se-qualcosa-non-va", "Se qualcosa non va", "I controlli da fare."],
        ],
      ],
      [
        "Come si usa da un programma o da Claude",
        [
          ["#/integrazioni/api-rest", "API REST", "Leggere i dati da un programma."],
          [
            "#/integrazioni/mcp-chiedere-dati-e-azioni-a-limen",
            "MCP",
            "Fare domande a Limen da Claude.",
          ],
          ["#/integrazioni/a2a-interoperabilita-tra-agent", "A2A", "Da un altro agente."],
          ["#/integrazioni/tile-vettoriali", "Tile", "I livelli per QGIS o una mappa propria."],
        ],
      ],
    ] as readonly (readonly [string, readonly Voce[]])[],
    libro: "Il libro",
    libroCosa: "Per approfondire, capitolo per capitolo.",
    documentazione: "Tutta la documentazione",
    documentazioneCosa: "La wiki completa del progetto su GitHub: manuale, API, dati, misure e decisioni.",
  },
  {
    titolo: "Wiki",
    lede: "Everything you need to understand Limen, starting from your question.",
    avvertenza:
      "Limen is not an official warning. For warnings, follow the Civil Protection bulletins and your municipality.",
    cerca: "Search the wiki",
    risultati: "Results",
    uno: "1 result",
    molti: (n: number) => `${n} results`,
    nessuno: "No results",
    percorsiTitolo: "Where to start",
    percorsi: [
      [
        "Resident",
        [
          ["#/come-funziona/in-breve", "What it is, briefly"],
          ["#/dashboard", "The map"],
          ["#/come-funziona/come-leggere-la-mappa", "How to read it"],
        ],
      ],
      [
        "Municipal officer",
        [
          ["#/come-funziona/l-allerta-per-comune", "The municipality alert"],
          ["#/verifiche", "How often it is right"],
          ["#/installare", "Install it"],
        ],
      ],
      [
        "Developer",
        [
          ["#/algoritmi", "The algorithms"],
          ["#/collegamenti", "The connections"],
          ["#/integrazioni", "API and MCP"],
          ["#/partecipare/chi-sviluppa", "Contribute"],
        ],
      ],
    ],
    domande: [
      [
        "What Limen is",
        [
          ["#/come-funziona/in-breve", "In brief", "What it does, in a few lines."],
          [
            "#/come-funziona/cosa-aggiunge-al-bollettino",
            "What it adds to the bulletin",
            "How it relates to official warnings.",
          ],
          ["#/come-funziona/limiti-dichiarati", "Declared limits", "What it cannot do."],
        ],
      ],
      [
        "How it computes the risk",
        [
          ["#/algoritmi", "The algorithms", "The formulas, one by one."],
          ["#/come-funziona/i-tre-motori", "The three engines", "Landslides, floods, wildfires."],
          ["#/modello", "The landslide model", "The parameters in use."],
          ["#/come-funziona/la-previsione", "The forecast", "How it looks ahead."],
        ],
      ],
      [
        "Which data, and how to get them",
        [
          ["#/fonti", "The sources", "Where to get them, with which licence and key."],
          ["#/come-funziona/il-layer-dati-gli-open-data", "The open data", "Slow, fast and ground truth."],
          ["#/installare/caricare-i-dati", "Load the data", "The install commands."],
        ],
      ],
      [
        "How they connect",
        [
          ["#/collegamenti", "From data to colour", "The path of each input to the map."],
          ["#/come-funziona/il-territorio-in-celle", "The land in cells", "Why 1 km."],
        ],
      ],
      [
        "How often it is right",
        [
          ["#/verifiche", "The checks", "Real events against what it said before."],
          [
            "#/come-funziona/come-si-misura-una-previsione-di-disastri",
            "How it is measured",
            "Why how often it alerts counts too.",
          ],
          ["#/come-funziona/limiti-dichiarati", "The limits", "What is still uncovered."],
        ],
      ],
      [
        "How to install and run it",
        [
          ["#/installare", "Install", "On a Mac or on a server."],
          ["#/installare/il-file-di-configurazione", "Configuration", "The settings file."],
          ["#/installare/se-qualcosa-non-va", "When something is wrong", "What to check."],
        ],
      ],
      [
        "How to use it from a program or from Claude",
        [
          ["#/integrazioni/api-rest", "REST API", "Read the data from a program."],
          [
            "#/integrazioni/mcp-chiedere-dati-e-azioni-a-limen",
            "MCP",
            "Ask Limen questions from Claude.",
          ],
          ["#/integrazioni/a2a-interoperabilita-tra-agent", "A2A", "From another agent."],
          ["#/integrazioni/tile-vettoriali", "Tiles", "Layers for QGIS or your own map."],
        ],
      ],
    ],
    libro: "The book",
    libroCosa: "To go deeper, chapter by chapter. In Italian.",
    documentazione: "All the documentation",
    documentazioneCosa: "The full project wiki on GitHub: manual, API, data, measurements and decisions. Mostly in Italian.",
  },
);

function termineDallHash(): string {
  return new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("q") ?? "";
}

/** Il termine resta nell'indirizzo, così la ricerca si condivide. */
function scrivi(termine: string): void {
  const query = new URLSearchParams(window.location.hash.split("?")[1] ?? "");
  if (termine) query.set("q", termine);
  else query.delete("q");
  const coda = query.toString();
  window.history.replaceState(null, "", `#/wiki${coda ? `?${coda}` : ""}`);
}

export default function WikiPage(): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const [termine, setTermine] = useState(termineDallHash);

  useEffect(() => {
    const vai = (): void => setTermine(termineDallHash());
    window.addEventListener("hashchange", vai);
    return () => window.removeEventListener("hashchange", vai);
  }, []);

  const cercando = termine.trim().length >= 2;
  const trovati = cerca(termine, lingua);
  const conta =
    trovati.length === 0 ? t.nessuno : trovati.length === 1 ? t.uno : t.molti(trovati.length);

  return (
    <article className="explainer wiki">
      <h1>{t.titolo}</h1>
      <p>{t.lede}</p>
      <p className="wiki-avvertenza">{t.avvertenza}</p>

      <form role="search" onSubmit={(e) => e.preventDefault()}>
        <label htmlFor="wiki-cerca">{t.cerca}</label>
        <input
          id="wiki-cerca"
          type="search"
          autoComplete="off"
          value={termine}
          onChange={(e) => {
            setTermine(e.target.value);
            scrivi(e.target.value);
          }}
        />
      </form>
      <p className="wiki-conta" role="status">
        {cercando ? conta : ""}
      </p>
      {trovati.length > 0 ? (
        <ol className="wiki-elenco" aria-label={t.risultati}>
          {trovati.map((r) => (
            <li key={`${r.href}|${r.titolo}`}>
              <a href={r.href}>{r.titolo}</a>
              <span>
                {r.dove}
                {r.estratto ? ` · ${r.estratto}` : ""}
              </span>
            </li>
          ))}
        </ol>
      ) : null}

      {cercando ? null : (
        <>
          <h2>{t.percorsiTitolo}</h2>
          {t.percorsi.map(([chi, passi]) => (
            <div className="wiki-percorso" key={chi}>
              <h3>{chi}</h3>
              <ol>
                {passi.map(([href, nome]) => (
                  <li key={href}>
                    <a href={href}>{nome}</a>
                  </li>
                ))}
              </ol>
            </div>
          ))}
          {t.domande.map(([domanda, voci]) => (
            <section key={domanda} data-domanda>
              <h2>{domanda}</h2>
              <ul className="wiki-elenco">
                {voci.map(([href, nome, spiegazione]) => (
                  <li key={href}>
                    <a href={href}>{nome}</a>
                    <span>{spiegazione}</span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <h2>
            <a href={config.bookUrl} target="_blank" rel="noreferrer">
              {t.libro}
            </a>
          </h2>
          <p>{t.libroCosa}</p>
          <h2>
            <a href={config.docsUrl} target="_blank" rel="noreferrer">
              {t.documentazione}
            </a>
          </h2>
          <p>{t.documentazioneCosa}</p>
        </>
      )}
    </article>
  );
}
