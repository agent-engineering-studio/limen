#!/usr/bin/env bash
# Facoltativo. I fattori per cella arrivano già col ripristino
# (cell_static_factors è nel dump); quello che il backup esclude di proposito
# sono i vettori ISPRA (`sorgenti.*`, mosaico PAI e IFFI) e le tabelle
# ricaricabili (pai_hazard, flood_hazard, osm_infrastructure, …). Li ricarica
# l'unico percorso dei dati statici, scripts/load_static_data.sh, dentro il
# job con LIMEN_STATICI=qui — come il worker dopo la pagina di installazione.
#
#   ./scripts/06-dati-statici.sh
#
# Scarica decine di GB sulla share `dati` (costo nel README) e dura ore: il
# job ha un tetto di 6 ore, e lo script è rieseguibile — riprende i `.part` e
# il bootstrap salta i passi la cui sorgente non è cambiata.
. "$(dirname "$0")/_comune.sh"

carica_config
esegui_job "LIMEN_STATICI=qui bash /app/scripts/load_static_data.sh"
msg "dati statici caricati: ./scripts/05-verifica.sh --dati per il quadro"
