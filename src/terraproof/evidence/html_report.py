"""The evidence report as one self-contained, offline HTML file.

The page loads nothing from the network (no scripts, fonts or styles from elsewhere) and is
deterministic: identical reports give identical bytes. English is left-to-right, Arabic right-to-left.
It shows the grade, the depth of what was checked, the coverage, counts by status, a map of the WGS 84
bounds and leaked test points that checks report, a filterable check table with each check's evidence,
the hashed inputs, tool versions and the limitation. It renders the report; it adds no finding.
"""

from __future__ import annotations

import html
import json
import math
from typing import Any

from terraproof._common import jsonable
from terraproof.evidence.grade import ADVISORY, CHECKS_PASSED, DECISION, REVIEW
from terraproof.evidence.report import LABELS, arabic_message, grade_display

# Checks that compare an output with the declared sources it was derived from.
DERIVATION_CHECK_IDS = frozenset({
    "accuracy.estimates",
    "bathymetry.reference_agreement",
    "geometry.metric_values",
    "raster.categorical_codes",
    "raster.mass_conservation",
    "raster.nodata_support",
    "raster.source_identity",
    "raster.vertical_units",
    "report.summary_value",
    "rs.cloud_mask_applied",
    "rs.index_formula",
    "rs.scale_applied_once",
    "rs.stack_reduction",
    "sar.filter_domain",
    "terrain.slope_consistent",
    "terrain.slope_formula",
})

HTML_LABELS = {
    "en": {
        "subtitle": "Deterministic offline geospatial evidence report",
        "brand_by": "By Geova",
        "depth_label": "Depth",
        "depth_derivation": "Derivation checked against declared sources",
        "depth_surface": "Output-only checks: how the output was derived was not checked",
        "depth_unverified": "Action required: a check failed, did not run, or needs review",
        "kpi_total": "Total checks",
        "kpi_pass": "Passed",
        "kpi_warn": "Warnings",
        "kpi_fail": "Failed",
        "kpi_not_run": "Not run",
        "kpi_files": "Hashed files",
        "map_title": "Spatial Footprint & Error Overlay",
        "map_legend_aou": "CRS Area of Use",
        "map_legend_aoi": "Declared AOI",
        "map_legend_ok": "Dataset Bounds (OK)",
        "map_legend_bad": "Dataset Bounds (Flagged)",
        "map_legend_leak": "Leaked Test Samples",
        "filter_all": "All",
        "evidence_toggle": "Evidence",
        "footer_note": "Generated offline and deterministically by Terraproof. Identical inputs produce identical reports.",
    },
    "ar": {
        "subtitle": "تقرير أدلة جغرافية حتمي يعمل دون اتصال",
        "brand_by": "من Geova",
        "depth_label": "العمق",
        "depth_derivation": "تحقق من الاشتقاق مقابل المصادر المعلنة",
        "depth_surface": "فحوصات على المخرج وحده: لم يُتحقَّق من اشتقاقه",
        "depth_unverified": "يتطلب إجراء: فحص فشل أو لم يُنفَّذ أو يحتاج مراجعة",
        "kpi_total": "إجمالي الفحوصات",
        "kpi_pass": "ناجح",
        "kpi_warn": "تحذير",
        "kpi_fail": "فشل",
        "kpi_not_run": "لم يُنفَّذ",
        "kpi_files": "ملفات موثّقة",
        "map_title": "معاينة النطاق المكاني ومواقع الملاحظات",
        "map_legend_aou": "نطاق صلاحية نظام الإحداثيات",
        "map_legend_aoi": "منطقة الدراسة (AOI)",
        "map_legend_ok": "حدود البيانات (سليمة)",
        "map_legend_bad": "حدود البيانات (خارج النطاق)",
        "map_legend_leak": "عينات اختبار متسربة مكانياً",
        "filter_all": "الكل",
        "evidence_toggle": "التفاصيل الرقمية",
        "footer_note": "تقرير حتمي ومولّد محلياً بدون إنترنت بواسطة Terraproof. المدخلات المتطابقة تنتج نفس التقرير تماماً.",
    },
}


