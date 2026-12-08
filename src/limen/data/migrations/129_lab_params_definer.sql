-- 129 — l'attivazione dei parametri del laboratorio passa da funzioni di `limen` (#884).
--
-- Con il livello d'allerta per comune (122) la versione attiva di
-- `lab_parameter_versions` decide l'allerta pubblica. L'ADR del #880 lo
-- aveva messo come condizione: da qui in poi `limen_lab` non cambia più lo
-- stato di una versione con un UPDATE. Lo fa solo attraverso tre funzioni
-- SECURITY DEFINER, proprietà di chi applica le migrazioni (`limen`), con il
-- search_path fissato:
--
-- - `lab_params_activate`: attiva solo una proposta con il gate GO e con una
--   prova prospettica misurata contro la versione attiva di adesso, con il
--   compare-and-swap sull'attiva attesa e lo stesso lock consultivo del repo;
-- - `lab_params_rollback`: toglie l'attiva e rimette la precedente, che
--   riparte con `activated_at = now()` (la sua finestra di conferma ricomincia);
-- - `lab_params_reject`: chiude una proposta rifiutata.
--
-- Ogni attivazione e ogni rollback scrivono la riga di `lab_parameter_audit`
-- nella stessa transazione. Errori: SQLSTATE `LP001` = l'attiva non è quella
-- attesa o la versione non è più una proposta (compare-and-swap), `LP002` =
-- la proposta non ha i requisiti (gate o prova prospettica).

CREATE OR REPLACE FUNCTION public.lab_params_activate(
    p_version_id bigint,
    p_expected_active_id bigint,
    p_actor text,
    p_checks jsonb DEFAULT NULL
) RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
DECLARE
    v_hazard  hazard_type;
    v_kind    text;
    v_status  text;
    v_gate    jsonb;
    v_current bigint;
BEGIN
    SELECT hazard_type, kind INTO v_hazard, v_kind
    FROM lab_parameter_versions WHERE id = p_version_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'versione % inesistente', p_version_id USING ERRCODE = 'LP002';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('limen-lab-params:' || v_hazard::text || ':' || v_kind));

    SELECT status, gate INTO v_status, v_gate
    FROM lab_parameter_versions WHERE id = p_version_id FOR UPDATE;
    SELECT id INTO v_current
    FROM lab_parameter_versions
    WHERE hazard_type = v_hazard AND kind = v_kind AND status = 'active';

    IF v_current IS DISTINCT FROM p_expected_active_id THEN
        RAISE EXCEPTION 'attiva %, attesa %: nessun cambio', v_current, p_expected_active_id
            USING ERRCODE = 'LP001';
    END IF;
    IF v_status <> 'proposed' THEN
        RAISE EXCEPTION 'la versione % non è più una proposta', p_version_id
            USING ERRCODE = 'LP001';
    END IF;
    IF v_gate IS NULL OR v_gate ->> 'outcome' IS DISTINCT FROM 'GO' THEN
        RAISE EXCEPTION 'la versione % non ha il gate GO', p_version_id USING ERRCODE = 'LP002';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM lab_prospective_evidence e
        WHERE e.version_id = p_version_id
          AND e.reference_version_id IS NOT DISTINCT FROM v_current
    ) THEN
        RAISE EXCEPTION 'la versione % non ha una prova prospettica contro l''attiva %',
            p_version_id, v_current USING ERRCODE = 'LP002';
    END IF;

    IF v_current IS NOT NULL THEN
        UPDATE lab_parameter_versions SET status = 'retired', ended_at = now()
        WHERE id = v_current;
    END IF;
    UPDATE lab_parameter_versions
    SET status = 'active', activated_at = now(), previous_id = v_current
    WHERE id = p_version_id;
    INSERT INTO lab_parameter_audit
        (version_id, hazard_type, kind, action, dry_run, actor, reasons, checks)
    VALUES (p_version_id, v_hazard, v_kind, 'activate', false, p_actor, '[]'::jsonb, p_checks);
END;
$function$;

CREATE OR REPLACE FUNCTION public.lab_params_rollback(
    p_hazard hazard_type,
    p_kind text,
    p_expected_active_id bigint,
    p_actor text,
    p_reasons jsonb
) RETURNS bigint
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
DECLARE
    v_active   bigint;
    v_previous bigint;
    v_restored bigint;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('limen-lab-params:' || p_hazard::text || ':' || p_kind));
    SELECT id, previous_id INTO v_active, v_previous
    FROM lab_parameter_versions
    WHERE hazard_type = p_hazard AND kind = p_kind AND status = 'active'
    FOR UPDATE;

    IF p_expected_active_id IS NOT NULL AND v_active IS DISTINCT FROM p_expected_active_id THEN
        RAISE EXCEPTION 'attiva %, attesa %: nessun rollback', v_active, p_expected_active_id
            USING ERRCODE = 'LP001';
    END IF;
    IF v_active IS NULL THEN
        RETURN NULL;
    END IF;

    UPDATE lab_parameter_versions SET status = 'rolled_back', ended_at = now()
    WHERE id = v_active;
    IF v_previous IS NOT NULL THEN
        UPDATE lab_parameter_versions
        SET status = 'active', ended_at = NULL, activated_at = now()
        WHERE id = v_previous AND status = 'retired'
        RETURNING id INTO v_restored;
    END IF;
    INSERT INTO lab_parameter_audit
        (version_id, hazard_type, kind, action, dry_run, actor, reasons)
    VALUES (
        v_active, p_hazard, p_kind, 'rollback', false, p_actor,
        coalesce(p_reasons, '[]'::jsonb) || to_jsonb(
            'torna attiva: ' || coalesce(v_restored::text, 'nessuna (valori di oggi)')
        )
    );
    RETURN v_restored;
END;
$function$;

CREATE OR REPLACE FUNCTION public.lab_params_reject(p_version_id bigint) RETURNS void
 LANGUAGE sql
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
    UPDATE lab_parameter_versions SET status = 'rejected', ended_at = now()
    WHERE id = p_version_id AND status = 'proposed';
$function$;

-- Una funzione nuova è eseguibile da PUBLIC: qui solo dal laboratorio (e
-- dal proprietario, che la esegue comunque).
REVOKE ALL ON FUNCTION public.lab_params_activate(bigint, bigint, text, jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.lab_params_rollback(hazard_type, text, bigint, text, jsonb)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION public.lab_params_reject(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.lab_params_activate(bigint, bigint, text, jsonb) TO limen_lab;
GRANT EXECUTE ON FUNCTION public.lab_params_rollback(hazard_type, text, bigint, text, jsonb)
    TO limen_lab;
GRANT EXECUTE ON FUNCTION public.lab_params_reject(bigint) TO limen_lab;

-- Lo stato e le date di una versione non si cambiano più a mano (111 li aveva concessi).
REVOKE UPDATE (status, previous_id, activated_at, ended_at) ON lab_parameter_versions
    FROM limen_lab;
