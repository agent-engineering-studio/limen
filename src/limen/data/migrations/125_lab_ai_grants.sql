-- 125 — l'AI passa al lab: un ruolo suo, `limen_lab_agents`, che scrive quello che scrivevano i job AI.
--
-- I job che parlano con un modello (narrativa delle regioni, revisore di
-- fedeltà, raccolta degli eventi dalla stampa, qualità dei dati, planner)
-- non girano più in `limen-core` ma nel servizio `lab-agents`.
--
-- Il confine, che aggiorna la promessa della 110: `limen_lab` (container `lab`
-- e `lab-api`, che fanno i backtest) scrive solo la coda degli esperimenti e
-- non scrive nessuna tabella della verità (`verifiche_eventi`,
-- `landslide_events`, `candidati_eventi`): un esperimento non può riscrivere il
-- proprio metro. Chi le scrive è `limen_lab_agents`, che non fa misure: la
-- raccolta degli eventi dalla stampa, la narrativa, il planner. I due ruoli
-- sono separati perché i due servizi hanno poteri diversi: uno ha le chiavi dei
-- modelli e scrive la verità, l'altro esegue codice di misura.
--
-- `limen_lab_agents` legge ogni tabella che esiste fino alla 125 in `public` e
-- in `sorgenti` (una tabella più recente che gli serve ha il suo GRANT), tranne
-- i dati di Telegram (116), i dati personali dei sensori dei cittadini e le chiavi
-- delle loro applicazioni TTN (come 110: chiuso per difetto, una tabella
-- nuova non gli è concessa finché una migrazione non lo dice). Scrive:
--   `job_runs`: la corsa e il battito del servizio (solo le colonne che
--     `job_runs_repo` scrive);
--   `spesa_llm`: ogni chiamata a Claude scrive la sua riga, che il tetto
--     mensile (`agents/llm_factory/budget.py`) rilegge prima della successiva;
--   `spiegazioni_regione`: narrativa e verdetto di fedeltà;
--   `verifiche_eventi`, `landslide_events`, `candidati_eventi`: la raccolta
--     degli eventi dalla stampa;
--   `app_cache` (key, value, expires_at): la cache dei riferimenti del grounding;
--   `lab_planner_sessions`: la sessione giornaliera del planner, solo INSERT;
--   `lab_proposte` (le stesse colonne della 113) ed `esperimenti` (solo INSERT,
--     le colonne di `esperimenti_repo.inserisci`): il planner registra le
--     proposte e, con `LAB__PLANNER_ENQUEUE`, le accoda.
--
-- Il ruolo nasce senza password: la mette l'API all'avvio da
-- `DB__LAB_AGENTS_PASSWORD`, come per `limen_lab` (110). Nessun GRANT su
-- `event_corrections`: la tabella arriva più avanti, e la migrazione che la
-- crea concede lei.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'limen_lab_agents') THEN
        CREATE ROLE limen_lab_agents LOGIN;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO limen_lab_agents;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO limen_lab_agents;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'sorgenti') THEN
        GRANT USAGE ON SCHEMA sorgenti TO limen_lab_agents;
        GRANT SELECT ON ALL TABLES IN SCHEMA sorgenti TO limen_lab_agents;
    END IF;
END $$;

REVOKE SELECT ON public.sensori_registranti, public.sensori_richieste, public.sensori_ttn
    FROM limen_lab_agents;
-- `chat_id` è un dato personale (116): le tabelle di Telegram non si leggono.
REVOKE SELECT ON public.telegram_chats, public.telegram_subscriptions,
    public.telegram_outbox, public.telegram_deliveries
    FROM limen_lab_agents;

GRANT INSERT (job_id, scope, host) ON public.job_runs TO limen_lab_agents;
GRANT UPDATE (finished_at, status, metrics, error) ON public.job_runs TO limen_lab_agents;
GRANT INSERT (origine, riferimento, modello, input_tokens, output_tokens, costo_usd)
    ON public.spesa_llm TO limen_lab_agents;
GRANT INSERT, UPDATE ON public.spiegazioni_regione TO limen_lab_agents;
GRANT INSERT, UPDATE ON public.verifiche_eventi TO limen_lab_agents;
GRANT INSERT, UPDATE ON public.landslide_events TO limen_lab_agents;
GRANT INSERT, UPDATE ON public.candidati_eventi TO limen_lab_agents;
GRANT INSERT ON public.lab_planner_sessions TO limen_lab_agents;
-- La cache del grounding (`GroundingService` con `KG__ENABLED`) scrive qui.
GRANT INSERT (key, value, expires_at), UPDATE (value, expires_at)
    ON public.app_cache TO limen_lab_agents;

GRANT INSERT (hazard_type, comando, parametri, identita, nome, ipotesi, prove,
              spazio_sha256, modello, motivi)
    ON public.lab_proposte TO limen_lab_agents;
GRANT UPDATE (stato, motivi, esperimento_id, deciso_da, deciso_at)
    ON public.lab_proposte TO limen_lab_agents;
GRANT INSERT (nome, descrizione, hazard_type, comando, parametri, argomenti, issue, priorita,
              identita, dipende_da, in_coda_da, fingerprint, fingerprint_inputs)
    ON public.esperimenti TO limen_lab_agents;

GRANT USAGE ON SEQUENCE
    public.job_runs_id_seq,
    public.spesa_llm_id_seq,
    public.candidati_eventi_id_seq,
    public.lab_planner_sessions_id_seq,
    public.lab_proposte_id_seq,
    public.esperimenti_id_seq
    TO limen_lab_agents;
