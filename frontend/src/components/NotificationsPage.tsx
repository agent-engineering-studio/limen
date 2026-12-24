// «Notifiche» (#838): come ricevere le allerte di un comune su Telegram.
//
// Con il bot attivo spiega l'iscrizione; senza, dice a chi installa Limen
// come crearne e collegarne uno. Se la lettura fallisce non dice né l'una
// né l'altra cosa: un bot dichiarato attivo che non risponde è peggio di
// una pagina che ammette di non sapere.

import { Alert, Anchor, Code, List } from "@mantine/core";
import { useCallback, useEffect, useState } from "react";
import type { JSX } from "react";

import { defaultApiClient } from "../lib/api-client";
import { testi, useLingua, useTesti } from "../lib/i18n";
import type { TelegramNotificationsResponse } from "../types";
import { config } from "../lib/env";
import SoloInstallata from "./SoloInstallata";

const T = testi(
  {
    demoTesto:
      "Un bot Telegram avvisa chi si iscrive quando il pericolo di frana, allagamento o incendio sale nei comuni scelti. Il bot e le iscrizioni stanno in un'installazione di Limen: la demo non ne ha.",
    pagina: "Notifiche",
    occhiello: "Monitoraggio · notifiche",
    titolo: "Le allerte del tuo comune su Telegram",
    lede: "Limen può scriverti su Telegram quando il pericolo di frana, allagamento o incendio sale nei comuni che scegli. Niente account: basta una chat con il bot.",
    caricamento: "Controllo se le notifiche sono attive…",
    errore:
      "Non riesco a sapere adesso se le notifiche Telegram sono attive su questa installazione.",
    riprova: "Riprova",
    attivoTitolo: "Notifiche Telegram attive",
    apri: (nome: string) => `Apri @${nome} su Telegram`,
    senzaNome:
      "Il bot è attivo, ma questa installazione non ne ha pubblicato il nome: chiedilo a chi la gestisce.",
    comeTitolo: "Come iscriversi",
    come: (max: number) => [
      "Apri la chat con il bot e scrivi /start: ti spiega cosa fa e che dati tiene.",
      "Scrivi /comune seguito dal nome, per esempio /comune Matera, oppure condividi la posizione: il bot trova il comune e non la conserva.",
      `Puoi seguire fino a ${max} comuni.`,
    ],
    cosaTitolo: "Che cosa ricevi",
    sempre: "sempre",
    aRichiesta: "a richiesta",
    comandiTitolo: "I comandi del bot",
    stopTitolo: "Come smettere",
    stop: "/rimuovi toglie un comune; /stop cancella la chat e tutte le iscrizioni. Bloccare il bot ha lo stesso effetto.",
    privacy:
      "Si conservano solo l'identificativo della chat, i codici ISTAT dei comuni scelti e le preferenze; mai la posizione.",
    privacyLink: "Dati personali",
    ufficiale:
      "Limen è un sistema sperimentale: non sostituisce gli avvisi ufficiali della Protezione Civile. Per gli allagamenti è una stima del modello, non un avviso di piena.",
    spentoTitolo: "Notifiche Telegram non ancora attive su questa installazione",
    spentoTesto:
      "Chi gestisce questa installazione non ha ancora collegato un bot. Se sei tu, bastano tre passi.",
    passiTitolo: "Attivare il bot (per chi installa Limen)",
    passo1:
      "Crea un bot dedicato con @BotFather: /newbot, poi scegli nome e username. Usane uno nuovo, separato da qualunque bot degli operatori: Limen legge i comandi in long polling, e un webhook o un altro poller sullo stesso token vanno in conflitto (Telegram risponde 409).",
    passo2: "Nel file .env dell'installazione imposta:",
    passo3:
      "Ricrea i servizi: core esegue il bot (limen worker), api serve questa pagina.",
    passo4:
      "Ricarica questa pagina: deve dire «Notifiche Telegram attive». Il token resta nel .env: questa pagina e l'API non lo mostrano mai.",
  },
  {
    demoTesto:
      "A Telegram bot writes to subscribers when the landslide, flood or wildfire hazard rises in the municipalities they chose. The bot and its subscriptions live in a Limen installation: the demo has none.",
    pagina: "Notifications",
    occhiello: "Monitoring · notifications",
    titolo: "Your municipality's alerts on Telegram",
    lede: "Limen can message you on Telegram when the landslide, flood or wildfire hazard rises in the municipalities you choose. No account: a chat with the bot is enough.",
    caricamento: "Checking whether notifications are active…",
    errore: "I cannot tell right now whether Telegram notifications are active on this installation.",
    riprova: "Try again",
    attivoTitolo: "Telegram notifications active",
    apri: (nome: string) => `Open @${nome} on Telegram`,
    senzaNome:
      "The bot is active, but this installation has not published its name: ask whoever runs it.",
    comeTitolo: "How to subscribe",
    come: (max: number) => [
      "Open the chat with the bot and send /start: it explains what it does and what data it keeps.",
      "Send /comune followed by the name, for example /comune Matera, or share your location: the bot finds the municipality and does not keep it.",
      `You can follow up to ${max} municipalities.`,
    ],
    cosaTitolo: "What you receive",
    sempre: "always",
    aRichiesta: "on request",
    comandiTitolo: "The bot's commands",
    stopTitolo: "How to stop",
    stop: "/rimuovi removes a municipality; /stop deletes the chat and all its subscriptions. Blocking the bot has the same effect.",
    privacy:
      "Only the chat identifier, the ISTAT codes of the chosen municipalities and the preferences are kept; never the location.",
    privacyLink: "Personal data",
    ufficiale:
      "Limen is an experimental system: it does not replace the official Civil Protection warnings. For floods it is a model estimate, not a flood warning.",
    spentoTitolo: "Telegram notifications are not active yet on this installation",
    spentoTesto:
      "Whoever runs this installation has not connected a bot yet. If that is you, three steps are enough.",
    passiTitolo: "Turning the bot on (for whoever installs Limen)",
    passo1:
      "Create a dedicated bot with @BotFather: /newbot, then choose a name and a username. Use a new one, separate from any operator bot: Limen reads commands by long polling, and a webhook or another poller on the same token conflict (Telegram answers 409).",
    passo2: "In the installation's .env file set:",
    passo3: "Recreate the services: core runs the bot (limen worker), api serves this page.",
    passo4:
      "Reload this page: it must say «Telegram notifications active». The token stays in the .env: this page and the API never show it.",
  },
);

