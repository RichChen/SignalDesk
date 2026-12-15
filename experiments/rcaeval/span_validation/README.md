# Held-out trace coverage

| Locked cohort | Cases | Shared top-two trace IDs in both windows | Direct top-two links with positive overlap in both windows | Metric correct / wrong / abstained | Status check changed metric decision |
| --- | ---: | ---: | ---: | --- | ---: |
| Online Boutique RE2-OB | 4 | 4 | 2 | 4 / 0 / 0 | 0 |
| Train Ticket RE2-TT | 6 | 3 | 0 | 5 / 1 / 0 | 0 |

The two usable Online Boutique pairs show why captured timing needs case-level interpretation. The p90 values below are in microseconds and summarized independently for each column. Arrows run from reference to observed.

| Opaque ID | Direct edge | Link count | Caller elapsed p90 | Caller elapsed minus captured child overlap p90 | Direct-edge overlap p90 | Benchmark label |
| --- | --- | --- | --- | --- | --- | --- |
| 0561646ab415bfea | checkoutservice to emailservice | 155 to 165 | 5,344 to 90,389 | 5,005 to 88,307 | 531 to 1,228 | emailservice |
| 09d7faccc7be71af | checkoutservice to currencyservice | 581 to 500 | 5,653 to 206,061 | 5,506 to 205,964 | 162 to 157 | currencyservice |

In both cases the largest rise is in elapsed time outside captured child overlap, while the benchmark labels identify the downstream service. Captured span timing provides an observation about instrumented requests. Treating that residual as caller-local causal evidence would disagree with both labels. The analysis did not set or score a timing-based decision threshold.

Every reviewed candidate span with a trace ID had numeric status 0 in Online Boutique and null in Train Ticket. No case supplied explicit comparable request outcomes in both windows. The status probe yielded no verdict and the paired pipeline kept the metric predictions. This comparison measures status availability only.

Run from the repository root with Python and PyArrow. Use the pinned `cases.parquet` file as `$index` or a path where it can be downloaded and cached. Repeat with `RE2-TT` and a separate output directory for the Train Ticket cohort.

~~~powershell
python -m experiments.rcaeval.span_validation.cohort $index --dataset RE2-OB
python -m experiments.rcaeval.span_validation.prepare $index $output --dataset RE2-OB
python -m experiments.rcaeval.span_validation.evaluate $index $output --dataset RE2-OB
~~~
