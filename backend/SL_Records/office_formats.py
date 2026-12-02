"""Formats the integration can open and safely commit without mislabelling bytes."""
EDIT_FORMATS = {'docx': 'word', 'xlsx': 'cell', 'pptx': 'slide', 'csv': 'cell'}
VIEW_FORMATS = {**EDIT_FORMATS, **dict.fromkeys(('doc', 'docm', 'odt', 'rtf'), 'word'),
    **dict.fromkeys(('xls', 'xlsm', 'ods'), 'cell'), **dict.fromkeys(('ppt', 'pptm', 'odp'), 'slide')}
OOXML_PARTS = {'docx': 'word/document.xml', 'xlsx': 'xl/workbook.xml', 'pptx': 'ppt/presentation.xml'}
