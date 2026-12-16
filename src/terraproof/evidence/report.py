"""Evidence report: a deterministic JSON document and Markdown renderings in English and Arabic."""

from __future__ import annotations

import json

from terraproof import __version__
from terraproof._common import jsonable, sha256_and_size
from terraproof.checks.base import CheckResult
from terraproof.evidence.grade import ADVISORY, CHECKS_PASSED, DECISION, REVIEW, grade_for

SCHEMA_VERSION = "terraproof.evidence/0.2"
LIMITATION_EN = (
    "The grade describes the data path and the checks that ran. "
    "It is not a certification of survey, engineering, legal, or safety fitness."
)
LIMITATION_AR = (
    "تصف الدرجة مسار البيانات والفحوصات التي نُفِّذت. "
    "وهي ليست شهادة بملاءمة المسح أو الهندسة أو الأمور القانونية أو السلامة."
)

LABELS = {
    "en": {
        "title": "Terraproof evidence report",
        "grade": "Grade",
        "grades": {DECISION: "Decision-grade", CHECKS_PASSED: "Checks passed (coverage not assessed)",
                   REVIEW: "Review required", ADVISORY: "Advisory only"},
        "statuses": {"pass": "pass", "warn": "warn", "fail": "fail", "not-run": "not-run"},
        "checks": "Checks",
        "inputs": "Inputs",
        "parameters": "Parameters",
        "versions": "Tool versions",
        "plugins": "Custom check plugins",
        "cols_plugins": ("Check", "Source", "Version", "SHA-256"),
        "custom_grade_suffix": " (with custom checks)",
        "limitation": "Limitation",
        "limitation_text": LIMITATION_EN,
        "no_checks": "No checks ran.",
        "none": "none",
        "coverage": "Coverage",
        "assessed": "Assessed against the declared verification contract.",
        "unassessed": ("Not assessed: no verification contract was declared, so passing checks do not show that "
                       "the output is fit for a decision."),
        "not_checked": "Applicable checks that did not run, and what would enable them:",
        "all_ran": "Every applicable catalogue check ran.",
        "next_step": ("Next step: your arguments ran every check of the goal {0}. Declare it with `propose` "
                      "(MCP: `propose_contract`), then check with the contract to make them required."),
        "next_step_mask": ("Next step: a validity mask was declared with nothing to verify it against. Supply its "
                           "QA layer (`qa_path`, `qa_kind`) or its sources (`support_sources`, `support_rule`)."),
        "next_step_underived": ("Next step: no source was given, so these checks read only the output itself; how it "
                                "was derived from its inputs was not checked. Declare it in the project file "
                                "(`verify_project` with `plan=true` describes it), or pass its sources and goal."),
        "unchecked_numbers": "Numbers in {0} that no declared summary checks: {1}.",
        "cols_checks": ("Check", "Status", "Input", "Message"),
        "cols_inputs": ("Role", "Path", "Kind", "SHA-256", "Bytes"),
        "bathymetry_bands": "Bathymetry by reference depth",
        "cols_bathymetry": ("Depth (m)", "Matched / reference", "Coverage", "MAE (m)", "RMSE (m)", "Bias (m)",
                            "Median (m)"),
        "roles": {
            "input": "input",
            "compare-to": "compare-to",
            "reference-input": "reference-input",
            "stac-item": "STAC Item",
            "dem": "dem",
            "index-band": "index source band",
            "stack-layer": "stack layer",
            "vertical-source": "vertical source",
            "support-source": "support source",
            "qa-source": "QA source band",
            "buffer-source": "buffer source",
            "categorical-source": "class source",
            "summary-source": "summary source",
            "summary-mask": "summary mask",
            "sar-filter-source": "unfiltered SAR source",
            "nir": "NIR source",
            "red": "red source",
            "qa": "qa",
            "accuracy-samples": "accuracy-samples",
            "class-areas": "class-areas",
            "manifest": "manifest",
            "contract": "verification contract",
            "plan": "plan",
            "bathymetry-config": "bathymetry config",
            "bathymetry-reference": "held-out soundings",
            "bathymetry-mask": "prediction mask",
            "bathymetry-training": "training points",
            "bathymetry-repeat": "repeat raster",
            "aoi": "area of interest",
            "mass-source": "mass source",
            "train-split": "training split",
            "test-split": "test split",
            "script": "Python script",
            "plugin-input": "plugin input",
        },
    },
    "ar": {
        "title": "تقرير أدلة Terraproof",
        "grade": "الدرجة",
        "grades": {DECISION: "جاهز للقرار", CHECKS_PASSED: "الفحوصات نجحت (التغطية غير مُقيَّمة)",
                   REVIEW: "يحتاج مراجعة", ADVISORY: "استرشادي فقط"},
        "statuses": {"pass": "ناجح", "warn": "تحذير", "fail": "فشل", "not-run": "لم يُنفَّذ"},
        "checks": "الفحوصات",
        "inputs": "المدخلات",
        "parameters": "المعاملات",
        "versions": "إصدارات الأدوات",
        "plugins": "إضافات الفحوصات المخصصة",
        "cols_plugins": ("الفحص", "المصدر", "الإصدار", "SHA-256"),
        "custom_grade_suffix": " (بفحوصات مخصصة)",
        "limitation": "القيود",
        "limitation_text": LIMITATION_AR,
        "no_checks": "لم يُنفَّذ أي فحص.",
        "none": "لا شيء",
        "coverage": "التغطية",
        "assessed": "قُيِّمت مقابل عقد التحقق المُعلَن.",
        "unassessed": ("غير مُقيَّمة: لم يُعلَن عقد تحقق، لذا نجاح الفحوصات لا يُثبت أن المُخرَج صالح "
                       "لاتخاذ قرار."),
        "not_checked": "فحوصات تنطبق ولم تُنفَّذ، وما يلزم لتشغيلها:",
        "all_ran": "نُفِّذ كل فحص منطبق من الكتالوج.",
        "next_step": ("الخطوة التالية: وسائطك شغّلت كل فحوصات الهدف {0}. أعلِنه بـ `propose` "
                      "(في MCP: `propose_contract`)، ثم افحص بالعقد لتصبح هذه الفحوصات مطلوبة."),
        "next_step_mask": ("الخطوة التالية: أُعلن قناع صلاحية بلا ما يُتحقق منه به. قدّم طبقة ضبط الجودة "
                           "(`qa_path`، `qa_kind`) أو مصادره (`support_sources`، `support_rule`)."),
        "next_step_underived": ("الخطوة التالية: لم يُقدَّم أي مصدر، فقرأت الفحوصات المُخرَج وحده ولم تتحقق من "
                                "اشتقاقه من مدخلاته. أعلِنه في ملف المشروع (`verify_project` مع `plan=true` يصف "
                                "شكله)، أو قدّم مصادره وهدفه."),
        "unchecked_numbers": "أرقام في {0} لا يفحصها أي ملخص مُعلَن: {1}.",
        "cols_checks": ("الفحص", "الحالة", "المدخل", "الرسالة"),
        "cols_inputs": ("الدور", "المسار", "النوع", "SHA-256", "الحجم (بايت)"),
        "bathymetry_bands": "نتائج الأعماق حسب العمق المرجعي",
        "cols_bathymetry": ("العمق (م)", "المطابق / المرجع", "التغطية", "متوسط الخطأ المطلق (م)", "RMSE (م)", "الانحياز (م)",
                            "الخطأ الوسيط (م)"),
        "roles": {
            "input": "مدخل",
            "compare-to": "مرجع المقارنة",
            "reference-input": "مدخل مرجعي",
            "stac-item": "عنصر STAC",
            "dem": "نموذج الارتفاع الرقمي",
            "index-band": "نطاق مصدر للمؤشر",
            "stack-layer": "طبقة من السلسلة",
            "vertical-source": "مصدر رأسي",
            "support-source": "مصدر نطاق البيانات الصالحة",
            "qa-source": "النطاق المصدر لضبط الجودة",
            "buffer-source": "مصدر النطاق العازل",
            "categorical-source": "مصدر الفئات",
            "summary-source": "مصدر الملخص",
            "summary-mask": "قناع الملخص",
            "sar-filter-source": "مصدر الرادار قبل الترشيح",
            "nir": "مصدر الأشعة تحت الحمراء القريبة",
            "red": "مصدر الحزمة الحمراء",
            "qa": "ضبط الجودة",
            "accuracy-samples": "عينات الدقة",
            "class-areas": "مساحات الفئات",
            "manifest": "بيان المنشأ",
            "contract": "عقد التحقق",
            "plan": "خطة",
            "bathymetry-config": "إعدادات فحص الأعماق",
            "bathymetry-reference": "نقاط قياس الاختبار",
            "bathymetry-mask": "قناع التقدير",
            "bathymetry-training": "نقاط التدريب",
            "bathymetry-repeat": "راستر التشغيل المكرر",
            "aoi": "منطقة الاهتمام",
            "mass-source": "مصدر الكمية الكلية",
            "train-split": "بيانات التدريب",
            "test-split": "بيانات الاختبار",
            "script": "سكريبت بايثون",
            "plugin-input": "مدخل إضافة",
        },
    },
}


