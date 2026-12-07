-- 117 — lo stato HTTP dell'ultimo errore di una fonte (#842, epic #848).
--
-- `salute_fonti.errore` è una frase in italiano per chi guarda la pagina; la
-- vista «Salute delle sorgenti» vuole anche il numero (429 quota, 503 giù),
-- senza ricavarlo dalla frase. NULL quando la fonte non ha risposto affatto
-- (timeout, connessione rifiutata) o quando l'errore è anteriore a questa
-- colonna. Aggiuntiva: il riversamento dei container vecchi non la nomina.

ALTER TABLE salute_fonti ADD COLUMN IF NOT EXISTS last_http_status integer;
