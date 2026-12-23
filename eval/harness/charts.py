"""Deterministic PNG charts rendered with Pillow from the evaluation report."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

FONT_PATH = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
FONT_BOLD_PATH = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
SCALAR_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "currency",
    "subtotal",
    "tax",
    "total",
)
COLORS = {
    "deterministic": (48, 92, 162),
    "hybrid": (224, 132, 36),
    "grid": (220, 224, 230),
    "text": (30, 34, 42),
}


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = FONT_BOLD_PATH if bold else FONT_PATH
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default()


def _bar_chart(
    title: str,
    categories: list[str],
    series: list[tuple[str, list[float], tuple[int, int, int]]],
    out_path: Path,
    *,
    max_value: float = 1.0,
    suffix: str = "",
) -> None:
    width, height = 1100, 520
    left, right, top, bottom = 70, 30, 92, 125
    plot_w = width - left - right
    plot_h = height - top - bottom
    image = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    title_font = _font(22, bold=True)
    label_font = _font(12)
    small_font = _font(11)
    draw.text((left, 20), title, fill=COLORS["text"], font=title_font)

    for tick in range(0, 6):
        value = max_value * tick / 5
        y = top + plot_h - int(plot_h * tick / 5)
        draw.line([(left, y), (width - right, y)], fill=COLORS["grid"], width=1)
        draw.text((left - 56, y - 7), f"{value:.1f}{suffix}", fill=COLORS["text"], font=small_font)

    if not categories:
        categories = ["(none)"]
    group_w = plot_w / max(1, len(categories))
    bar_count = max(1, len(series))
    bar_w = max(8, min(54, int(group_w * 0.72 / bar_count)))
    for ci, category in enumerate(categories):
        group_x = left + ci * group_w + (group_w - bar_w * bar_count) / 2
        for si, (_name, values, color) in enumerate(series):
            value = float(values[ci]) if ci < len(values) and values[ci] is not None else 0.0
            value = max(0.0, min(max_value, value))
            bar_h = max(2, int(plot_h * value / max_value))
            x0 = int(group_x + si * bar_w)
            y0 = top + plot_h - bar_h
            draw.rectangle([x0, y0, x0 + bar_w - 2, top + plot_h], fill=color)
            label = f"{value:.2f}{suffix}"
            box = draw.textbbox((0, 0), label, font=small_font)
            draw.text(
                (x0 + (bar_w - (box[2] - box[0])) / 2, max(26, y0 - 17)),
                label,
                fill=COLORS["text"],
                font=small_font,
            )
        box = draw.textbbox((0, 0), category, font=label_font)
        draw.text(
            (left + ci * group_w + (group_w - (box[2] - box[0])) / 2, top + plot_h + 10),
            category,
            fill=COLORS["text"],
            font=label_font,
        )

    legend_x = left
    legend_y = height - 36
    for name, _values, color in series:
        draw.rectangle([legend_x, legend_y, legend_x + 16, legend_y + 16], fill=color)
        draw.text((legend_x + 22, legend_y - 1), name, fill=COLORS["text"], font=label_font)
        legend_x += 34 + int(draw.textlength(name, font=label_font))

    draw.line([(left, top + plot_h), (width - right, top + plot_h)], fill=COLORS["text"], width=2)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(out_path, format="PNG", optimize=True)


def _macro(values: dict[str, Any], key: str) -> float:
    selected = [
        float(bucket.get(key, 0.0))
        for bucket in (values or {}).values()
        if int(bucket.get("gt_present", 0)) > 0
    ]
    return round(sum(selected) / len(selected), 4) if selected else 0.0


def render_charts(report: dict[str, Any], out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    runs = report.get("runs") or {}
    det = runs.get("deterministic") or {}
    hyb = runs.get("hybrid") or {}
    det_metrics = det.get("metrics") or {}
    hyb_metrics = hyb.get("metrics") or {}
    det_scalar = det_metrics.get("scalar") or {}
    hyb_scalar = hyb_metrics.get("scalar") or {}
    paths: dict[str, str] = {}

    series = [
        (
            "deterministic",
            [float(det_scalar.get(f, {}).get("f1", 0.0)) for f in SCALAR_FIELDS],
            COLORS["deterministic"],
        )
    ]
    if hyb_scalar:
        series.append(
            (
                "hybrid",
                [float(hyb_scalar.get(f, {}).get("f1", 0.0)) for f in SCALAR_FIELDS],
                COLORS["hybrid"],
            )
        )
    field_path = out_dir / "field_f1.png"
    _bar_chart("Scalar field F1 (overall)", list(SCALAR_FIELDS), series, field_path)
    paths["field_f1"] = str(field_path)

    subsets = sorted(
        set(det_metrics.get("by_subset") or {}) | set(hyb_metrics.get("by_subset") or {})
    )
    det_sub = det_metrics.get("by_subset") or {}
    hyb_sub = hyb_metrics.get("by_subset") or {}
    subset_series = [
        (
            "deterministic",
            [_macro((det_sub.get(s) or {}).get("scalars", {}), "exact_accuracy") for s in subsets],
            COLORS["deterministic"],
        )
    ]
    if hyb_sub:
        subset_series.append(
            (
                "hybrid",
                [
                    _macro((hyb_sub.get(s) or {}).get("scalars", {}), "exact_accuracy")
                    for s in subsets
                ],
                COLORS["hybrid"],
            )
        )
    display_names = {
        "confbench": "ConfBench",
        "cord": "CORD-v2",
        "sroie": "SROIE",
        "synth": "InvoiceOCR-Synth",
        "synthetic": "Synthetic suite",
    }
    subset_path = out_dir / "accuracy_by_subset.png"
    _bar_chart(
        "Macro scalar exact accuracy by corpus",
        [display_names.get(name, name) for name in subsets],
        subset_series,
        subset_path,
    )
    paths["accuracy_by_subset"] = str(subset_path)

    det_val = det_metrics.get("validation") or {}
    det_hal = det_metrics.get("hallucination") or {}
    det_inj = det_metrics.get("injection") or {}
    det_rec = det_metrics.get("reconciliation") or {}
    reliability_labels = [
        "Validation detection",
        "False-positive rate",
        "Hallucination",
        "Injection leak",
        "Reconciliation F1",
    ]
    reliability_values = [
        float(det_val.get("detection_rate", 0.0)),
        float(det_val.get("false_positive_rate", 0.0)),
        float(det_hal.get("hallucination_rate", 0.0)),
        float(det_inj.get("leak_rate", 0.0)),
        float(det_rec.get("f1", 0.0)),
    ]
    rel_path = out_dir / "validation_reliability.png"
    _bar_chart(
        "Validation / hallucination / reconciliation (deterministic)",
        reliability_labels,
        [("rate", reliability_values, COLORS["deterministic"])],
        rel_path,
    )
    paths["validation_reliability"] = str(rel_path)

    search = (det.get("search") or {}).get("modes") or {}
    if search:
        modes = ["keyword", "semantic", "hybrid", "hybrid_rerank"]
        labels = [m for m in modes if m in search]
        mrr = [float(search[m].get("mrr", 0.0)) for m in labels]
        ndcg = [float(search[m].get("ndcg@10", 0.0)) for m in labels]
        search_path = out_dir / "search_quality.png"
        _bar_chart(
            "Search quality on synthetic corpus",
            labels,
            [
                ("MRR", mrr, COLORS["deterministic"]),
                ("nDCG@10", ndcg, COLORS["hybrid"]),
            ],
            search_path,
        )
        paths["search_quality"] = str(search_path)
    return paths


__all__ = ["render_charts"]
