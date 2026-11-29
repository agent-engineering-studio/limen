"""Lo schema delle feature per pericolo, e i campioni nella sua matrice.

Lo schema e la regola dei non misurati sono di Limen; la matrice, il suo
SHA-256 e la potatura delle colineari vengono da `limen_ml.matrix`.
"""

from __future__ import annotations

import math

from limen_ml import matrix as _matrix
from limen_ml.matrix import TrainingMatrix, matrix_sha, prune_collinear

from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.repos.training_samples_repo import TrainingSample

# Order matters — the booster's feature_names list is persisted to MLflow
# so the live engine projects bundles onto the same vector.
#
# Il nome resta `CANONICAL_FEATURES` ed è la lista **delle frane**: i run già
# registrati in MLflow portano questo schema, e rinominarla non comprerebbe
# niente. Le liste per pericolo stanno in `FEATURES_BY_HAZARD`.
CANONICAL_FEATURES: tuple[str, ...] = (
    "static.susc_ispra",
    "static.iffi_density_500",
    "static.distance_to_iffi_m",
    "static.slope_deg",
    "static.twi",
    "static.curvature",
    "static.litho_weight",
    "static.pai_class_norm",
    "insar.velocity_mmy",
    "insar.accel_mmy2",
    "insar.scatterer_count",
    # Antecedent rainfall at the sample's (cell, time) — CERRA replay
    # (ml/rain_features.py). Absent (pre-enrichment rows) degrades to 0.
    "rain.rain_24h_mm",
    "rain.rain_72h_mm",
    "rain.rain_30d_mm",
    "rain.max_i_24h_mmh",
    # #482, in coda: un modello già registrato legge il suo `feature_names.json`
    # e non le vede. La PGA massima dei terremoti che hanno scosso la cella
    # nella finestra del motore V1 (`seismic.giorni_da_leggere`), presa solo
    # dagli eventi fino al campione; il suolo sigillato dalla tabella statica.
    "seismic.pga_max_g",
    "static.imperviousness_norm",
    # Le componenti EGMS Ortho L3 (migrazione 072), servite dal bundle come le
    # altre `insar.*` dalla correzione della #568.
    "insar.velocita_verticale_mmy",
    "insar.velocita_est_mmy",
    # Dal CSV L3 (#380): l'accelerazione riempie `insar.accel_mmy2`, che
    # prima era sempre NULL.
    "insar.stagionalita_verticale_mm",
    # #700: accelerazione verticale con segno (mediana e 10° percentile) e la
    # coda della velocità verticale, sugli stessi pixel della velocità. Da qui
    # `insar.accel_mmy2`, il modulo p90, non si calcola più: resta nello schema
    # per l'ordine, ed è mancante.
    "insar.accelerazione_verticale_mmy2",
    "insar.accelerazione_verticale_p10_mmy2",
    "insar.velocita_verticale_p10_mmy",
)

#: Feature dell'incendio (#68). **Lista separata, non in coda alla comune.**
#:
#: L'issue lasciava la scelta: accodare `fire.*` a `CANONICAL_FEATURES` o
#: tenere liste per pericolo. Accodare darebbe a un modello frane sei colonne
#: sempre a zero e a un modello incendio sedici — densità IFFI, velocità
#: InSAR, litologia descrivono un versante che si muove, non un bosco che
#: brucia. Colonne costanti non fanno danno all'albero, ma fanno danno a chi
#: legge lo SHAP: sedici feature a importanza zero nascondono le tre che
#: contano.
#:
#: `rain.rain_30d_mm` è l'unica riusata, e non per comodità: trenta giorni di
#: pioggia sono la stessa grandezza per un versante saturo e per un bosco
#: secco, letta con il segno opposto.
WILDFIRE_FEATURES: tuple[str, ...] = (
    # Meteo del giorno, dalla catena FWI ricostruita (ml/fire_features.py).
    "fire.fwi",
    "fire.isi",
    "fire.dc",
    # Statiche: combustibile, morfologia, interfaccia urbano-foresta.
    "fire.fuel_class_norm",
    "fire.wui_proximity_norm",
    "fire.density_hist",
    "static.slope_deg",
    # Pioggia antecedente: qui è un *inibitore*, non un innesco.
    "rain.rain_30d_mm",
)

#: Feature dell'alluvione (#482): quelle di `_build_flood_features`, che prima
#: finivano proiettate sullo schema delle frane e uscivano quasi tutte a zero.
#: Solo colonne che anche il bundle del motore porta, perché al servizio lo
#: sfidante legge il bundle: `distance_to_road_m` resta nel campione ma non
#: nello schema, il bundle non la ha. La parte dinamica (pioggia, portata
#: storiche) manca ancora, come la baseline.
FLOOD_FEATURES: tuple[str, ...] = (
    "static.flood_hazard_norm",
    "static.imperviousness_norm",
    "static.quota_sul_fondo_m",
    "static.elevation_m",
    "static.slope_deg",
    "static.twi",
)

#: Quale schema per quale pericolo. Un pericolo senza voce usa quello delle
#: frane, che è il comportamento di prima della #68.
FEATURES_BY_HAZARD: dict[HazardType, tuple[str, ...]] = {
    HazardType.LANDSLIDE: CANONICAL_FEATURES,
    HazardType.WILDFIRE: WILDFIRE_FEATURES,
    HazardType.FLOOD: FLOOD_FEATURES,
}


def features_for(hazard: HazardType) -> tuple[str, ...]:
    """Lo schema ordinato di un pericolo."""
    return FEATURES_BY_HAZARD.get(hazard, CANONICAL_FEATURES)


#: Le misure EGMS che una cella senza pixel non ha (#698). Mancanti restano
#: NaN fino al modello, in addestramento e in servizio: a 0.0 un bosco dove il
#: satellite non vede entrava come un versante fermo. `insar.scatterer_count`
#: resta fuori: zero pixel è un conteggio vero.
NON_MISURATA_SE_ASSENTE: frozenset[str] = frozenset(
    {
        "insar.velocity_mmy",
        "insar.accel_mmy2",
        "insar.velocita_verticale_mmy",
        "insar.velocita_est_mmy",
        "insar.stagionalita_verticale_mm",
        "insar.accelerazione_verticale_mmy2",
        "insar.accelerazione_verticale_p10_mmy2",
        "insar.velocita_verticale_p10_mmy",
    }
)


def valore_assente(name: str) -> float:
    """Il valore di una feature che il campione, o il bundle, non porta."""
    return math.nan if name in NON_MISURATA_SE_ASSENTE else 0.0


def to_matrix(
    samples: list[TrainingSample], *, hazard: HazardType = DEFAULT_HAZARD
) -> TrainingMatrix:
    """La matrice ordinata dello schema del pericolo: ``limen_ml.matrix.to_matrix``.

    Una feature che il campione non porta prende `valore_assente`; ciò che non
    è un numero (un `None`, il codice CLC `landuse_code`, che è provenienza e
    non una colonna) resta fuori dalla matrice.
    """
    return _matrix.to_matrix(samples, features_for(hazard), missing=valore_assente)


__all__ = [
    "CANONICAL_FEATURES",
    "TrainingMatrix",
    "matrix_sha",
    "prune_collinear",
    "to_matrix",
]
