"""V2 training pipeline (`limen train`).

End-to-end: fetch samples → spatial-block CV → Optuna AUC-PR tuning →
LightGBM fit with class weights → isotonic calibration → SHAP
explainer → MLflow tracking + Model Registry.

The computation (tuning, cross-validation, algorithm comparison, final fit,
calibration, SHAP) is `limen_ml.train`; the samples from the database, the
baselines, the promotion gate and MLflow stay here.

The function is designed to be safely callable on an empty dataset
(early-exit with a warning) so the CLI smoke tests can run on a freshly
migrated DB without IFFI seeded.
"""

from __future__ import annotations

import json
import math
import pickle
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog
from limen_ml import train as ml_train
from limen_ml.folds import fold_index
from limen_ml.metrics import band_coverage

from limen.config.settings import Settings, get_settings
from limen.core.logging import get_logger
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.repos.training_samples_repo import (
    TrainingSample,
    fetch_samples,
    fetch_wildfire_ready_samples,
    list_blocks,
)
from limen.ml.baseline import baseline_for, caine_baseline
from limen.ml.dataset import matrix_sha, prune_collinear, to_matrix
from limen.ml.feature_store import spatial_block_folds
from limen.ml.metrics import (
    auc_pr,
    brier_score,
    hit_rate_far,
    threshold_sweep,
    tss,
)
from limen.ml.promozione import gate_validazione

_log: structlog.stdlib.BoundLogger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class TrainResult:
    """Headline outputs of one training run."""

    run_id: str | None
    model_version: str | None
    auc_pr_mean: float
    auc_pr_std: float
    brier_mean: float
    baseline_auc_pr: float
    # La metà del gate che la CV può decidere; `promoted` lo scrive il backtest (#483).
    validazione_superata: bool


def _need_minimum_samples(samples: list[TrainingSample]) -> bool:
    """LightGBM needs both classes and at least a handful of rows (`limen_ml.train.too_few`)."""
    return ml_train.too_few([s.label for s in samples])


