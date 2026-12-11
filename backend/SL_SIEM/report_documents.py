"""Portable report downloads from an archived, tenant-scoped facts snapshot."""
import csv
import io
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether
from .presentation import report_labels, source_label


def safe_text(value):
    text = str(value) if value is not None else ''
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text)
    return "'"+text if text.lstrip().startswith(('=', '+', '-', '@')) else text


def report_csv(payload, digest, section_key='metrics'):
    payload = report_labels(payload)
    columns = ['Metric', 'Value', 'Previous', 'Scope']
    rows = [[item['label'], item['value'], item['previous'], item['scope']] for item in payload['metrics']]
    if section_key != 'metrics':
        selected = next((item for item in payload['sections'] if item['key'] == section_key), None)
        if selected is None:
            raise ValueError('Choose a section included in this report.')
        columns, rows = selected['columns'], selected['rows']
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Organization', 'Source', 'Period start', 'Period end', 'Section', *columns, 'Snapshot SHA256'])
    for row in rows:
        writer.writerow([safe_text(payload['organization']['name']), source_label(payload['source']), payload['period']['start'],
            payload['period']['end'], section_key, *[safe_text(value) for value in row], digest])
    return '\ufeff'+output.getvalue()


def report_xlsx(payload, digest):
    payload = report_labels(payload)
    workbook = Workbook()
    workbook.remove(workbook.active)
    def sheet(title, columns, rows):
        ws = workbook.create_sheet(title[:31])
        ws.append(columns)
        for row in rows:
            ws.append([value if isinstance(value, (int, float)) and not isinstance(value, bool) else safe_text(value) for value in row])
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.fill, cell.font = PatternFill('solid', fgColor='12243C'), Font(color='FFFFFF', bold=True)
        for column in ws.columns:
            ws.column_dimensions[column[0].column_letter].width = min(58, max(16, max(len(str(cell.value or '')) for cell in column)+2))
            for cell in column:
                cell.alignment = Alignment(vertical='top', wrap_text=True)
        return ws
    sheet('Report information', ['Field', 'Value'], [
        ['Organization', payload['organization']['name']], ['Report', payload['title']], ['Source', source_label(payload['source'])],
        ['Generated', payload['generated_at']], ['Period start', payload['period']['start']], ['Period end', payload['period']['end']],
        ['Prepared by', payload['prepared_by']], ['Snapshot SHA256', digest],
        *[[f'Summary {index+1}', text] for index, text in enumerate(payload['summary'])],
        *[[f'Limitation {index+1}', text] for index, text in enumerate(payload['limitations'])]])
    sheet('Metrics', ['Metric', 'Value', 'Previous period', 'Change', 'Scope'],
        [[item['label'], item['value'], item['previous'], item['change'], item['scope']] for item in payload['metrics']])
    sheet('Collection confidence', ['Measure', 'Value'], [[key.replace('_', ' ').title(), value] for key, value in payload['coverage'].items()])
    if payload['trend']:
        sheet('Daily observations', ['Local date', 'Observations'], [[row['date'], row['observations']] for row in payload['trend']])
    for index, item in enumerate(payload['sections']):
        ws = sheet(f'{index+1:02d} {item["title"]}', item['columns'], item['rows'])
        ws.append([])
        ws.append(['Rows included / matching', f'{item["included"]} / {item["total"]}'])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def report_pdf(payload, digest):
    payload = report_labels(payload)
    output = io.BytesIO()
    navy, blue, muted = [colors.HexColor(value) for value in ('#12243c', '#2864b4', '#526278')]
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle('Cover', fontSize=24, leading=29, textColor=navy, fontName='Helvetica-Bold', spaceAfter=10))
    styles.add(ParagraphStyle('Sub', fontSize=10, leading=14, textColor=muted, spaceAfter=7))
    styles.add(ParagraphStyle('Heading', fontSize=13, leading=18, textColor=navy, fontName='Helvetica-Bold', spaceBefore=12, spaceAfter=8, keepWithNext=True))
    styles.add(ParagraphStyle('Cell', fontSize=8, leading=11, textColor=navy, wordWrap='CJK'))
    styles.add(ParagraphStyle('HeaderCell', parent=styles['Cell'], textColor=colors.white, fontName='Helvetica-Bold'))
    width, height = landscape(A4)
    content = width-32*mm
    def display(value):
        if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T[0-9:.]+(?:Z|[+-]\d{2}:\d{2})', value):
            try:
                return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(ZoneInfo('Africa/Nairobi')).strftime('%d %b %Y %H:%M EAT')
            except ValueError:
                pass
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return f'{value:,}'
        return str(value if value is not None else '')
    def p(value, style='Cell'):
        text = display(value)
        if style == 'Cell' and len(text) > 600:
            text = text[:600]+' ... [full archived text in Excel/CSV]'
        return Paragraph(escape(text), styles[style])
    def table(columns, rows, weights=None):
        weights = weights or [1]*len(columns)
        grid = Table([[p(value, 'HeaderCell') for value in columns]]+[[p(value) for value in row] for row in rows],
            colWidths=[content*value/sum(weights) for value in weights], repeatRows=1, hAlign='LEFT')
        grid.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), navy), ('ROWBACKGROUNDS', (0, 1), (-1, -1),
            [colors.white, colors.HexColor('#f3f6fa')]), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 8), ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]))
        return grid
    label = 'SYNTHETIC TRAINING DATA' if payload['source'] == 'simulation' else 'IMPORTED SECURITY OBSERVATIONS'
    period = payload['period']
    story = [p('SL SIEM / SECURITY REPORTING', 'Sub'), p(payload['organization']['name'], 'Sub'),
        p(payload['title'], 'Cover'), p(payload['template_title'], 'Sub'), p(label, 'Heading'),
        p(f'Reporting window: {display(period["start"])} to {display(period["end"])}', 'Sub'),
        p(f'Prepared by {payload["prepared_by"]} | Generated {display(payload["generated_at"])}', 'Sub'),
        p('Management brief', 'Heading'), *[p(text, 'Sub') for text in payload['summary']]]
    preferred = ('events', 'priority_alerts', 'critical_findings', 'open_findings', 'endpoints', 'disconnected')
    highlights = [item for key in preferred for item in payload['metrics'] if item['key'] == key]
    if not highlights:
        highlights = payload['metrics'][:6]
    if highlights:
        story += [p('At a glance', 'Heading'), table(['Measure', 'Value'],
            [[item['label'], item['value']] for item in highlights], [3, 1])]
    metrics = [[item['label'], f'{item["value"]:,}', '-' if item['previous'] is None else f'{item["previous"]:,}'] for item in payload['metrics']]
    paired = [metrics[index]+(metrics[index+1] if index+1 < len(metrics) else ['', '', '']) for index in range(0, len(metrics), 2)]
    coverage = [[key.replace('_', ' ').title(), display(value) if value not in (None, '') else 'Not available'] for key, value in payload['coverage'].items()]
    paired_coverage = [coverage[index]+(coverage[index+1] if index+1 < len(coverage) else ['', '']) for index in range(0, len(coverage), 2)]
    story += [PageBreak(), p('Key measures and collection confidence', 'Heading'),
        p('Previous compares the preceding equal rolling window. A dash denotes current stored state, which is not a historical comparison.', 'Sub'),
        table(['Measure', 'Value', 'Previous', 'Measure', 'Value', 'Previous'], paired, [3, 1, 1, 3, 1, 1]),
        p('Collection confidence', 'Heading'),
        table(['Measure', 'Stored value', 'Measure', 'Stored value'], paired_coverage, [1, 1.5, 1, 1.5]),
        p('Current-state metrics use the records available at generation. Missing or stale collection is an evidence gap; zero recorded activity does not establish zero risk.', 'Sub')]
    if payload['sections']:
        story.append(PageBreak())
    for item in payload['sections']:
        story += [p(item['title'], 'Heading'),
            p(f'Included {item["included"]:,} of {item["total"]:,} matching rows. '+item.get('explanation', ''), 'Sub')]
        if item['rows']:
            weights = [2.6 if any(word in name.lower() for word in ('action', 'title', 'software', 'path')) else 1 for name in item['columns']]
            story.append(table(item['columns'], item['rows'], weights))
        else:
            story.append(p('No matching records were available in this scoped snapshot.', 'Sub'))
    story += [PageBreak(), p('Scope, evidence and review', 'Heading'), *[p(text, 'Sub') for text in payload['limitations']],
        p('PDF cells display at most 600 characters to keep long source guidance readable. Excel and CSV retain the full text included in the archived snapshot.', 'Sub'),
        p(f'Snapshot SHA256: {digest}', 'Sub'),
        p('The digest identifies the archived report facts. It is not a digital signature or certification.', 'Sub'),
        p('Record your review decision and note against this report in the ERP reporting workspace.', 'Sub')]
    def page(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(blue)
        canvas.line(16*mm, height-11*mm, width-16*mm, height-11*mm)
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(muted)
        canvas.drawString(16*mm, 10*mm, f'{payload["organization"]["code"]} | SL SIEM | Internal review')
        canvas.drawRightString(width-16*mm, 10*mm, f'{source_label(payload["source"]).upper()} | Page {doc.page}')
        canvas.restoreState()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), leftMargin=16*mm, rightMargin=16*mm,
        topMargin=17*mm, bottomMargin=17*mm, title=payload['title'], author=payload['prepared_by'])
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return output.getvalue()
