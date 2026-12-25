# Fase 2 — Ciclo, MCP e skill programmate

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ogni mattina alle 10:00 il sito pubblico si aggiorna da solo, e ogni mattina gli eventi reali si confrontano con la previsione di Limen e con il bollettino ufficiale.

**Architecture:** `limen cycle` porta i dati in pari, `limen export-demo` li fotografa, `scripts/pubblica_demo.sh` li pubblica. Il server MCP offre gli stessi passi a Claude, protetti da token. Due skill, avviate dalle attività pianificate di Claude Desktop, mettono in fila i passi e riferiscono. Nessun modello e nessuna chiave dentro Limen.

**Tech Stack:** Python 3.12, asyncpg, limen-agents (server MCP, `check_numbers`), bash, `gh`.

**Spec:** l'incarico «Fase 2 — Ciclo, MCP e skill» e `docs/superpowers/plans/2026-12-25-cronoprogramma-issue.md`.

## Vincoli

- Tutti i dati su CrucialHD; la copia del backup su OneDrive personale. Disco non montato: ci si ferma, non si ripiega sul disco interno.
- L'LLM non cambia mai un punteggio, una classe o un'allerta. Un testo che non passa `check_numbers` non si salva: resta quello deterministico.
- Strumenti che scrivono o avviano: `MCP_ADMIN_TOKEN`, chiusi se manca.
- Un calcolo fallito, incompleto o vecchio non si pubblica: resta online il sito di prima, con la sua data.
- Il worker acceso resta l'unico a calcolare: il suo lucchetto vale solo dentro il suo processo.
- Nessuna migrazione applicata si modifica. Nessuna soglia cambia.

## Review Focus

- Il Mac dormiva alle 10:00: la corsa si recupera una volta sola, non una per ogni giorno perso.
- Il worker è acceso ma fermo da ore: non deve bastare «è vivo» per dire «dati freschi».
- Una regione su venti manca: si ferma tutto e si dice quale.
- La pioggia fa ripartire il calcolo durante l'esportazione (successo il 25/12): si riprova, al massimo tre volte.
- Il caricamento cade a metà: la Release di prima deve restare utilizzabile.

---

## PR A — Il sito si aggiorna ogni mattina

### Task 1: `limen cycle`

**Files:** Create `src/limen/core/ciclo.py`, `src/limen/cli/cycle.py`; Modify `src/limen/cli/main.py`; Test `tests/unit/test_ciclo.py`, `tests/integration/test_ciclo.py`.

**Interfaces:**
- `@dataclass(frozen=True) StatoCiclo(worker_vivo: bool, vecchie: tuple[tuple[str, str], ...], previsioni_vecchie: tuple[str, ...], fwi_fermo_giorni: int | None)` con `pronto: bool`; `vecchie` sono le coppie (regione, pericolo).
- `async def leggi_stato(settings, adesso) -> StatoCiclo` legge `latest_risk`, `job_runs` e `fwi_state`.
- `limen cycle [--stato] [--attesa-minuti 30]`: uscita 0 pronto, 1 non pronto o fallito. `--stato` stampa JSON e non scrive.

