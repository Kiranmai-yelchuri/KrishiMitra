import re
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

from app.schemas.phase1 import ReportRequest

_TELUGU_CHAR_RE = re.compile(r"[\u0c00-\u0c7f]")
_FONTS_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_BUNDLED_LATIN_FONT = _FONTS_DIR / "NotoSans-Regular.ttf"
_BUNDLED_TELUGU_FONT = _FONTS_DIR / "NotoSansTelugu-Regular.ttf"
_WINDOWS_GAUTAMI_FONT = Path(r"C:\Windows\Fonts\gautami.ttf")


def _configure_unicode_font(pdf: FPDF) -> tuple[str, bool]:
    """Register Unicode Latin + Telugu fonts when available; return (font_family, unicode_enabled)."""
    if _BUNDLED_LATIN_FONT.exists() and _BUNDLED_TELUGU_FONT.exists():
        pdf.add_font("NotoSans", "", str(_BUNDLED_LATIN_FONT))
        pdf.add_font("NotoSansTelugu", "", str(_BUNDLED_TELUGU_FONT))
        pdf.set_fallback_fonts(["NotoSansTelugu"])
        return "NotoSans", True
    if _WINDOWS_GAUTAMI_FONT.exists():
        pdf.add_font("Gautami", "", str(_WINDOWS_GAUTAMI_FONT))
        return "Gautami", True
    return "Helvetica", False


def _normalize_punctuation(value: str) -> str:
    replacements = {
        "\u2013": "-",
        "\u2014": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u00a0": " ",
    }
    normalized = value
    for src, target in replacements.items():
        normalized = normalized.replace(src, target)
    return normalized


def _prepare_text(value: str, *, unicode_enabled: bool) -> str:
    """Preserve Unicode Telugu characters when a Telugu font is registered; else Latin-1 safe."""
    normalized = _normalize_punctuation(value)
    if unicode_enabled:
        return normalized
    return normalized.encode("latin-1", errors="replace").decode("latin-1")


def _contains_telugu(data: ReportRequest) -> bool:
    fields: list[str] = [
        data.crop,
        data.growth_stage or "",
        data.condition_name or "",
        data.confidence_label or "",
        data.severity or "",
        data.one_line_summary or "",
        *data.visible_symptoms,
        *data.possible_diseases,
        *data.preventive_advice,
        *data.what_we_see,
        *data.immediate_actions,
        *data.prevention_steps,
        *data.sources,
    ]
    if data.treatment_schedule:
        fields.append(data.treatment_schedule.spray_note)
        for opt in data.treatment_schedule.options:
            fields.extend([opt.purpose, opt.recommended_input, opt.duration_and_interval])
    if data.technical_details:
        fields.append(data.technical_details.growth_stage_note)
        fields.extend(data.technical_details.alternative_causes)
        fields.append(data.technical_details.disclaimer)
    return any(_TELUGU_CHAR_RE.search(item) for item in fields if item)


