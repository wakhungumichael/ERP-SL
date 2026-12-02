import hashlib

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from Platform_Core.models import Tenant
from SL_Projects.models import ProjectDocument, TaskAttachment
from SL_Records.models import Document, DocumentLink, DocumentVersion
from SL_Records.services import event, next_reference


class Command(BaseCommand):
    help = "Preview or adopt existing project files into the private repository, preserving logical attachment IDs."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            tenant = Tenant.objects.get(code=options["tenant"])
        except Tenant.DoesNotExist:
            raise CommandError("Organization not found.")
        count = 0
        for model, lookup in [(ProjectDocument, "project__tenant"), (TaskAttachment, "task__tenant")]:
            for attachment in model.objects.filter(**{lookup: tenant}, repository_document__isnull=True).order_by("pk"):
                if not options["apply"]:
                    count += 1
                    continue
                with transaction.atomic():
                    attachment = model.objects.select_for_update().get(pk=attachment.pk)
                    if attachment.repository_document_id:
                        continue
                    context = attachment.project if model is ProjectDocument else attachment.task
                    actor = attachment.uploaded_by or context.created_by
                    if not actor:
                        raise CommandError(f"Attachment {model.__name__}:{attachment.pk} needs an uploading user before adoption.")
                    old_storage, old_name = attachment.file.storage, attachment.file.name
                    try:
                        source = attachment.file.open("rb")
                    except (OSError, ValueError):
                        raise CommandError(f"Attachment {model.__name__}:{attachment.pk} has an unavailable file. No changes committed for this attachment.")
                    with source:
                        digest = hashlib.sha256()
                        for chunk in source.chunks():
                            digest.update(chunk)
                        source.seek(0)
                        document = Document.objects.create(tenant=tenant, branch=context.branch, reference=next_reference(tenant), title=attachment.original_name, owner=actor, created_by=actor, project_access_only=True, current_version=1)
                        DocumentLink.objects.create(document=document, **{"project" if model is ProjectDocument else "task": context})
                        version = DocumentVersion.objects.create(document=document, number=1, file=File(source, name=attachment.original_name), original_name=attachment.original_name,
                            content_type=attachment.content_type, size_bytes=attachment.size_bytes, sha256=digest.hexdigest(), change_reason="Adopted existing project attachment", uploaded_by=actor)
                        attachment.repository_document, attachment.file = document, version.file.name
                        attachment.save(update_fields=["repository_document", "file"])
                        event(document, actor, "legacy_adopted", f"Preserved attachment {model.__name__}:{attachment.pk}; original timestamp {attachment.created_at.isoformat()}.")
                        # Remove the formerly public copy only after the new private reference commits.
                        transaction.on_commit(lambda storage=old_storage, name=old_name: storage.delete(name))
                        count += 1
        self.stdout.write(f"{'Adopted' if options['apply'] else 'Would adopt'} {count} attachment(s).")