async def run_training(
    *, settings: Settings | None = None, hazard: HazardType = DEFAULT_HAZARD
) -> TrainResult:
    """End-to-end training entry point. Returns a :class:`TrainResult`.

    Idempotent in the sense that re-running with the same dataset
    deterministically produces the same metrics (seeds + folds are
    fixed). Missing optional deps degrade gracefully: with `ml` not
    installed the call returns early with a logged warning.

    ``hazard`` sceglie schema di feature, baseline e nome del modello
    registrato insieme (#68): confrontare un challenger incendio con la
    baseline delle frane non misurerebbe niente.
    """
    s = settings or get_settings()
    try:
        import mlflow
        import optuna  # noqa: F401
    except ImportError as exc:
        _log.warning(
            "training.skip.deps_missing",
            error=str(exc),
            hint="install the `ml` dependency group",
        )
        return TrainResult(
            run_id=None,
            model_version=None,
            auc_pr_mean=0.0,
            auc_pr_std=0.0,
            brier_mean=0.0,
            baseline_auc_pr=0.0,
            validazione_superata=False,
        )

    # Per l'incendio solo i campioni con il meteo ricostruito: un positivo
    # senza FWI entrerebbe con zero, cioè con la lezione sbagliata (#68).
    samples = (
        await fetch_wildfire_ready_samples()
        if hazard is HazardType.WILDFIRE
        else await fetch_samples(hazard=hazard)
    )
    if _need_minimum_samples(samples):
        _log.warning("training.skip.too_few_samples", count=len(samples))
        return TrainResult(
            run_id=None,
            model_version=None,
            auc_pr_mean=0.0,
            auc_pr_std=0.0,
            brier_mean=0.0,
            baseline_auc_pr=0.0,
            validazione_superata=False,
        )

    matrix = to_matrix(samples, hazard=hazard)
    matrix, collinear_dropped = prune_collinear(matrix, threshold=s.training.collinearity_prune_r)
    if collinear_dropped:
        _log.warning(
            "training.collinear_pruned",
            dropped=[(a, b, round(r, 3)) for a, b, r in collinear_dropped],
        )
    blocks = await list_blocks()
    folds = spatial_block_folds(blocks, k=s.training.spatial_cv_folds, rng_seed=s.training.seed)

    mlflow.set_tracking_uri(s.scoring.mlflow_tracking_uri)
    prepara_esperimento(s.scoring.mlflow_experiment, s.scoring.mlflow_artifact_root)
    mlflow.set_experiment(s.scoring.mlflow_experiment)

    with mlflow.start_run() as run:
        mlflow.log_params(
            {
                "hazard": hazard.value,
                "n_samples": len(samples),
                "positives": int(matrix.y.sum()),
                "spatial_blocks": len(blocks),
                "cv_folds": s.training.spatial_cv_folds,
                "optuna_trials": s.training.optuna_trials,
                "seed": s.training.seed,
                # L'impronta del dataset: stessi input ⇒ stesso SHA, che è il
                # criterio di riproducibilità della #68. Registrata come
                # parametro e non come metrica perché non è un numero da
                # confrontare, è un'identità.
                "matrix_sha256": matrix_sha(matrix),
            }
        )
        mlflow.set_tag("hazard", hazard.value)

        # Optuna (TPE con il seme della configurazione) sull'AUC-PR media dei
        # fold spaziali; i modelli della CV hanno il seme fisso `CV_SEED`.
        best_params = ml_train.tune(
            matrix,
            folds,
            trials=s.training.optuna_trials,
            timeout_s=s.training.optuna_timeout_seconds,
            seed=s.training.seed,
            study_name=f"limen-{run.info.run_id}",
        )
        mlflow.log_params({f"best_{k}": v for k, v in best_params.items()})

        cv = ml_train.cross_validate(matrix, folds, best_params)
        auc_pr_mean, auc_pr_std, brier_mean = cv.auc_pr_mean, cv.auc_pr_std, cv.brier_mean
        oof_prob, oof_y = cv.oof_prob, cv.y

        baseline_scores = baseline_for(hazard)(samples)
        # `nan` = campione la cui baseline non è calcolabile (per l'incendio,
        # meteo non arricchito). Si escludono dal confronto invece di
        # sostituirli con zero: zero regalerebbe alla baseline i veri negativi
        # che non abbiamo misurato.
        import numpy as np

        finite = np.isfinite(baseline_scores)
        baseline_auc = auc_pr(matrix.y[finite], baseline_scores[finite]) if finite.any() else 0.0
        if not finite.all():
            _log.warning(
                "training.baseline_partial",
                hazard=hazard.value,
                scored=int(finite.sum()),
                total=len(finite),
            )
        # Riferimento lineare/di soglia, per pericolo: per le frane la legge di
        # potenza di Caine nuda, per l'incendio non esiste un secondo
        # riferimento distinto dalla V1 (che è già FWI-only), quindi il
        # confronto con gli altri algoritmi prende quel ruolo.
        caine_scores = caine_baseline(samples) if hazard is HazardType.LANDSLIDE else None
        caine_auc = auc_pr(matrix.y, caine_scores) if caine_scores is not None else 0.0

        # Random Forest, logistica standardizzata (il riferimento lineare: se il
        # boosting non la batte, la struttura non-lineare non compra niente) e
        # LightGBM, sugli stessi fold del modello finale (#68).
        algorithms = ml_train.compare_algorithms(matrix, folds, seed=s.training.seed)
        for name, scores in algorithms.items():
            mlflow.log_metrics(
                {f"alg_{name}_auc_pr": scores["auc_pr"], f"alg_{name}_brier": scores["brier"]}
            )
        _log.info(
            "training.algorithms",
            hazard=hazard.value,
            **{k: round(v["auc_pr"], 4) for k, v in algorithms.items()},
        )

        # Sul campione caso-controllo (un positivo ogni ~6 righe): utili per
        # confrontare due run, non con il backtest né con il gate (#483).
        hit_rate, far = hit_rate_far(matrix.y, oof_prob, threshold=0.5)
        tss_05, _, spec_05 = tss(matrix.y, oof_prob, threshold=0.5)

        sep = calibrazione_separata(oof_prob, oof_y, matrix.groups, folds)
        calibrator = sep.calibrator
        brier_calibrated = sep.brier
        conformal = sep.conformal

        mlflow.log_metrics(
            {
                "auc_pr_mean": auc_pr_mean,
                "auc_pr_std": auc_pr_std,
                "brier_mean": brier_mean,
                "brier_calibrated": brier_calibrated,
                "baseline_auc_pr": baseline_auc,
                "caine_baseline_auc_pr": caine_auc,
                "hit_rate_at_0_5": hit_rate,
                "far_at_0_5": far,
                "tss_at_0_5": tss_05,
                "specificity_at_0_5": spec_05,
                **{f"conformal_{k}": v for k, v in conformal.items()},
                "calibrazione_righe_fit": sep.righe[0],
                "calibrazione_righe_conformal": sep.righe[1],
                "calibrazione_righe_valutazione": sep.righe[2],
                **(
                    {}
                    if sep.copertura_q90 is None
                    else {"copertura_q90_valutazione": sep.copertura_q90}
                ),
            }
        )
        mlflow.log_param("collinear_dropped", json.dumps(collinear_dropped))
        # Operating points at 50/70/90% recall — what does catching X% of
        # the landslides cost, for the ML and both references?
        sweeps: list[tuple[str, Any]] = [("ml", oof_prob), ("v1", baseline_scores)]
        if caine_scores is not None:
            sweeps.append(("caine", caine_scores))
        for label, scores in sweeps:
            for point in threshold_sweep(matrix.y, scores):
                r = int(point["recall_target"] * 100)
                mlflow.log_metrics(
                    {
                        f"{label}_far_at_r{r}": point.get("far", 1.0),
                        f"{label}_tss_at_r{r}": point.get("tss", 0.0),
                    }
                )

        # Fit the final model on ALL data using the best params + log it.
        final_model = ml_train.fit_final(matrix, best_params, seed=s.training.seed)

        # Un nome di modello registrato per pericolo: lo stage di un modello
        # incendio non deve poter promuovere un modello frane.
        registered = s.scoring.mlflow_registered_model
        if hazard is not DEFAULT_HAZARD:
            registered = f"{registered}-{hazard.value}"
        info = mlflow.lightgbm.log_model(
            final_model.booster_,
            artifact_path="model",
            registered_model_name=registered,
        )

        with tempfile.TemporaryDirectory() as tmpd:
            tmp = Path(tmpd)
            (tmp / "feature_names.json").write_text(json.dumps(list(matrix.feature_names)))
            (tmp / "conformal.json").write_text(json.dumps(conformal))
            with (tmp / "calibrator.pkl").open("wb") as fh:
                pickle.dump(calibrator, fh)
            explainer = ml_train.shap_explainer(final_model)
            if explainer is not None:
                with (tmp / "shap_explainer.pkl").open("wb") as fh:
                    pickle.dump(explainer, fh)
            for name in (
                "feature_names.json",
                "conformal.json",
                "calibrator.pkl",
                "shap_explainer.pkl",
            ):
                p = tmp / name
                if p.exists():
                    mlflow.log_artifact(str(p))

        # Hit rate, falsi allarmi e anticipo non si misurano qui: il campione è
        # caso-controllo e non sa l'ora dell'evento. Li misura `limen backtest`
        # con LIMEN_BACKTEST_CHALLENGER, che scrive `promoted` (#483).
        validazione = gate_validazione(
            s, ml_auc_pr=auc_pr_mean, ml_brier=brier_calibrated, baseline_auc_pr=baseline_auc
        )
        mlflow.set_tag("gate_validazione", str(validazione))
        mlflow.set_tag("promoted", "False")
        versione = info.registered_model_version
        model_version = str(versione) if versione is not None else None

        _log.info(
            "training.done",
            hazard=hazard.value,
            run_id=run.info.run_id,
            n_samples=len(samples),
            auc_pr_mean=auc_pr_mean,
            baseline_auc_pr=baseline_auc,
            validazione_superata=validazione,
            model_version=model_version,
        )

        return TrainResult(
            run_id=run.info.run_id,
            model_version=model_version,
            auc_pr_mean=auc_pr_mean,
            auc_pr_std=auc_pr_std,
            brier_mean=brier_calibrated,
            baseline_auc_pr=baseline_auc,
            validazione_superata=validazione,
        )


