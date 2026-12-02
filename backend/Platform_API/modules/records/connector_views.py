"""Scanner job queue and narrow external document exchange API."""
import hashlib
import json
from datetime import timedelta
from pathlib import Path

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from SL_Records import models as m
from SL_Records.access import require
from SL_Records.capture import _capture_scan, SCAN_SUFFIXES
from SL_Records.connectors import active_actor, bounded_integer, current_role, digest, issue_secret, connector_event
from .views import RecordsAPIView, DocumentsAPIView, DocumentAPIView, DownloadAPIView, DocumentActionAPIView


def job_data(job):
    return {"id": job.pk, "station": job.station_id, "pages": job.pages, "status": job.status,
            "document": job.document_id, "error": job.error}


def paged_connections(request, queryset, fields, ordering_fields):
    from rest_framework.pagination import PageNumberPagination
    ordering = request.query_params.get("ordering", "name")
    if ordering not in ordering_fields | {f"-{field}" for field in ordering_fields}:
        raise ValidationError({"ordering": "Choose a supported connection sort order."})
    if query := request.query_params.get("q", "").strip():
        queryset = queryset.filter(name__icontains=query[:200])
    paginator = PageNumberPagination()
    paginator.page_size = 25
    paginator.page_size_query_param = "page_size"
    paginator.max_page_size = 100
    page = paginator.paginate_queryset(queryset.order_by(ordering, "pk").values(*fields), request)
    return paginator.get_paginated_response(list(page))


class StationsAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        fields = ("id", "name", "connection_type", "adapter", "device", "last_seen")
        if "page" in request.query_params:
            return paged_connections(request, m.ScannerStation.objects.filter(tenant=self.tenant, is_active=True), fields, {"name", "last_seen"})
        return Response(list(m.ScannerStation.objects.filter(tenant=self.tenant, is_active=True).values(*fields)))

    def post(self, request):
        require(request.user, "manage_record_configuration")
        name = str(request.data.get("name", "")).strip()[:180]
        if not name:
            raise ValidationError({"name": "Name this scanner workstation."})
        connection_type = request.data.get("connection_type", "")
        adapter = request.data.get("adapter", "")
        device = request.data.get("device", "")
        if connection_type not in ("", "driver", "network") or adapter not in ("", "wia", "sane"):
            raise ValidationError("Choose a supported scanner connection and adapter.")
        if not isinstance(device, str) or len(device) > 500:
            raise ValidationError({"device": "Device ID must be at most 500 characters."})
        device = device.strip()
        if any((connection_type, adapter, device)) and not all((connection_type, adapter, device)):
            raise ValidationError("Provide the connection type, adapter and device ID together.")
        secret, token_hash = issue_secret()
        station = m.ScannerStation.objects.create(tenant=self.tenant, name=name, token_hash=token_hash, connection_type=connection_type, adapter=adapter, device=device)
        connector_event(request.user, self.tenant, "station_registered", station)
        return Response({"id": station.pk, "name": name, "station_key": secret}, status=201)

    def delete(self, request, pk):
        require(request.user, "manage_record_configuration")
        with transaction.atomic():
            station = get_object_or_404(m.ScannerStation.objects.select_for_update(), tenant=self.tenant, pk=pk)
            station.is_active = False
            station.save(update_fields=["is_active"])
            station.scanjob_set.filter(status__in=["queued", "claimed"]).update(status="failed", error="Station connection revoked.")
            connector_event(request.user, self.tenant, "station_revoked", station)
        return Response(status=204)


class ScanJobsAPIView(RecordsAPIView):
    @transaction.atomic
    def delete(self, request, pk):
        require(request.user, "add_document")
        job = get_object_or_404(m.ScanJob.objects.select_for_update(), tenant=self.tenant, requested_by=request.user, pk=pk)
        if job.status not in {"queued", "claimed", "cancelled"}:
            raise ValidationError("This job has already finished.")
        job.status, job.error = "cancelled", "Cancelled. A running device may still finish; its local output is retained without repository capture."
        job.save()
        return Response(job_data(job))

    def get(self, request, pk):
        require(request.user, "add_document")
        job = get_object_or_404(m.ScanJob, tenant=self.tenant, requested_by=request.user, pk=pk)
        return Response(job_data(job))

    def post(self, request):
        require(request.user, "add_document")
        require(request.user, "view_document")
        with transaction.atomic():
            station = get_object_or_404(m.ScannerStation.objects.select_for_update(), tenant=self.tenant, is_active=True, pk=request.data.get("station"))
            profile = get_object_or_404(m.CaptureProfile, tenant=self.tenant, is_active=True, pk=request.data.get("profile"))
            pages = bounded_integer(request.data.get("pages", 1), "pages", 1, profile.max_pages)
            if not station.last_seen or station.last_seen < timezone.now() - timedelta(minutes=2):
                raise ValidationError("The scanner station is offline. Start its local agent, then retry.")
            if station.scanjob_set.filter(status__in=["queued", "claimed"]).count() >= 10:
                raise ValidationError("This scanner already has ten pending jobs.")
            job = m.ScanJob.objects.create(tenant=self.tenant, station=station, profile=profile, requested_by=request.user, pages=pages,
                request_role=current_role(request.user, self.tenant), profile_revision=profile.updated_at)
        return Response(job_data(job), status=201)


