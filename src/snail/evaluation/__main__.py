"""CLI entry point for the built-in evaluation harness."""

from __future__ import annotations

import json

from snail.evaluation.harness import run_evaluation


def main() -> None:
    """Print the evaluation report as JSON."""

    print(json.dumps(run_evaluation().to_dict(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
