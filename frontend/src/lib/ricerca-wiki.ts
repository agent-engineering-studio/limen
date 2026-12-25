// La ricerca della wiki, tutta nel browser: le guide, sezione per sezione, e le
// fonti. Le ancore sono quelle italiane, per posizione, come in `DocPage`.

import { ALGORITMI_MARKDOWN, ALGORITMI_MARKDOWN_EN } from "../content/algoritmi";
import { GUIDA_MARKDOWN, GUIDA_MARKDOWN_EN } from "../content/guida";
import { INSTALLARE_MARKDOWN, INSTALLARE_MARKDOWN_EN } from "../content/installare";
import { INTEGRAZIONI_MARKDOWN, INTEGRAZIONI_MARKDOWN_EN } from "../content/integrazioni";
import { PARTECIPARE_MARKDOWN, PARTECIPARE_MARKDOWN_EN } from "../content/partecipare";
import { FONTI } from "./fonti";
import type { Lingua } from "./i18n";
import { parseMarkdown, slugify } from "./markdown";
import type { Block } from "./markdown";

export interface Risultato {
  titolo: string;
  dove: string;
  estratto: string;
  href: string;
}

const MASSIMO = 20;

const PAGINE = [
  {
    route: "#/come-funziona",
    nome: { it: "Come funziona", en: "How it works" },
    testo: { it: GUIDA_MARKDOWN, en: GUIDA_MARKDOWN_EN },
  },
  {
    route: "#/algoritmi",
    nome: { it: "Algoritmi", en: "Algorithms" },
    testo: { it: ALGORITMI_MARKDOWN, en: ALGORITMI_MARKDOWN_EN },
  },
  {
    route: "#/installare",
    nome: { it: "Installare", en: "Install" },
    testo: { it: INSTALLARE_MARKDOWN, en: INSTALLARE_MARKDOWN_EN },
  },
  {
    route: "#/integrazioni",
    nome: { it: "Integrazioni", en: "Integrations" },
    testo: { it: INTEGRAZIONI_MARKDOWN, en: INTEGRAZIONI_MARKDOWN_EN },
  },
  {
    route: "#/partecipare",
    nome: { it: "Partecipare", en: "Take part" },
    testo: { it: PARTECIPARE_MARKDOWN, en: PARTECIPARE_MARKDOWN_EN },
  },
] as const;

const semplice = (s: string): string =>
  s
    .replace(/<!--[\s\S]*?-->/g, " ")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[*`]/g, "")
    .replace(/\s+/g, " ")
    .trim();

// Un carattere per un carattere, così la posizione trovata vale anche nell'originale.
const piatto = (s: string): string =>
  Array.from(s, (c) => c.normalize("NFD")[0]!.toLowerCase()[0]).join("");

function testoDi(b: Block): string {
  switch (b.kind) {
    case "paragraph":
    case "quote":
    case "code":
      return b.text;
    case "list":
      return b.items.join(" · ");
    case "table":
      return [b.header, ...b.rows].map((r) => r.join(" · ")).join(" · ");
    case "flow":
      return b.steps.map((s) => `${s.label} ${s.detail ?? ""}`).join(" · ");
    default:
      return "";
  }
}

interface Voce {
  titolo: string;
  dove: string;
  testo: string;
  href: string;
}

function sezioni(lingua: Lingua): Voce[] {
  return PAGINE.flatMap((p) => {
    const ancore = parseMarkdown(p.testo.it).flatMap((b) =>
      b.kind === "heading" && b.level >= 2 ? [slugify(b.text)] : [],
    );
    const voci: Voce[] = [{ titolo: p.nome[lingua], dove: p.nome[lingua], testo: "", href: p.route }];
    let k = 0;
    for (const b of parseMarkdown(p.testo[lingua])) {
      if (b.kind === "heading" && b.level >= 2) {
        const ancora = ancore[k++] ?? slugify(b.text);
        // `DocPage` dà un id solo a `##` e `###`: il resto sta nella sezione sopra.
        if (b.level <= 3) {
          voci.push({
            titolo: semplice(b.text),
            dove: p.nome[lingua],
            testo: "",
            href: `${p.route}/${ancora}`,
          });
          continue;
        }
      }
      if (b.kind === "heading" && b.level <= 1) continue;
      const voce = voci[voci.length - 1]!;
      voce.testo += ` ${semplice(b.kind === "heading" ? b.text : testoDi(b))}`;
    }
    return voci;
  });
}

function fonti(lingua: Lingua): Voce[] {
  return FONTI.map((f) => ({
    titolo: `${f.ente}: ${f.dataset[lingua]}`,
    dove: lingua === "it" ? "Fonti" : "Sources",
    testo: semplice(
      [
        f.cosa[lingua],
        f.accesso[lingua],
        f.interpretazione[lingua],
        ...f.ottenere.passi.map((p) => p[lingua]),
        f.senza[lingua],
        f.licenza,
        f.ottenere.variabile ?? "",
        f.ottenere.comando ?? "",
      ].join(" "),
    ),
    href: `#/fonti/${f.id}`,
  }));
}

const indici: Partial<Record<Lingua, Voce[]>> = {};

function estratto(testo: string, da: number): string {
  const inizio = Math.max(0, da - 60);
  const fine = inizio + 160;
  return `${inizio > 0 ? "…" : ""}${testo.slice(inizio, fine).trim()}${fine < testo.length ? "…" : ""}`;
}

/** Senza accenti e maiuscole; prima chi ha il termine nel titolo. */
export function cerca(termine: string, lingua: Lingua): readonly Risultato[] {
  const ago = piatto(termine.trim());
  if (ago.length < 2) return [];
  const voci = (indici[lingua] ??= [...sezioni(lingua), ...fonti(lingua)]);
  const nelTitolo: Risultato[] = [];
  const nelTesto: Risultato[] = [];
  for (const { titolo, dove, testo, href } of voci) {
    const pulito = testo.trim();
    const t = piatto(titolo).includes(ago);
    const i = piatto(pulito).indexOf(ago);
    if (t) nelTitolo.push({ titolo, dove, href, estratto: estratto(pulito, 0) });
    else if (i >= 0) nelTesto.push({ titolo, dove, href, estratto: estratto(pulito, i) });
  }
  return [...nelTitolo, ...nelTesto].slice(0, MASSIMO);
}
