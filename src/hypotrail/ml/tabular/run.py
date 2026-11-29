"""Out-of-fold prediction over verified development rows supplied by the caller."""

from collections.abc import Mapping, Sequence

import numpy as np

from hypotrail.ml.tabular.configuration import Preparation


def predict_development(
    rows: Sequence[Mapping[str, float | str | None]],
    targets: Sequence[float],
    folds: Sequence[int],
    configuration: str,
    preparation: Preparation | None = None,
) -> tuple[float, ...]:
    """Predict each row with a model fitted on the other folds, in the original order."""
    observed = np.asarray(targets, dtype=float)
    membership = np.asarray(folds)
    if observed.shape != (len(rows),) or membership.shape != observed.shape:
        raise ValueError("Development rows, targets, and folds must align.")
    if not np.isfinite(observed).all():
        raise ValueError("Development targets must be finite.")
    fold_ids = np.unique(membership)
    if len(fold_ids) < 2 or membership.dtype.kind not in "iu" or fold_ids[0] < 1:
        raise ValueError("Development predictions require at least two valid folds.")

    predictions = np.empty_like(observed)
    if configuration == "mean_baseline":
        for fold in fold_ids:
            validation = membership == fold
            predictions[validation] = observed[~validation].mean()
    elif configuration == "linear" and preparation is not None:
        inputs = preparation.inputs(rows)
        for fold in fold_ids:
            validation = membership == fold
            training = ~validation
            model = preparation.pipeline().fit(inputs[training], observed[training])
            predictions[validation] = model.predict(inputs[validation])
    else:
        raise ValueError("Unknown development Configuration or missing linear preparation.")
    return tuple(predictions.tolist())
