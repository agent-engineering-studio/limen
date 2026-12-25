// La navigazione della testata in tre modalità (#840): Monitoraggio,
// Analisi, Ricerca. Sul desktop ogni modalità è un menu; sotto i 900 px un
// solo bottone apre un cassetto con tutte e tre. I due rami stanno sempre
// nel DOM e il CSS mostra quello giusto: un `matchMedia` renderebbe la
// testata diversa nei test e al primo disegno.

import { useCallback, useRef, useState } from "react";
import type { JSX } from "react";
import { Popover, UnstyledButton, useMantineColorScheme, type MantineColorScheme } from "@mantine/core";

import { config } from "../lib/env";
import { testi, useTesti } from "../lib/i18n";
import {
  NAV_GROUPS,
  itemOfPage,
  modeOfPage,
  type NavGroup,
  type NavItemId,
  type NavMode,
  type Page,
} from "../lib/navigation";

const T = testi(
  {
    navigazione: "Navigazione",
    apriMenu: "Apri il menu",
    chiudiMenu: "Chiudi il menu",
    menu: "Menu",
    home: "Home",
    dati: "Dati",
    installa: "Installa",
    tema: "Tema",
    nomeTema: { light: "Chiaro", dark: "Scuro", auto: "Come il sistema" } satisfies Record<MantineColorScheme, string>,
    modo: {
      monitoring: "Monitoraggio",
      analysis: "Analisi",
      research: "Ricerca",
    } satisfies Record<NavMode, string>,
    voce: {
      map: "Mappa",
      regions: "Regioni da monitorare",
      layers: "Catalogo livelli",
      notifications: "Notifiche",
      checks: "Verifiche",
      atlas: "Atlante degli eventi",
      workspace: "Workspace territoriale",
      laboratory: "Laboratorio",
      observatory: "Osservatorio scientifico",
      guide: "Come funziona",
      integrations: "Integrazioni",
      sensors: "Sensori",
      sources: "Fonti",
      weather: "Meteo",
    } satisfies Record<NavItemId, string>,
  },
  {
    navigazione: "Navigation",
    apriMenu: "Open the menu",
    chiudiMenu: "Close the menu",
    menu: "Menu",
    home: "Home",
    dati: "Data",
    installa: "Install",
    tema: "Theme",
    nomeTema: { light: "Light", dark: "Dark", auto: "Same as the system" },
    modo: { monitoring: "Monitoring", analysis: "Analysis", research: "Research" },
    voce: {
      map: "Map",
      regions: "Regions to watch",
      layers: "Layer catalogue",
      notifications: "Notifications",
      checks: "Checks",
      atlas: "Events atlas",
      workspace: "Territorial workspace",
      laboratory: "Laboratory",
      observatory: "Scientific observatory",
      guide: "How it works",
      integrations: "Integrations",
      sensors: "Sensors",
      sources: "Sources",
      weather: "Weather",
    },
  },
);

/** Una modalità come disclosure e non come `role="menu"`: sono link di
 *  navigazione, e un menu applicativo cambierebbe i tasti con cui si
 *  percorrono. Il Popover è già nel bundle per i livelli della mappa. */
function ModoNav({
  gruppo,
  attivo,
  voceAttiva,
}: {
  gruppo: NavGroup;
  attivo: boolean;
  voceAttiva: NavItemId | null;
}): JSX.Element {
  const t = useTesti(T);
  const [aperto, setAperto] = useState(false);
  const idElenco = `nav-elenco-${gruppo.mode}`;
  return (
    <Popover
      opened={aperto}
      onChange={setAperto}
      position="bottom-start"
      offset={6}
      shadow="md"
      withRoles={false}
      returnFocus
    >
      <Popover.Target>
        <UnstyledButton
          className={`nav-modo ${attivo ? "on" : ""}`}
          aria-expanded={aperto}
          aria-controls={idElenco}
          onClick={() => setAperto((a) => !a)}
          onKeyDown={(e) => {
            // Mantine ascolta Esc solo dentro l'elenco: dal bottone non chiudeva.
            if (e.key === "Escape") setAperto(false);
          }}
        >
          <span>{t.modo[gruppo.mode]}</span>
          {attivo && voceAttiva ? (
            // La voce aperta accanto alla modalità: senza, «Ricerca»
            // evidenziata non dice se si è sulla guida o sulle fonti.
            <span className="nav-modo-voce">· {t.voce[voceAttiva]}</span>
          ) : null}
          <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden>
            <path d="M2 3.5l3 3 3-3" stroke="currentColor" strokeWidth="1.5" fill="none" />
          </svg>
        </UnstyledButton>
      </Popover.Target>
      <Popover.Dropdown className="nav-modo-menu">
        <ul id={idElenco}>
          {gruppo.items.map((i) => (
            <li key={i.id}>
              <a
                href={i.href}
                aria-current={i.id === voceAttiva ? "page" : undefined}
                className={i.id === voceAttiva ? "on" : ""}
                onClick={() => setAperto(false)}
              >
                {t.voce[i.id]}
              </a>
            </li>
          ))}
        </ul>
      </Popover.Dropdown>
    </Popover>
  );
}

const TEMI: readonly MantineColorScheme[] = ["light", "dark", "auto"];

/** Il tema dell'interfaccia (#840): chiaro, scuro o quello del sistema. La
 *  scelta resta nel browser (`CHIAVE_TEMA`); la mappa resta scura comunque,
 *  perché è lì che la scala del rischio è verificata. */
