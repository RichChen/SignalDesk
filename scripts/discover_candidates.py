"""Build a SignalDesk shortlist from a local pair of RCAEval Parquet recordings."""

import argparse
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile


def build_handoff(metrics, traces):
    from experiments.rcaeval.candidate_discovery.handoff import render
    from experiments.rcaeval.candidate_discovery.metrics import metric_ranking
    from experiments.rcaeval.candidate_discovery.rule import discover
    from experiments.rcaeval.span_pair.evaluate import get_windows, read_spans, sha256

    ranked = metric_ranking(metrics)
    windows = get_windows(metrics)
    spans = read_spans(traces) if ranked else {}
    result = discover([row["service"] for row in ranked], spans, windows)
    # Bind the opaque identifier to both input files, independently of their paths.
    digest_pair = f"{sha256(metrics)}|{sha256(traces) if ranked else None}"
    fingerprint = hashlib.sha256(digest_pair.encode("ascii")).hexdigest()
    packet = {"id": fingerprint[:16], "metric_ranking": ranked, **result}
    return packet, render({"cases": [packet]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metrics", type=Path, required=True, help="Service metrics from one incident")
    parser.add_argument("--traces", type=Path, required=True, help="Spans from the same incident and period")
    parser.add_argument("--output", type=Path, required=True, help="Destination HTML handoff")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".html" or args.output.resolve() in {
        args.metrics.resolve(), args.traces.resolve()
    }:
        parser.error("Choose a separate .html file for the handoff")

    temporary = None
    try:
        packet, html = build_handoff(args.metrics, args.traces)
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=args.output.parent,
                                delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(html)
        temporary.replace(args.output)
    except (OSError, ValueError, KeyError, ImportError) as exc:
        parser.exit(1, f"Cannot create handoff: {exc}\n")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print(f"{packet['id']}: {', '.join(packet['graph_candidates']) or 'no candidates'}")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
