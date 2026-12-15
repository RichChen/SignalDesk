"""Seal and score the separate Train Ticket cohort using the direction evaluator."""
from pathlib import Path

from experiments.rcaeval.direction.evaluate import main


if __name__ == "__main__":
    main(here=Path(__file__).resolve().parent)
