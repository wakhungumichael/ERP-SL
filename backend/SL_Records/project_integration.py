"""Keep project attachment interfaces while storing each new file only once."""
from django.db import transaction

from .models import Document, DocumentLink
from .services import add_version, event, next_reference


@transaction.atomic
def capture_project_file(*, actor, upload, project=None, task=None):
    tenant = task.tenant if task else project.tenant
    branch = task.branch if task else project.branch
    document = Document.objects.create(
        tenant=tenant, branch=branch, reference=next_reference(tenant),
        title=upload.name[:255], owner=actor, created_by=actor, project_access_only=True,
    )
    DocumentLink.objects.create(document=document, project=project, task=task)
    event(document, actor, "captured", "Captured through Projects & Tasks.")
    version = add_version(document, upload, actor, reason="Initial project upload", preserve_project_upload=True)
    return document, version
