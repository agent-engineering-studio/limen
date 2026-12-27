// Il sito pubblico: tutte le pagine, sulla fotografia dei dati.

import AlgoritmiPage from "../components/AlgoritmiPage";
import CollegamentiPage from "../components/CollegamentiPage";
import EventsAtlasPage from "../components/EventsAtlasPage";
import FontiPage from "../components/FontiPage";
import GuidaPage from "../components/GuidaPage";
import InstallarePage from "../components/InstallarePage";
import InstallazionePage from "../components/InstallazionePage";
import IntegrationsPage from "../components/IntegrationsPage";
import LaboratorioPage from "../components/LaboratorioPage";
import LayerCataloguePage from "../components/LayerCataloguePage";
import NotificationsPage from "../components/NotificationsPage";
import OsservatorioPage from "../components/OsservatorioPage";
import PartecipaPage from "../components/PartecipaPage";
import PrivacyPage from "../components/PrivacyPage";
import RegioniPage from "../components/RegioniPage";
import SciencePage from "../components/SciencePage";
import SensoriPage from "../components/SensoriPage";
import ShadowDiagnosticsPage from "../components/ShadowDiagnosticsPage";
import VerifichePage from "../components/VerifichePage";
import WeatherPage from "../components/WeatherPage";
import WikiPage from "../components/WikiPage";
import WorkspacePage, { FissaNelWorkspace } from "../components/WorkspacePage";
import { LabDashboardPage } from "../components/lab/LabDashboardPage";
import { LabTodayPage } from "../components/lab/LabTodayPage";
import HomeZen from "../components/zen/HomeZen";
import { inColonna, soloInItaliano } from "./cornice";
import type { AzioniComune, Pagine } from "./tipi";

export const PAGINE: Pagine = {
  home: HomeZen,
  regioni: inColonna(RegioniPage),
  livelli: inColonna(LayerCataloguePage),
  notifiche: inColonna(NotificationsPage),
  verifiche: inColonna(() => <VerifichePage />),
  atlante: inColonna(EventsAtlasPage),
  workspace: inColonna(WorkspacePage),
  lab: LabTodayPage,
  labTechnical: LabDashboardPage,
  laboratorio: inColonna(LaboratorioPage),
  osservatorio: inColonna(OsservatorioPage),
  wiki: inColonna(WikiPage),
  guida: soloInItaliano(GuidaPage),
  algoritmi: inColonna(AlgoritmiPage),
  collegamenti: inColonna(CollegamentiPage),
  science: soloInItaliano(SciencePage),
  shadow: inColonna(ShadowDiagnosticsPage),
  integrations: soloInItaliano(IntegrationsPage),
  sensori: inColonna(SensoriPage),
  fonti: inColonna(FontiPage),
  meteo: inColonna(WeatherPage),
  installare: inColonna(InstallarePage),
  installazione: inColonna(InstallazionePage),
  partecipare: inColonna(PartecipaPage),
  privacy: inColonna(PrivacyPage),
};

export const AZIONI_COMUNE: AzioniComune = ({ comune }) => (
  <FissaNelWorkspace istat={comune.istat_code} nome={comune.name} />
);
