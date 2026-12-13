#!/usr/bin/env python3
"""
Generate a realistic 1,200-row historical enterprise operations dataset
for training and validating the Task Delay Prediction ML pipeline.

Usage:
    python scripts/generate_sample_dataset.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = PROJECT_ROOT / "samples" / "datasets" / "operations_tasks_history.csv"

DEPARTMENTS = ["Engineering", "Security", "Product", "Operations", "HR", "Analytics"]
DEPT_DELAY_BIAS = {
    "Engineering": 1.2,
    "Security": 1.8,
    "Product": 0.9,
    "Operations": 1.5,
    "HR": 0.2,
    "Analytics": 0.7,
}

PRIORITIES = ["Low", "Medium", "High", "Critical"]
PRIORITY_DELAY_BIAS = {
    "Low": -0.5,
    "Medium": 0.4,
    "High": 1.4,
    "Critical": 2.3,
}


def generate_operations_history(n_rows: int = 1200, seed: int = 42) -> pd.DataFrame:
    """Create a deterministic, realistic operations task history DataFrame."""
    rng = np.random.default_rng(seed)

    departments = rng.choice(DEPARTMENTS, size=n_rows, p=[0.28, 0.14, 0.18, 0.20, 0.10, 0.10])
    priorities = rng.choice(PRIORITIES, size=n_rows, p=[0.18, 0.37, 0.30, 0.15])
    budget = np.round(rng.lognormal(mean=9.3, sigma=0.6, size=n_rows).clip(2000, 80000), -2)
    estimated_hours = np.round(rng.gamma(shape=3.0, scale=28.0, size=n_rows).clip(8, 360), 0)
    team_size = rng.integers(1, 13, size=n_rows)
    dependencies_count = rng.poisson(lam=2.2, size=n_rows).clip(0, 10)
    complexity_score = np.round(rng.uniform(1.0, 10.0, size=n_rows), 1)
    completion_pct = np.round(rng.uniform(0.0, 100.0, size=n_rows), 0)

    # Realistic nonlinear delay signal + irreducible operational noise
    dept_effect = np.array([DEPT_DELAY_BIAS[d] for d in departments])
    prio_effect = np.array([PRIORITY_DELAY_BIAS[p] for p in priorities])
    workload_pressure = (estimated_hours / np.maximum(team_size * 18.0, 1.0)) * 1.4
    dependency_drag = dependencies_count * (0.45 + 0.08 * complexity_score)
    progress_mitigation = -(completion_pct / 100.0) * 2.6
    budget_effect = np.where(budget > 30000, 0.9, 0.0)
    noise = rng.normal(loc=0.0, scale=1.35, size=n_rows)

    raw_delay = (
        dept_effect
        + prio_effect
        + workload_pressure
        + dependency_drag
        + progress_mitigation
        + budget_effect
        + noise
        - 1.2
    )
    days_delayed = np.rint(np.clip(raw_delay, 0.0, 35.0)).astype(int)

    return pd.DataFrame({
        "Task_ID": [f"HIST-{1000 + i}" for i in range(n_rows)],
        "Department": departments,
        "Priority": priorities,
        "Budget": budget.astype(int),
        "Estimated_Hours": estimated_hours.astype(int),
        "Team_Size": team_size.astype(int),
        "Dependencies_Count": dependencies_count.astype(int),
        "Complexity_Score": complexity_score,
        "Completion_Pct": completion_pct.astype(int),
        "Days_Delayed": days_delayed,
    })


def main() -> int:
    DEFAULT_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    df = generate_operations_history()
    df.to_csv(DEFAULT_OUTPUT, index=False)
    print(f"Generated {len(df)} rows at {DEFAULT_OUTPUT}")
    print(f"Target 'Days_Delayed' summary:\n{df['Days_Delayed'].describe().round(2)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
