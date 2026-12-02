import hashlib
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from Platform_Core.models import OrganizationMembership

from SL_Records import models as m, microsoft as ms
from SL_Records.access import require, require_edit
from SL_Records.capture import get_profile, profile_defaults, profile_snapshot
from SL_Records.connectors import active_actor, digest
from SL_Records.preview import verified_bytes
from SL_Records.services import add_version, ensure_mutable, event, next_reference
from SL_Records.editing_providers import provider_for
from SL_Records.office_policy import prepare_working_copy
from .serializers import DocumentSerializer
from .views import RecordsAPIView


def identity_for(view):
    require(view.request.user, "view_document")
    return m.MicrosoftIdentity.objects.get_or_create(tenant=view.tenant, user=view.request.user)[0]


class MicrosoftSettingsAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        config = m.MicrosoftConnection.objects.filter(tenant=self.tenant).first()
        identity = m.MicrosoftIdentity.objects.filter(tenant=self.tenant, user=request.user).first()
        data = {"outlook_enabled": False, "office_enabled": False}
        if config:
            data = {field: getattr(config, field) for field in ["directory_id", "client_id", "outlook_enabled", "office_enabled"]}
        data.update({"connected": bool(identity and identity.encrypted_cache and config and identity.config_fingerprint == ms.fingerprint(config)),
            "operator_ready": bool(settings.RECORDS_CONNECTOR_KEY and settings.RECORDS_MICROSOFT_SECRETS.get(self.tenant.code)),
            "redirect_uri": settings.RECORDS_PUBLIC_URL + "/api/records/microsoft/callback/"})
        return Response(data)

    @transaction.atomic
    def post(self, request):
        require(request.user, "manage_record_configuration")
        try:
            values = {"directory_id": uuid.UUID(str(request.data.get("directory_id"))), "client_id": uuid.UUID(str(request.data.get("client_id")))}
        except (ValueError, TypeError, AttributeError):
            raise ValidationError("Provide valid Microsoft directory and application UUIDs.")
        for name in ["outlook_enabled", "office_enabled"]:
            if not isinstance(request.data.get(name), bool):
                raise ValidationError({name: "Choose enabled or disabled."})
            values[name] = request.data[name]
        # Configuration changes invalidate existing consent/cache on purpose.
        m.MicrosoftConnection.objects.update_or_create(tenant=self.tenant, defaults=values)
        m.MicrosoftIdentity.objects.filter(tenant=self.tenant).update(encrypted_cache="", encrypted_flow="", flow_state_hash=None)
        from Platform_Core.audit import log_business_event
        log_business_event(event_group="system", event_type="records_microsoft_configuration", actor=request.user, tenant=self.tenant,
            metadata={"outlook_enabled": values["outlook_enabled"], "office_enabled": values["office_enabled"]})
        return self.get(request)


class MicrosoftConnectAPIView(RecordsAPIView):
    def post(self, request):
        require(request.user, "view_document")
        with transaction.atomic():
            identity = identity_for(self)
            identity = m.MicrosoftIdentity.objects.select_for_update().get(pk=identity.pk)
            return Response({"url": ms.begin(identity)})

    def delete(self, request):
        identity = identity_for(self)
        identity.encrypted_cache = identity.encrypted_flow = ""
        identity.flow_state_hash = None
        identity.save()
        return Response(status=204)


class MicrosoftOfficeHealthAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        if not ms.configuration(self.tenant).office_enabled:
            raise ValidationError("Microsoft 365 editing is disabled for this organization.")
        identity = identity_for(self)
        drive = ms.graph(identity, "/me/drive?$select=id,driveType")
        if not drive.get("id"):
            raise ValidationError("Microsoft did not return a usable OneDrive for this account.")
        return Response({"status": "reachable", "drive_type": drive.get("driveType", "unknown"),
                         "note": "OneDrive responded for your account. Editing licence and save permissions still require a real editing test."})