def tool_versions() -> dict:
    import numpy
    import pyogrio
    import pyproj
    import rasterio
    import shapely

    return {
        "terraproof": __version__,
        "pyproj": pyproj.__version__,
        "shapely": shapely.__version__,
        "numpy": numpy.__version__,
        "pyogrio": pyogrio.__version__,
        "rasterio": rasterio.__version__,
        "gdal": rasterio.__gdal_version__,
    }


def input_record(path: str, role: str, kind: str) -> dict:
    digest, size = sha256_and_size(path)
    return {"path": path, "role": role, "kind": kind, "sha256": digest, "bytes": size}


def build_report(
    *,
    inputs: list[dict],
    results: list[CheckResult],
    parameters: dict,
    contract: dict | str | None = None,
) -> dict:
    """Assemble the report. It holds no timestamps, so identical inputs give identical JSON.

    `grade` is the grade to act on: the contract's grade when one is declared, otherwise the grade the
    checks support on their own, which is never decision-grade. `coverage` says whether coverage was
    assessed and lists the applicable checks that did not run."""
    ordered = sorted(results, key=lambda result: (result.id, result.message))
    report = {
        "schema_version": SCHEMA_VERSION,
        "grade": grade_for(results),
        "checks": [result.to_dict() for result in ordered],
        "inputs": sorted(inputs, key=lambda record: (record["role"], record["path"])),
        "parameters": parameters,
        "tool_versions": tool_versions(),
        "limitation": LIMITATION_EN,
    }
    if contract is not None:
        from terraproof.evidence.contract import coverage, diagnostics, load_contract
        from pathlib import Path
        from terraproof.evidence.bundle import capture_companions
        normalized, record = load_contract(contract, with_record=True)
        if record:
            report['inputs'].append(record)
            report['inputs'].sort(key=lambda r: (r['role'], r['path']))
        report['companions'] = capture_companions(report, Path.cwd())
        report["verification"] = coverage(report, normalized)
        report["diagnostics"] = diagnostics(report)
        report["grade"] = report["verification"]["grade"]
    from terraproof.checks.registry import is_builtin_check, plugin_provenance
    custom_ids = {r.id for r in ordered if not is_builtin_check(r.id)}
    if "verification" in report:
        custom_ids.update(report["verification"].get("custom_checks") or ())
    if custom_ids:
        report["custom_checks_used"] = True
        report["plugins"] = plugin_provenance(custom_ids)
    report["coverage"] = coverage_summary(report)
    step = next_step(report)
    if step:
        report["next_step"] = step
    return report


