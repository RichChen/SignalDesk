"""Rank services from one unlabeled RCAEval metrics recording."""

import math

import pyarrow.parquet as pq

from experiments.rcaeval.evaluate import rank, window_scores
from experiments.rcaeval.zero_baseline.evaluate import without_zero_reference


def metric_ranking(path):
    source = pq.ParquetFile(path)
    names = source.schema_arrow.names
    if len(set(names)) != len(names) or "time" not in names:
        raise ValueError("Expected distinct metric columns and a time column")
    metrics = [name for name in names if "_" in name and name != "time"]
    if not metrics:
        raise ValueError("No service metrics in this recording")

    rows = []
    for batch in source.iter_batches(columns=["time", *metrics], batch_size=512):
        values = [column.to_pylist() for column in batch.columns]
        for timestamp, *measurements in zip(*values):
            if timestamp is None or not math.isfinite(float(timestamp)):
                raise ValueError("Invalid metric timestamp")
            # The existing RCAEval scorer takes CSV cells. In particular, "0" is
            # a measured zero and the empty string denotes a missing reading.
            cells = tuple("" if value is None else str(value) for value in measurements)
            rows.append((float(timestamp), cells))
    rows.sort(key=lambda item: item[0])
    if len({timestamp for timestamp, _ in rows}) != len(rows):
        raise ValueError("Duplicate metric timestamps")
    width = len(rows) // 4
    if width < 4:
        raise ValueError("Insufficient metric observations")
    data = list(enumerate(metrics)), [cells for _, cells in rows], width
    kept, _ = without_zero_reference(data)
    scores = window_scores(kept, "early")
    return [{"service": name, **scores[name]} for name, shift in rank([scores]) if shift > 0]
