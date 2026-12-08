-- 120 — la revisione scientifica di un esperimento finito (#877).
--
-- `limen lab rivedi` controlla una misura finita contro la checklist
-- deterministica di `config/lab_review.yaml` (tasso di base, split, periodo
-- sigillato, numerosità e intervalli, verità indipendente, provenienza,
-- carico di allerte, coerenza della decisione) e scrive qui il documento:
-- voci, prove, verdetto, ed eventualmente il commento non vincolante dell'LLM.
-- `limen lab decidi` la riscrive con la decisione proposta e si ferma sulle
-- voci bloccanti fallite, salvo `--force`.
--
-- Nessuna colonna esistente andava bene: `metriche` e `provenienza` le scrive
-- la corsa, e una revisione non è una misura. Colonna nulla senza default:
-- solo metadati, nessuna riscrittura; le righe di prima restano senza
-- revisione. `riprova` la azzera insieme alle metriche. I grant della 110 sono
-- a tabella intera e coprono la colonna nuova.

ALTER TABLE esperimenti ADD COLUMN IF NOT EXISTS review jsonb;
