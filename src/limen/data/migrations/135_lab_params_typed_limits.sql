-- 135 — i limiti tipizzati dei parametri del laboratorio anche nel database (#866).
--
-- Fino alla 130 `lab_params_activate` ricontrollava gate GO, prova
-- prospettica, compare-and-swap e aggregazione `day`, ma non i limiti
-- tipizzati di `config/parameter_promotion.yaml` (finestra, decadimento,
-- soglia): li controllava solo `core/parameter_promotion.check_limits`, in
-- Python. Un client che salta il Python poteva attivare una regola fuori dai
-- limiti, e con ALERT__LEVEL=comune quella regola decide l'allerta pubblica.
--
-- `lab_parameter_limits` tiene i limiti effettivi per (pericolo, tipo,
-- chiave): il pavimento della soglia è già quello del pericolo (il più alto
-- fra `cutoff.low` e il limite inferiore di Moderato nel suo YAML). La
-- riempie dallo YAML `limen.data.migrate.run_migrations`, dopo le migrazioni,
-- con il ruolo che le applica (`limen`): ogni `limen migrate` e ogni avvio di
-- `limen-core` la riallineano. I ruoli del laboratorio la leggono soltanto.
-- I numeri restano nello YAML: qui ce n'è solo la copia.
--
-- `lab_params_activate` ora:
-- - rifiuta con LP002, senza toccare la versione, se per (pericolo, tipo) non
--   c'è nessun limite: una tabella vuota non lascia passare niente;
-- - chiude la proposta (`rejected`) con la sua riga d'audit `reject` se i
--   parametri violano un limite, ne manca uno obbligatorio o portano una
--   chiave senza limite; così anche l'aggregazione diversa da `day`, che la
--   130 rifiutava con LP002 lasciando la proposta aperta per sempre (i
--   parametri non cambiano). Il rifiuto resta scritto, quindi la funzione non
--   solleva: ritorna `rejected` (e `activated` quando attiva). Il tipo di
--   ritorno cambia, quindi la funzione si toglie e si ricrea, con i suoi
--   permessi (129, 130, 131).

CREATE TABLE IF NOT EXISTS lab_parameter_limits (
    hazard_type  hazard_type NOT NULL,
    kind         text        NOT NULL,
    key          text        NOT NULL,
    value_type   text        NOT NULL CHECK (value_type IN ('integer', 'number', 'choice')),
    low          numeric,
    high         numeric,
    choices      text[],
    required     boolean     NOT NULL,
    synced_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (hazard_type, kind, key),
    CHECK ((value_type = 'choice') = (choices IS NOT NULL)),
    CHECK (
        value_type = 'choice'
        OR (low IS NOT NULL AND high IS NOT NULL AND low <= high)
    )
);

GRANT SELECT ON lab_parameter_limits TO limen_lab, limen_lab_agents;

DROP FUNCTION IF EXISTS public.lab_params_activate(bigint, bigint, text, jsonb);

CREATE FUNCTION public.lab_params_activate(
    p_version_id bigint,
    p_expected_active_id bigint,
    p_actor text,
    p_checks jsonb DEFAULT NULL
) RETURNS text
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
DECLARE
    v_hazard     hazard_type;
    v_kind       text;
    v_status     text;
    v_gate       jsonb;
    v_params     jsonb;
    v_current    bigint;
    v_violations text[];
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
    -- Nessun limite allineato non vuol dire «nessun limite»: non si attiva.
    IF NOT EXISTS (
        SELECT 1 FROM lab_parameter_limits l
        WHERE l.hazard_type = v_hazard AND l.kind = v_kind
    ) THEN
        RAISE EXCEPTION 'nessun limite tipizzato per % %: lab_parameter_limits non allineata '
            '(limen migrate), attivazione rifiutata', v_hazard, v_kind
            USING ERRCODE = 'LP002';
    END IF;

    IF jsonb_typeof(v_params) IS DISTINCT FROM 'object' THEN
        v_violations := ARRAY['parametri non sono un oggetto JSON'];
    ELSE
        SELECT array_agg(msg ORDER BY msg) INTO v_violations
        FROM (
            SELECT format('chiave %s senza limite', k) AS msg
            FROM jsonb_object_keys(v_params) AS k
            WHERE NOT EXISTS (
                SELECT 1 FROM lab_parameter_limits l
                WHERE l.hazard_type = v_hazard AND l.kind = v_kind AND l.key = k
            )
            UNION ALL
            SELECT format('%s mancante', l.key)
            FROM lab_parameter_limits l
            WHERE l.hazard_type = v_hazard AND l.kind = v_kind
              AND l.required AND NOT v_params ? l.key
            UNION ALL
            SELECT CASE l.value_type
                WHEN 'choice' THEN format('%s %s non ammessa (%s)',
                    l.key, v_params -> l.key, array_to_string(l.choices, ', '))
                ELSE format('%s %s fuori da [%s, %s]',
                    l.key, v_params -> l.key, l.low, l.high)
            END
            FROM lab_parameter_limits l
            WHERE l.hazard_type = v_hazard AND l.kind = v_kind AND v_params ? l.key
              AND NOT CASE l.value_type
                WHEN 'choice' THEN
                    jsonb_typeof(v_params -> l.key) = 'string'
                    AND (v_params ->> l.key) = ANY (l.choices)
                WHEN 'integer' THEN
                    jsonb_typeof(v_params -> l.key) = 'number'
                    AND (v_params ->> l.key) ~ '^-?[0-9]+$'
                    AND (v_params ->> l.key)::numeric BETWEEN l.low AND l.high
                ELSE
                    jsonb_typeof(v_params -> l.key) = 'number'
                    AND (v_params ->> l.key)::numeric BETWEEN l.low AND l.high
              END
        ) AS v;
    END IF;
    -- La regola della 130 resta anche senza la riga `aggregation` in tabella:
    -- è strutturale (solo `day` è servita), non una soglia dello YAML.
    IF v_kind = 'alert_rule' AND v_params ->> 'aggregation' IS DISTINCT FROM 'day' THEN
        v_violations := coalesce(v_violations, ARRAY[]::text[]) || format(
            'aggregazione %s: solo day è servita', coalesce(v_params ->> 'aggregation', 'niente'));
    END IF;

    IF v_violations IS NOT NULL THEN
        UPDATE lab_parameter_versions SET status = 'rejected', ended_at = now()
        WHERE id = p_version_id;
        INSERT INTO lab_parameter_audit
            (version_id, hazard_type, kind, action, dry_run, actor, reasons, checks)
        VALUES (
            p_version_id, v_hazard, v_kind, 'reject', false, p_actor,
            to_jsonb(ARRAY['limiti tipizzati violati (database)'] || v_violations), p_checks
        );
        RETURN 'rejected';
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
    RETURN 'activated';
END;
$function$;

REVOKE ALL ON FUNCTION public.lab_params_activate(bigint, bigint, text, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.lab_params_activate(bigint, bigint, text, jsonb)
    TO limen_lab, limen_lab_agents;
