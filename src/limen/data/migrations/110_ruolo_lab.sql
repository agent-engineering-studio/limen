-- 110 — un ruolo per il laboratorio che legge tutto e scrive solo la sua coda (#873).
--
-- Il container `lab` e il `lab-api` si collegavano come `limen`, proprietario
-- di ogni tabella: un backtest con un bug poteva riscrivere `latest_risk` o le
-- soglie di calibrazione. I comandi di misura dentro il laboratorio non
-- scrivono niente: le migrazioni sono spente (`LIMEN_SENZA_MIGRAZIONI`), le
-- cache vanno su disco, il tag `promoted` di MLflow è vietato. Scrive solo il
-- runner, nelle tre tabelle della coda.
--
-- `limen_lab` legge ogni tabella di `public` e di `sorgenti`, anche quelle che
-- una migrazione aggiungerà (privilegi di default): una misura nuova non deve
-- aspettare una concessione. Restano fuori i dati personali dei sensori dei
-- cittadini e le chiavi delle loro applicazioni TTN. Scrive `esperimenti`,
-- `esperimenti_tentativi` e `lab_exposures`; `lab_holdouts` la legge e basta,
-- quindi il laboratorio non può allargarsi il budget né chiudere un periodo.
--
-- Il ruolo nasce senza password: la mette l'API all'avvio da
-- `DB__LAB_PASSWORD`, come per `limen_tiles` (078). La stessa variabile, nella
-- compose, fa collegare `lab` e `lab-api` come `limen_lab`: vuota, restano
-- `limen` come prima.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'limen_lab') THEN
        CREATE ROLE limen_lab LOGIN;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO limen_lab;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO limen_lab;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO limen_lab;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'sorgenti') THEN
        GRANT USAGE ON SCHEMA sorgenti TO limen_lab;
        GRANT SELECT ON ALL TABLES IN SCHEMA sorgenti TO limen_lab;
        ALTER DEFAULT PRIVILEGES IN SCHEMA sorgenti GRANT SELECT ON TABLES TO limen_lab;
    END IF;
END $$;

REVOKE SELECT ON public.sensori_registranti, public.sensori_richieste, public.sensori_ttn
    FROM limen_lab;

GRANT INSERT, UPDATE ON public.esperimenti, public.esperimenti_tentativi TO limen_lab;
GRANT INSERT ON public.lab_exposures TO limen_lab;
GRANT USAGE ON SEQUENCE public.esperimenti_id_seq, public.lab_exposures_id_seq TO limen_lab;