class MicrosoftCallbackAPIView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        # A form POST keeps authorization codes out of access-log query strings.
        outcome = "failed"
        with transaction.atomic():
            identity = m.MicrosoftIdentity.objects.select_for_update().select_related("tenant", "user").filter(
                flow_state_hash=digest(str(request.data.get("state", "")))).first()
            if identity and identity.flow_created_at and identity.flow_created_at > timezone.now() - timedelta(minutes=10):
                flow = ms.unseal(identity.encrypted_flow)
                identity.encrypted_flow, identity.flow_state_hash = "", None
                identity.save(update_fields=["encrypted_flow", "flow_state_hash"])
                try:
                    active_actor(identity.user, identity.tenant)
                    config = ms.configuration(identity.tenant)
                    if identity.config_fingerprint != ms.fingerprint(config):
                        raise ValidationError("Configuration changed.")
                    app, cache = ms.application(config, identity)
                    result = app.acquire_token_by_auth_code_flow(flow, dict(request.data.items()))
                    if "access_token" in result:
                        identity.encrypted_cache = ms.seal(cache.serialize())
                        identity.save(update_fields=["encrypted_cache"])
                        outcome = "connected"
                except (ValueError, ValidationError, ms.requests.RequestException):
                    pass
        return HttpResponseRedirect(settings.RECORDS_PUBLIC_URL + "/records/integrations?microsoft=" + outcome)


class OutlookAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "add_document")
        identity = identity_for(self)
        if not ms.configuration(self.tenant).outlook_enabled:
            raise ValidationError("Outlook import is disabled for this organization.")
        page = str(request.query_params.get("page", "1"))
        if not page.isdigit() or not 1 <= int(page) <= 100:
            raise ValidationError("Choose a page from 1 to 100.")
        response = ms.graph(identity, "/me/messages?$select=id,subject,from,receivedDateTime,hasAttachments&$orderby=receivedDateTime%20desc&$top=20&$skip=" + str((int(page)-1)*20))
        return Response({"results": response.get("value", []), "has_more": bool(response.get("@odata.nextLink")), "page": int(page)})

    def post(self, request):
        require(request.user, "add_document")
        identity = identity_for(self)
        if not ms.configuration(self.tenant).outlook_enabled:
            raise ValidationError("Outlook import is disabled for this organization.")
        message_id = str(request.data.get("message_id", ""))
        if not message_id or len(message_id) > 2000:
            raise ValidationError("Choose a message from your connected mailbox.")
        source_hash = digest(message_id)
        prior = m.MailImport.objects.filter(identity=identity, source_hash=source_hash).first()
        if prior:
            self.document(prior.document_id)
            return Response({"id": prior.document_id, "replayed": True})
        profile = get_profile(self.tenant, request.data.get("capture_profile"))
        message = ms.graph(identity, "/me/messages/"+quote(message_id, safe="")+"?$select=subject,from,receivedDateTime")
        body = ms.graph(identity, "/me/messages/"+quote(message_id, safe="")+"/$value", binary=True)
        with transaction.atomic():
            m.MicrosoftIdentity.objects.select_for_update().get(pk=identity.pk)
            prior = m.MailImport.objects.filter(identity=identity, source_hash=source_hash).first()
            if prior:
                self.document(prior.document_id)
                return Response({"id": prior.document_id, "replayed": True})
            active_actor(request.user, self.tenant)
            require(request.user, "add_document")
            membership = OrganizationMembership.objects.get(user=request.user, tenant=self.tenant, is_active=True)
            values = {"title": (message.get("subject") or "Imported Outlook email")[:255], "document_type": "Email",
                "branch": profile.branch_id if profile and profile.branch_id else membership.branch_id,
                "confidentiality": profile.confidentiality if profile else "confidential",
                "sender": (((message.get("from") or {}).get("emailAddress") or {}).get("address") or "")[:255], "direction": "incoming"}
            if profile:
                values = profile_defaults(profile, values)
            serializer = DocumentSerializer(data=values, context=self.context())
            serializer.is_valid(raise_exception=True)
            reference = next_reference(self.tenant, direction="incoming", document_type="Email")
            document = serializer.save(tenant=self.tenant, reference=reference, owner=request.user, created_by=request.user,
                capture_settings=profile_snapshot(profile) if profile else {})
            event(document, request.user, "captured", "Imported selected Outlook message; original MIME includes attachments.")
            add_version(document, SimpleUploadedFile("outlook-message.eml", body, content_type="message/rfc822"), request.user, reason="Outlook import")
            m.MailImport.objects.create(identity=identity, source_hash=source_hash, document=document)
        return Response({"id": document.pk}, status=201)


