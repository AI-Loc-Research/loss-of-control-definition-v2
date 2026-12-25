"""Task 08 (human judgement of Task 2C): compare the two coders' sheets of the 50 sampled scenarios.

    uv run python -m src.scripts.compare_coders_08_task_2c

Set the paths below, then run from the repo root.

Input: only the two coder sheets (they already hold the models' answers and tags). Each sheet is
checked with the rules of analyse_08_task_2c.py, and the script stops if the two sheets do not have
the same scenarios or the same model answers. The input sheets are never changed.

Output: an Excel file and an image. The Excel sheets:
    summary       the two main tables, all components: the models' scores from each coder, and how
                  often the two coders agree
    by_component  the same numbers per component
    llm_vs_human  precision and recall of each model on present vs not present, against each coder
    differences   every cell where the two coders differ
    notes         how each number is counted, and warnings about the data
The image shows the summary and the agreement per component on present / not present.

The differences are only listed; the coders' labels are used as they are, without a consensus step.
"""

import os

import matplotlib

matplotlib.use("Agg")  # render to a file only; no window needed

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402
from openpyxl.styles import Alignment, Font  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from src.scripts import analyse_08_task_2c as single  # noqa: E402
from src.scripts.analyse_08_task_2c import (  # noqa: E402
    KEY, MIN_PRESENT, MODEL_NAMES, NOT_SPECIFIED, PRESENT, pct)
from src.scripts.tag_agreement import (  # noqa: E402
    CARD, CARD_EDGE, COMPONENTS, FONT, INK, INK_2, MODELS, PAGE, STRIPE, pretty)

# --- Set these (paths relative to the repo root) ---
CODERS = {   # column prefix in the sheet -> path
    "adya": "materials/08_task_2c_50_random_scenarios_adya.xlsx",
    "rujuta": "materials/08_task_2c_50_random_scenarios_rujuta.xlsx",
}
OUTPUT_PATH = "output/08_task_2c_two_coder_comparison.xlsx"
IMAGE_PATH = "output/08_task_2c_two_coder_comparison.png"
IMAGE_TITLE = "Human judgement of the LLM extractions: two coders, 50 LoC scenarios"

ALL = "All components"
FOUND, NOT_FOUND = "Present", "Not specified"
NO_ALPHA = "n/a"
A, B = CODERS   # the two coders

SCORES_HEADING, AGREEMENT_HEADING = "How each coder rated the models", "Agreement between the two coders"
SCORES = [("Models describe the same thing", None), *((f"{MODEL_NAMES[m]} correct", m) for m in MODELS)]
AGREEMENTS = [("Component found or not", "presence"), ("Same or Different", "same_entity"),
              ("Correct or Incorrect", "correct")]


# --- Agreement statistics (two coders, no missing labels) ---
def krippendorff_alpha(pairs: list[tuple]) -> float | None:
    """Nominal alpha. None when there are no pairs or only one label was ever used."""
    values = [v for pair in pairs for v in pair]
    n = len(values)
    if n == 0:
        return None
    counts = [values.count(v) for v in set(values)]
    expected = 1 - sum(c * (c - 1) for c in counts) / (n * (n - 1))
    if expected == 0:
        return None
    observed = sum(x != y for x, y in pairs) / len(pairs)
    return 1 - observed / expected


def gwet_ac1(pairs: list[tuple], labels: list[str]) -> float | None:
    """Gwet's AC1, with chance agreement over all the labels a coder could choose."""
    if not pairs:
        return None
    values = [v for pair in pairs for v in pair]
    shares = [values.count(label) / len(values) for label in labels]
    chance = sum(p * (1 - p) for p in shares) / (len(labels) - 1)
    observed = sum(x == y for x, y in pairs) / len(pairs)
    return (observed - chance) / (1 - chance)