def grade_display(report: dict, lang: str = "en") -> str:
    """Human-readable grade label, explicitly qualified whenever custom plugin checks participated."""
    labels = LABELS[lang]
    base = labels["grades"][report["grade"]]
    if report.get("custom_checks_used"):
        return base + labels["custom_grade_suffix"]
    return base


def next_step(report: dict) -> dict | None:
    """Without a contract: the goal profiles whose every check the caller's own arguments ran, and the
    `propose_contract` call that would make them required. Advisory; it never changes the grade and
    reads only the caller's arguments, never task text."""
    if "verification" in report or "plan" in report["parameters"]:
        return None
    from terraproof.evidence.contract import profiles, recheck_arguments, supplied_arguments
    from terraproof.evidence.propose import command_flags
    ran = {check["id"] for check in report["checks"]}
    enabled = sorted(name for name, entry in profiles().items() if set(entry["checks"]) <= ran)
    missing = {}
    if (report["parameters"].get("output_form") == "validity-mask"
            and not {"rs.cloud_mask_applied", "raster.nodata_support"} & ran):
        # A declared mask with nothing to verify it against: name what each mask goal needs, never which file.
        missing = {"qa-masked": ["qa_path", "qa_kind"], "nodata-support": ["support_sources", "support_rule"]}
    if not enabled and not missing:
        # Nothing a source enables ran: say so, so that passing form checks are not read as a verified derivation.
        from terraproof.checks.registry import check_catalog
        catalog = check_catalog()
        if any(catalog.get(check, {}).get("enabled_by") for check in ran):
            return None
        return {"profiles": [], "derivation_checked": False,
                "why": "No source was given, so these checks read only the output itself; how it was derived "
                       "was not checked. Declare it in the project file (verify_project with plan=true "
                       "describes it), or pass its sources and goal."}
    outputs = [record["path"] for record in report["inputs"] if record["role"] == "input"]
    given = supplied_arguments(report["parameters"])
    arguments = {key: value for key, value in recheck_arguments({"paths": outputs, "parameters": given}).items()
                 if key != "paths"}
    if not enabled:
        return {"profiles": [], "missing": missing,
                "why": "A validity mask was declared, but nothing to verify it against was given. Supply its QA "
                       "layer (qa-masked) or the sources whose valid cells it should follow (nodata-support)."}
    return {"profiles": enabled, **({"missing": missing} if missing else {}),
            "why": "These checks ran from your arguments but are not required, so the grade cannot be "
                   "decision-grade. Declare the goal to make them required.",
            "propose_contract": {"paths": outputs, "profiles": enabled, "arguments": arguments},
            "command": ["python", "-m", "terraproof", "propose", *outputs,
                        *[part for name in enabled for part in ("--profile", name)], *command_flags(arguments)]}


def coverage_summary(report: dict) -> dict:
    """Whether coverage was assessed, and the catalogue checks that apply to the checked inputs but did not run."""
    from terraproof.checks.registry import check_catalog
    catalog = check_catalog()
    kinds = {record["kind"] for record in report["inputs"] if record["role"] == "input"}
    ran = {check["id"] for check in report["checks"]}
    if "plan" in report["parameters"]:  # a plan preflight has no output whose coverage it could assess
        return {"assessed": False, "not_checked": []}
    not_checked = [{"check": check_id, "description": entry["description"], "enabled_by": entry["enabled_by"]}
                   for check_id, entry in sorted(catalog.items())
                   if entry.get("enabled_by") and kinds & set(entry["applies_to"]) and check_id not in ran]
    # Report numbers no declared summary covers: listed so a grade is never read as covering them.
    unchecked = {}
    for check in report["checks"]:
        if check["id"] == "report.summary_value" and check["evidence"].get("undeclared_numbers"):
            unchecked[check["evidence"]["output"]] = check["evidence"]["undeclared_numbers"]
    return {"assessed": "verification" in report, "not_checked": not_checked,
            **({"unchecked_numbers": [{"path": path, "keys": keys} for path, keys in sorted(unchecked.items())]}
               if unchecked else {})}