def session_data(session):
    return {"id": session.pk, "status": session.status, "web_url": session.web_url, "document": session.document_id,
            "can_recover": session.status == "preparing" and session.created_at <= timezone.now() - timedelta(minutes=10)}


def audit_office_session(session, action):
    from Platform_Core.audit import log_business_event
    log_business_event(event_group="data_lifecycle", event_type=f"records_office_{action}",
        tenant=session.tenant, actor=session.user, obj=session.document, branch=session.document.branch,
        note="Microsoft editing session action.", metadata={"session_id": session.pk, "status": session.status})


def release_checkout(session):
    document = m.Document.objects.select_for_update().get(pk=session.document_id)
    if document.checked_out_by_id == session.user_id and document.checked_out_at == session.checkout_at:
        document.checked_out_by = document.checked_out_at = None
        document.save()
        event(document, session.user, "checkin", "Released Microsoft 365 working copy checkout.")


def cleanup(session, identity):
    try:
        if session.item_id:
            provider_for(identity).delete_working_copy(session.item_id)
        session.status = "closed"
    except ValidationError:
        session.status = "cleanup_pending"
    session.save(update_fields=["status", "item_id"])
    audit_office_session(session, "cleanup")


class OfficeSessionsAPIView(RecordsAPIView):
    def get(self, request, pk):
        document = self.document(pk)
        require(request.user, "change_document")
        require_edit(request.user, document)
        return Response([session_data(s) for s in m.OfficeEditSession.objects.filter(tenant=self.tenant, document_id=pk, user=request.user).exclude(status="closed").order_by("-pk")[:10]])

    def post(self, request, pk):
        require(request.user, "change_document")
        identity = identity_for(self)
        if not ms.configuration(self.tenant).office_enabled:
            raise ValidationError("Microsoft 365 editing is disabled for this organization.")
        if request.data.get("consent") is not True:
            raise ValidationError("Confirm uploading a working copy to your organization's Microsoft 365 account.")
        with transaction.atomic():
            document = self.document(pk, lock=True)
            require_edit(request.user, document)
            ensure_mutable(document)
            if document.legal_holds.filter(released_at__isnull=True).exists():
                raise ValidationError("A legal hold prevents starting an external editing session.")
            if document.checked_out_by_id:
                raise ValidationError("Check in the existing checkout before starting an Office session.")
            version = get_object_or_404(document.versions, number=document.current_version)
            suffix = Path(version.original_name).suffix.lower()
            if suffix not in {".docx", ".xlsx", ".pptx"}:
                raise ValidationError("Browser Office editing supports DOCX, XLSX and PPTX. Use the original desktop application for other formats.")
            body = verified_bytes(version)
            body = prepare_working_copy(self.tenant, suffix, body)
            document.checked_out_by, document.checked_out_at = request.user, timezone.now()
            document.save()
            event(document, request.user, "checkout", "Microsoft 365 editing")
            session = m.OfficeEditSession.objects.create(tenant=self.tenant, user=request.user, document=document,
                version=document.current_version, revision=document.revision, checkout_at=document.checked_out_at,
                working_copy_sha256=hashlib.sha256(body).hexdigest())
        try:
            session.item_id, session.web_url = provider_for(identity).create_working_copy(self.tenant.pk, suffix, body)
            if not session.item_id or not ms.trusted_office_url(session.web_url):
                raise ValidationError("Microsoft did not return a valid Office working-copy link.")
            interrupted = False
            with transaction.atomic():
                locked = m.OfficeEditSession.objects.select_for_update().get(pk=session.pk)
                if locked.status != "preparing":
                    # A delayed upload completed after recovery. Record the
                    # item so it can be cleaned up; never reopen the session.
                    locked.item_id, locked.web_url = session.item_id, session.web_url
                    locked.status = "cleanup_pending"
                    locked.save(update_fields=["item_id", "web_url", "status"])
                    session = locked
                    interrupted = True
                else:
                    locked.item_id, locked.web_url, locked.status = session.item_id, session.web_url, "ready"
                    locked.save(update_fields=["item_id", "web_url", "status"])
                    session = locked
            if interrupted:
                raise ValidationError("The preparation was recovered while Microsoft was responding. Cleanup will be attempted.")
            audit_office_session(session, "ready")
        except ValidationError:
            with transaction.atomic():
                release_checkout(session)
            if session.item_id:
                cleanup(session, identity)
            else:
                # A failed or timed-out upload may have reached Microsoft.
                # Without its ID the server cannot assert remote deletion.
                m.OfficeEditSession.objects.filter(pk=session.pk).update(status="recovery_pending")
                session.status = "recovery_pending"
                audit_office_session(session, "preparation_uncertain")
            raise
        return Response(session_data(session), status=201)