def _esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _verification_depth(report: dict) -> str:
    """unverified unless the grade is checks-passed or decision-grade; then derivation when a check comparing the
    output with its declared sources passed, otherwise surface."""
    checks = report.get("checks", [])
    if not checks or report.get("grade") not in (DECISION, CHECKS_PASSED):
        return "unverified"
    if any(c["id"] in DERIVATION_CHECK_IDS and c["status"] == "pass" for c in checks):
        return "derivation"
    return "surface"


def _coverage_html(report: dict, labels: dict) -> str:
    coverage = report.get("coverage")
    if not coverage:
        return ""
    parts = [f'<p>{_esc(labels["assessed" if coverage["assessed"] else "unassessed"])}</p>']
    if "verification" in report:
        verification = report["verification"]
        parts.append(f'<p><strong>{_esc(verification["status"])}</strong>: '
                     f'{verification["passed"]}/{verification["required"]}</p>')
    if coverage["not_checked"]:
        items = "".join(f'<li><code>{_esc(item["check"])}</code>: '
                        + ", ".join(f"<code>{_esc(name)}</code>" for name in item["enabled_by"]) + "</li>"
                        for item in coverage["not_checked"])
        parts.append(f'<p>{_esc(labels["not_checked"])}</p><ul>{items}</ul>')
    else:
        parts.append(f'<p>{_esc(labels["all_ran"])}</p>')
    if report.get("next_step", {}).get("derivation_checked") is False:
        parts.append(f'<p>{_esc(labels["next_step_underived"])}</p>')
    return f'<section class="card"><h2>{_esc(labels["coverage"])}</h2>{"".join(parts)}</section>'


def _extract_spatial_layers(checks: list[dict]) -> dict[str, Any]:
    boxes: list[dict[str, Any]] = []
    aou_boxes: list[dict[str, Any]] = []
    aoi_boxes: list[dict[str, Any]] = []
    points: list[dict[str, Any]] = []
    for check in checks:
        ev = check.get("evidence") or {}
        cid = check["id"]
        status = check["status"]
        wgs = ev.get("wgs84_bounds")
        if isinstance(wgs, list) and len(wgs) == 4 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in wgs):
            boxes.append({"bounds": wgs, "status": status, "label": f"{cid}: {ev.get('input', '')}"})
        aou = ev.get("crs_area_of_use")
        if isinstance(aou, dict) and all(isinstance(aou.get(k), (int, float)) for k in ("west", "south", "east", "north")):
            if aou["west"] <= aou["east"]:
                aou_boxes.append({
                    "bounds": [aou["west"], aou["south"], aou["east"], aou["north"]],
                    "label": f"CRS Area of Use: {aou.get('name', '')}",
                })
        aoi = ev.get("aoi_wgs84_bounds")
        if isinstance(aoi, list) and len(aoi) == 4 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in aoi):
            aoi_boxes.append({"bounds": aoi, "label": "Declared AOI"})
        leaked = ev.get("leaked_points_wgs84")
        if isinstance(leaked, list):
            for pt in leaked:
                if isinstance(pt, list) and len(pt) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in pt):
                    points.append({"lon": pt[0], "lat": pt[1], "label": f"{cid}: ({pt[0]}, {pt[1]})"})
    return {"boxes": boxes, "aou_boxes": aou_boxes, "aoi_boxes": aoi_boxes, "points": points}


