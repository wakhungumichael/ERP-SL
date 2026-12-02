"""Provider contract for controlled external editing working copies.

Providers only handle temporary files. Document permissions, checkout and
version commits remain the responsibility of the records service.
The controller must call office_policy.prepare_working_copy before uploading.
New adapters must verify DOCX tracking support before advertising it in admin.
"""
from typing import Protocol
from urllib.parse import quote
import uuid

from rest_framework.exceptions import ValidationError
from . import microsoft


class EditingProvider(Protocol):
    def create_working_copy(self, tenant_id: int, suffix: str, body: bytes) -> tuple[str, str]: ...
    def read_working_copy(self, item_id: str) -> bytes: ...
    def delete_working_copy(self, item_id: str) -> None: ...


class Microsoft365Provider:
    def __init__(self, identity):
        self.identity = identity

    def create_working_copy(self, tenant_id, suffix, body):
        if suffix not in {".docx", ".xlsx", ".pptx"}:
            raise ValidationError("Microsoft 365 supports DOCX, XLSX and PPTX working copies.")
        item = microsoft.graph(self.identity, f"/me/drive/root:/EDRMS-{tenant_id}-{uuid.uuid4().hex}{suffix}:/content", "PUT", body)
        item_id = str(item.get("id", ""))[:500]
        web_url = str(item.get("webUrl", ""))[:2000]
        return item_id, web_url

    def read_working_copy(self, item_id):
        return microsoft.graph(self.identity, "/me/drive/items/" + quote(item_id, safe="") + "/content", binary=True, download=True)

    def delete_working_copy(self, item_id):
        microsoft.graph(self.identity, "/me/drive/items/" + quote(item_id, safe=""), "DELETE")


def provider_for(identity) -> EditingProvider:
    return Microsoft365Provider(identity)