@dataclass(frozen=True, slots=True)
class CalibrazioneSeparata:
    calibrator: Any
    #: Brier calibrato sulle righe di valutazione, che il calibratore non ha visto.
    brier: float
    #: ``{"q80": …, "q90": …, "q95": …}`` dalle righe conformal; un livello che
    #: quelle righe non bastano a garantire manca, non vale infinito.
    conformal: dict[str, float]
    #: Quota degli esiti di valutazione dentro ``p ± q90``.
    copertura_q90: float | None
    righe: tuple[int, int, int]


def calibrazione_separata(
    oof_prob: Any, y: Any, groups: Any, folds: list[list[str]]
) -> CalibrazioneSeparata:
    """Calibratore, bande e misura su tre gruppi di fold spaziali disgiunti (limen-ml#14).

    Prima il calibratore isotonico, le bande conformal e il Brier che decide
    ``gate_validazione`` venivano dalle stesse righe out-of-fold: il Brier
    premiava un calibratore che aveva già visto quegli esiti, e le bande erano
    troppo strette. Il fold ``k`` va in ``k mod 3``: 0 calibratore, 1 bande,
    2 misura. Fold interi, perché righe vicine si somigliano."""
    import numpy as np

    if len(folds) < 3:
        raise ValueError(
            f"servono almeno 3 fold spaziali per separare la calibrazione, ne ho {len(folds)}"
        )
    ruolo = fold_index(groups, folds) % 3
    cal = ml_train.calibrate_apart(oof_prob, y, fit=ruolo == 0, conformal=ruolo == 1)
    valuta = ruolo == 2
    if not valuta.any():
        raise ValueError("nessuna riga nei fold di valutazione della calibrazione")
    p_val = np.clip(np.asarray(cal.calibrator.predict(oof_prob[valuta]), dtype=float), 0.0, 1.0)
    y_val = y[valuta]
    conformal = {f"q{round((1 - b.alpha) * 100)}": b.q for b in cal.bands if math.isfinite(b.q)}
    copertura = None
    if "q90" in conformal:
        copertura = band_coverage(y_val, p_val, conformal["q90"])["all"].share
    return CalibrazioneSeparata(
        calibrator=cal.calibrator,
        brier=brier_score(y_val, p_val),
        conformal=conformal,
        copertura_q90=copertura,
        righe=(cal.fit_rows, cal.conformal_rows, int(valuta.sum())),
    )


def prepara_esperimento(nome: str, radice_artefatti: str) -> None:
    """Crea l'esperimento con gli artefatti in ``radice_artefatti`` se non
    esiste ancora (#302). Uno che esiste resta dov'è: spostarlo vorrebbe dire
    riscrivere gli URI già registrati."""
    import mlflow

    if radice_artefatti and mlflow.get_experiment_by_name(nome) is None:
        mlflow.create_experiment(nome, artifact_location=radice_artefatti)


__all__ = ["CalibrazioneSeparata", "TrainResult", "calibrazione_separata", "run_training"]