def _render_svg_map(spatial: dict[str, Any], hlabels: dict[str, str]) -> str:
    boxes = spatial["boxes"]
    aou_boxes = spatial["aou_boxes"]
    aoi_boxes = spatial["aoi_boxes"]
    points = spatial["points"]
    if not (boxes or aou_boxes or aoi_boxes or points):
        return ""

    xs: list[float] = []
    ys: list[float] = []
    for item in boxes + aou_boxes + aoi_boxes:
        b = item["bounds"]
        xs.extend([b[0], b[2]])
        ys.extend([b[1], b[3]])
    for pt in points:
        xs.append(pt["lon"])
        ys.append(pt["lat"])

    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    dx = max(maxx - minx, 0.05)
    dy = max(maxy - miny, 0.05)
    pad_x = dx * 0.12
    pad_y = dy * 0.15
    minx -= pad_x
    maxx += pad_x
    miny -= pad_y
    maxy += pad_y

    W, H = 680.0, 260.0
    M = 36.0
    pw, ph = W - 2 * M, H - 2 * M

    def sx(x: float) -> float:
        return M + ((x - minx) / (maxx - minx)) * pw

    def sy(y: float) -> float:
        return M + ((maxy - y) / (maxy - miny)) * ph

    elems: list[str] = [
        f'<rect x="{M}" y="{M}" width="{pw}" height="{ph}" fill="#0f172a" stroke="#334155" stroke-width="1" rx="6"/>'
    ]
    # Subtle 4x4 graticule
    for i in range(1, 4):
        gx = M + pw * i / 4.0
        gy = M + ph * i / 4.0
        elems.append(f'<line x1="{gx:.1f}" y1="{M}" x2="{gx:.1f}" y2="{M + ph}" stroke="#1e293b" stroke-width="1"/>')
        elems.append(f'<line x1="{M}" y1="{gy:.1f}" x2="{M + pw}" y2="{gy:.1f}" stroke="#1e293b" stroke-width="1"/>')

    # Axis ticks
    elems.append(f'<text x="{M}" y="{H - 10}" fill="#94a3b8" font-size="11">{minx:.3f}°E</text>')
    elems.append(f'<text x="{W - M}" y="{H - 10}" fill="#94a3b8" font-size="11" text-anchor="end">{maxx:.3f}°E</text>')
    elems.append(f'<text x="{M - 6}" y="{M + 10}" fill="#94a3b8" font-size="11" text-anchor="end">{maxy:.2f}°</text>')
    elems.append(f'<text x="{M - 6}" y="{M + ph}" fill="#94a3b8" font-size="11" text-anchor="end">{miny:.2f}°</text>')

    def _rect(bounds: list[float], fill: str, stroke: str, dash: str, label: str) -> str:
        x1, x2 = sx(bounds[0]), sx(bounds[2])
        y1, y2 = sy(bounds[3]), sy(bounds[1])
        rw = max(x2 - x1, 4.0)
        rh = max(y2 - y1, 4.0)
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        return (
            f'<rect x="{x1:.1f}" y="{y1:.1f}" width="{rw:.1f}" height="{rh:.1f}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="2"{dash_attr}>'
            f'<title>{_esc(label)}</title></rect>'
        )

    for item in aou_boxes:
        elems.append(_rect(item["bounds"], "rgba(16,185,129,0.10)", "#10b981", "6,4", item["label"]))
    for item in aoi_boxes:
        elems.append(_rect(item["bounds"], "rgba(56,189,248,0.12)", "#38bdf8", "4,3", item["label"]))
    for item in boxes:
        bad = item["status"] in ("fail", "warn")
        fill = "rgba(239,68,68,0.22)" if bad else "rgba(59,130,246,0.22)"
        stroke = "#ef4444" if bad else "#60a5fa"
        elems.append(_rect(item["bounds"], fill, stroke, "", item["label"]))
    for pt in points:
        cx, cy = sx(pt["lon"]), sy(pt["lat"])
        elems.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.5" fill="#ef4444" stroke="#ffffff" stroke-width="1.2">'
            f'<title>{_esc(pt["label"])}</title></circle>'
        )

    legend_items = []
    if aou_boxes:
        legend_items.append(f'<span class="leg"><i style="background:#10b981"></i>{_esc(hlabels["map_legend_aou"])}</span>')
    if aoi_boxes:
        legend_items.append(f'<span class="leg"><i style="background:#38bdf8"></i>{_esc(hlabels["map_legend_aoi"])}</span>')
    if any(b["status"] == "pass" for b in boxes):
        legend_items.append(f'<span class="leg"><i style="background:#60a5fa"></i>{_esc(hlabels["map_legend_ok"])}</span>')
    if any(b["status"] != "pass" for b in boxes):
        legend_items.append(f'<span class="leg"><i style="background:#ef4444"></i>{_esc(hlabels["map_legend_bad"])}</span>')
    if points:
        legend_items.append(f'<span class="leg"><i style="background:#ef4444;border-radius:50%"></i>{_esc(hlabels["map_legend_leak"])}</span>')

    svg = f'<svg viewBox="0 0 {int(W)} {int(H)}" class="map-svg" role="img" aria-label="{_esc(hlabels["map_title"])}">' + "".join(elems) + "</svg>"
    return (
        f'<section class="card"><h2>{_esc(hlabels["map_title"])}</h2>'
        f'{svg}<div class="legend">{"".join(legend_items)}</div></section>'
    )