def _write_section_heading(
    pdf: FPDF,
    title: str,
    *,
    font_family: str,
    unicode_enabled: bool,
) -> None:
    pdf.ln(3)
    pdf.set_x(pdf.l_margin)
    heading_style = "" if unicode_enabled else "B"
    pdf.set_font(font_family, heading_style, 13 if unicode_enabled else 12)
    pdf.set_text_color(28, 94, 52)
    pdf.cell(
        0,
        8,
        _prepare_text(title, unicode_enabled=unicode_enabled),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_draw_color(200, 220, 205)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(2)
    pdf.set_text_color(30, 30, 30)
    pdf.set_font(font_family, "", 11)


def _write_bullet_list(
    pdf: FPDF,
    items: list[str],
    empty_message: str,
    *,
    unicode_enabled: bool,
) -> None:
    if not items:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(
            0,
            6,
            _prepare_text(empty_message, unicode_enabled=unicode_enabled),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        return

    for item in items:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(
            0,
            6,
            _prepare_text(f"- {item}", unicode_enabled=unicode_enabled),
            new_x="LMARGIN",
            new_y="NEXT",
        )


def _write_treatment_table(
    pdf: FPDF,
    data: ReportRequest,
    *,
    font_family: str,
    unicode_enabled: bool,
    use_te_labels: bool,
) -> None:
    schedule = data.treatment_schedule
    if not schedule:
        return

    _write_section_heading(
        pdf,
        "చికిత్స మరియు స్ప్రే షెడ్యూల్" if use_te_labels else "Treatment & Spray Schedule",
        font_family=font_family,
        unicode_enabled=unicode_enabled,
    )
    if schedule.spray_note:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(
            0,
            6,
            _prepare_text(schedule.spray_note, unicode_enabled=unicode_enabled),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.ln(1.5)

    if not schedule.options:
        no_opts = (
            "ప్రత్యేక స్ప్రే షెడ్యూల్ సూచించబడలేదు."
            if use_te_labels
            else "No specific spray schedule options recommended."
        )
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(
            0,
            6,
            _prepare_text(no_opts, unicode_enabled=unicode_enabled),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        return

    headers = (
        ("ఉద్దేశ్యం", "సిఫార్సు చేసిన ఇన్‌పుట్", "వ్యవధి / విరామం")
        if use_te_labels
        else ("Purpose", "Recommended Input", "Duration & Interval")
    )
    pdf.set_font(font_family, "", 10)
    headings_style = FontFace(
        emphasis="" if unicode_enabled else "B",
        fill_color=(232, 245, 236),
        color=(28, 94, 52),
    )
    with pdf.table(
        col_widths=(30, 40, 30),
        line_height=6,
        headings_style=headings_style,
    ) as table:
        header_row = table.row()
        for col in headers:
            header_row.cell(_prepare_text(col, unicode_enabled=unicode_enabled))
        for opt in schedule.options:
            row = table.row()
            row.cell(_prepare_text(opt.purpose or "-", unicode_enabled=unicode_enabled))
            row.cell(_prepare_text(opt.recommended_input or "-", unicode_enabled=unicode_enabled))
            row.cell(_prepare_text(opt.duration_and_interval or "-", unicode_enabled=unicode_enabled))
    pdf.set_font(font_family, "", 11)


def generate_crop_report_pdf(data: ReportRequest) -> bytes:
    """Generate a downloadable crop advisory PDF report as raw bytes."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    is_te = data.language.strip().lower().startswith("te")
    needs_telugu = is_te or _contains_telugu(data)
    font_family, unicode_enabled = (
        _configure_unicode_font(pdf) if needs_telugu else ("Helvetica", False)
    )
    use_te_labels = is_te and unicode_enabled

    pdf.add_page()

    # Title
    pdf.set_font(font_family, "" if unicode_enabled else "B", 18)
    pdf.set_text_color(28, 94, 52)
    title = (
        "KrishiMitra - పంట సలహా నివేదిక"
        if use_te_labels
        else "KrishiMitra - Crop Advisory Report"
    )
    pdf.cell(
        0,
        12,
        _prepare_text(title, unicode_enabled=unicode_enabled),
        new_x="LMARGIN",
        new_y="NEXT",
        align="C",
    )
    pdf.ln(2)

    # Crop Information
    crop_info_heading = "పంట వివరాలు" if use_te_labels else "Crop Information"
    crop_label = "పంట" if use_te_labels else "Crop"
    stage_label = "పెరుగుదల దశ" if use_te_labels else "Growth Stage"
    lang_label = "భాష" if use_te_labels else "Language"
    not_specified = "పేర్కొనబడలేదు" if use_te_labels else "Not specified"

    _write_section_heading(
        pdf,
        crop_info_heading,
        font_family=font_family,
        unicode_enabled=unicode_enabled,
    )
    info_lines = [
        f"{crop_label}: {data.crop}",
        f"{stage_label}: {data.growth_stage or not_specified}",
        f"{lang_label}: {data.language}",
    ]
    if data.condition_name:
        cond_label = "గుర్తించిన స్థితి" if use_te_labels else "Condition"
        info_lines.append(f"{cond_label}: {data.condition_name}")
    if data.confidence_label or data.confidence_percent is not None:
        conf_label = "నమ్మకం స్థాయి" if use_te_labels else "Confidence"
        conf_parts = []
        if data.confidence_label:
            conf_parts.append(data.confidence_label)
        if data.confidence_percent is not None:
            conf_parts.append(f"{data.confidence_percent}%")
        info_lines.append(f"{conf_label}: {' - '.join(conf_parts)}")
    if data.severity:
        sev_label = "తీవ్రత" if use_te_labels else "Severity"
        info_lines.append(f"{sev_label}: {data.severity}")

    for line in info_lines:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(
            0,
            6,
            _prepare_text(line, unicode_enabled=unicode_enabled),
            new_x="LMARGIN",
            new_y="NEXT",
        )

    # Summary (structured diagnosis one-line summary)
    if data.one_line_summary:
        _write_section_heading(
            pdf,
            "సారాంశం" if use_te_labels else "Summary",
            font_family=font_family,
            unicode_enabled=unicode_enabled,
        )
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(
            0,
            6,
            _prepare_text(data.one_line_summary, unicode_enabled=unicode_enabled),
            new_x="LMARGIN",
            new_y="NEXT",
        )

    # What We See (prefers structured what_we_see, falls back to visible_symptoms)
    seen_items = data.what_we_see or data.visible_symptoms
    _write_section_heading(
        pdf,
        "మనం గమనించినవి" if use_te_labels else "What We See",
        font_family=font_family,
        unicode_enabled=unicode_enabled,
    )
    _write_bullet_list(
        pdf,
        seen_items,
        "లక్షణాలు నమోదు చేయబడలేదు." if use_te_labels else "No visible symptoms recorded.",
        unicode_enabled=unicode_enabled,
    )

    # Possible Diseases
    _write_section_heading(
        pdf,
        "అనుమానిత వ్యాధులు" if use_te_labels else "Possible Diseases",
        font_family=font_family,
        unicode_enabled=unicode_enabled,
    )
    _write_bullet_list(
        pdf,
        data.possible_diseases,
        "వ్యాధులు గుర్తించబడలేదు." if use_te_labels else "No possible diseases identified.",
        unicode_enabled=unicode_enabled,
    )

    # Immediate Actions (optional structured section)
    if data.immediate_actions:
        _write_section_heading(
            pdf,
            "తక్షణ చర్యలు" if use_te_labels else "Immediate Actions",
            font_family=font_family,
            unicode_enabled=unicode_enabled,
        )
        _write_bullet_list(
            pdf,
            data.immediate_actions,
            "",
            unicode_enabled=unicode_enabled,
        )

    # Treatment & Spray Schedule table (optional structured section)
    _write_treatment_table(
        pdf,
        data,
        font_family=font_family,
        unicode_enabled=unicode_enabled,
        use_te_labels=use_te_labels,
    )

    # Prevention Steps (prefers structured prevention_steps, falls back to preventive_advice)
    prevention_items = data.prevention_steps or data.preventive_advice
    _write_section_heading(
        pdf,
        "నివారణ చర్యలు" if use_te_labels else "Prevention Steps",
        font_family=font_family,
        unicode_enabled=unicode_enabled,
    )
    _write_bullet_list(
        pdf,
        prevention_items,
        "నివారణ సలహాలు ఇవ్వబడలేదు." if use_te_labels else "No preventive advice provided.",
        unicode_enabled=unicode_enabled,
    )

    # Source References
    if data.sources:
        _write_section_heading(
            pdf,
            "ఆధార పత్రాలు" if use_te_labels else "Source References",
            font_family=font_family,
            unicode_enabled=unicode_enabled,
        )
        _write_bullet_list(
            pdf,
            data.sources,
            "",
            unicode_enabled=unicode_enabled,
        )

    # Technical Details & Disclaimer
    _write_section_heading(
        pdf,
        "సాంకేతిక వివరాలు మరియు గమనిక" if use_te_labels else "Technical Details & Disclaimer",
        font_family=font_family,
        unicode_enabled=unicode_enabled,
    )
    if data.technical_details:
        if data.technical_details.growth_stage_note:
            stage_note_label = "పెరుగుదల దశ గమనిక" if use_te_labels else "Growth stage note"
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(
                0,
                6,
                _prepare_text(
                    f"{stage_note_label}: {data.technical_details.growth_stage_note}",
                    unicode_enabled=unicode_enabled,
                ),
                new_x="LMARGIN",
                new_y="NEXT",
            )
        if data.technical_details.alternative_causes:
            alt_label = "ఇతర సంభావ్య కారణాలు" if use_te_labels else "Alternative causes"
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(
                0,
                6,
                _prepare_text(
                    f"{alt_label}: {', '.join(data.technical_details.alternative_causes)}",
                    unicode_enabled=unicode_enabled,
                ),
                new_x="LMARGIN",
                new_y="NEXT",
            )
        pdf.ln(2)

    pdf.set_x(pdf.l_margin)
    pdf.set_font(font_family, "" if unicode_enabled else "I", 9)
    pdf.set_text_color(100, 100, 100)
    default_disclaimer = (
        "గమనిక: ఈ సలహా నివేదిక ప్రాథమిక సమాచారం కోసం మాత్రమే. రసాయన మందులు వాడే ముందు "
        "దయచేసి స్థానిక వ్యవసాయ అధికారిని లేదా KVK నిపుణులను సంప్రదించండి."
        if use_te_labels
        else (
            "Disclaimer: This advisory report is for informational guidance only. "
            "Please consult a local agricultural officer or agronomist before applying "
            "chemical treatments."
        )
    )
    disclaimer_text = (
        data.technical_details.disclaimer
        if (data.technical_details and data.technical_details.disclaimer)
        else default_disclaimer
    )
    pdf.multi_cell(
        0,
        5,
        _prepare_text(disclaimer_text, unicode_enabled=unicode_enabled),
        new_x="LMARGIN",
        new_y="NEXT",
    )

    return bytes(pdf.output())
