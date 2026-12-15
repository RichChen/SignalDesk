# Bounded trace-graph candidate discovery

The unit of evaluation is a recorded incident. The existing metric service ranking supplies the first-ranked service as the seed and the second-ranked service, when available, as a retained candidate. Discovery receives only the metric ranking, captured spans, and time windows. Ground-truth labels are used after candidate lists have been generated to measure membership in each list.

## Eligibility and ranking

Both arms retain only services with a positive metric shift score. A flat recording yields an empty shortlist.

1. Use the reference and observed windows from the span-pair analysis. For sorted unique metric timestamps `t` and `w = len(t) // 4`, reference is `[t[0], t[w])` and observed is `[t[-2*w], t[-w])`, in Unix seconds.
2. Reuse the span-pair reader. Its span key is `(traceID, spanID)`. It collapses identical records, drops conflicting records with the same key, and excludes spans with missing trace, span or service IDs or invalid timing. A link requires a child’s recorded `parentSpanID` to resolve to a different captured span in the same trace. Use the parent’s start time to assign the link to a window.
3. Consider directed cross-service links incident to the seed. The parent service is the caller and the child service is the callee. A candidate is upstream when it calls the seed and downstream when the seed calls it. An eligible service is outside metric top two and has at least one linked trace in the observed window. Multiple child spans in one trace add links but contribute only one trace to the support of a directed edge.
4. Rank eligible services by descending observed distinct-trace count on their strongest incident edge, then by descending reference distinct-trace count on that same edge, then by service name. The strongest edge for a service is ordered by those same two counts, then by caller and callee name. Reciprocal calls retain their own support counts.
5. Append the first eligible service to metric top two. If eligibility yields no service, return metric top two. Record the window bounds, observed and reference link and trace counts for each eligible directed edge, and one captured example per edge and window with support. The example is the lexicographically first `(trace ID, caller span ID, callee span ID)` linked pair, with both start times.

## Comparison

Report candidate membership of the labeled service for metric top two, metric top three, and graph-assisted discovery. Report candidate-list size and any gains or losses in label coverage between lists. Metric top three is the same maximum-size comparison. Metric top two isolates what the additional slot contributes. Captured call links describe service communication within sampled telemetry. A graph candidate is a service to investigate and carries no change to root-cause predictions or actions.

## Locked comparison

Use the pinned RCAEval case index and raw metrics and trace Parquet files. For both metric lists, rank services by the existing early-window robust median-shift score, with zero-median and zero-MAD reference metrics omitted. Exclude exactly zero service scores. Do not apply the diagnosis confidence gate to these candidate lists.

Use two different cohorts. The retrospective development replay contains the previously missed checkout and travel cases, the other direction errors for email and product catalog, and the separate travel loss repeat from the Train Ticket stress evaluation. The held-out cohort has two recording IDs from each of CPU, memory, delay and loss per RE2-OB and RE2-TT. Require traces and exclude physical cases from the pilot, handoff, zero-baseline, direction, Train Ticket stress and both span-validation cohorts, as well as the retrospective replay. Match prior physical cases with each cohort's original hash scheme. Within a stratum, pick the first two by ascending 16-hex SHA-256 prefix of `signaldesk-candidate-discovery-v1|<case>`. Limit inference to those two systems and four fault strata.

Each metric arm consumes one logical metric request for the same ranked observations. Graph-assisted discovery adds one logical trace query when a seed and a recorded trace file are available. Record rows inspected as a raw processing-volume measure. A no-neighbor result still incurs the query. Report source checksums, query totals, returned size distributions, graph expansion frequency, and paired coverage gains and losses versus each metric baseline. Keep the held-out scoring separate from the retrospective results. Seal candidate outputs and their cohort, protocol and rule hashes before the scoring command requests the benchmark label column.