# --- Read and check the sheets ---
def read_sheet(coder: str) -> pd.DataFrame:
    """One coder's sheet, checked with the rules of analyse_08_task_2c.py, indexed by scenario."""
    single.CODER, single.CODER_PATH = coder, CODERS[coder]   # that script reads these settings
    df = single.read_coder_sheet()
    single.check_tags(df)
    single.check_rules(df)
    return df.set_index(KEY)


def check_same_input(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """Stop if scenarios or model answers differ between the sheets; return b in the row order of a."""
    only = sorted(set(a.index) ^ set(b.index))
    if only:
        raise ValueError(f"Scenarios that are in only one of the two sheets: {only}")
    b = b.loc[a.index]
    diffs = [f"{key} {c}" for c in ["scenario_text", *single.model_columns()] for key in a.index[a[c] != b[c]]]
    if diffs:
        raise ValueError("Model answers or texts differ between the two sheets:\n  " + "\n  ".join(diffs[:20]))
    return b


def build_cells(sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per scenario x component, with the model tags and both coders' labels."""
    rows = []
    for key in sheets[A].index:
        for comp in COMPONENTS:
            base = sheets[A].loc[key]
            row = {"paper_id": key[0], "scenario_id": key[1], "component": comp,
                   "scenario_text": base["scenario_text"]}
            for m in MODELS:
                row[f"model_{m}"] = FOUND if base[f"{comp}_uncertainty_{m}"] in PRESENT else NOT_FOUND
            row["gate"] = sum(row[f"model_{m}"] == FOUND for m in MODELS) >= MIN_PRESENT
            for coder, df in sheets.items():
                r = df.loc[key]
                text = r[f"{coder}_{comp}_coder_extraction"].strip()
                missing = " ".join(text.split()).lower() == NOT_SPECIFIED.lower()
                row[f"{coder}_extraction"] = text
                row[f"{coder}_presence"] = NOT_FOUND if missing else FOUND
                row[f"{coder}_same_entity"] = r[f"{coder}_{comp}_same_entity"]
                for m in MODELS:
                    row[f"{coder}_correct_{m}"] = r[f"{coder}_{comp}_correct_{m}"]
            rows.append(row)
    return pd.DataFrame(rows)


def by_component(cells: pd.DataFrame):
    """(name, rows) for each component, then for all components."""
    for comp in COMPONENTS:
        yield comp, cells[cells["component"] == comp]
    yield ALL, cells


def label_pairs(cells: pd.DataFrame, field: str) -> list[tuple]:
    """Both coders' labels for a field, without cells where either label is N/A."""
    pairs = zip(cells[f"{A}_{field}"], cells[f"{B}_{field}"])
    return [p for p in pairs if "N/A" not in p]


# --- Numbers for one set of cells ---
def rate(n: int, d: int) -> str:
    """'95.9% (256/267)'."""
    return f"{pct(n, d):.1f}% ({n}/{d})" if d else "n/a (0 cells)"


def score_counts(cells: pd.DataFrame, coder: str, model: str | None) -> tuple[int, int]:
    """Same-entity (model None) or correctness of one model: (n, denominator). N/A stays in the denominator."""
    d = cells[cells["gate"]]
    if model is None:
        return int((d[f"{coder}_same_entity"] == "Same").sum()), len(d)
    d = d[d[f"model_{model}"] == FOUND]
    return int((d[f"{coder}_correct_{model}"] == "Correct").sum()), len(d)


def agreement_pairs(cells: pd.DataFrame, what: str) -> tuple[list[tuple], list[str]]:
    """Both coders' labels, and the labels they could choose, for one of AGREEMENTS."""
    if what == "presence":
        return list(zip(cells[f"{A}_presence"], cells[f"{B}_presence"])), [FOUND, NOT_FOUND]
    gated = cells[cells["gate"]]
    if what == "same_entity":
        return label_pairs(gated, "same_entity"), ["Same", "Different"]
    pairs = [p for m in MODELS for p in label_pairs(gated[gated[f"model_{m}"] == FOUND], f"correct_{m}")]
    return pairs, ["Correct", "Incorrect"]


def agreement_stats(cells: pd.DataFrame, what: str) -> dict:
    """Percent agreement, alpha and AC1 for one of AGREEMENTS."""
    pairs, labels = agreement_pairs(cells, what)
    alpha, ac1 = krippendorff_alpha(pairs), gwet_ac1(pairs, labels)
    return {"Percent": rate(sum(x == y for x, y in pairs), len(pairs)),
            "Alpha": NO_ALPHA if alpha is None else round(alpha, 3) + 0.0,   # + 0.0: no "-0.0"
            "AC1": NO_ALPHA if ac1 is None else round(ac1, 3)}


# --- Output tables ---
def summary_scores(cells: pd.DataFrame) -> pd.DataFrame:
    """All components: what each coder's labels say about the models."""
    rows = []
    for title, model in SCORES:
        counts = {c: score_counts(cells, c, model) for c in CODERS}
        total, denom = sum(n for n, _ in counts.values()), sum(d for _, d in counts.values())
        rows.append({SCORES_HEADING: title, **{c.capitalize(): rate(*counts[c]) for c in CODERS},
                     "Average": f"{pct(total, denom):.1f}%"})
    return pd.DataFrame(rows)


def summary_agreement(cells: pd.DataFrame) -> pd.DataFrame:
    """All components: how often the two coders chose the same label."""
    return pd.DataFrame([{AGREEMENT_HEADING: title, **agreement_stats(cells, what)} for title, what in AGREEMENTS])


def scores_by_component(cells: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame([
        {"Component": name, **{f"{title}: {c.capitalize()}": rate(*score_counts(d, c, model))
                               for title, model in SCORES for c in CODERS}}
        for name, d in by_component(cells)])


def agreement_by_component(cells: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame([
        {"Component": name, **{f"{title}: {stat}": value for title, what in AGREEMENTS
                               for stat, value in agreement_stats(d, what).items()}}
        for name, d in by_component(cells)])


def llm_vs_human(cells: pd.DataFrame, coder: str) -> pd.DataFrame:
    """Each model's present / not present call against one coder's, over all cells."""
    rows = []
    for name, d in by_component(cells):
        row = {f"Compared with {coder.capitalize()}": name}
        human = d[f"{coder}_presence"] == FOUND
        for m in MODELS:
            model = d[f"model_{m}"] == FOUND
            both = int((model & human).sum())
            row[f"{MODEL_NAMES[m]}: precision"] = rate(both, int(model.sum()))
            row[f"{MODEL_NAMES[m]}: recall"] = rate(both, int(human.sum()))
        rows.append(row)
    return pd.DataFrame(rows)


def differences(cells: pd.DataFrame) -> pd.DataFrame:
    """Every cell where the coders gave a different presence, same_entity or correct_<model> label."""
    rows = []
    for _, r in cells.iterrows():
        for field in ["presence", "same_entity", *(f"correct_{m}" for m in MODELS)]:
            if r[f"{A}_{field}"] != r[f"{B}_{field}"]:
                rows.append({"paper_id": r["paper_id"], "scenario_id": r["scenario_id"],
                             "component": r["component"], "label": field,
                             A: r[f"{A}_{field}"], B: r[f"{B}_{field}"],
                             f"{A}_extraction": r[f"{A}_extraction"], f"{B}_extraction": r[f"{B}_extraction"],
                             "scenario_text": r["scenario_text"]})
    return pd.DataFrame(rows, columns=["paper_id", "scenario_id", "component", "label", A, B,
                                       f"{A}_extraction", f"{B}_extraction", "scenario_text"])


def notes(cells: pd.DataFrame) -> pd.DataFrame:
    gated = cells[cells["gate"]]
    knowledge = int((gated["component"] == "knowledge").sum())
    return pd.DataFrame([
        ("Data", f"{len(cells) // len(COMPONENTS)} scenarios x {len(COMPONENTS)} components = {len(cells)} cells. "
                 f"Sheets: {', '.join(CODERS.values())}"),
        ("Checked cells", f"{len(gated)}: at least {MIN_PRESENT} of {len(MODELS)} models tagged the component Clear "
                          "or Ambiguous. The coders skipped Same / Correct for the other cells"),
        ("Models' scores", "Same / checked cells; Correct / checked cells where that model found the component. "
                           "N/A counts as not Same / not Correct"),
        ("Present or not", f"Coder: coder_extraction is anything except '{NOT_SPECIFIED}'. Model: tag is Clear or "
                           "Ambiguous. Uses all cells"),
        ("Agreement on Same and Correct", "Checked cells without N/A: the rules force N/A for both coders, so "
                                          "counting them would raise the agreement"),
        ("Alpha", "Krippendorff's alpha (nominal). Very low when nearly all labels are the same, even if the coders "
                  f"almost always agree. '{NO_ALPHA}' = not computable, only one label was used"),
        ("AC1", "Gwet's AC1: also corrects for chance, but stays stable when nearly all labels are the same"),
        ("Precision / recall", "The coder is taken as the truth. Precision: of what the model found, how much the "
                               "coder also found. Recall: of what the coder found, how much the model also found"),
        ("Warning: not blind", "Both coders saw the models' answers while coding. This can raise the agreement "
                               "between the coders and with the models"),
        ("Warning: Kimi K2.5", "Its answers were already reviewed by humans in phase 1; GLM-5.3 and DeepSeek V4.1 "
                               "are raw model output"),
        ("Warning: knowledge", f"Only {knowledge} checked cells, so one label moves its scores a lot"),
        ("Differences", "Listed only. The coders' labels are used as they are, without a consensus step"),
    ], columns=["Item", "Meaning"])


def write_sheet(writer, name: str, *tables: pd.DataFrame) -> None:
    """Tables below each other, with bold headers and totals, readable widths and wrapped text."""
    start = 0
    for table in tables:
        table.to_excel(writer, sheet_name=name, index=False, startrow=start)
        ws = writer.sheets[name]
        for row in ws.iter_rows(min_row=start + 1, max_row=start + 1 + len(table)):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top", horizontal="left")
                cell.font = Font(bold=cell.row == start + 1 or row[0].value == ALL)
        start += len(table) + 3
    for i in range(1, ws.max_column + 1):   # width from the values; long headers wrap
        longest = max(len(str(v)) for t in tables if i <= t.shape[1] for v in t.iloc[:, i - 1])
        ws.column_dimensions[get_column_letter(i)].width = min(max(longest + 3, 14), 60)
    if len(tables) == 1:
        ws.freeze_panes = "A2"


# --- Image: same style as 07_task_2c_tag_agreement.png ---
def save_image(cells: pd.DataFrame, path: str) -> None:
    """Three white cards (scores, agreement, agreement per component) and the notes below them."""
    per_component = pd.DataFrame([
        {"Component found or not, per component": name if name == ALL else pretty(name),
         **agreement_stats(d, "presence")} for name, d in by_component(cells)])
    tables = [summary_scores(cells), summary_agreement(cells), per_component]
    n_scen = len(cells) // len(COMPONENTS)
    lines = [f"{n_scen} scenarios × {len(COMPONENTS)} components, {len(CODERS)} coders, {len(MODELS)} models.  "
             f"Alpha = Krippendorff's alpha, AC1 = Gwet's AC1.  {NO_ALPHA} = not computable (only one label used).",
             "Alpha is very low when nearly all labels are the same, even if the coders almost always agree; "
             "read it together with AC1.",
             "Not blind: both coders saw the models' answers. Kimi K2.5's answers were already reviewed by "
             "humans in phase 1."]

    side, pad, row_h, gap, title_h, line_h = 0.45, 0.32, 0.50, 0.35, 0.95, 0.32   # inches
    first_w, col_w = 5.6, 2.3
    card_w = 2 * pad + first_w + 3 * col_w
    heights = [2 * pad + (len(t) + 1) * row_h for t in tables]
    width = 2 * side + card_w
    height = title_h + sum(heights) + gap * len(tables) + line_h * len(lines) + side

    with plt.rc_context({"font.family": FONT, "font.size": 13.5}):
        fig = plt.figure(figsize=(width, height), facecolor=PAGE)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, width)
        ax.set_ylim(height, 0)   # y grows downward
        ax.axis("off")
        ax.text(width / 2, title_h / 2, IMAGE_TITLE, ha="center", va="center", fontsize=17,
                fontweight="semibold", color=INK)
        top, x0 = title_h, side + pad
        x1 = x0 + first_w + 3 * col_w
        for table, card_h in zip(tables, heights):
            ax.add_patch(FancyBboxPatch((side, top), card_w, card_h, boxstyle="round,pad=0,rounding_size=0.20",
                                        facecolor=CARD, edgecolor=CARD_EDGE, linewidth=0.8, zorder=0))
            for i, values in enumerate([tuple(table.columns), *table.itertuples(index=False, name=None)]):
                y = top + pad + (i + 0.5) * row_h
                bold = "semibold" if i == 0 or values[0] == ALL else "normal"
                if i and i % 2 == 0 and values[0] != ALL:
                    ax.add_patch(Rectangle((x0, y - row_h / 2), x1 - x0, row_h, facecolor=STRIPE,
                                           edgecolor="none", zorder=1))
                if i == 0 or values[0] == ALL:   # rule below the header, above the total
                    y_rule = y + row_h / 2 if i == 0 else y - row_h / 2
                    ax.plot([x0, x1], [y_rule, y_rule], color=INK_2, linewidth=1.0, zorder=2)
                ax.text(x0 + 0.1, y, values[0], ha="left", va="center", fontweight=bold, color=INK, zorder=3)
                for j, value in enumerate(values[1:]):
                    text = f"{value:.3f}" if isinstance(value, float) else str(value)
                    ax.text(x0 + first_w + (j + 0.5) * col_w, y, text, ha="center", va="center",
                            fontweight=bold, color=INK, zorder=3)
            top += card_h + gap
        for k, line in enumerate(lines):
            ax.text(side + 0.1, top + k * line_h, line, ha="left", va="center", fontsize=11.5, color=INK_2)
        fig.savefig(path, dpi=200, facecolor=PAGE)
        plt.close(fig)


def main() -> None:
    sheets = {coder: read_sheet(coder) for coder in CODERS}
    sheets[B] = check_same_input(sheets[A], sheets[B])
    cells = build_cells(sheets)
    scores, agreement = summary_scores(cells), summary_agreement(cells)

    os.makedirs(os.path.dirname(OUTPUT_PATH) or ".", exist_ok=True)
    with pd.ExcelWriter(OUTPUT_PATH, engine="openpyxl") as writer:
        write_sheet(writer, "summary", scores, agreement)
        write_sheet(writer, "by_component", scores_by_component(cells), agreement_by_component(cells))
        write_sheet(writer, "llm_vs_human", *(llm_vs_human(cells, c) for c in CODERS))
        write_sheet(writer, "differences", differences(cells))
        write_sheet(writer, "notes", notes(cells))
    save_image(cells, IMAGE_PATH)

    print(f"\n{len(sheets[A])} scenarios, all components\n")
    print(scores.to_string(index=False) + "\n\n" + agreement.to_string(index=False))
    print(f"\nSaved: {OUTPUT_PATH}\nSaved: {IMAGE_PATH}")


if __name__ == "__main__":
    main()
