# RCAEval candidate discovery results

The graph pass recovered both known shortlist misses in the retrospective replay. On the 16 new recordings it matched both metric lists at 15/16, with twice the logical query count. Coverage measures whether a candidate list contains the benchmark service.

## Coverage and cost

| Cohort | Metric top two | Metric top three | Graph-assisted | Graph gained / lost vs either metric list | Graph expansions | Metric / graph queries | Trace rows scanned |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Four previously reviewed errors | 2/4 | 2/4 | 4/4 | 2 / 0 | 4/4 | 4 / 8 | 1,862,008 |
| Earlier Train Ticket travel repeat | 0/1 | 0/1 | 1/1 | 1 / 0 | 1/1 | 1 / 2 | 877,130 |
| Held-out RE2-OB | 8/8 | 8/8 | 8/8 | 0 / 0 | 6/8 | 8 / 16 | 3,016,696 |
| Held-out RE2-TT | 7/8 | 7/8 | 7/8 | 0 / 0 | 6/8 | 8 / 16 | 5,798,972 |
| Held-out combined | 15/16 | 15/16 | 15/16 | 0 / 0 | 12/16 | 16 / 32 | 8,815,668 |

Every metric top-two list returned two services, and every metric top-three list returned three. Graph returned three services in all five retrospective recordings and in twelve held-out recordings. In the other four held-out recordings it returned two services. This gave 44 held-out candidates for graph-assisted discovery, compared with 32 for metric top two and 48 for metric top three. One logical query covers a metric ranking or an attempted trace lookup. Row volumes are from whole-recording Parquet scans, which apply the comparison windows locally.

## Where the lists differed

| Retrospective recording | Benchmark service | Metric rank | Metric seed | Graph addition | Distinct reference / observed traces on selected edge |
| --- | --- | ---: | --- | --- | ---: |
| `6404ffc29c0b6a03` | `checkoutservice` | 4 | `emailservice` | `checkoutservice` | 163 / 142 |
| `3b7a4c68bab9276e` | `ts-travel-service` | 5 | `ts-admin-travel-service` | `ts-travel-service` | 56 / 52 |
| `345876a0c9648c5a` | `emailservice` | 2 | `checkoutservice` | `currencyservice` | 243 / 240 |
| `09a162eee19c745c` | `productcatalogservice` | 2 | `recommendationservice` | `frontendservice` | 3,503 / 1,730 |
| `7681e0c016062853` (earlier repeat) | `ts-travel-service` | 5 | `ts-admin-travel-service` | `ts-travel-service` | 57 / 53 |

The only held-out label outside metric top two was Train Ticket loss case `48307d9f3bda7d07`. The benchmark’s `ts-auth-service` ranked 15th by metrics and had no eligible direct link to the seed, `ts-preserve-other-service`. The graph appended `ts-travel2-service`, which had 11 distinct observed traces on its strongest link. All three methods missed the label. The retrospective recoveries describe specific recorded paths. The held-out cohort provided one opportunity to recover a label outside the metric top two and yielded no coverage gain.

## Reproduce

Use Python with PyArrow from the repository root. Set `$index` to the pinned `cases.parquet` from the revision in the cohort lock. A directory such as `$env:TEMP/sd-rcaeval-direction-holdout` may already have a compatible `index.parquet`. Run the same commands with `--cohort development` for the retrospective replay. Existing raw files in the output directory and recognized prior RCAEval caches are reused.

```powershell
$out = Join-Path $env:TEMP 'sd-rcaeval-candidate-discovery'
python -m experiments.rcaeval.candidate_discovery.evaluate lock $index $out
python -m experiments.rcaeval.candidate_discovery.evaluate fetch $index $out --cohort heldout
python -m experiments.rcaeval.candidate_discovery.evaluate predict $index $out --cohort heldout
python -m experiments.rcaeval.candidate_discovery.evaluate score $index $out --cohort heldout
```

Prediction seals computed before scoring were `2bb21b4b146fdb67ccc4bfae93bd6888246e8ef9cb8b461e19e1859d25e06821` for held-out and `167a496a2c098544b6088c2ca04d8d6a79b0a082609c1deb0c55b1550a899308` for development. Scored results list the candidate sets, ranked edge support, and source checksums for each recording. The operator development packet contains observation-derived values with content-based incident IDs.

[Protocol](PROTOCOL.md) · [Cohort lock](cohort.json) · [Held-out results](RESULTS_HELDOUT.json) · [Development results](RESULTS_DEVELOPMENT.json) · [Operator packet](OPERATOR_DEVELOPMENT.json)