def report_exit_code(report: dict) -> int:
    from terraproof.evidence.grade import EXIT_CODES
    return EXIT_CODES[report["grade"]]


def to_json(report: dict) -> str:
    return json.dumps(jsonable(report), sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _code(text: object) -> str:
    return f"`{text}`"


def _param_value(value: object, labels: dict) -> str:
    if value is None:
        return labels["none"]
    if isinstance(value, bool):
        return "true" if value else "false"
    return _code(value)


# Arabic summaries of check outcomes, by check id and status, for the Arabic Markdown and HTML reports. Each
# summary says what the status establishes for that check in general; the numbers of a particular run follow it
# (see _arabic_details), and the English message with every detail stays in the JSON report. A check or status
# without a summary keeps its English message.
AR_CHECK_SUMMARIES: dict[str, dict[str, str]] = {
    "crs.defined": {
        "pass": "نظام الإحداثيات (CRS) معرّف للمدخل.",
        "fail": "لا يوجد نظام إحداثيات (CRS) معرّف للمدخل.",
    },
    "crs.consistent": {
        "pass": "جميع المدخلات تشترك في نظام إحداثيات واحد.",
        "fail": "أنظمة الإحداثيات تختلف بين المدخلات؛ أعد الإسقاط إلى نظام واحد قبل الدمج.",
        "not-run": "تعذّرت مقارنة أنظمة الإحداثيات لأن بعض المدخلات بلا CRS.",
    },
    "crs.metric_operation": {
        "pass": "نظام الإحداثيات المسقط بوحدات المتر أو القدم مناسب للعملية المترية.",
        "fail": "نظام الإحداثيات غير مناسب للقياس المتري (جغرافي بالدرجات، أو مركزي أرضي، أو Web Mercator المشوَّه).",
        "warn": "تعذّر تأكيد أن وحدات نظام الإحداثيات مترية أو بالقدم؛ راجعها قبل العملية.",
        "not-run": "تعذّر تقييم ملاءمة نظام الإحداثيات للعملية المترية.",
    },
    "crs.area_of_use": {
        "pass": "حدود البيانات تقع داخل نطاق صلاحية نظام الإحداثيات المعلن.",
        "warn": "حدود البيانات تمتد خارج نطاق صلاحية نظام الإحداثيات، حيث دقته غير معرّفة.",
        "fail": "حدود البيانات خارج نطاق نظام الإحداثيات أو منطقة الاهتمام، أو عند Null Island (0,0)، أو ليست درجات صالحة.",
        "not-run": "تعذّر فحص نطاق صلاحية نظام الإحداثيات.",
    },
    "geometry.valid": {
        "pass": "جميع الأشكال الهندسية صالحة.",
        "fail": "توجد أشكال هندسية غير صالحة (تقاطع ذاتي أو حلقات مكسورة).",
    },
    "geometry.non_empty": {
        "pass": "لا توجد أشكال هندسية فارغة أو مفقودة.",
        "warn": "توجد أشكال هندسية فارغة أو مفقودة (null/empty).",
    },
    "geometry.type_consistent": {
        "pass": "الطبقة تحتوي عائلة هندسية واحدة.",
        "warn": "الطبقة تخلط بين عائلات هندسية مختلفة.",
    },
    "geometry.winding": {
        "pass": "اتجاه حلقات المضلعات يتبع قاعدة اليد اليمنى في RFC 7946.",
        "warn": "حلقات بعض المضلعات تخالف قاعدة اليد اليمنى في GeoJSON (RFC 7946).",
    },
    "geometry.duplicates": {
        "pass": "لا توجد أشكال هندسية متطابقة طوبولوجياً في الطبقة.",
        "fail": "توجد أزواج أشكال هندسية متطابقة طوبولوجياً (مكررة).",
        "not-run": "تعذّرت قراءة الأشكال الهندسية لفحص التكرار.",
    },
    "geometry.overlaps": {
        "pass": "لا تتشارك أي مضلعات في مساحة موجبة.",
        "fail": "توجد مضلعات تتداخل في مساحة موجبة.",
        "not-run": "تعذّرت قراءة الأشكال الهندسية لفحص التداخل.",
    },
    "scope.record_count": {
        "pass": "عدد السجلات في المخرج يطابق المرجع.",
        "warn": "عدد السجلات في المخرج يختلف عن المرجع.",
        "not-run": "تعذّرت مقارنة عدد السجلات.",
    },
    "raster.nodata_declared": {
        "pass": "قيمة عدم البيانات (nodata) معرّفة.",
        "warn": "قيمة عدم البيانات (nodata) غير معرّفة.",
        "fail": "قيمة عدم البيانات (nodata) غير معرّفة، والنطاق يحمل قيمة تعبئة (fill) معروفة بعيدة عن بقية قيمه، فتُحسب "
                "كبيانات؛ عرّفها كقيمة nodata أو احجبها قبل حساب الإحصاءات.",
    },
    "raster.cog_layout": {
        "pass": "تخطيط GeoTIFF اجتاز الفحص التخطيطي (وليس تحققاً كاملاً من COG).",
        "warn": "ملاحظات على تخطيط GeoTIFF (التبليط أو النظرات العامة أو ضغط JPEG الفاقد).",
    },
    "raster.grid_alignment": {
        "pass": "الشبكات متطابقة في نظام الإحداثيات وحجم البكسل ونقطة الأصل.",
        "fail": "الشبكات غير محاذية (نظام الإحداثيات أو حجم البكسل أو نقطة الأصل).",
    },
    "raster.resampling": {
        "pass": "طريقة إعادة التشكيل مناسبة للبيانات الفئوية.",
        "fail": "طريقة إعادة التشكيل تمزج رموز الفئات؛ استخدم nearest أو mode.",
        "not-run": "تعذّر تقييم طريقة إعادة التشكيل.",
    },
    "raster.source_identity": {
        "pass": "القيم الصالحة وأقنعة الصلاحية وبيانات الشبكة تطابق المصدر.",
        "fail": "القيم الصالحة أو أقنعة الصلاحية أو بيانات الشبكة تختلف عن المصدر.",
        "not-run": "تعذّر التحقق من مطابقة الراستر للمصدر.",
    },
    "raster.mass_conservation": {
        "pass": "الكمية الكلية (عدد أو كتلة) محفوظة ضمن هامش السماح بعد النقل إلى الشبكة الجديدة.",
        "fail": "الكمية الكلية غير محفوظة: إعادة تشكيل غير محافظة (مثل bilinear أو nearest) خلقت كمية أو فقدتها.",
        "not-run": "تعذّرت مقارنة الكمية الكلية بين المصدر والمخرج.",
    },
    "rs.reflectance_range": {
        "pass": "قيم الانعكاس في العيّنة ضمن نطاق معقول (فحص معقولية بالعيّنة).",
        "fail": "قيم الانعكاس في العيّنة خارج النطاق المعقول أو غير منتهية.",
        "not-run": "لا توجد قيم صالحة كافية لتقييم نطاق الانعكاس.",
    },
    "rs.index_range": {
        "pass": "قيم المؤشر في العيّنة ضمن [-1, 1] (فحص معقولية بالعيّنة).",
        "fail": "قيم المؤشر في العيّنة خارج [-1, 1] أو غير منتهية.",
        "not-run": "لا توجد قيم صالحة كافية لتقييم نطاق المؤشر.",
    },
    "rs.scale_applied_once": {
        "pass": "قيم المخرج تطابق فك ترميز المعايرة (scale/offset) مرة واحدة.",
        "fail": "قيم المخرج لا تطابق فك ترميز المعايرة مرة واحدة (لم يُطبَّق، أو طُبِّق مرتين، أو بمعايرة أخرى).",
        "not-run": "تعذّر التحقق من تطبيق المعايرة مقابل المدخل الخام.",
    },
    "rs.cloud_mask_applied": {
        "pass": "البكسلات التي تستبعدها طبقة ضبط الجودة محجوبة في المخرج.",
        "fail": "المخرج لا يطابق قناع ضبط الجودة المعلن.",
        "not-run": "تعذّر التحقق من قناع ضبط الجودة.",
    },
    "rs.temporal_scope": {
        "pass": "جميع عناصر STAC ضمن النطاق الزمني المعلن.",
        "fail": "بعض عناصر STAC خارج النطاق الزمني المعلن.",
        "not-run": "تعذّر تقييم النطاق الزمني.",
    },
    "rs.baseline_consistency": {
        "pass": "جميع مشاهد Sentinel-2 لها نفس الـ offset المخزَّن لقيم الانعكاس (BOA).",
        "fail": "المشاهد لا تتفق في الـ offset المخزَّن لقيم الانعكاس، أو لا تحقق قاعدة Baseline المعلنة: offset مخزَّن 0 "
                "(قبل Baseline 04.00، أو أزاله الكتالوج) أو -0.1 (Baseline 04.00 أو بعده)؛ طبّق offset كل مشهد قبل الدمج أو الطرح.",
        "not-run": "تعذّر تأكيد اتساق Processing Baseline لغياب البيانات الوصفية.",
    },
    "rs.index_formula": {
        "pass": "كل خلايا المؤشر ودعمها الصالح تطابق المعادلة المعايَرة.",
        "fail": "المؤشر الناتج لا يطابق المعادلة المعايَرة أو يحمل قيماً بلا دعم صالح.",
        "warn": "القيم المقارنة متطابقة، لكن في المخرج حجب إضافي يحتاج مراجعة سياسة ضبط الجودة.",
        "not-run": "تعذّر التحقق من معادلة المؤشر لغياب الحزم أو المعاملات المطلوبة.",
    },
    "terrain.slope_consistent": {
        "pass": "الميل الناتج متسق مع نموذج الارتفاع الرقمي ووحداته.",
        "fail": "الميل الناتج لا يتسق مع نموذج الارتفاع الرقمي (الوحدات الرأسية أو تباعد البكسلات).",
        "warn": "الميل لا يطابق الطريقة المتوقعة ولا خطأً معروفاً؛ راجعه.",
        "not-run": "تعذّرت مقارنة الميل بنموذج الارتفاع.",
    },
    "terrain.slope_formula": {
        "pass": "كل قيم الميل وقناع الحواف تطابق طريقة الفروق المركزية المعلنة.",
        "fail": "قيم الميل أو قناع الحواف تخالف طريقة الفروق المركزية المعلنة.",
        "not-run": "تعذّر التحقق من معادلة الميل.",
    },
    "sar.value_domain": {
        "pass": "قيم الارتداد الراداري ضمن المجال المعلن (dB أو خطي).",
        "fail": "قيم الارتداد الراداري خارج المجال المعلن (احتمال الخلط بين الديسيبل والخطي).",
        "not-run": "تعذّر تقييم مجال قيم الرادار.",
    },
    "sar.geocoded": {
        "pass": "الراستر يحمل نظام إحداثيات وتحويلاً جغرافياً فعلياً.",
        "fail": "الراستر غير مصحح جغرافياً (نقاط تحكم فقط أو تحويل وحدة).",
        "not-run": "تعذّر فحص التصحيح الجغرافي.",
    },
    "sar.orbit_consistency": {
        "pass": "جميع مشاهد الرادار من نفس المدار النسبي واتجاه المسار (صاعد أو هابط).",
        "fail": "مشاهد الرادار تخلط بين مدارات أو اتجاهات مسار مختلفة؛ الطرح بينها يُظهر تغيّر هندسة الرصد كتغيّر سطحي.",
        "not-run": "تعذّر التحقق من مدارات الرادار لغياب بيانات المدار.",
    },
    "geoai.spatial_leakage": {
        "pass": "عينات الاختبار مفصولة مكانياً عن عينات التدريب.",
        "fail": "تسرّب مكاني بين بيانات التدريب والاختبار (تداخل أو مسافة أقل من الحد المعلن).",
        "warn": "عينات الاختبار متداخلة بإحكام مع عينات التدريب (يُرجَّح تقسيم عشوائي لبيانات مترابطة مكانياً).",
        "not-run": "تعذّر فحص التسرّب المكاني.",
    },
    "stac.provenance": {
        "pass": "عنصر STAC يسجّل التاريخ ورمز الإسقاط.",
        "warn": "عنصر STAC ينقصه التاريخ أو رمز الإسقاط.",
    },
    "accuracy.sample_design": {
        "pass": "تصميم عينة الدقة يستوفي الحد الأدنى لكل فئة.",
        "fail": "تصميم عينة الدقة فيه فئات غير ممثَّلة أو غير صالحة.",
        "warn": "بعض الفئات دون الحد الأدنى من العينات، أو تنقص مساحات الفئات.",
        "not-run": "لم تُقدَّم عينات دقة صالحة.",
    },
    "accuracy.estimates": {
        "pass": "حُسبت مصفوفة الالتباس وتقديرات المساحة المعدّلة وفترات الثقة 95%.",
        "not-run": "تعذّر حساب تقديرات المساحة المعدّلة.",
    },
    "provenance.reproducible": {
        "pass": "بيان المنشأ موثَّق وبصمات ملفاته متطابقة.",
        "fail": "فشل التحقق من بيان المنشأ (ملفات متغيرة أو مفقودة أو غير مغطاة).",
        "warn": "تحقق بيان المنشأ مع ملاحظات تحتاج مراجعة.",
    },
    "preflight.metric_crs": {
        "pass": "الخطة تجري العملية المترية في نظام إحداثيات مسقط مناسب.",
        "fail": "الخطة تجري العملية المترية في نظام غير مناسب (جغرافي أو مركزي أرضي أو Web Mercator).",
        "warn": "تعذّر تأكيد وحدات نظام الإحداثيات في الخطة.",
        "not-run": "لم تُقيَّم ملاءمة نظام الإحداثيات في الخطة.",
    },
    "lint.static_analysis": {
        "pass": "الفحص الساكن لسكريبتات بايثون لم يرصد أخطاء جغرافية صامتة.",
        "warn": "الفحص الساكن رصد ملاحظات تحتاج مراجعة في كود بايثون الجغرافي.",
        "fail": "الفحص الساكن رصد أخطاء جغرافية صامتة في كود بايثون.",
    },
    "audit.discovery": {
        "fail": "تعذّرت قراءة ملف اكتشفه التدقيق.",
        "not-run": "ملفات اكتشفها التدقيق تجاوزت الحد الأقصى ولم تُفحص.",
    },
}


# A geodesic measurement does not depend on the storage CRS, so its pass says something else.
AR_GEODESIC_PASS = "نظام الإحداثيات يعرّف إهليلجاً، فهو مناسب للقياس الجيوديسي عليه؛ هذا الفحص لا يتحقق من القيم المقيسة نفسها."
# Several mass sources are summed rather than regridded, so their outcomes say so.
AR_SUMMED_SOURCES = {
    "pass": "مجموع المخرج يساوي مجموع الكميات الكلية للمصادر ضمن هامش السماح.",
    "fail": "مجموع المخرج لا يساوي مجموع الكميات الكلية للمصادر: قد يكون المخرج متوسطها لا مجموعها، أو نقص مصدر أو تكرّر.",
}


def _arabic_details(check: dict) -> list[str]:
    evidence = check.get("evidence") or {}
    details = []
    distortion = evidence.get("distortion")
    if isinstance(distortion, dict):
        details.append(f"Web Mercator: خطأ المسافة نحو {distortion['linear_error_pct']}% والمساحة نحو "
                       f"{distortion['area_error_pct']}% عند خط العرض {distortion['center_latitude']}")
    elif evidence.get("web_mercator"):
        details.append("Web Mercator")
    for key, label in (("invalid_count", "غير صالح"), ("null_count", "مفقود"), ("empty_count", "فارغ"),
                       ("duplicate_pair_count", "أزواج مكررة"), ("overlap_pair_count", "أزواج متداخلة"),
                       ("unmasked_flagged_pixels", "بكسلات مستبعدة غير محجوبة"),
                       ("mismatched_cells", "خلايا غير متطابقة"), ("leaked_test_count", "عينات اختبار متسرّبة"),
                       ("null_island_coordinates", "إحداثيات عند Null Island (0,0)")):
        if evidence.get(key):
            details.append(f"{label}: {evidence[key]}")
    if evidence.get("longitude_overflow_deg") is not None:
        details.append(f"تمتد {evidence['longitude_overflow_deg']} درجة طول خارج نطاق الصلاحية، ضمن هامش "
                       f"{evidence['transverse_mercator_margin_deg']:g} درجات المقبول لإسقاط ميركاتور المستعرض")
    for key, label in (("null_island_suspected", "يُشتبه في Null Island (0,0)"),
                       ("swapped_axes_suspected", "تبديل خط العرض بخط الطول يضعها داخل النطاق"),
                       ("outside_aoi", "لا تلامس منطقة الاهتمام"),
                       ("invalid_geographic_bounds", "حدود خارج مجال الدرجات"),
                       ("interleaved_split_suspected", "تقسيم متداخل")):
        if evidence.get(key):
            details.append(label)
    for fill in evidence.get("undeclared_fill") or []:
        means = "" if fill.get("mean_without") is None or fill.get("mean_with") is None else (
            f"، المتوسط {fill['mean_with']:.6g} معها و{fill['mean_without']:.6g} بدونها")
        details.append(f"النطاق {fill['band']}: القيمة {fill.get('value_text', fill['value'])} في {fill['count']} خلية "
                       f"({fill['share']:.1%}){means}")
    if check["id"] == "raster.mass_conservation" and evidence.get("source_totals"):
        details.append(f"عدد المصادر المجموعة: {len(evidence['source_totals'])}")
    if check["id"] == "raster.mass_conservation" and evidence.get("mass_ratio") is not None:
        details.append(f"نسبة الكمية المحفوظة: {evidence['mass_ratio']}")
    return details


# A GeoTIFF nodata value applies to every band, so a multi-band file is told to mask the fill, as in English.
AR_NODATA_FAIL_MULTI_BAND = (
    "قيمة عدم البيانات (nodata) غير معرّفة، والنطاق يحمل قيمة تعبئة (fill) معروفة بعيدة عن بقية قيمه، فتُحسب كبيانات؛ "
    "احجب هذه الخلايا في النطاق المذكور قبل حساب الإحصاءات. قيمة nodata في GeoTIFF تسري على كل النطاقات، "
    "فلا تعرّفها إلا إذا لم يحملها نطاق آخر كبيانات صالحة."
)


def arabic_message(check: dict) -> str:
    """The Arabic summary of a check outcome with its numbers, or its English message when none is written."""
    summary = AR_CHECK_SUMMARIES.get(check["id"], {}).get(check["status"])
    geodesic = (check.get("evidence") or {}).get("metric_basis") == "geodesic"
    if check["id"] == "crs.metric_operation" and check["status"] == "pass" and geodesic:
        summary = AR_GEODESIC_PASS
    if check["id"] == "raster.mass_conservation" and (check.get("evidence") or {}).get("source_totals"):
        summary = AR_SUMMED_SOURCES.get(check["status"], summary)
    if check["id"] == "raster.nodata_declared" and check["status"] == "fail"             and (check.get("evidence") or {}).get("band_count", 1) > 1:
        summary = AR_NODATA_FAIL_MULTI_BAND
    if check["id"] == "raster.nodata_declared" and (check.get("evidence") or {}).get("nodata_conflict"):
        summary = ("توجد خلايا تعبئة غير محجوبة رغم تعريف قيمة nodata. احجب الخلايا في النطاق المذكور "
                   "مع الحفاظ على قناع nodata الحالي.")
    if summary is None:
        return check["message"]
    details = _arabic_details(check)
    return f"{summary} ({'؛ '.join(details)})" if details else summary


def render_markdown(report: dict, lang: str = "en") -> str:
    if lang not in LABELS:
        raise ValueError(f"unsupported language: {lang!r}")
    labels = LABELS[lang]
    lines = [
        f"# {labels['title']}",
        "",
        f"**{labels['grade']}:** {grade_display(report, lang)}",
        "",
        f"## {labels['checks']}",
        "",
    ]

    if "verification" in report:
        verification = report["verification"]
        title = "Verification contract" if lang == "en" else "عقد التحقق"
        v_grade = labels["grades"][verification["grade"]] + (
            labels["custom_grade_suffix"] if report.get("custom_checks_used") else ""
        )
        lines[4:4] = [f"## {title}", "", f"**{verification['status']}** — "
                       f"{verification['passed']}/{verification['required']}; "
                       f"{v_grade}", "",
                       ("| Path | Required check | Status |" if lang == 'en' else
                        "| المسار | الفحص المطلوب | الحالة |"), "|---|---|---|"] + [
            f"| {_cell(r['path'])} | {_cell(r['check'])} | {_cell(r['status'])} |"
            for r in verification['requirements']] + [""]

    if "coverage" in report:
        coverage = report["coverage"]
        section = [f"## {labels['coverage']}", "", labels["assessed" if coverage["assessed"] else "unassessed"], ""]
        if coverage["not_checked"]:
            section += [labels["not_checked"], ""] + [
                f"- {_code(item['check'])}: " + ", ".join(_code(name) for name in item["enabled_by"])
                for item in coverage["not_checked"]] + [""]
        else:
            section += [labels["all_ran"], ""]
        if report.get("next_step", {}).get("profiles"):
            section += [labels["next_step"].format(", ".join(_code(n) for n in report["next_step"]["profiles"])), ""]
        if report.get("next_step", {}).get("missing"):
            section += [labels["next_step_mask"], ""]
        if report.get("next_step", {}).get("derivation_checked") is False:
            section += [labels["next_step_underived"], ""]
        for item in coverage.get("unchecked_numbers", []):
            section += [labels["unchecked_numbers"].format(_code(item["path"]),
                                                           ", ".join(_code(key) for key in item["keys"])), ""]
        lines[lines.index(f"## {labels['checks']}"):lines.index(f"## {labels['checks']}")] = section

    if report["checks"]:
        lines.append("| " + " | ".join(labels["cols_checks"]) + " |")
        lines.append("|---|---|---|---|")
        for check in report["checks"]:
            evidence = check["evidence"]
            paths = [evidence["input"]] if "input" in evidence else list(evidence.get("inputs", []))
            lines.append(
                "| "
                + " | ".join(
                    [
                        _cell(_code(check["id"])),
                        _cell(labels["statuses"][check["status"]]),
                        _cell(", ".join(_code(path) for path in paths)),
                        _cell(arabic_message(check) if lang == "ar" else check["message"]),
                    ]
                )
                + " |"
            )
    else:
        lines.append(labels["no_checks"])
    lines.append("")

    bands = next((check["evidence"].get("depth_bands") for check in report["checks"]
                  if check["id"] == "bathymetry.coverage"), None)
    if bands:
        lines += [f"## {labels['bathymetry_bands']}", "", "| " + " | ".join(labels["cols_bathymetry"]) + " |",
                  "|---|---|---|---|---|---|---|"]
        for band in bands:
            lower, upper = band["min_m"], band["max_m_exclusive"]
            interval = f"{lower:g}+" if upper is None else f"[{lower:g}, {upper:g})"
            counts = f"{band['matched_cells']} / {band['reference_cells']}"
            coverage = f"{band['coverage']:.1%}" if band["coverage"] is not None else "—"
            errors = [f"{band[key]:.3f}" if band[key] is not None else "—"
                      for key in ("mae_m", "rmse_m", "bias_m", "median_error_m")]
            lines.append("| " + " | ".join([interval, counts, coverage, *errors]) + " |")
        lines.append("")

    lines += [f"## {labels['inputs']}", ""]
    lines.append("| " + " | ".join(labels["cols_inputs"]) + " |")
    lines.append("|---|---|---|---|---|")
    for record in report["inputs"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(labels["roles"][record["role"]]),
                    _cell(_code(record["path"])),
                    _cell(record["kind"]),
                    _cell(_code(record["sha256"])),
                    _cell(record["bytes"]),
                ]
            )
            + " |"
        )
    lines.append("")

    lines += [f"## {labels['parameters']}", ""]
    for key, value in report["parameters"].items():
        lines.append(f"- {_code(key)}: {_param_value(value, labels)}")
    lines.append("")

    if report.get("plugins"):
        lines += [f"## {labels['plugins']}", "", "| " + " | ".join(labels["cols_plugins"]) + " |", "|---|---|---|---|"]
        for entry in report["plugins"]:
            ver = entry.get("version") or entry.get("package") or labels["none"]
            sha = _code(entry["sha256"]) if entry.get("sha256") else labels["none"]
            lines.append(
                "| "
                + " | ".join([
                    _cell(_code(entry["id"])),
                    _cell(_code(entry["source"])),
                    _cell(ver),
                    _cell(sha),
                ])
                + " |"
            )
        lines.append("")

    lines += [f"## {labels['versions']}", ""]
    for key, value in report["tool_versions"].items():
        lines.append(f"- {_code(key)}: {_code(value)}")
    lines.append("")

    lines += [f"## {labels['limitation']}", "", labels["limitation_text"], ""]
    return "\n".join(lines)
