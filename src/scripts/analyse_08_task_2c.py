"""Stage 8 Task C (§3.3): same-entity rate and per-model correctness from one coder's verification sheet.

    run: uv run python -m src.scripts.analyse_08_task_2c

Set the paths below, then run from the repo root.

Input:
    CODER_PATH  the coder's sheet: the 50 sampled scenarios with the model columns, plus per
                component the 5 columns <coder>_<component>_coder_extraction / _same_entity /
                _correct_<model>
    TAGS_PATH   the merged judgements sheet (all 193 scenarios), for the tag agreement column and
                to check that the model columns in the coder sheet were not changed

Definitions (literal, as in the task message):
    present         a model's tag is Clear or Ambiguous
    gate            >= 2 of the 3 models present; otherwise the component is skipped
    tag agreement   all 3 tags equal / 193 scenarios (as in tag_agreement.py)
    same-entity     Same / cells that pass the gate
    correct_<m>     Correct / cells that pass the gate where model m is present
N/A labels stay in the denominators. A model tagged Ambiguous writes "Not specified" (prompt rule),
so its correctness is N/A and counts as not correct; a component where fewer than 2 models gave a
value has same_entity N/A and counts as not Same.

Before counting, the sheet is checked against the coding rules and the script stops on a violation:
    skipped component                 same_entity and all correct_<m> are N/A
    gate passed, model value given    correct_<m> is Correct or Incorrect
    gate passed, "Not specified"      correct_<m> is N/A
    gate passed, >= 2 values given    same_entity is Same or Different
    gate passed, < 2 values given     same_entity is N/A (our convention: nothing to compare)

Output: printed, and saved as an Excel file (report, counts and definitions sheets).
"""

import os

import pandas as pd
from openpyxl.utils import get_column_letter

from src.scripts.tag_agreement import COMPONENTS, MODELS, agreement_table, check_tags

# --- Set these (paths relative to the repo root) ---
CODER = "rujuta"   # column prefix in the coder sheet
CODER_PATH = "materials/08_task_2c_50_random_scenarios_rujuta.xlsx"
CODER_SHEET = "sample"
TAGS_PATH = "output/07_task_2c_llm_judgements_merged.xlsx"
TAGS_SHEET = "judgements"
OUTPUT_PATH = f"output/08_task_2c_human_judgement_result_{CODER}.xlsx"

PRESENT = {"Clear", "Ambiguous"}
NOT_SPECIFIED = "Not specified"
MIN_PRESENT = 2      # gate: verify a component when at least this many models flagged it present
SAME_LABELS = {"Same", "Different", "N/A"}
CORRECT_LABELS = {"Correct", "Incorrect", "N/A"}
KEY = ["paper_id", "scenario_id"]
MODEL_NAMES = {"kimi_2.5": "Kimi K2.5", "glm_5.3": "GLM-5.3", "deepseek_v4.1": "DeepSeek V4.1"}


def col(comp: str, field: str) -> str:
    """Coder column, e.g. adya_access_correct_glm_5.3."""
    return f"{CODER}_{comp}_{field}"


def model_columns() -> list[str]:
    return [f"{c}_{x}{m}" for c in COMPONENTS for m in MODELS for x in ("uncertainty_", "")]


def coder_columns() -> list[str]:
    fields = ["coder_extraction", "same_entity"] + [f"correct_{m}" for m in MODELS]
    return [col(c, f) for c in COMPONENTS for f in fields]


def read_coder_sheet() -> pd.DataFrame:
    """The coder sheet without its empty (formatted-only) rows; stop on missing columns or keys."""
    df = pd.read_excel(CODER_PATH, sheet_name=CODER_SHEET, dtype=str, keep_default_na=False)
    missing = [c for c in KEY + model_columns() + coder_columns() if c not in df.columns]
    if missing:
        raise ValueError(f"Columns not found in {CODER_PATH}: {missing[:10]}")
    df = df[(df[df.columns] != "").any(axis=1)].reset_index(drop=True)
    if (df["paper_id"] == "").any() or (df["scenario_id"] == "").any():
        raise ValueError(f"{CODER_PATH}: a row has an empty paper_id or scenario_id")
    if df.duplicated(KEY).any():
        raise ValueError(f"{CODER_PATH}: duplicate scenarios\n{df[df.duplicated(KEY, keep=False)][KEY]}")
    return df