export function SelettoreTema(): JSX.Element {
  const t = useTesti(T);
  const { colorScheme, setColorScheme } = useMantineColorScheme();
  return (
    <div className="lingua-switch tema-switch" role="group" aria-label={t.tema}>
      {TEMI.map((tema) => (
        <button
          key={tema}
          type="button"
          className={tema === colorScheme ? "on" : ""}
          aria-pressed={tema === colorScheme}
          aria-label={t.nomeTema[tema]}
          title={t.nomeTema[tema]}
          onClick={() => setColorScheme(tema)}
        >
          <IconaTema tema={tema} />
        </button>
      ))}
    </div>
  );
}

function IconaTema({ tema }: { tema: MantineColorScheme }): JSX.Element {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      {tema === "light" ? (
        <>
          <circle cx="12" cy="12" r="4.5" />
          <path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8" />
        </>
      ) : tema === "dark" ? (
        <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" />
      ) : (
        <>
          <rect x="3" y="4" width="18" height="12" rx="1.5" />
          <path d="M8 20h8M12 16v4" />
        </>
      )}
    </svg>
  );
}

/** Le quattro voci del sito pubblico. Ogni pagina che non è di un'altra voce
 *  è dentro la wiki. */
function NavPubblica({ page }: { page: Page }): JSX.Element {
  const t = useTesti(T);
  const attiva =
    page === "home" || page === "privacy" || page === "partecipare"
      ? null
      : page === "dashboard"
        ? "mappa"
        : page === "fonti"
          ? "dati"
          : page === "installare" || page === "installazione"
            ? "installa"
            : "wiki";
  const voci = [
    { id: "mappa", href: "#/dashboard", testo: t.voce.map },
    { id: "wiki", href: "#/wiki", testo: "Wiki" },
    { id: "dati", href: "#/fonti", testo: t.dati },
    { id: "installa", href: "#/installare", testo: t.installa },
  ];
  return (
    <nav className="zen-nav" aria-label={t.navigazione}>
      {voci.map((v) => (
        <a key={v.id} href={v.href} aria-current={v.id === attiva ? "page" : undefined}>
          {v.testo}
        </a>
      ))}
    </nav>
  );
}

export function AppNav({ page }: { page: Page }): JSX.Element {
  return config.demo ? <NavPubblica page={page} /> : <NavModi page={page} />;
}

function NavModi({ page }: { page: Page }): JSX.Element {
  const t = useTesti(T);
  const [aperto, setAperto] = useState(false);
  const cassetto = useRef<HTMLDialogElement | null>(null);
  const apri = useCallback(() => {
    cassetto.current?.showModal();
    setAperto(true);
  }, []);
  const chiudi = useCallback(() => cassetto.current?.close(), []);
  const modoAttivo = modeOfPage(page);
  const voceAttiva = itemOfPage(page)?.id ?? null;

  return (
    <>
      <nav className="app-nav app-nav-modi" aria-label={t.navigazione}>
        {NAV_GROUPS.map((g) => (
          // La chiave porta la pagina: cambiare rotta da un altro link chiude
          // l'elenco rimasto aperto.
          <ModoNav key={`${g.mode}-${page}`} gruppo={g} attivo={g.mode === modoAttivo} voceAttiva={voceAttiva} />
        ))}
      </nav>

      <button
        type="button"
        className="nav-burger"
        onClick={apri}
        aria-label={t.apriMenu}
        aria-haspopup="dialog"
        aria-expanded={aperto}
        aria-controls="nav-cassetto"
      >
        <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden>
          <path d="M4 7h16M4 12h16M4 17h16" stroke="currentColor" strokeWidth="2" />
        </svg>
      </button>
      {/* Un <dialog> nativo e non il Drawer di Mantine: trappola del focus,
          Esc e ritorno del focus al bottone li dà il browser, senza 70 kB in
          più nel bundle. */}
      <dialog
        id="nav-cassetto"
        ref={cassetto}
        className="nav-cassetto"
        aria-labelledby="nav-cassetto-titolo"
        onClose={() => setAperto(false)}
        onClick={(e) => {
          // Il clic sullo sfondo arriva al <dialog> stesso: chiude.
          if (e.target === e.currentTarget) chiudi();
        }}
      >
        <div className="nav-cassetto-testa">
          <h2 id="nav-cassetto-titolo">{t.menu}</h2>
          <button type="button" className="nav-cassetto-chiudi" onClick={chiudi} aria-label={t.chiudiMenu}>
            ✕
          </button>
        </div>
        <nav aria-label={t.navigazione}>
          <a href="#/" className={page === "home" ? "on" : ""} onClick={chiudi}>
            {t.home}
          </a>
          {NAV_GROUPS.map((g) => (
            <section key={g.mode} aria-labelledby={`nav-modo-${g.mode}`}>
              <h3 id={`nav-modo-${g.mode}`}>{t.modo[g.mode]}</h3>
              <ul>
                {g.items.map((i) => (
                  <li key={i.id}>
                    <a
                      href={i.href}
                      aria-current={i.id === voceAttiva ? "page" : undefined}
                      className={i.id === voceAttiva ? "on" : ""}
                      onClick={chiudi}
                    >
                      {t.voce[i.id]}
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </nav>
      </dialog>
    </>
  );
}

export default AppNav;
