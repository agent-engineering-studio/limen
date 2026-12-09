-- 133 · Il terzo esito di una misura del laboratorio: INCONCLUSIVE (#978).
--
-- Fino a qui una corsa poteva chiudersi solo GO o NO-GO, e il decisore
-- registrava come NO-GO anche un gate che diceva «non so» (evidenza
-- insufficiente, campione sotto il minimo, versione dei dati non accertata).
-- Un NO-GO è una violazione dimostrata; un'evidenza che manca non lo è.
--
-- INCONCLUSIVE chiude la corsa, non il caso: la misura successiva del
-- programma, su dati nuovi, lo rivaluta. Non autorizza niente in produzione
-- (`lab_params_activate` chiede ancora GO).

DO $$
DECLARE
    nome text;
BEGIN
    -- Il CHECK di 107 è anonimo: lo si cerca per definizione, non per nome.
    SELECT conname INTO nome
      FROM pg_constraint
     WHERE conrelid = 'esperimenti'::regclass AND contype = 'c'
       AND pg_get_constraintdef(oid) LIKE '%decisione%''NO-GO''%'
       AND pg_get_constraintdef(oid) NOT LIKE '%IS NULL%';
    -- Senza il vecchio CHECK, uno nuovo accanto a lui rifiuterebbe ogni
    -- INCONCLUSIVE in silenzio: meglio fermarsi qui.
    IF nome IS NULL THEN
        RAISE EXCEPTION 'CHECK su esperimenti.decisione non trovato';
    END IF;
    EXECUTE format('ALTER TABLE esperimenti DROP CONSTRAINT %I', nome);
END $$;

ALTER TABLE esperimenti DROP CONSTRAINT IF EXISTS esperimenti_decisione_values;
ALTER TABLE esperimenti ADD CONSTRAINT esperimenti_decisione_values
    CHECK (decisione IN ('GO', 'NO-GO', 'INCONCLUSIVE'));

ALTER TABLE lab_ai_decisions DROP CONSTRAINT IF EXISTS lab_ai_decisions_kind_decision;
ALTER TABLE lab_ai_decisions ADD CONSTRAINT lab_ai_decisions_kind_decision CHECK (
    (subject_kind = 'planner_proposal' AND decision IN ('accept', 'reject', 'hold'))
    OR (subject_kind = 'experiment' AND decision IN ('go', 'no_go', 'inconclusive'))
    OR (subject_kind = 'parameter_version'
        AND decision IN ('activate', 'reject', 'hold', 'rollback'))
);
