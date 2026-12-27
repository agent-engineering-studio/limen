// Il menu della testata: quello del sito pubblico e quello dell'installazione
// (#1066). Le voci che ne aprono altre sono una disclosure.

import { useState } from "react";
import type { JSX } from "react";
import { Popover, UnstyledButton, useMantineColorScheme, type MantineColorScheme } from "@mantine/core";

import { config } from "../lib/env";
import { testi, useTesti } from "../lib/i18n";
import {
  MENU_INSTALLAZIONE,
  MENU_PUBBLICO,
  vociAttive,
  type NavGroup,
  type NavItemId,
  type Page,
} from "../lib/navigation";
import { indirizzoPubblico } from "../lib/sito-pubblico";

const T = testi(
  {
    navigazione: "Navigazione",
    tema: "Tema",
    nomeTema: { light: "Chiaro", dark: "Scuro", auto: "Come il sistema" } satisfies Record<MantineColorScheme, string>,
    sitoPubblico: "Sito pubblico",
    voce: {
      map: "Mappa",
      analysis: "Analisi",
      regions: "Regioni da monitorare",
      layers: "Catalogo livelli",
      notifications: "Notifiche",
      checks: "Verifiche",
      atlas: "Atlante degli eventi",
      workspace: "Workspace territoriale",
      laboratory: "Laboratorio",
      experiments: "Esperimenti",
      observatory: "Osservatorio scientifico",
      wiki: "Wiki",
      data: "Dati",
      install: "Installa",
      status: "Stato dell'installazione",
    } satisfies Record<NavItemId, string>,
  },
  {
    navigazione: "Navigation",
    tema: "Theme",
    nomeTema: { light: "Light", dark: "Dark", auto: "Same as the system" },
    sitoPubblico: "Public site",
    voce: {
      map: "Map",
      analysis: "Analysis",
      regions: "Regions to watch",
      layers: "Layer catalogue",
      notifications: "Notifications",
      checks: "Checks",
      atlas: "Events atlas",
      workspace: "Territorial workspace",
      laboratory: "Laboratory",
      experiments: "Experiments",
      observatory: "Scientific observatory",
      wiki: "Wiki",
      data: "Data",
      install: "Install",
      status: "State of the installation",
    },
  },
);

/** Un gruppo come disclosure e non come `role="menu"`: sono link di
 *  navigazione, e un menu applicativo cambierebbe i tasti con cui si
 *  percorrono. */
function GruppoNav({ gruppo, attive }: { gruppo: NavGroup; attive: readonly NavItemId[] }): JSX.Element {
  const t = useTesti(T);
  const [aperto, setAperto] = useState(false);
  const idElenco = `nav-elenco-${gruppo.id}`;
  return (
    <Popover
      opened={aperto}
      onChange={setAperto}
      position="bottom-start"
      offset={6}
      withRoles={false}
      returnFocus
    >
      <Popover.Target>
        <UnstyledButton
          className={`nav-modo ${attive.includes(gruppo.id) ? "on" : ""}`}
          aria-expanded={aperto}
          aria-controls={idElenco}
          onClick={() => setAperto((a) => !a)}
          onKeyDown={(e) => {
            // Mantine ascolta Esc solo dentro l'elenco: dal bottone non chiudeva.
            if (e.key === "Escape") setAperto(false);
          }}
        >
          <span>{t.voce[gruppo.id]}</span>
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
                aria-current={attive.includes(i.id) ? "page" : undefined}
                className={attive.includes(i.id) ? "on" : ""}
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

export function AppNav({ page }: { page: Page }): JSX.Element {
  const t = useTesti(T);
  const menu = config.demo ? MENU_PUBBLICO : MENU_INSTALLAZIONE;
  const attive = vociAttive(menu, page);
  return (
    <nav className={config.demo ? "zen-nav" : "app-nav"} aria-label={t.navigazione}>
      {menu.map((v) =>
        "items" in v ? (
          // La chiave porta la pagina: cambiare rotta da un altro link chiude
          // l'elenco rimasto aperto.
          <GruppoNav key={`${v.id}-${page}`} gruppo={v} attive={attive} />
        ) : (
          <a
            key={v.id}
            href={v.href}
            className={attive.includes(v.id) ? "on" : ""}
            aria-current={attive.includes(v.id) ? "page" : undefined}
          >
            {t.voce[v.id]}
          </a>
        ),
      )}
      {config.demo ? null : (
        <a href={indirizzoPubblico()} target="_blank" rel="noreferrer">
          {t.sitoPubblico} ↗
        </a>
      )}
    </nav>
  );
}

export default AppNav;