def check_model_columns(coder: pd.DataFrame, merged: pd.DataFrame) -> None:
    """Stop if a scenario is not in the merged sheet, or a model tag / value differs from it."""
    m = coder[KEY + model_columns()].merge(merged[KEY + model_columns()], on=KEY, how="left",
                                           suffixes=("", "_merged"), indicator=True)
    lost = m[m["_merge"] == "left_only"]
    if len(lost):
        raise ValueError(f"Scenarios not found in {TAGS_PATH}:\n{lost[KEY]}")
    diffs = [f"{r['paper_id']} {r['scenario_id']} {c}" for c in model_columns()
             for _, r in m[m[c] != m[f"{c}_merged"]].iterrows()]
    if diffs:
        raise ValueError(f"Model columns in {CODER_PATH} differ from {TAGS_PATH}:\n  " + "\n  ".join(diffs[:20]))


def check_rules(df: pd.DataFrame) -> None:
    """Stop if a label breaks the coding rules (see the docstring); report the Excel cell."""
    cols = list(df.columns)

    def where(i: int, c: str) -> str:
        return f"{get_column_letter(cols.index(c) + 1)}{i + 2} ({df.at[i, 'paper_id']} {df.at[i, 'scenario_id']})"

    problems = []
    for i, r in df.iterrows():
        for comp in COMPONENTS:
            n_present = sum(r[f"{comp}_uncertainty_{m}"] in PRESENT for m in MODELS)
            has_value = {m: r[f"{comp}_{m}"].strip() != NOT_SPECIFIED for m in MODELS}
            gate = n_present >= MIN_PRESENT
            ext, se = col(comp, "coder_extraction"), col(comp, "same_entity")
            if r[ext].strip() == "":
                problems.append(f"{where(i, ext)}: coder extraction is empty")
            if r[se] not in SAME_LABELS:
                problems.append(f"{where(i, se)}: {r[se]!r} is not one of {sorted(SAME_LABELS)}")
            elif not gate and r[se] != "N/A":
                problems.append(f"{where(i, se)}: component skipped (< {MIN_PRESENT} models present), must be N/A")
            elif gate and sum(has_value.values()) < 2 and r[se] != "N/A":
                problems.append(f"{where(i, se)}: fewer than 2 models gave a value, must be N/A")
            elif gate and sum(has_value.values()) >= 2 and r[se] == "N/A":
                problems.append(f"{where(i, se)}: 2+ models gave a value, must be Same or Different")
            for m in MODELS:
                c = col(comp, f"correct_{m}")
                if r[c] not in CORRECT_LABELS:
                    problems.append(f"{where(i, c)}: {r[c]!r} is not one of {sorted(CORRECT_LABELS)}")
                elif not gate and r[c] != "N/A":
                    problems.append(f"{where(i, c)}: component skipped (< {MIN_PRESENT} models present), must be N/A")
                elif gate and not has_value[m] and r[c] != "N/A":
                    problems.append(f"{where(i, c)}: model wrote 'Not specified', must be N/A")
                elif gate and has_value[m] and r[c] == "N/A":
                    problems.append(f"{where(i, c)}: model gave a value, must be Correct or Incorrect")
    if problems:
        raise ValueError(f"{len(problems)} rule violation(s) in {CODER_PATH}:\n  " + "\n  ".join(problems[:30]))


def pct(n: int, d: int) -> float | None:
    return round(100 * n / d, 1) if d else None


