"""Inter-rater agreement for the manual rubric (Cohen's kappa and percent agreement)."""
from __future__ import annotations

from collections import Counter

import pandas as pd


def cohen_kappa(a: list, b: list) -> float | None:
    pairs = [(x, y) for x, y in zip(a, b) if x not in ("", None) and y not in ("", None)
             and not (isinstance(x, float) and pd.isna(x)) and not (isinstance(y, float) and pd.isna(y))]
    if not pairs:
        return None
    n = len(pairs)
    po = sum(x == y for x, y in pairs) / n
    ca, cb = Counter(x for x, _ in pairs), Counter(y for _, y in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def agreement_table(df: pd.DataFrame, col_a: str = "rater1_label", col_b: str = "rater2_label",
                    by: str | None = "generator") -> pd.DataFrame:
    groups = [("all", df)] + (list(df.groupby(by)) if by and by in df else [])
    rows = []
    for name, g in groups:
        a, b = g[col_a].tolist(), g[col_b].tolist()
        paired = [(x, y) for x, y in zip(a, b) if str(x).strip() and str(y).strip() and str(x) != "nan"
                  and str(y) != "nan"]
        rows.append({"group": name, "n_rated_by_both": len(paired),
                     "percent_agreement": (sum(x == y for x, y in paired) / len(paired)) if paired else None,
                     "cohen_kappa": cohen_kappa(a, b)})
    return pd.DataFrame(rows)
