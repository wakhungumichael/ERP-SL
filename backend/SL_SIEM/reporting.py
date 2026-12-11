"""Tenant-scoped printable reports; text is escaped and no remote assets load."""
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
from .presentation import security_label

NAVY = colors.HexColor("#12243c")
BLUE = colors.HexColor("#2864b4")
MUTED = colors.HexColor("#526278")
LIGHT = colors.HexColor("#edf2f8")


def security_pdf(*, tenant, title, columns, rows, total_count, filters, prepared_by, distribution, synthetic=True):
    output = BytesIO()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("ReportTitle", fontName="Helvetica-Bold", fontSize=24, leading=29, textColor=NAVY, spaceAfter=8))
    styles.add(ParagraphStyle("ReportSub", fontSize=10, leading=15, textColor=MUTED, spaceAfter=8))
    styles.add(ParagraphStyle("ReportSection", fontName="Helvetica-Bold", fontSize=12, leading=16, textColor=NAVY, spaceBefore=16, spaceAfter=8, keepWithNext=True))
    styles.add(ParagraphStyle("ReportCell", fontSize=8, leading=11, textColor=NAVY))
    styles.add(ParagraphStyle("ReportHeader", fontName="Helvetica-Bold", fontSize=8, leading=11, textColor=colors.white))
    styles.add(ParagraphStyle("ReportSmall", fontSize=8, leading=12, textColor=MUTED))
    def p(text, style="ReportCell"):
        return Paragraph(escape(str(text or "-")), styles[style])
    page_width, page_height = landscape(A4)
    width = page_width - 32 * mm
    generated = timezone.localtime(timezone.now()).strftime("%d %B %Y, %H:%M %Z")
    story = [p("SL SIEM / SECURITY OPERATIONS", "ReportSub"), p(title, "ReportTitle"),
        p(tenant.name, "ReportSub"),
        p("SIMULATION REPORT - SYNTHETIC SECURITY DATA" if synthetic else "SECURITY REPORT - IMPORTED SECURITY OBSERVATIONS", "ReportSection"),
        p("This report contains fictional training records. It does not describe current production security activity or confirm cyberattacks." if synthetic else
            "This report contains imported security engine observations and ERP investigation records. Detections require analyst review and do not confirm a breach.", "ReportSub")]
    metadata = [
        [p("GENERATED", "ReportSmall"), p(generated), p("PREPARED BY", "ReportSmall"), p(prepared_by)],
        [p("ORGANIZATION", "ReportSmall"), p(f"{tenant.name} ({tenant.code})"), p("MATCHING RECORDS", "ReportSmall"), p(f"{total_count:,}")],
        [p("FILTERS", "ReportSmall"), p(security_label(filters)), p("SOURCE", "ReportSmall"), p("Stored synthetic SIEM records" if synthetic else "Imported security engine alerts / ERP investigation records")],
    ]
    meta = Table(metadata, colWidths=[width * .13, width * .4, width * .15, width * .32])
    meta.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), LIGHT), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story += [Spacer(1, 8), meta, p("1 / Management summary", "ReportSection"),
        p(f"The selected filters match {total_count:,} {'synthetic' if synthetic else 'source'} records in this organization. The register below includes the first {len(rows):,} matching records. Counts and the distribution use the full filtered dataset. Review detections against supporting evidence before assigning an incident classification.", "ReportSub")]
    if distribution:
        chart = Drawing(width, 104)
        max_count = max(distribution.values()) or 1
        palette = {"critical": "#a52435", "high": "#dc6a25", "medium": "#b78013", "low": "#2864b4", "informational": "#6e7c8f"}
        bar_width = (width - 30) / max(1, len(distribution))
        for i, (name, count) in enumerate(distribution.items()):
            x = 12 + i * bar_width
            height = max(2, 60 * count / max_count)
            chart.add(Rect(x, 25, bar_width * .6, height, fillColor=colors.HexColor(palette.get(name, "#2864b4")), strokeColor=None))
            chart.add(String(x, 30 + height, f"{count:,}", fontName="Helvetica-Bold", fontSize=9, fillColor=NAVY))
            chart.add(String(x, 10, str(name).replace("_", " ").title()[:24], fontName="Helvetica", fontSize=8, fillColor=MUTED))
        story += [KeepTogether([p("2 / Record distribution", "ReportSection"), chart])]
    story += [p("3 / Filtered security register", "ReportSection")]
    if rows:
        table_data = [[p(name.upper(), "ReportHeader") for name in columns]] + [[p(value) for value in row] for row in rows]
        # Descriptions/titles get more room than timestamps and status columns.
        vulnerability_weights = {'finding': 1.3, 'endpoint': 1.5, 'software': 1.5, 'version': 1.35,
            'cvss': .65, 'severity': .8, 'source status': 1, 'erp stage': 1, 'owner': 1, 'due': 1.05}
        weights = [vulnerability_weights.get(name.lower(), 1) if 'CVSS' in columns else
            2.4 if name.lower() in {"description", "title", "finding", "rule"} else
            1.4 if name.lower() in {"endpoint", "observed", "software"} else 1 for name in columns]
        col_widths = [width * weight / sum(weights) for weight in weights]
        table = Table(table_data, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f7fa")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7), ("LINEBELOW", (0, 0), (-1, 0), .5, BLUE)]))
        story.append(table)
    else:
        story.append(p("No records match the selected filters.", "ReportSub"))
    story += [p("4 / Review and next actions", "ReportSection"),
        p("Validate each relevant observation against its event evidence. Assign an investigation owner, document triage decisions, and track remediation through the incident workflow. Reassess endpoint connectivity before treating an offline agent as a security incident.", "ReportSub"),
        p("Scope and limitations", "ReportSection"),
        p(("Synthetic demonstration only. No production security engine connection, certification, confirmed breach, trained ML finding or verified monitoring coverage is asserted. " if synthetic else
            "Imported alert windows are bounded and do not establish complete log coverage or current agent connectivity. Full evidence remains in the source Indexer. No automated endpoint containment or remediation was performed. ")
            + "The PDF register is capped at 200 rows; CSV exports include up to 10,000 matching records. Counts are a point-in-time application snapshot.", "ReportSmall"),
        Spacer(1, 12), p("Reviewed by: _________________________     Role: _________________________     Date: ______________", "ReportSmall"),
        p("Review/sign-off is a manual record. Downloading this report does not approve or certify its findings.", "ReportSmall")]

    def page(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(BLUE)
        canvas.setLineWidth(2)
        canvas.line(16 * mm, page_height - 12 * mm, page_width - 16 * mm, page_height - 12 * mm)
        canvas.setFont("Helvetica-Bold", 8)
        canvas.setFillColor(NAVY)
        canvas.drawString(16 * mm, 11 * mm, "Siakora Labs Limited | SL SIEM")
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(page_width - 16 * mm, 11 * mm, f"{'SYNTHETIC' if synthetic else 'SECURITY OBSERVATIONS'} / INTERNAL REVIEW | Page {doc.page}")
        canvas.restoreState()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), leftMargin=16 * mm, rightMargin=16 * mm,
        topMargin=18 * mm, bottomMargin=19 * mm, title=f"SL SIEM - {title}", author="Siakora Labs Limited")
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return output.getvalue()
