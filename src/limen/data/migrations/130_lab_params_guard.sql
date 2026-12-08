-- 130 — l'attivazione ricontrolla l'aggregazione, e il rifiuto scrive il suo audit (#884).
--
-- R36: `check_limits` (core/parameter_promotion.py) ammette per `alert_rule`
-- solo l'aggregazione `day`, l'unica il cui valore è salvato e servito. La
-- funzione d'attivazione lo ricontrolla nel database: una regola con un'altra
-- aggregazione non diventa attiva nemmeno se arriva da un client che salta il
-- controllo in Python. È una regola strutturale, non una soglia tarata: le
-- soglie restano negli YAML.
--
-- `lab_params_reject` prende chi rifiuta, i motivi e i controlli, e scrive
-- la riga di `lab_parameter_audit` nella stessa transazione, come
-- l'attivazione e il rollback. La firma a un argomento (129) si toglie: un
-- rifiuto senza audit non resta possibile.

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
    v_params  jsonb;
    v_current bigint;
BEGIN
    SELECT hazard_type, kind INTO v_hazard, v_kind
    FROM lab_parameter_versions WHERE id = p_version_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'versione % inesistente', p_version_id USING ERRCODE = 'LP002';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('limen-lab-params:' || v_hazard::text || ':' || v_kind));

    SELECT status, gate, params INTO v_status, v_gate, v_params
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
    IF v_kind = 'alert_rule' AND v_params ->> 'aggregation' IS DISTINCT FROM 'day' THEN
        RAISE EXCEPTION 'la versione % aggrega con %: solo day è servita',
            p_version_id, coalesce(v_params ->> 'aggregation', 'niente')
            USING ERRCODE = 'LP002';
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

DROP FUNCTION IF EXISTS public.lab_params_reject(bigint);

-- Il rifiuto chiude la proposta anche in prova (`p_dry_run`), come faceva il
-- repo prima di questa migrazione: `dry_run` dice solo che l'interruttore
-- LAB__APPLY era spento. Se la versione non è più una proposta lo stato non
-- cambia, ma la decisione resta nell'audit.
CREATE OR REPLACE FUNCTION public.lab_params_reject(
    p_version_id bigint,
    p_actor text,
    p_reasons jsonb,
    p_checks jsonb,
    p_dry_run boolean
) RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
DECLARE
    v_hazard hazard_type;
    v_kind   text;
BEGIN
    SELECT hazard_type, kind INTO v_hazard, v_kind
    FROM lab_parameter_versions WHERE id = p_version_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'versione % inesistente', p_version_id USING ERRCODE = 'LP002';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('limen-lab-params:' || v_hazard::text || ':' || v_kind));

    UPDATE lab_parameter_versions SET status = 'rejected', ended_at = now()
    WHERE id = p_version_id AND status = 'proposed';
    INSERT INTO lab_parameter_audit
        (version_id, hazard_type, kind, action, dry_run, actor, reasons, checks)
    VALUES (
        p_version_id, v_hazard, v_kind, 'reject', p_dry_run, p_actor,
        coalesce(p_reasons, '[]'::jsonb), p_checks
    );
END;
$function$;

REVOKE ALL ON FUNCTION public.lab_params_activate(bigint, bigint, text, jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.lab_params_reject(bigint, text, jsonb, jsonb, boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.lab_params_activate(bigint, bigint, text, jsonb) TO limen_lab;
GRANT EXECUTE ON FUNCTION public.lab_params_reject(bigint, text, jsonb, jsonb, boolean)
    TO limen_lab;