class OfficeSessionActionAPIView(RecordsAPIView):
    def post(self, request, pk, action):
        require(request.user, "change_document")
        session = get_object_or_404(m.OfficeEditSession, pk=pk, tenant=self.tenant, user=request.user)
        document = self.document(session.document_id)
        require_edit(request.user, document)
        identity = identity_for(self)
        if action == "recover-preparation":
            with transaction.atomic():
                session = m.OfficeEditSession.objects.select_for_update().get(pk=session.pk)
                if session.status != "preparing" or session.created_at > timezone.now() - timedelta(minutes=10):
                    raise ValidationError("This preparation is not eligible for recovery yet.")
                release_checkout(session)
                session.status = "recovery_pending"
                session.save(update_fields=["status"])
                audit_office_session(session, "recovery")
            return Response(session_data(session))
        if action == "cleanup":
            if session.status != "cleanup_pending":
                raise ValidationError("No cleanup is pending.")
            cleanup(session, identity)
            return Response(session_data(session))
        if action not in {"save", "cancel"}:
            raise ValidationError("Unknown Office action.")
        if session.status == "closed" or session.status == "cleanup_pending":
            return Response(session_data(session))
        if session.status != "ready":
            raise ValidationError("This working copy is not ready. Check its Microsoft 365 upload before retrying.")
        if action == "save":
            ensure_mutable(document)
            if document.legal_holds.filter(released_at__isnull=True).exists():
                raise ValidationError("A legal hold prevents saving external edits. The working copy is retained.")
        body = provider_for(identity).read_working_copy(session.item_id) if action == "save" else None
        with transaction.atomic():
            session = m.OfficeEditSession.objects.select_for_update().get(pk=session.pk)
            if session.status != "ready":
                return Response(session_data(session))
            document = self.document(session.document_id, lock=True)
            require_edit(request.user, document)
            if action == "save":
                ensure_mutable(document)
                if document.legal_holds.filter(released_at__isnull=True).exists():
                    raise ValidationError("A legal hold prevents saving external edits. The working copy is retained.")
                if document.current_version != session.version or document.revision != session.revision or document.checked_out_by_id != request.user.pk or document.checked_out_at != session.checkout_at:
                    raise ValidationError("The EDRMS document changed. Your Microsoft working copy is retained; review the conflict before saving another version.")
                version = document.versions.get(number=session.version)
                if hashlib.sha256(body).hexdigest() != (session.working_copy_sha256 or version.sha256):
                    reason = str(request.data.get("reason", "")).strip()
                    if not reason:
                        raise ValidationError({"reason": "Describe the Office changes before saving a version."})
                    add_version(document, SimpleUploadedFile(version.original_name, body, content_type=version.content_type), request.user, reason=reason)
                else:
                    release_checkout(session)
            else:
                release_checkout(session)
            session.status = "cleanup_pending"
            session.save(update_fields=["status"])
        cleanup(session, identity)
        return Response(session_data(session))
