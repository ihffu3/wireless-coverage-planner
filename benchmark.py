"""Reproduce the three synthetic baseline-to-placement comparisons."""
from backend.engine import simulate
from backend.examples import get_example
from backend.optimizer import optimize

BUDGET = dict(maxStations=3, maxEvaluations=120, timeLimitSeconds=30.0,
              coverageTarget=0.95, tolerance=1e-9, strategy="legacy", seed=61)
EXPECTED = {"campus": ("45.12%", "79.17%"),
            "office": ("52.29%", "84.60%"),
            "industrial": ("48.81%", "80.57%")}


def main():
    for name, expected in EXPECTED.items():
        project = get_example(name)
        before = simulate(project)["stats"]["coverageRatio"]
        result = optimize(project, BUDGET.copy())
        after = result["stats"]["coverageRatio"]
        measured = (f"{before:.2%}", f"{after:.2%}")
        print(f"{name:12} {measured[0]} -> {measured[1]}  "
              f"{result['evaluations']} evaluations, {result['stopReason']}")
        if measured != expected or not result["feasible"]:
            raise SystemExit(f"Expected {expected} and a feasible placement. Check the time budget.")


if __name__ == "__main__":
    main()
