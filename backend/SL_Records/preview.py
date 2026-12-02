"""Bounded private preview derivatives. Originals and version hashes never change."""
import hashlib
import io
import shutil
import subprocess
import zipfile
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory

from defusedxml import ElementTree
from django.conf import settings
from PIL import Image, ImageSequence
from rest_framework.exceptions import ValidationError
from .inspection import inspection_blocker

OFFICE_FORMATS = {'.doc', '.docx', '.docm', '.xls', '.xlsx', '.xlsm', '.ppt', '.pptx', '.pptm', '.odt', '.ods', '.odp', '.rtf', '.odg', '.vsd', '.vsdx'}
TEXT_FORMATS = {'.txt', '.csv', '.log', '.md', '.json', '.xml', '.yaml', '.yml', '.html', '.htm', '.css', '.js', '.py', '.ini', '.sql'}
IMAGE_FORMATS = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.tif', '.tiff', '.ico'}


def email_text(body):
    message = BytesParser(policy=policy.default).parsebytes(body)
    part = message.get_body(preferencelist=('plain',))
    value = '\n'.join(f'{key}: {message.get(key, "")}' for key in ['Subject', 'From', 'To', 'Date']) + '\n\n'
    if part:
        value += str(part.get_content())
    elif html := message.get_body(preferencelist=('html',)):
        class MailText(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.hidden = 0
                self.parts = []
            def handle_starttag(self, tag, attrs):
                if tag in {'script', 'style', 'head'}:
                    self.hidden += 1
                if not self.hidden and tag in {'br', 'p', 'div', 'tr', 'li'}:
                    self.parts.append('\n')
            def handle_endtag(self, tag):
                if tag in {'script', 'style', 'head'}:
                    self.hidden = max(0, self.hidden - 1)
            def handle_data(self, data):
                if not self.hidden:
                    self.parts.append(data)
        parser = MailText()
        parser.feed(str(html.get_content()))
        value += ''.join(parser.parts)
    else:
        value += 'No displayable message body. Open the original in your mail application.'
    names = [str(part.get_filename() or 'attachment') for part in message.iter_attachments()]
    if names:
        value += '\n\nAttachments:\n' + '\n'.join(names)
    return value


def verified_bytes(version):
    if version.document.record_status == 'disposed':
        raise ValidationError('Retrieval is blocked after disposition.')
    if blocker := inspection_blocker(version):
        raise ValidationError(blocker)
    with version.file.open('rb') as file:
        body = file.read(20 * 1024 * 1024 + 1)
    if len(body) > 20 * 1024 * 1024 or hashlib.sha256(body).hexdigest() != version.sha256:
        raise ValidationError('File integrity verification failed or the interactive size limit was exceeded.')
    return body


def office_pdf(body, suffix):
    command = shutil.which(getattr(settings, 'RECORDS_OFFICE_CONVERTER', 'soffice'))
    if not command:
        return None
    with TemporaryDirectory(prefix='edrms-preview-') as directory:
        root = Path(directory)
        source = root / ('source'+suffix)
        source.write_bytes(body)
        profile = root / 'profile'
        profile.mkdir()
        # Verified LibreOffice Common/Security/Scripting properties. This is
        # defense in depth; the operator must still isolate filesystem/network.
        properties = {'MacroSecurityLevel': '3', 'DisableMacrosExecution': 'true',
                      'DisableActiveContent': 'true', 'BlockUntrustedRefererLinks': 'true'}
        xml = '<?xml version="1.0"?><oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
        xml += ''.join(f'<prop oor:name="{name}" oor:op="fuse"><value>{value}</value></prop>' for name, value in properties.items())
        (profile / 'registrymodifications.xcu').write_text(xml + '</item></oor:items>')
        try:
            subprocess.run([command, '-env:UserInstallation='+profile.as_uri(), '--headless', '--norestore',
                '--convert-to', 'pdf', '--outdir', str(root), str(source)], check=True, timeout=90, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            raise ValidationError('The configured Office preview converter could not render this file. Download the original or contact the administrator.')
        target = root / 'source.pdf'
        if not target.is_file() or target.stat().st_size > 20 * 1024 * 1024:
            raise ValidationError('The Office preview is unavailable or exceeds the interactive size limit.')
        return target.read_bytes()


def office_text(body, suffix):
    """Read bounded OOXML/ODF text without executing formulas, macros or links."""
    import re
    import posixpath
    if suffix not in {'.docx', '.xlsx', '.pptx', '.odt', '.ods', '.odp'}:
        return None
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        consumed = 0
        def xml(name):
            nonlocal consumed
            info = archive.getinfo(name)
            consumed += info.file_size
            if info.file_size > 4 * 1024 * 1024 or consumed > 16 * 1024 * 1024:
                raise ValidationError('Office text exceeds the bounded preview limit.')
            return ElementTree.fromstring(archive.read(info))
        if suffix == '.docx':
            root = xml('word/document.xml')
            ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            def current_text(node):
                # Compare the final text of tracked revisions, not deleted words
                # that remain in the package for review. XML indentation is not text.
                if node.tag in {ns+'del', ns+'moveFrom'}:
                    return ''
                if node.tag == ns+'t':
                    return node.text or ''
                if node.tag == ns+'tab':
                    return '\t'
                if node.tag in {ns+'br', ns+'cr'}:
                    return '\n'
                return ''.join(current_text(child) for child in node)
            value = '\n'.join(current_text(p) for p in root.iter(ns+'p'))
            note = 'Text-only Word preview; page layout, drawings and some fields require the Office converter or original application.'
        elif suffix == '.pptx':
            names = sorted((n for n in archive.namelist() if re.fullmatch(r'ppt/slides/slide[0-9]+\.xml', n)), key=lambda n: int(re.search(r'([0-9]+)\.xml$', n)[1]))[:50]
            ns = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
            value = '\n\n'.join(f'Slide {index + 1}\n' + '\n'.join(''.join(p.itertext()) for p in xml(name).iter(ns+'p')) for index, name in enumerate(names))
            note = 'Text-only PowerPoint preview; up to 50 slide parts in file order. Images, charts, animations and layout require the Office converter or original application.'
        elif suffix == '.xlsx':
            ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
            shared = []
            if 'xl/sharedStrings.xml' in archive.namelist():
                for item in xml('xl/sharedStrings.xml').iter(ns+'si'):
                    if len(shared) >= 20000:
                        break
                    shared.append(''.join(item.itertext()))
            names = sorted((n for n in archive.namelist() if re.fullmatch(r'xl/worksheets/sheet[0-9]+\.xml', n)), key=lambda n: int(re.search(r'([0-9]+)\.xml$', n)[1]))[:3]
            labels = {}
            if 'xl/workbook.xml' in archive.namelist() and 'xl/_rels/workbook.xml.rels' in archive.namelist():
                relations = {item.get('Id'): item.get('Target', '') for item in xml('xl/_rels/workbook.xml.rels') if item.get('TargetMode') != 'External'}
                ordered = []
                for sheet in xml('xl/workbook.xml').iter(ns+'sheet'):
                    target = relations.get(sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'), '')
                    target = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/'+target)
                    if re.fullmatch(r'xl/worksheets/sheet[0-9]+\.xml', target) and target in archive.namelist() and target not in ordered:
                        ordered.append(target)
                        labels[target] = sheet.get('name', target.rsplit('/', 1)[-1])[:255]
                if ordered:
                    names = ordered[:3]
            sections = []
            for name in names:
                lines = [labels.get(name, 'Worksheet ' + re.search(r'([0-9]+)\.xml$', name)[1])]
                for index, row in enumerate(xml(name).iter(ns+'row')):
                    if index >= 200:
                        break
                    cells = []
                    for cell in list(row)[:30]:
                        item = cell.find(ns+'v')
                        value = item.text or '' if item is not None else ''
                        if cell.get('t') == 's':
                            value = shared[int(value)] if value.isdigit() and int(value) < len(shared) else '[shared text beyond preview limit]'
                        elif cell.get('t') == 'inlineStr':
                            value = ''.join(cell.find(ns+'is').itertext()) if cell.find(ns+'is') is not None else ''
                        elif not value and cell.find(ns+'f') is not None:
                            value = '=' + (cell.find(ns+'f').text or '')
                        cells.append(f'{cell.get("r", "cell")}: {value}')
                    lines.append(' | '.join(cells))
                sections.append('\n'.join(lines))
            value = '\n\n'.join(sections)
            note = 'Raw Excel values; first 3 worksheet parts, 200 rows and 30 cells per row. Dates may be serial numbers; formulas are not recalculated. Layout requires the Office converter or original application.'
        elif suffix in {'.odt', '.ods', '.odp'}:
            root = xml('content.xml')
            ns = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'
            value = '\n'.join(''.join(node.itertext()) for node in root.iter() if node.tag in {ns+'p', ns+'h'})
            note = 'Text-only OpenDocument preview; images, formatting, spreadsheet calculations and page layout require the Office converter or original application.'
        else:
            return None
    return value[:200000].encode(), 'text/plain; charset=utf-8', 'text', note + ' Up to 200,000 characters.'


def preview_bytes(version):
    body = verified_bytes(version)
    suffix = Path(version.original_name).suffix.lower()
    if suffix == '.pdf':
        return body, 'application/pdf', 'pdf', ''
    if suffix in TEXT_FORMATS:
        encoding = 'utf-16' if body.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
        value = body.decode(encoding, errors='replace')
        return value[:200000].encode(), 'text/plain; charset=utf-8', 'text', 'Text preview is limited to 200,000 characters.' if len(value) > 200000 else ''
    if suffix == '.eml':
        value = email_text(body)
        return value[:200000].encode(), 'text/plain; charset=utf-8', 'text', 'Email text preview (up to 200,000 characters); original formatting and attachments remain in the downloaded MIME file.'
    if suffix in IMAGE_FORMATS:
        frames = []
        try:
            with Image.open(io.BytesIO(body)) as source:
                count = getattr(source, 'n_frames', 1)
                pixels = 0
                for frame in ImageSequence.Iterator(source):
                    pixels += frame.width * frame.height
                    if pixels > 50_000_000 or len(frames) >= 50:
                        break
                    frames.append(frame.convert('RGB'))
            if not frames:
                raise ValueError()
            result = io.BytesIO()
            if count > 1 and suffix in {'.tif', '.tiff'}:
                frames[0].save(result, format='PDF', save_all=True, append_images=frames[1:])
                if result.tell() > 20 * 1024 * 1024:
                    raise ValueError('Preview exceeds size limit')
                return result.getvalue(), 'application/pdf', 'pdf', 'TIFF preview; at most 50 pages and 50 million pixels.'
            frames[0].thumbnail((2400,2400))
            frames[0].save(result, format='PNG')
            return result.getvalue(), 'image/png', 'image', 'Image preview; original resolution is retained in the download.'
        except (OSError, ValueError, Image.DecompressionBombError):
            raise ValidationError('This image cannot be safely previewed. Download the original for a supported desktop viewer.')
        finally:
            for frame in frames:
                frame.close()
    if suffix in {'.mp3','.wav','.ogg','.m4a','.mp4','.webm'}:
        kinds = {'.mp3':'audio/mpeg','.wav':'audio/wav','.ogg':'audio/ogg','.m4a':'audio/mp4','.mp4':'video/mp4','.webm':'video/webm'}
        return body, kinds[suffix], 'video' if suffix in {'.mp4','.webm'} else 'audio', 'Playback depends on browser codec support.'
    if suffix in OFFICE_FORMATS:
        converted = office_pdf(body, suffix)
        if converted is not None:
            return converted, 'application/pdf', 'pdf', 'Rendered Office preview; the original remains unchanged.'
        fallback = office_text(body, suffix)
        if fallback:
            return fallback
        raise ValidationError('Configure the private Office preview converter for this format, or download the original. Microsoft 365 editing is available when connected.')
    raise ValidationError('This format needs a specialist viewer. The original can be downloaded; no universal format renderer is configured.')
