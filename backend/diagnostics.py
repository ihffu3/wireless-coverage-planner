"""Vectorized coverage-class summaries for engineering-v1 grid results."""

from __future__ import annotations

import numpy as np


ANALYSIS_VERSION = "analysis-v1.1"
CLASS_NAMES = (
    "covered",
    "rx-only-fail",
    "sinr-only-fail",
    "both-fail",
    "no-stations",
    "masked",
)
_EFFECTIVE_CLASSES = CLASS_NAMES[:5]


def classify_coverage(valid_mask, rx_dbm, sinr_db, areas_m2, has_stations: bool,
                      rx_threshold_dbm: float, sinr_threshold_db: float):
    """Return point labels, the existing coverage mask, and class area totals.

    ``rx_dbm`` and ``sinr_db`` are the original evaluator arrays. Comparisons
    use the same inclusive thresholds as engineering-v1 coverage; masked cells
    are assigned first and never enter an effective-area denominator.
    """
    valid = np.asarray(valid_mask, dtype=bool)
    rx = np.asarray(rx_dbm, dtype=float)
    sinr = np.asarray(sinr_db, dtype=float)
    areas = np.asarray(areas_m2, dtype=float)
    if not (valid.ndim == rx.ndim == sinr.ndim == areas.ndim == 1
            and valid.shape == rx.shape == sinr.shape == areas.shape):
        raise ValueError("coverage diagnostic arrays must be equal-length one-dimensional arrays")

    point_classes = np.full(valid.shape, "masked", dtype=object)
    covered = valid.copy()
    if has_stations:
        rx_pass = rx >= float(rx_threshold_dbm)
        sinr_pass = sinr >= float(sinr_threshold_db)
        covered &= rx_pass & sinr_pass
        point_classes[covered] = "covered"
        point_classes[valid & ~rx_pass & sinr_pass] = "rx-only-fail"
        point_classes[valid & rx_pass & ~sinr_pass] = "sinr-only-fail"
        point_classes[valid & ~rx_pass & ~sinr_pass] = "both-fail"
    else:
        covered[:] = False
        point_classes[valid] = "no-stations"

    valid_area = float(np.sum(areas[valid]))
    class_stats = {}
    for name in _EFFECTIVE_CLASSES:
        class_mask = point_classes == name
        area = float(np.sum(areas[class_mask]))
        class_stats[name] = {
            "areaM2": area,
            "pointCount": int(np.count_nonzero(class_mask)),
            "ratio": area / valid_area if valid_area > 0.0 else None,
        }
    masked = point_classes == "masked"
    class_stats["masked"] = {
        "areaM2": float(np.sum(areas[masked])),
        "pointCount": int(np.count_nonzero(masked)),
        "ratio": None,
    }
    return point_classes, covered, {"analysisVersion": ANALYSIS_VERSION, "classes": class_stats}
