// L'installazione Docker: la mappa dal vivo e ciò che serve a gestirla. Una
// rotta che non sta qui si apre sul sito pubblico (`lib/sito-pubblico.ts`).

import EsportaComune from "../components/EsportaComune";
import InstallazionePage from "../components/InstallazionePage";
import PrivacyPage from "../components/PrivacyPage";
import RegioniPage from "../components/RegioniPage";
import SensoriPage from "../components/SensoriPage";
import WeatherPage from "../components/WeatherPage";
import { inColonna } from "./cornice";
import type { AzioniComune, Pagine } from "./tipi";

export const PAGINE: Pagine = {
  installazione: inColonna(InstallazionePage),
  meteo: inColonna(WeatherPage),
  regioni: inColonna(RegioniPage),
  // Il modulo chiede di aver letto le regole «di questa pagina»: resta intera.
  sensori: inColonna(SensoriPage),
  privacy: inColonna(PrivacyPage),
};

export const AZIONI_COMUNE: AzioniComune = EsportaComune;