def count_table(df: pd.DataFrame, tags: pd.DataFrame) -> pd.DataFrame:
    """Per component (plus 'All components'): numerators and literal denominators."""
    rows = []
    for comp in COMPONENTS:
        present = {m: df[f"{comp}_uncertainty_{m}"].isin(PRESENT) for m in MODELS}
        gate = sum(p.astype(int) for p in present.values()) >= MIN_PRESENT
        row = {"component": comp, "gate_n": int(gate.sum()),
               "same_n": int((gate & (df[col(comp, "same_entity")] == "Same")).sum())}
        for m in MODELS:
            denom = gate & present[m]
            row[f"present_{m}"] = int(denom.sum())
            row[f"correct_{m}"] = int((denom & (df[col(comp, f"correct_{m}")] == "Correct")).sum())
        rows.append(row)
    counts = pd.DataFrame(rows)
    total = counts.drop(columns="component").sum()
    counts.loc[len(counts)] = {"component": "All components", **total.to_dict()}

    all3 = tags.set_index("component")
    counts["tag_all3_n"] = counts["component"].map(all3["All-3 agree (n)"]).astype(int)
    counts["tag_scenarios_n"] = counts["component"].map(all3["n_scenarios"]).astype(int)
    counts["tag_all3_pct"] = [pct(n, d) for n, d in zip(counts["tag_all3_n"], counts["tag_scenarios_n"])]
    counts["same_pct"] = [pct(n, d) for n, d in zip(counts["same_n"], counts["gate_n"])]
    for m in MODELS:
        counts[f"correct_{m}_pct"] = [pct(n, d) for n, d in zip(counts[f"correct_{m}"], counts[f"present_{m}"])]
    return counts


def report_table(counts: pd.DataFrame) -> pd.DataFrame:
    """The §3.3 table: 'pct% (n/d)' per cell."""
    def cell(p, n, d):
        return "n/a (0 cells)" if p is None else f"{p:.1f}% ({n}/{d})"

    rows = []
    for _, r in counts.iterrows():
        row = {"Component": r["component"],
               "Tag agreement, All-3": cell(r["tag_all3_pct"], r["tag_all3_n"], r["tag_scenarios_n"]),
               "Same-entity rate": cell(r["same_pct"], r["same_n"], r["gate_n"])}
        for m in MODELS:
            row[f"Correct, {MODEL_NAMES[m]}"] = cell(r[f"correct_{m}_pct"], r[f"correct_{m}"], r[f"present_{m}"])
        rows.append(row)
    return pd.DataFrame(rows)


def main() -> None:
    coder = read_coder_sheet()
    merged = pd.read_excel(TAGS_PATH, sheet_name=TAGS_SHEET, dtype=str, keep_default_na=False)
    check_tags(merged)
    check_model_columns(coder, merged)
    check_rules(coder)

    counts = count_table(coder, agreement_table(merged))
    report = report_table(counts)
    definitions = pd.DataFrame([
        ("coder", f"{CODER} ({CODER_PATH})"),
        ("scenarios verified", len(coder)),
        ("present", "model tag is Clear or Ambiguous"),
        ("gate", f">= {MIN_PRESENT} of {len(MODELS)} models present; otherwise the component is skipped"),
        ("tag agreement, All-3", f"all 3 tags equal / {len(merged)} scenarios ({TAGS_PATH})"),
        ("same-entity rate", "Same / cells that pass the gate (N/A counts as not Same)"),
        ("correct, <model>", "Correct / cells that pass the gate where that model is present "
                             "(N/A counts as not correct)"),
    ], columns=["item", "value"])

    print(f"\nTask C §3.3, coder {CODER}: {len(coder)} scenarios ({CODER_PATH})\n")
    print(report.to_string(index=False))

    out_dir = os.path.dirname(OUTPUT_PATH)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with pd.ExcelWriter(OUTPUT_PATH) as writer:
        report.to_excel(writer, sheet_name="report", index=False)
        counts.to_excel(writer, sheet_name="counts", index=False)
        definitions.to_excel(writer, sheet_name="definitions", index=False)
    print(f"\nSaved: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
