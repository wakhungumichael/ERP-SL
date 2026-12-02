import io
import zipfile
from django.test import SimpleTestCase
from .preview import office_text


class OfficeTextPreviewTests(SimpleTestCase):
    def test_word_compares_final_revision_text_and_preserves_tabs(self):
        body = self.package({'word/document.xml': '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body><w:p><w:r><w:t>Deliver</w:t><w:tab/></w:r>
          <w:del><w:r><w:delText>ten days</w:delText></w:r></w:del>
          <w:ins><w:r><w:t>five days</w:t><w:br/><w:t>Signed</w:t></w:r></w:ins>
          </w:p></w:body></w:document>'''})
        self.assertEqual(office_text(body, '.docx')[0], b'Deliver\tfive days\nSigned')

    def package(self, files):
        body = io.BytesIO()
        with zipfile.ZipFile(body, 'w') as archive:
            for name, value in files.items():
                archive.writestr(name, value)
        return body.getvalue()

    def test_excel_preserves_cell_references_shared_text_and_unevaluated_formulas(self):
        namespace = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        body = self.package({
            'xl/sharedStrings.xml': f'<sst xmlns="{namespace}"><si><t>Supplier</t></si></sst>',
            'xl/workbook.xml': f'<workbook xmlns="{namespace}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Budget" r:id="rId1"/></sheets></workbook>',
            'xl/_rels/workbook.xml.rels': '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
            'xl/worksheets/sheet1.xml': f'<worksheet xmlns="{namespace}"><sheetData><row><c r="A1" t="s"><v>0</v></c><c r="C1"><v>42</v></c><c r="D1"><f>SUM(C1:C2)</f></c></row></sheetData></worksheet>',
        })
        value, mime, kind, note = office_text(body, '.xlsx')
        self.assertIn(b'A1: Supplier | C1: 42 | D1: =SUM(C1:C2)', value)
        self.assertTrue(value.startswith(b'Budget\n'))
        self.assertEqual(kind, 'text')
        self.assertIn('not recalculated', note)

    def test_powerpoint_and_open_document_text_fallbacks(self):
        body = self.package({'ppt/slides/slide2.xml': '<p:sld xmlns:p="urn:test" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:p><a:r><a:t>Board briefing</a:t></a:r></a:p></p:sld>'})
        self.assertIn(b'Board briefing', office_text(body, '.pptx')[0])
        body = self.package({'content.xml': '<office xmlns:t="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><t:p>Open document body</t:p></office>'})
        self.assertIn(b'Open document body', office_text(body, '.odt')[0])