def render_html(report: dict, *, lang: str = "en") -> str:
    """The report as one self-contained HTML page; identical reports give identical bytes."""
    if lang not in LABELS:
        raise ValueError(f"unsupported language: {lang!r}")
    report = jsonable(report)
    labels = LABELS[lang]
    hlabels = HTML_LABELS[lang]
    direction = "rtl" if lang == "ar" else "ltr"
    grade = report["grade"]
    grade_label = grade_display(report, lang)
    grade_class = {DECISION: "grade-decision", CHECKS_PASSED: "grade-decision", REVIEW: "grade-review",
                   ADVISORY: "grade-advisory"}[grade]

    depth = _verification_depth(report)
    depth_text = {
        "derivation": hlabels["depth_derivation"],
        "surface": hlabels["depth_surface"],
        "unverified": hlabels["depth_unverified"],
    }[depth]
    depth_class = {"derivation": "depth-high", "surface": "depth-mid", "unverified": "depth-low"}[depth]

    checks = report.get("checks", [])
    counts = {s: sum(1 for c in checks if c["status"] == s) for s in ("pass", "warn", "fail", "not-run")}
    inputs = report.get("inputs", [])

    spatial_html = _render_svg_map(_extract_spatial_layers(checks), hlabels)

    check_rows: list[str] = []
    for check in checks:
        ev = check.get("evidence") or {}
        if "input" in ev:
            paths = [ev["input"]]
        elif "inputs" in ev:
            paths = list(ev.get("inputs", []))
        elif ev.get("output"):
            paths = [ev["output"]]
        else:
            paths = []
        path_html = ", ".join(f"<code>{_esc(p)}</code>" for p in paths) if paths else "—"
        msg = arabic_message(check) if lang == "ar" else check["message"]
        ev_json = json.dumps(ev, sort_keys=True, indent=2, ensure_ascii=False)
        status = check["status"]
        check_rows.append(
            f'<tr data-status="{_esc(status)}">'
            f'<td><code>{_esc(check["id"])}</code></td>'
            f'<td><span class="badge st-{_esc(status)}">{_esc(labels["statuses"][status])}</span></td>'
            f'<td class="paths">{path_html}</td>'
            f'<td>{_esc(msg)}'
            f'<details class="ev"><summary>{_esc(hlabels["evidence_toggle"])}</summary>'
            f'<pre>{_esc(ev_json)}</pre></details></td>'
            f'</tr>'
        )

    input_rows: list[str] = []
    for rec in inputs:
        role_label = labels["roles"].get(rec["role"], rec["role"])
        input_rows.append(
            f'<tr><td>{_esc(role_label)}</td>'
            f'<td><code>{_esc(rec["path"])}</code></td>'
            f'<td>{_esc(rec["kind"])}</td>'
            f'<td><code class="sha">{_esc(rec["sha256"])}</code></td>'
            f'<td>{_esc(rec["bytes"])}</td></tr>'
        )

    version_pills = "".join(
        f'<span class="ver"><strong>{_esc(k)}</strong> {_esc(v)}</span>'
        for k, v in sorted((report.get("tool_versions") or {}).items())
    )

    plugins_html = ""
    if report.get("plugins"):
        cols_p = labels["cols_plugins"]
        p_rows = "".join(
            f'<tr><td><code>{_esc(p["id"])}</code></td>'
            f'<td><code>{_esc(p["source"])}</code></td>'
            f'<td>{_esc(p.get("version") or p.get("package") or labels["none"])}</td>'
            f'<td><code class="sha">{_esc(p.get("sha256") or labels["none"])}</code></td></tr>'
            for p in report["plugins"]
        )
        plugins_html = (
            f'<section class="card"><h2>{_esc(labels["plugins"])}</h2>'
            f'<table><thead><tr><th>{_esc(cols_p[0])}</th><th>{_esc(cols_p[1])}</th>'
            f'<th>{_esc(cols_p[2])}</th><th>{_esc(cols_p[3])}</th></tr></thead>'
            f'<tbody>{p_rows}</tbody></table></section>'
        )

    cols_c = labels["cols_checks"]
    cols_i = labels["cols_inputs"]

    return f'''<!DOCTYPE html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(labels["title"])} — {_esc(grade_label)}</title>
<style>
:root {{ --bg:#0b1120; --surface:#111827; --card:#162033; --border:#25324a; --text:#e2e8f0; --muted:#94a3b8; --green:#10b981; --amber:#f59e0b; --red:#ef4444; --blue:#38bdf8; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:24px; background:var(--bg); color:var(--text); font-family:system-ui,-apple-system,"Segoe UI","Noto Sans Arabic","Tahoma",sans-serif; line-height:1.55; }}
.wrap {{ max-width:1100px; margin:0 auto; display:flex; flex-direction:column; gap:18px; }}
.hero {{ background:linear-gradient(135deg,#111827,#172554); border:1px solid var(--border); border-radius:14px; padding:22px 26px; display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:16px; }}
.hero h1 {{ margin:0 0 4px; font-size:1.55rem; }}
.hero .sub {{ color:var(--muted); font-size:.95rem; margin:0; }}
.seal {{ text-align:center; padding:12px 20px; border-radius:12px; font-weight:700; font-size:1.1rem; min-width:200px; border:2px solid; }}
.grade-decision {{ background:rgba(16,185,129,.15); color:#34d399; border-color:#10b981; }}
.grade-review {{ background:rgba(245,158,11,.15); color:#fbbf24; border-color:#f59e0b; }}
.grade-advisory {{ background:rgba(239,68,68,.15); color:#f87171; border-color:#ef4444; }}
.depth {{ margin-top:10px; display:inline-block; padding:4px 10px; border-radius:999px; font-size:.82rem; font-weight:600; }}
.depth-high {{ background:rgba(16,185,129,.18); color:#6ee7b7; }}
.depth-mid {{ background:rgba(56,189,248,.18); color:#7dd3fc; }}
.depth-low {{ background:rgba(239,68,68,.18); color:#fca5a5; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:12px; }}
.kpi {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }}
.kpi .num {{ font-size:1.6rem; font-weight:700; }}
.kpi .lbl {{ font-size:.82rem; color:var(--muted); }}
.card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px 20px; overflow-x:auto; }}
.card h2 {{ margin:0 0 12px; font-size:1.15rem; }}
.filters {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px; }}
.filters button {{ background:#0f172a; color:var(--text); border:1px solid var(--border); border-radius:8px; padding:6px 12px; cursor:pointer; font-size:.85rem; }}
.filters button.active {{ background:#1d4ed8; border-color:#3b82f6; color:#fff; }}
table {{ width:100%; border-collapse:collapse; font-size:.9rem; }}
th,td {{ text-align:start; padding:10px 12px; border-bottom:1px solid var(--border); vertical-align:top; }}
th {{ color:var(--muted); font-weight:600; font-size:.82rem; text-transform:uppercase; }}
code {{ font-family:ui-monospace,SFMono-Regular,Consolas,monospace; font-size:.83rem; background:#0f172a; padding:2px 5px; border-radius:4px; word-break:break-all; }}
.sha {{ font-size:.76rem; color:#93c5fd; }}
.badge {{ display:inline-block; padding:2px 9px; border-radius:999px; font-weight:600; font-size:.78rem; white-space:nowrap; }}
.st-pass {{ background:rgba(16,185,129,.18); color:#34d399; }}
.st-warn {{ background:rgba(245,158,11,.18); color:#fbbf24; }}
.st-fail {{ background:rgba(239,68,68,.18); color:#f87171; }}
.st-not-run {{ background:rgba(148,163,184,.2); color:#cbd5e1; }}
details.ev {{ margin-top:6px; }}
details.ev summary {{ cursor:pointer; color:var(--blue); font-size:.8rem; }}
details.ev pre {{ margin:6px 0 0; padding:10px; background:#0b1120; border:1px solid var(--border); border-radius:8px; font-size:.78rem; overflow-x:auto; direction:ltr; text-align:left; }}
.map-svg {{ width:100%; max-height:280px; display:block; }}
.legend {{ display:flex; flex-wrap:wrap; gap:14px; margin-top:10px; font-size:.82rem; color:var(--muted); }}
.leg {{ display:inline-flex; align-items:center; gap:6px; }}
.leg i {{ display:inline-block; width:12px; height:12px; border-radius:2px; }}
.versions {{ display:flex; flex-wrap:wrap; gap:8px; }}
.ver {{ background:#0f172a; border:1px solid var(--border); border-radius:8px; padding:4px 10px; font-size:.82rem; }}
.limitation {{ border-inline-start:4px solid var(--amber); background:rgba(245,158,11,.08); padding:14px 16px; border-radius:8px; font-size:.9rem; }}
footer {{ color:var(--muted); font-size:.8rem; text-align:center; padding-top:4px; }}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <div>
      <h1>{_esc(labels["title"])}</h1>
      <p class="sub">{_esc(hlabels["subtitle"])} · {_esc(hlabels["brand_by"])}</p>
      <span class="depth {depth_class}">{_esc(hlabels["depth_label"])}: {_esc(depth_text)}</span>
    </div>
    <div class="seal {grade_class}">{_esc(labels["grade"])}: {_esc(grade_label)}</div>
  </header>

  <section class="kpis">
    <div class="kpi"><div class="num">{len(checks)}</div><div class="lbl">{_esc(hlabels["kpi_total"])}</div></div>
    <div class="kpi"><div class="num" style="color:var(--green)">{counts["pass"]}</div><div class="lbl">{_esc(hlabels["kpi_pass"])}</div></div>
    <div class="kpi"><div class="num" style="color:var(--amber)">{counts["warn"]}</div><div class="lbl">{_esc(hlabels["kpi_warn"])}</div></div>
    <div class="kpi"><div class="num" style="color:var(--red)">{counts["fail"]}</div><div class="lbl">{_esc(hlabels["kpi_fail"])}</div></div>
    <div class="kpi"><div class="num" style="color:var(--muted)">{counts["not-run"]}</div><div class="lbl">{_esc(hlabels["kpi_not_run"])}</div></div>
    <div class="kpi"><div class="num" style="color:var(--blue)">{len(inputs)}</div><div class="lbl">{_esc(hlabels["kpi_files"])}</div></div>
  </section>

  {_coverage_html(report, labels)}

  {spatial_html}

  <section class="card">
    <h2>{_esc(labels["checks"])}</h2>
    <div class="filters">
      <button class="active" onclick="tpFilter('all',this)">{_esc(hlabels["filter_all"])} ({len(checks)})</button>
      <button onclick="tpFilter('fail',this)">{_esc(labels["statuses"]["fail"])} ({counts["fail"]})</button>
      <button onclick="tpFilter('warn',this)">{_esc(labels["statuses"]["warn"])} ({counts["warn"]})</button>
      <button onclick="tpFilter('not-run',this)">{_esc(labels["statuses"]["not-run"])} ({counts["not-run"]})</button>
      <button onclick="tpFilter('pass',this)">{_esc(labels["statuses"]["pass"])} ({counts["pass"]})</button>
    </div>
    <table id="tp-checks">
      <thead><tr><th>{_esc(cols_c[0])}</th><th>{_esc(cols_c[1])}</th><th>{_esc(cols_c[2])}</th><th>{_esc(cols_c[3])}</th></tr></thead>
      <tbody>{"".join(check_rows) if check_rows else f'<tr><td colspan="4">{_esc(labels["no_checks"])}</td></tr>'}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>{_esc(labels["inputs"])}</h2>
    <table>
      <thead><tr><th>{_esc(cols_i[0])}</th><th>{_esc(cols_i[1])}</th><th>{_esc(cols_i[2])}</th><th>{_esc(cols_i[3])}</th><th>{_esc(cols_i[4])}</th></tr></thead>
      <tbody>{"".join(input_rows)}</tbody>
    </table>
  </section>

  {plugins_html}

  <section class="card">
    <h2>{_esc(labels["versions"])}</h2>
    <div class="versions">{version_pills}</div>
  </section>

  <section class="limitation">
    <strong>{_esc(labels["limitation"])}:</strong> {_esc(labels["limitation_text"])}
  </section>

  <footer>{_esc(hlabels["footer_note"])}</footer>
</div>
<script>
function tpFilter(status, btn) {{
  document.querySelectorAll('.filters button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('#tp-checks tbody tr').forEach(tr => {{
    tr.style.display = (status === 'all' || tr.dataset.status === status) ? '' : 'none';
  }});
}}
</script>
</body>
</html>
'''