- [ ] Test: tutte le coppie fresche → `pronto`; una regione vecchia → non pronto e nominata; worker vivo ma dati vecchi → non pronto; nessuna riga → non pronto.
- [ ] Worker vivo (battito entro 3 minuti): non rifà lo sweep, aspetta che i dati tornino freschi, poi scade con errore. La previsione saltata (il Mac dormiva all'ora del cron) la calcola lui, se il worker non la sta già facendo. Calcola tutto solo con `--worker-spento`: al risveglio del Mac il battito è vecchio di ore anche se il worker è acceso.
- [ ] Worker spento: `fwi-backfill` se la catena è ferma da più di `fwi.max_gap_days`, poi `run_hourly_monitoring` e `run_forecast_history_job`, che scrivono anche l'allerta per comune.
- [ ] `limen forecast-history` da CLI passa dallo stesso job: oggi non aggiorna i comuni.

L'età massima dei dati sta in `src/limen/config/ciclo.yaml`: 90 minuti per i punteggi, 8 ore per la previsione. Sono limiti operativi, non soglie di pericolo.

### Task 2: pubblicazione senza domande

**Files:** Modify `scripts/pubblica_demo.sh`; Test `tests/unit/test_pubblica_demo.py`.

- [ ] `--si` salta le due domande; senza `--si` e senza terminale lo script si ferma.
- [ ] Il pacchetto si carica con un nome provvisorio e si rinomina solo a caricamento riuscito: con `--clobber` un'interruzione toglie il file buono.
- [ ] Rifiuta una fotografia più vecchia di quella già online.
- [ ] `--verifica` aspetta che `https://agentengineering.it/limen/data/manifest.json` mostri la nuova `istantanea`; oltre 10 minuti esce con errore.

### Task 3: skill `limen-refresh`

**Files:** Create `.claude/skills/limen-refresh/SKILL.md`, `scripts/refresh.sh`; Test `tests/unit/test_refresh_sh.py`.

`scripts/refresh.sh` fa tutto ciò che non richiede giudizio, e la skill lo lancia, legge l'esito e riferisce:

- [ ] disco montato → container accesi → `limen cycle` → esportazione in `/Volumes/CrucialHD/limen/demo/AAAA-MM-GG` (al massimo 3 tentativi, solo per `FotografiaMossaError`) → pubblicazione → verifica online;
- [ ] un lucchetto su file impedisce due corse insieme; una data già pubblicata oggi non si rifà;
- [ ] tiene i 3 pacchetti più recenti fra quelli creati dallo script, riconosciuti da un file `.limen-refresh`; non tocca altro;
- [ ] backup con `limen backup`, poi copia su OneDrive personale degli ultimi 3;
- [ ] riepilogo in italiano: data online, comuni in allerta, cosa è fallito.

I container restano accesi: il worker aggiorna i dati ogni ora.

### Task 4: attività pianificata

- [ ] Una corsa vera a mano, seguita dall'inizio alla fine.
- [ ] Attività «limen-refresh» alle 10:00 in Claude Desktop, con recupero della corsa persa.

## PR B — Strumenti MCP e testi delle regioni

**Files:** Modify `src/limen/mcp/tools.py`, `src/limen/mcp/server.py`; Create `src/limen/mcp/lavori.py`, `src/limen/agents/testi_regione.py`, `src/limen/cli/region_text.py`; Test `tests/unit/test_mcp_ciclo.py`, `tests/integration/test_testi_regione.py`.

| Strumento | Token | Cosa fa |
|---|---|---|
| `tool_cycle_status()` | no | lo stato di `limen cycle --stato` |
| `tool_cycle_start(admin_token)` | sì | avvia il ciclo in sottofondo e torna subito |
| `tool_text_context(aoi_id?, hazard?)` | no | i numeri della regione, le regole di scrittura e il testo deterministico; senza `aoi_id`, l'elenco delle regioni da raccontare |
| `tool_text_save(admin_token, aoi_id, hazard, livello, testo, testo_en?, modello?)` | sì | `check_numbers`, poi `spiegazioni_regione` |
| `tool_export(admin_token)` | sì | esporta su CrucialHD, senza pubblicare |

- [x] Test: senza token gli strumenti che scrivono rispondono con errore; un numero inventato non si salva; `score` e `breakdown` identici prima e dopo.
- [x] La skill scrive i testi solo per le regioni con la classe cambiata, prima di esportare. Se i testi falliscono, il sito si pubblica lo stesso con quelli deterministici.

Pubblicare non è uno strumento MCP: resta nello script della skill, con il `gh` dell'utente e nessun token nei container.

Scelte fatte scrivendo il codice:

- La skill usa `limen region-text`, la stessa logica da riga di comando: l'attività pianificata non dipende da un server MCP acceso né da un token.
- I lavori lunghi passano da `scripts/refresh.sh` (`--dati`, `--prova`), che ha già lucchetto, controllo del disco e tetti di tempo. Nel container lo script non c'è e gli strumenti rispondono con un errore.
- Un testo che parla di una classe diversa da quella di adesso non si mostra più, né nell'API né sul sito: al suo posto c'è quello deterministico.
- Un testo si riscrive ogni giorno anche a classe ferma, se la regione è da Moderato in su: la pioggia di ieri non è quella di oggi.

## PR C — Fact check con il bollettino

**Files:** Modify `.claude/skills/limen-fact-check/SKILL.md`; Create `src/limen/data/repos/confronto_bollettino.py`, `src/limen/cli/confronto_bollettino.py`; Test `tests/integration/test_confronto_bollettino.py`.

- [ ] `limen bulletin-check ISTAT PERICOLO QUANDO` stampa tre voci: cosa è successo, cosa prevedeva Limen prima, quale livello dava il bollettino di quel giorno per la zona. Senza bollettino archiviato risponde «non disponibile», mai «verde». Per gli incendi risponde «non coperto».
- [ ] La skill registra ogni evento verificato, anche i mancati, con le tre voci dentro `misura`.
- [ ] Il bollettino si scarica ogni giorno dal job che esiste già: `limen-refresh` controlla che quello di oggi ci sia.
- [ ] Attività «limen-fact-check» ogni mattina alle 11:00, dopo l'aggiornamento.

La raccolta dei bollettini dal 2020 e il conteggio dei casi restano nella #1053.

## Cosa resta fuori

UI snella per gli operatori, fiumi via EWDS, neve nel motore frane, agenti dedicati su GPU: ognuno ha il suo piano.

## Decisioni dell'utente (approvate il 25/12/2026)

1. **Pubblicazione automatica.** Ogni mattina il sito va online senza chiedere un sì ogni volta, se tutti i controlli passano. Approvato.
2. **Il Mac.** Alle 10:00 deve essere sveglio, con CrucialHD collegato e Claude Desktop aperto. Se dorme, la corsa si recupera al risveglio.
