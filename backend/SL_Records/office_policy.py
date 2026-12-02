"""Organization policy shared by Office editing adapters; originals are immutable."""
from io import BytesIO
from pathlib import PurePosixPath
import zipfile

from lxml import etree
from rest_framework.exceptions import ValidationError
from .models import OfficeEditingPolicy

WORD = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
STRICT_WORD = 'http://purl.oclc.org/ooxml/wordprocessingml/main'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
SETTINGS_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings'
TYPES = 'http://schemas.openxmlformats.org/package/2006/content-types'
SETTINGS_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml'
LIMIT = 20 * 1024 * 1024


def auto_tracking(tenant):
    value = OfficeEditingPolicy.objects.filter(tenant=tenant).values_list('auto_track_changes', flat=True).first()
    return True if value is None else value


def onlyoffice_review(tenant, suffix):
    # Omit the override when disabled: preserve tracking already in a document.
    return {'review': {'trackChanges': True, 'reviewDisplay': 'markup'}} if suffix == 'docx' and auto_tracking(tenant) else {}


def prepare_working_copy(tenant, suffix, body):
    """Adapters call this before upload. Word's setting is a default, not a lock.

    Future providers must verify that they honor DOCX revision settings before
    advertising this capability. Other formats retain their existing settings.
    """
    if suffix != '.docx' or not auto_tracking(tenant):
        return body
    return enable_word_tracking(body)


def enable_word_tracking(body):
    """Set trackRevisions on a temporary DOCX, preserving all unrelated parts."""
    try:
        with zipfile.ZipFile(BytesIO(body)) as source:
            infos = source.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or len(names) > 5000 or sum(info.file_size for info in infos) > 80 * 1024 * 1024:
                raise ValueError('Package exceeds preparation limits.')
            if any(name.startswith('_xmlsignatures/') for name in names):
                raise ValidationError('This signed Word package cannot be prepared for automatic tracking. Use an unsigned editable copy.')
            parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
            def xml(name, tag, namespace):
                if name not in names:
                    return etree.Element('{'+namespace+'}'+tag, nsmap={None: namespace})
                if source.getinfo(name).file_size > 4 * 1024 * 1024:
                    raise ValueError('XML part exceeds preparation limit.')
                root = etree.fromstring(source.read(name), parser)
                if root.getroottree().docinfo.doctype or root.tag != '{'+namespace+'}'+tag:
                    raise ValueError('Unexpected Office XML.')
                return root
            # Resolve the settings part through its relationship, not a guessed path.
            relations = xml('word/_rels/document.xml.rels', 'Relationships', REL)
            links = [item for item in relations if item.get('Type', '').endswith('/settings')]
            if len(links) > 1 or (links and links[0].get('TargetMode') == 'External'):
                raise ValueError('Unsupported settings relationship.')
            settings_path = 'word/settings.xml'
            word_namespace = WORD
            if links:
                target = links[0].get('Target', '')
                if target.startswith('/'):
                    settings_path = target.lstrip('/')
                else:
                    settings_path = 'word/' + target
                if '..' in PurePosixPath(settings_path).parts or not settings_path.startswith('word/') or '\\' in settings_path:
                    raise ValueError('Unexpected settings part location.')
                if links[0].get('Type', '').startswith('http://purl.oclc.org/'):
                    word_namespace = STRICT_WORD
            else:
                if 'word/document.xml' not in names:
                    raise ValueError('Missing Word document part.')
                # A relationship is necessary even for a minimal DOCX without settings.
                used = {item.get('Id') for item in relations}
                identifier = 'rIdEdRmsSettings'
                while identifier in used:
                    identifier += '1'
                etree.SubElement(relations, '{'+REL+'}Relationship', Id=identifier, Type=SETTINGS_REL, Target='settings.xml')
            document_settings = xml(settings_path, 'settings', word_namespace)
            tag = '{'+word_namespace+'}trackRevisions'
            tracking = document_settings.find(tag)
            if tracking is not None and tracking.get('{'+word_namespace+'}val', 'true') in {'true', '1', 'on'} and links:
                return body
            if tracking is None:
                tracking = etree.Element(tag)
                # trackRevisions follows revisionView and precedes later settings.
                preceding = {'writeProtection', 'view', 'zoom', 'removePersonalInformation', 'removeDateAndTime',
                    'doNotDisplayPageBoundaries', 'displayBackgroundShape', 'printPostScriptOverText', 'printFractionalCharacterWidth',
                    'printFormsData', 'embedTrueTypeFonts', 'embedSystemFonts', 'saveSubsetFonts', 'saveFormsData',
                    'mirrorMargins', 'alignBordersAndEdges', 'bordersDoNotSurroundHeader', 'bordersDoNotSurroundFooter',
                    'gutterAtTop', 'hideSpellingErrors', 'hideGrammaticalErrors', 'activeWritingStyle', 'proofState',
                    'formsDesign', 'attachedTemplate', 'linkStyles', 'stylePaneFormatFilter', 'stylePaneSortMethod',
                    'documentType', 'mailMerge', 'revisionView'}
                index = 0
                for child in document_settings:
                    if etree.QName(child).localname not in preceding:
                        break
                    index += 1
                document_settings.insert(index, tracking)
            tracking.set('{'+word_namespace+'}val', 'true')
            content_types = xml('[Content_Types].xml', 'Types', TYPES)
            part_name = '/' + settings_path
            overrides = [item for item in content_types if item.get('PartName') == part_name]
            if overrides:
                overrides[0].set('ContentType', SETTINGS_TYPE)
            else:
                etree.SubElement(content_types, '{'+TYPES+'}Override', PartName=part_name, ContentType=SETTINGS_TYPE)
            replacements = {settings_path: document_settings, '[Content_Types].xml': content_types,
                'word/_rels/document.xml.rels': relations}
            replacements = {name: etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True) for name, root in replacements.items()}
            output = BytesIO()
            with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as target:
                for info in infos:
                    target.writestr(info, replacements.pop(info.filename) if info.filename in replacements else source.read(info))
                for name, data in replacements.items():
                    target.writestr(name, data)
            if output.tell() > LIMIT:
                raise ValueError('Prepared copy exceeds upload limit.')
            return output.getvalue()
    except ValidationError:
        raise
    except (zipfile.BadZipFile, KeyError, ValueError, OSError, RuntimeError, NotImplementedError, etree.LxmlError):
        raise ValidationError('Automatic tracking could not prepare this Word file. Check that it is a valid editable DOCX.')
