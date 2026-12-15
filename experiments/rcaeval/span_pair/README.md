# RCAEval mirrored checkout and email errors

This retrospective audit uses the two cases where the direction baseline swapped checkout and email. The gold label determined the pair. In the checkout delay case, the baseline ranked email and shipping ahead of checkout, so this analysis measures a gold-informed diagnostic comparison. It does not measure a redeployable candidate-selection rule or a change in holdout accuracy.

| Recording | Baseline | Injected service | Checkout → email direct links / caller spans | Email server RPC P90 |
| --- | --- | --- | --- | --- |
| RE3-OB email F2 | checkout | email | 74/74 → 3/71 | 211 → 213 µs |
| RE2-OB checkout delay | email | checkout | 163/163 → 142/142 | 417 → 417 µs |

In the email F2 recording, checkout's outbound email RPC reported status code 14 on 68 of 71 observed calls. Only three email server spans were captured for 71 calls. The timing of those three server spans cannot resolve whether the unlinked calls reached email. The recorded evidence localizes the visible failure to the checkout-to-email call path, with service attribution unresolved.

In the checkout delay recording, checkout's outbound email RPC duration P90 rose from 4,713 to 205,010 µs. Its exclusive P90 rose from 4,444 to 204,759 µs while the matched email server P90 remained 417 µs in both windows. Checkout's `PlaceOrder` duration P90 rose from 177,824 to 3,535,218 µs. Its exclusive P90 rose from 133,514 to 1,286,962 µs and direct-child overlap P90 from 39,576 to 2,248,256 µs. The matched RPCs support a checkout-side timing interpretation in this recording. Exclusive wall time also includes waiting outside recorded child intervals, including caller-side transport and instrumentation gaps. It does not measure CPU time.

The reference window starts at the first metric timestamp and stops before the first timestamp of the second quarter. The observed window uses the same third-quarter rows as the frozen direction comparison. A parent belongs to the window containing its start. Direct child intervals join on trace ID and parent span ID across the full capture, clip to the parent bounds, and are unioned before subtraction. Edge overlap is conditional on a positive recorded intersection. Service and operation quantiles use nearest-rank P90 over per-span measurements, so the reported P90 columns need not add up. Route-level counts and raw status-code histograms are included to expose changes in the composition of captured spans.

[Results, source URLs and checksums](RESULTS.json)

From the repository root with PyArrow installed, use the prepared direction cohort directory and a trace cache. The script checks the index, metrics and trace SHA-256 values and validates both trace counts against the pinned index.

```powershell
$direction = Join-Path $env:TEMP 'sd-rcaeval-direction-holdout'
$traces = Join-Path $env:TEMP 'rcaeval-span-pair'
python -m experiments.rcaeval.span_pair.evaluate $direction $traces --download
```
