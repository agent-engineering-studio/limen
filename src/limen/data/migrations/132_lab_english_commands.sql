-- 132 — i comandi del laboratorio con i nomi inglesi della CLI.
--
-- I comandi di `limen` sono in inglese; i vecchi nomi italiani restano alias
-- nascosti (`limen.core.command_names`). Le righe del laboratorio nominano i
-- comandi che il runner lancia: qui prendono i nomi nuovi, e le opzioni di
-- `measure` e `measure-crop-burning` salvate in `argomenti` pure.
--
--   misura            → measure
--   misura-coltivi    → measure-crop-burning
--   verifiche-report  → verifications-report
--   catalogo-verita   → truth-catalog
--
-- `identita` non cambia: `limen.core.lab.identita` calcola l'impronta con i
-- nomi di prima, così una misura già fatta resta la stessa misura e i
-- tentativi sul periodo sigillato si contano come prima. Il codice legge
-- comunque anche i nomi vecchi, per le righe che un container non ancora
-- aggiornato scrive fra questa migrazione e il deploy.
--
-- Idempotente: una seconda volta non trova più nomi vecchi. Il registro delle
-- azioni (`lab_actions.detail`) resta com'è: è la storia.

SET LOCAL lock_timeout = '5s';

UPDATE esperimenti SET comando = CASE comando
        WHEN 'misura' THEN 'measure'
        WHEN 'misura-coltivi' THEN 'measure-crop-burning'
        WHEN 'verifiche-report' THEN 'verifications-report'
        WHEN 'catalogo-verita' THEN 'truth-catalog'
    END
WHERE comando IN ('misura', 'misura-coltivi', 'verifiche-report', 'catalogo-verita');

UPDATE esperimenti SET argomenti = ARRAY(
        SELECT regexp_replace(regexp_replace(regexp_replace(regexp_replace(
               regexp_replace(regexp_replace(regexp_replace(a,
                   '^--pericolo(=|$)', '--hazard\1'),
                   '^--stima-fino(=|$)', '--estimate-until\1'),
                   '^--stima(=|$)', '--estimate\1'),
                   '^--verifica(=|$)', '--verify\1'),
                   '^--copertura(=|$)', '--coverage\1'),
                   '^--classi(=|$)', '--classes\1'),
                   '^--regioni(=|$)', '--regions\1')
        FROM unnest(argomenti) WITH ORDINALITY AS t(a, n)
        ORDER BY n)
WHERE comando IN ('measure', 'measure-crop-burning')
  AND EXISTS (
        SELECT 1 FROM unnest(argomenti) AS a
        WHERE a ~ '^--(pericolo|stima-fino|stima|verifica|copertura|classi|regioni)(=|$)');

UPDATE lab_proposte SET comando = CASE comando
        WHEN 'misura' THEN 'measure'
        WHEN 'misura-coltivi' THEN 'measure-crop-burning'
        WHEN 'verifiche-report' THEN 'verifications-report'
        WHEN 'catalogo-verita' THEN 'truth-catalog'
    END
WHERE comando IN ('misura', 'misura-coltivi', 'verifiche-report', 'catalogo-verita');

UPDATE lab_exposures SET command = CASE command
        WHEN 'misura' THEN 'measure'
        WHEN 'misura-coltivi' THEN 'measure-crop-burning'
        WHEN 'verifiche-report' THEN 'verifications-report'
        WHEN 'catalogo-verita' THEN 'truth-catalog'
    END
WHERE command IN ('misura', 'misura-coltivi', 'verifiche-report', 'catalogo-verita');

UPDATE lab_campaigns SET command = CASE command
        WHEN 'misura' THEN 'measure'
        WHEN 'misura-coltivi' THEN 'measure-crop-burning'
        WHEN 'verifiche-report' THEN 'verifications-report'
        WHEN 'catalogo-verita' THEN 'truth-catalog'
    END
WHERE command IN ('misura', 'misura-coltivi', 'verifiche-report', 'catalogo-verita');
