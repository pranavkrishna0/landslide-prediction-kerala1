"""
PDF Report Generator
=====================
Generates a downloadable PDF prediction report.
Install: pip install reportlab
"""

from pathlib import Path
from datetime import datetime

try:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                    Table, TableStyle, HRFlowable)
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.graphics import renderPDF
    HAS_REPORTLAB = True
except ImportError:
    HAS_REPORTLAB = False

import io


RISK_COLORS = {
    "Very High": colors.HexColor("#dc2626"),
    "High":      colors.HexColor("#ea580c"),
    "Moderate":  colors.HexColor("#ca8a04"),
    "Low":       colors.HexColor("#16a34a"),
}


def generate_pdf(prediction_data: dict) -> bytes:
    """
    Generate a PDF report from prediction data.
    Returns PDF as bytes (to stream to browser).
    """
    if not HAS_REPORTLAB:
        raise ImportError("Install reportlab: pip install reportlab")

    buffer = io.BytesIO()
    doc    = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm,
        topMargin=2*cm,   bottomMargin=2*cm,
        title="Landslide Susceptibility Report",
    )

    styles  = getSampleStyleSheet()
    content = []

    # ── Title block ────────────────────────────────────────────
    title_style = ParagraphStyle(
        "title", parent=styles["Title"],
        fontSize=22, textColor=colors.HexColor("#0f1117"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "sub", parent=styles["Normal"],
        fontSize=11, textColor=colors.HexColor("#6b7280"),
        spaceAfter=16,
    )
    content.append(Paragraph("Landslide Susceptibility Report", title_style))
    content.append(Paragraph("Kerala, India — AI-Powered GIS Prediction System", sub_style))
    content.append(HRFlowable(width="100%", thickness=1,
                               color=colors.HexColor("#e5e7eb"), spaceAfter=16))

    # ── Location & timestamp ───────────────────────────────────
    lat  = prediction_data.get("latitude",  0)
    lon  = prediction_data.get("longitude", 0)
    ts   = prediction_data.get("timestamp", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    mdl  = prediction_data.get("model_used", "random_forest")

    info_data = [
        ["Location",    f"{lat:.5f}°N, {lon:.5f}°E"],
        ["Date & Time", ts],
        ["Model Used",  mdl.replace("_", " ").title()],
        ["Software",    "Kerala LandSlideAI v1.0 — MSc CS Dissertation"],
    ]
    info_table = Table(info_data, colWidths=[4*cm, 12*cm])
    info_table.setStyle(TableStyle([
        ("FONTNAME",    (0,0),(-1,-1), "Helvetica"),
        ("FONTSIZE",    (0,0),(-1,-1), 10),
        ("FONTNAME",    (0,0),(0,-1),  "Helvetica-Bold"),
        ("TEXTCOLOR",   (0,0),(0,-1),  colors.HexColor("#374151")),
        ("TEXTCOLOR",   (1,0),(1,-1),  colors.HexColor("#1f2937")),
        ("ROWBACKGROUNDS",(0,0),(-1,-1),[colors.HexColor("#f9fafb"), colors.white]),
        ("GRID",        (0,0),(-1,-1), 0.5, colors.HexColor("#e5e7eb")),
        ("TOPPADDING",  (0,0),(-1,-1), 6),
        ("BOTTOMPADDING",(0,0),(-1,-1),6),
        ("LEFTPADDING", (0,0),(-1,-1), 10),
    ]))
    content.append(info_table)
    content.append(Spacer(1, 18))

    # ── Risk result banner ─────────────────────────────────────
    risk_lvl   = prediction_data.get("risk_level",  "Unknown")
    risk_score = prediction_data.get("risk_score",  0)
    risk_prob  = prediction_data.get("probability", 0)
    risk_color = RISK_COLORS.get(risk_lvl, colors.grey)

    risk_data = [[
        Paragraph(f'<b><font size="28" color="{risk_color.hexval()}">{risk_score}%</font></b>', styles["Normal"]),
        Paragraph(f'<b><font size="18">{risk_lvl} Risk</font></b><br/>'
                  f'<font size="11" color="#6b7280">Probability: {risk_prob*100:.1f}%  |  Score: {risk_score}/100</font>',
                  styles["Normal"]),
    ]]
    risk_table = Table(risk_data, colWidths=[3.5*cm, 12.5*cm])
    risk_table.setStyle(TableStyle([
        ("BACKGROUND",    (0,0),(-1,-1), colors.HexColor("#f9fafb")),
        ("GRID",          (0,0),(-1,-1), 1, risk_color),
        ("TOPPADDING",    (0,0),(-1,-1), 14),
        ("BOTTOMPADDING", (0,0),(-1,-1), 14),
        ("LEFTPADDING",   (0,0),(-1,-1), 16),
        ("VALIGN",        (0,0),(-1,-1), "MIDDLE"),
        ("ALIGN",         (0,0),(0,-1),  "CENTER"),
    ]))
    content.append(risk_table)
    content.append(Spacer(1, 20))

    # ── Extracted features table ───────────────────────────────
    section_style = ParagraphStyle(
        "section", parent=styles["Heading2"],
        fontSize=13, textColor=colors.HexColor("#1f2937"),
        spaceBefore=12, spaceAfter=8,
    )
    content.append(Paragraph("Extracted Environmental Features", section_style))

    feats = prediction_data.get("features", {})
    feat_rows = [
        ["Feature",              "Value",                      "Unit"],
        ["Elevation",            str(feats.get("elevation_m",    "N/A")), "metres"],
        ["Slope",                str(feats.get("slope_deg",      "N/A")), "degrees"],
        ["Aspect",               str(feats.get("aspect_deg",     "N/A")), "degrees"],
        ["Curvature",            str(feats.get("curvature",      "N/A")), "1/m²"],
        ["TWI (Topographic Wetness)", str(feats.get("twi",       "N/A")), "index"],
        ["NDVI (Vegetation)",    str(feats.get("ndvi",           "N/A")), "-1 to +1"],
        ["Rainfall (7-day)",     str(feats.get("rainfall_7d_mm", "N/A")), "mm"],
        ["Rainfall (15-day)",    str(feats.get("rainfall_15d_mm","N/A")), "mm"],
        ["Clay Content",         str(feats.get("clay_pct",       "N/A")), "%"],
        ["Sand Content",         str(feats.get("sand_pct",       "N/A")), "%"],
        ["Silt Content",         str(feats.get("silt_pct",       "N/A")), "%"],
        ["Soil Texture Class",   str(feats.get("soil_class",     "N/A")), "—"],
        ["Land Use / Land Cover",str(feats.get("lulc_class",     "N/A")), "—"],
    ]
    feat_table = Table(feat_rows, colWidths=[7*cm, 5*cm, 4*cm])
    feat_table.setStyle(TableStyle([
        ("BACKGROUND",     (0,0),(-1,0),  colors.HexColor("#1f2937")),
        ("TEXTCOLOR",      (0,0),(-1,0),  colors.white),
        ("FONTNAME",       (0,0),(-1,0),  "Helvetica-Bold"),
        ("FONTSIZE",       (0,0),(-1,-1), 10),
        ("ROWBACKGROUNDS", (0,1),(-1,-1), [colors.white, colors.HexColor("#f9fafb")]),
        ("GRID",           (0,0),(-1,-1), 0.5, colors.HexColor("#e5e7eb")),
        ("TOPPADDING",     (0,0),(-1,-1), 6),
        ("BOTTOMPADDING",  (0,0),(-1,-1), 6),
        ("LEFTPADDING",    (0,0),(-1,-1), 10),
        ("FONTNAME",       (0,1),(0,-1),  "Helvetica-Bold"),
        ("TEXTCOLOR",      (0,1),(0,-1),  colors.HexColor("#374151")),
    ]))
    content.append(feat_table)
    content.append(Spacer(1, 20))

    # ── Feature importance ─────────────────────────────────────
    content.append(Paragraph("Feature Importance (Random Forest Model)", section_style))
    fi = prediction_data.get("feature_importance", {})
    fi_rows = [["Feature", "Importance (%)"]] + [
        [k.replace("_", " ").title(), f"{v*100:.2f}%"]
        for k, v in sorted(fi.items(), key=lambda x: x[1], reverse=True)
    ]
    fi_table = Table(fi_rows, colWidths=[9*cm, 7*cm])
    fi_table.setStyle(TableStyle([
        ("BACKGROUND",     (0,0),(-1,0),  colors.HexColor("#1f2937")),
        ("TEXTCOLOR",      (0,0),(-1,0),  colors.white),
        ("FONTNAME",       (0,0),(-1,0),  "Helvetica-Bold"),
        ("FONTSIZE",       (0,0),(-1,-1), 10),
        ("ROWBACKGROUNDS", (0,1),(-1,-1), [colors.white, colors.HexColor("#f9fafb")]),
        ("GRID",           (0,0),(-1,-1), 0.5, colors.HexColor("#e5e7eb")),
        ("TOPPADDING",     (0,0),(-1,-1), 5),
        ("BOTTOMPADDING",  (0,0),(-1,-1), 5),
        ("LEFTPADDING",    (0,0),(-1,-1), 10),
    ]))
    content.append(fi_table)
    content.append(Spacer(1, 20))

    # ── Model performance ──────────────────────────────────────
    content.append(Paragraph("Model Performance Summary", section_style))
    perf_rows = [
        ["Metric",    "Random Forest", "XGBoost"],
        ["Accuracy",  "83.86%",        "79.77%"],
        ["Precision", "51.04%",        "—"],
        ["Recall",    "76.89%",        "85.28%"],
        ["F1-Score",  "61.35%",        "—"],
        ["ROC-AUC",   "0.9030",        "0.8870"],
    ]
    perf_table = Table(perf_rows, colWidths=[6*cm, 5*cm, 5*cm])
    perf_table.setStyle(TableStyle([
        ("BACKGROUND",     (0,0),(-1,0),  colors.HexColor("#1f2937")),
        ("TEXTCOLOR",      (0,0),(-1,0),  colors.white),
        ("FONTNAME",       (0,0),(-1,0),  "Helvetica-Bold"),
        ("FONTSIZE",       (0,0),(-1,-1), 10),
        ("ROWBACKGROUNDS", (0,1),(-1,-1), [colors.white, colors.HexColor("#f9fafb")]),
        ("GRID",           (0,0),(-1,-1), 0.5, colors.HexColor("#e5e7eb")),
        ("TOPPADDING",     (0,0),(-1,-1), 6),
        ("BOTTOMPADDING",  (0,0),(-1,-1), 6),
        ("LEFTPADDING",    (0,0),(-1,-1), 10),
        ("ALIGN",          (1,0),(-1,-1), "CENTER"),
    ]))
    content.append(perf_table)
    content.append(Spacer(1, 20))

    # ── Disclaimer ─────────────────────────────────────────────
    content.append(HRFlowable(width="100%", thickness=0.5,
                               color=colors.HexColor("#e5e7eb"), spaceAfter=10))
    disclaimer_style = ParagraphStyle(
        "disc", parent=styles["Normal"],
        fontSize=8, textColor=colors.HexColor("#9ca3af"), leading=12,
    )
    content.append(Paragraph(
        "DISCLAIMER: This prediction is generated by a machine learning model trained on historical "
        "landslide data for Kerala, India. It is intended for research and educational purposes only. "
        "This report should not be used as the sole basis for emergency decisions. Always consult "
        "qualified geotechnical engineers and official disaster management authorities for safety-critical decisions.",
        disclaimer_style
    ))
    content.append(Spacer(1, 6))
    content.append(Paragraph(
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | "
        f"Kerala LandSlideAI — MSc Computer Science Dissertation | "
        f"Model: {mdl.replace('_',' ').title()}",
        disclaimer_style
    ))

    # Build PDF
    doc.build(content)
    return buffer.getvalue()
