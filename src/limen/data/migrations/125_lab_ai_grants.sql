-- 125 — l'AI passa al lab: `limen_lab` scrive quello che scrivevano i job AI.
--
-- I job che parlano con un modello (narrativa delle regioni, revisore di
-- fedeltà, raccolta degli eventi dalla stampa, qualità dei dati, planner)
-- non girano più in `limen-core` ma nel servizio `lab-agents`, che si collega
-- come `limen_lab`. Il ruolo scriveva solo la coda degli esperimenti (110):
-- ora gli servono le tabelle dei suoi job, e nient'altro. Solo GRANT.
--
-- `job_runs`: ogni job traccia la corsa e il battito del servizio.
-- `spesa_llm`: ogni chiamata a Claude scrive la sua riga, che il tetto
--   mensile (`agents/llm_factory/budget.py`) rilegge prima della successiva.
-- `spiegazioni_regione`: narrativa e verdetto di fedeltà.
-- `verifiche_eventi`, `landslide_events`, `candidati_eventi`: la raccolta
--   degli eventi dalla stampa.
-- `lab_planner_sessions`: la sessione giornaliera del planner (le proposte
--   hanno già il loro GRANT per colonne, 113).
-- Le tabelle di `qualita_dati_repo` (`job_runs`, `latest_risk`,
--   `dataset_versions`) il ruolo le legge già (110); la scrittura è `job_runs`.
--
-- Nessun GRANT su `event_corrections`: la tabella arriva più avanti, e la
-- migrazione che la crea concede lei.

GRANT INSERT, UPDATE ON public.job_runs TO limen_lab;
GRANT INSERT ON public.spesa_llm TO limen_lab;
GRANT INSERT, UPDATE ON public.spiegazioni_regione TO limen_lab;
GRANT INSERT, UPDATE ON public.verifiche_eventi TO limen_lab;
GRANT INSERT, UPDATE ON public.landslide_events TO limen_lab;
GRANT INSERT, UPDATE ON public.candidati_eventi TO limen_lab;
GRANT INSERT ON public.lab_planner_sessions TO limen_lab;

GRANT USAGE ON SEQUENCE
    public.job_runs_id_seq,
    public.spesa_llm_id_seq,
    public.candidati_eventi_id_seq,
    public.lab_planner_sessions_id_seq
    TO limen_lab;