class StationAuthentication(BaseAuthentication):
    def authenticate(self, request):
        parts = get_authorization_header(request).decode(errors="replace").split()
        if len(parts) != 2 or parts[0] != "Scanner":
            raise AuthenticationFailed("Use the station's scoped Scanner credential.")
        station = m.ScannerStation.objects.filter(token_hash=digest(parts[1]), is_active=True).first()
        if not station:
            raise AuthenticationFailed("Station credential is invalid or revoked.")
        # Stations have no user privileges. Only this endpoint accepts them.
        return None, station

    def authenticate_header(self, request):
        return "Scanner"


class StationAgentAPIView(APIView):
    authentication_classes = [StationAuthentication]
    permission_classes = []

    @transaction.atomic
    def post(self, request):
        station = m.ScannerStation.objects.select_for_update().get(pk=request.auth.pk)
        if not station.is_active:
            raise AuthenticationFailed("Station revoked.")
        station.last_seen = timezone.now()
        station.save(update_fields=["last_seen"])
        if request.data.get("job"):
            job = get_object_or_404(m.ScanJob.objects.select_for_update(), station=station, pk=request.data["job"])
            if job.status in {"completed", "cancelled", "failed"}:
                return Response(job_data(job))
            if job.status != "claimed":
                raise ValidationError("This scan job is not awaiting a result.")
            if request.data.get("failed"):
                job.status, job.error = "failed", "Scanner could not complete the job. Check the local station log and device."
            else:
                active_actor(job.requested_by, station.tenant)
                require(job.requested_by, "add_document")
                if current_role(job.requested_by, station.tenant) != job.request_role:
                    raise PermissionDenied("The requesting officer's selected role changed. Request a new scan.")
                profile = m.CaptureProfile.objects.select_for_update().get(pk=job.profile_id)
                if not profile.is_active or job.pages > profile.max_pages or profile.updated_at != job.profile_revision:
                    raise ValidationError("The capture profile changed. Cancel and request a new scan.")
                upload = request.FILES.get("file")
                if not upload or Path(upload.name).suffix.lower() not in SCAN_SUFFIXES or not 0 < upload.size <= 20 * 1024 * 1024:
                    raise ValidationError("Return a nonempty supported scan file up to 20 MiB.")
                body = upload.read()
                sha = hashlib.sha256(body).hexdigest()
                prior = m.ScanReceipt.objects.filter(profile=profile, sha256=sha).first()
                if prior:
                    # Avoid leaking the identity of another officer's confidential scan.
                    from SL_Records.access import visible_documents
                    if not visible_documents(job.requested_by).filter(pk=prior.document_id).exists():
                        raise ValidationError("This scan was already captured; contact the records officer.")
                    job.document = prior.document
                else:
                    _capture_scan(profile, job.requested_by, upload.name, body, sha, reason=f"Scanner workstation job {job.pk}")
                    job.document = m.ScanReceipt.objects.get(profile=profile, sha256=sha).document
                job.status = "completed"
            job.save()
            return Response(job_data(job))
        # A lost station does not silently rescan an already-fed original.
        station.scanjob_set.filter(status="claimed", claimed_at__lt=timezone.now() - timedelta(minutes=30)).update(status="failed", error="Station result timed out. Check its local output before rescanning.")
        if station.scanjob_set.filter(status="claimed").exists():
            return Response({"job": None})
        job = station.scanjob_set.select_for_update().filter(status="queued").order_by("pk").first()
        if not job:
            return Response({"job": None})
        job.status, job.claimed_at = "claimed", timezone.now()
        job.save()
        return Response({"job": job_data(job)})


class IntegrationClientsAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "manage_record_configuration")
        if "page" in request.query_params:
            return paged_connections(request, m.IntegrationClient.objects.filter(tenant=self.tenant, user=request.user, is_active=True), ("id", "name", "scopes", "is_active"), {"name"})
        return Response(list(m.IntegrationClient.objects.filter(tenant=self.tenant, user=request.user).values("id", "name", "scopes", "is_active")))

    def post(self, request):
        require(request.user, "manage_record_configuration")
        scopes = request.data.get("scopes", [])
        if not isinstance(scopes, list) or not scopes or set(scopes) - {"read", "capture", "archive", "link"}:
            raise ValidationError("Choose read, capture, archive and/or link scopes.")
        if "capture" in scopes:
            require(request.user, "add_document")
        if "archive" in scopes:
            require(request.user, "change_document")
        if "link" in scopes:
            require(request.user, "change_document")
        name = str(request.data.get("name", "")).strip()[:180]
        if not name:
            raise ValidationError({"name": "Name the external system."})
        secret, token_hash = issue_secret()
        client = m.IntegrationClient.objects.create(tenant=self.tenant, user=request.user, name=name, token_hash=token_hash,
            role_name=current_role(request.user, self.tenant), scopes=sorted(set(scopes)))
        connector_event(request.user, self.tenant, "exchange_key_issued", client)
        return Response({"id": client.pk, "api_key": secret, "scopes": client.scopes}, status=201)

    def delete(self, request, pk):
        require(request.user, "manage_record_configuration")
        client = get_object_or_404(m.IntegrationClient, tenant=self.tenant, user=request.user, pk=pk)
        client.is_active = False
        client.save(update_fields=["is_active"])
        connector_event(request.user, self.tenant, "exchange_key_revoked", client)
        return Response(status=204)


class ExchangeAuthentication(BaseAuthentication):
    def authenticate(self, request):
        parts = get_authorization_header(request).decode(errors="replace").split()
        if len(parts) != 2 or parts[0] != "EDRMS":
            raise AuthenticationFailed("Use an EDRMS scoped API key.")
        client = m.IntegrationClient.objects.select_related("user", "tenant").filter(token_hash=digest(parts[1]), is_active=True).first()
        if not client:
            raise AuthenticationFailed("API key is invalid or revoked.")
        active_actor(client.user, client.tenant)
        if current_role(client.user, client.tenant) != client.role_name:
            raise PermissionDenied("The integration role changed; issue a new key after reviewing access.")
        scope = "read" if request.method in {"GET", "HEAD"} else "archive" if request.path.endswith("/archive/") else "link" if request.path.endswith("/references/") else "capture"
        if scope not in client.scopes:
            raise PermissionDenied("This API key does not allow this action.")
        return client.user, client

    def authenticate_header(self, request):
        return "EDRMS"


class ExchangeDocumentsAPIView(DocumentsAPIView):
    authentication_classes = [ExchangeAuthentication]

    @transaction.atomic
    def post(self, request):
        client = m.IntegrationClient.objects.select_for_update().get(pk=request.auth.pk)
        key = request.headers.get("Idempotency-Key", "")
        if not key or len(key) > 180:
            raise ValidationError("Provide an Idempotency-Key header (1–180 characters).")
        upload = request.FILES.get("file")
        if upload and upload.size > 20 * 1024 * 1024:
            raise ValidationError("The maximum upload is 20 MiB.")
        payload = request.data.get("data", None)
        try:
            payload = json.loads(payload) if isinstance(payload, str) else payload or dict(request.data)
            serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        except (TypeError, ValueError):
            raise ValidationError("Provide metadata JSON in the data part.")
        sha = hashlib.sha256(serialized.encode())
        if upload:
            sha.update(upload.name.encode())
            for chunk in upload.chunks():
                sha.update(chunk)
            upload.seek(0)
        fingerprint = sha.hexdigest()
        prior = m.ExchangeReceipt.objects.filter(client=client, key=key).first()
        if prior:
            if prior.fingerprint != fingerprint:
                return Response({"detail": "This idempotency key was used for different content."}, status=409)
            from SL_Records.access import visible_documents
            get_object_or_404(visible_documents(request.user), pk=prior.document_id)
            return Response({"id": prior.document_id, "replayed": True})
        response = super().post(request)
        m.ExchangeReceipt.objects.create(client=client, key=key, fingerprint=fingerprint, document_id=response.data["id"])
        return response


class ExchangeDocumentAPIView(DocumentAPIView):
    authentication_classes = [ExchangeAuthentication]
    http_method_names = ["get", "head", "options"]


class ExchangeDownloadAPIView(DownloadAPIView):
    authentication_classes = [ExchangeAuthentication]


class ExchangeArchiveAPIView(DocumentActionAPIView):
    authentication_classes = [ExchangeAuthentication]

    def post(self, request, pk):
        require(request.user, "change_document")
        return super().post(request, pk, "archive")