const ENV_BOT = [
  "NOTIFICATIONS__TELEGRAM__BOT_TOKEN=<token>",
  "NOTIFICATIONS__TELEGRAM__BOT_USERNAME=<username>",
  "NOTIFICATIONS__TELEGRAM__SUBSCRIPTIONS__ENABLED=true",
].join("\n");

const RICREA = "docker compose up -d --no-deps api core";

export default function NotificationsPage(): JSX.Element {
  return config.demo ? <Descritta /> : <Notifiche />;
}

function Descritta(): JSX.Element {
  const t = useTesti(T);
  return (
    <div className="explainer sci">
      <SoloInstallata titolo={t.titolo} descrizione={t.demoTesto} />
    </div>
  );
}

function Notifiche(): JSX.Element {
  const t = useTesti(T);
  const [stato, setStato] = useState<TelegramNotificationsResponse | null>(null);
  const [errore, setErrore] = useState(false);
  const [tentativo, setTentativo] = useState(0);
  const riprova = useCallback(() => setTentativo((n) => n + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    setErrore(false);
    defaultApiClient
      .getTelegramNotifications(ctrl.signal)
      .then(setStato)
      .catch(() => {
        if (!ctrl.signal.aborted) setErrore(true);
      });
    return () => ctrl.abort();
  }, [tentativo]);

  return (
    <div className="explainer sci" aria-label={t.pagina}>
      <header>
        <p className="exp-eyebrow">{t.occhiello}</p>
        <h2>{t.titolo}</h2>
        <p className="exp-lede">{t.lede}</p>
      </header>
      {errore ? (
        <Alert color="gray" role="alert">
          {t.errore}{" "}
          <button type="button" onClick={riprova}>
            {t.riprova}
          </button>
        </Alert>
      ) : !stato ? (
        <p role="status">{t.caricamento}</p>
      ) : stato.configured ? (
        <Attivo stato={stato} />
      ) : (
        <Spento />
      )}
    </div>
  );
}

function Attivo({ stato }: { stato: TelegramNotificationsResponse }): JSX.Element {
  const t = useTesti(T);
  const { lingua } = useLingua();
  const descr = (x: { description_it: string; description_en: string }): string =>
    lingua === "en" ? x.description_en : x.description_it;
  return (
    <>
      <Alert color="teal" title={t.attivoTitolo}>
        {stato.bot_url && stato.bot_username ? (
          <Anchor href={stato.bot_url} target="_blank" rel="noreferrer">
            {t.apri(stato.bot_username)}
          </Anchor>
        ) : (
          t.senzaNome
        )}
      </Alert>
      <section className="salute" aria-labelledby="notifiche-come">
        <h3 id="notifiche-come">{t.comeTitolo}</h3>
        <List type="ordered">
          {t.come(stato.max_municipalities).map((r) => (
            <List.Item key={r}>{r}</List.Item>
          ))}
        </List>
      </section>
      <section className="salute" aria-labelledby="notifiche-cosa">
        <h3 id="notifiche-cosa">{t.cosaTitolo}</h3>
        <List>
          {stato.messages.map((m) => (
            <List.Item key={m.kind}>
              <strong>{m.command === null ? t.sempre : t.aRichiesta}</strong> — {descr(m)}
            </List.Item>
          ))}
        </List>
      </section>
      <section className="salute" aria-labelledby="notifiche-comandi">
        <h3 id="notifiche-comandi">{t.comandiTitolo}</h3>
        <List>
          {stato.commands.map((c) => (
            <List.Item key={c.command}>
              <Code>{c.usage}</Code> — {descr(c)}
            </List.Item>
          ))}
        </List>
      </section>
      <section className="salute" aria-labelledby="notifiche-stop">
        <h3 id="notifiche-stop">{t.stopTitolo}</h3>
        <p>{t.stop}</p>
        <p>
          {t.privacy} <Anchor href="#/privacy">{t.privacyLink}</Anchor>
        </p>
        <p className="installazione-nota">{t.ufficiale}</p>
      </section>
    </>
  );
}

function Spento(): JSX.Element {
  const t = useTesti(T);
  return (
    <>
      <Alert color="gray" title={t.spentoTitolo}>
        {t.spentoTesto}
      </Alert>
      <section className="salute" aria-labelledby="notifiche-passi">
        <h3 id="notifiche-passi">{t.passiTitolo}</h3>
        <List type="ordered">
          <List.Item>
            {t.passo1}{" "}
            <Anchor href="https://t.me/BotFather" target="_blank" rel="noreferrer">
              @BotFather
            </Anchor>
          </List.Item>
          <List.Item>
            {t.passo2}
            <Code block>{ENV_BOT}</Code>
          </List.Item>
          <List.Item>
            {t.passo3}
            <Code block>{RICREA}</Code>
          </List.Item>
          <List.Item>{t.passo4}</List.Item>
        </List>
      </section>
    </>
  );
}
