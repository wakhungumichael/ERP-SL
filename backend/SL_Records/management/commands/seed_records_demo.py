"""Add repeatable, clearly marked EDMS examples without replacing user records."""
from datetime import timedelta
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import BaseCommand, CommandError, call_command
from django.db import transaction
from django.utils import timezone

from Platform_Core.models import (OrganizationMembership, Tenant, TenantBranch, WorkflowDefinition,
    WorkflowEntityBinding, WorkflowInboxItem, WorkflowNodeDefinition, WorkflowTransitionDefinition)
from SL_Projects.models import Project, ProjectTask
from SL_Records.models import (CaptureProfile, Classification, DataClass, Descriptor, Document, DocumentLink,
    LegalHold, MetadataField, RegistryEntry, RetentionSchedule, SavedSearch)
from SL_Records.services import add_version, event, sync_workflow
from SL_Records.workflows import approval_metadata


class Command(BaseCommand):
    help = "Add [DEMO] documents, files, correspondence and a review workflow to one existing organization."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--user", required=True, help="Existing active organization administrator who owns the examples.")
        parser.add_argument("--grant-superuser", help="Also make an existing platform superuser a member of this organization.")
        parser.add_argument("--skip-projects", action="store_true", help="Seed records only, without Projects & Tasks objects or links.")

    def handle(self, *args, **options):
        try:
            tenant = Tenant.objects.get(code=options["tenant"])
            actor = get_user_model().objects.get(username=options["user"], is_active=True)
        except (Tenant.DoesNotExist, get_user_model().DoesNotExist):
            raise CommandError("Choose an existing organization and active user.")
        if not OrganizationMembership.objects.filter(tenant=tenant, user=actor, is_active=True, is_org_admin=True).exists():
            raise CommandError("The example owner must be an administrator of the selected organization.")
        viewer = None
        if options.get("grant_superuser"):
            try:
                viewer = get_user_model().objects.get(username=options["grant_superuser"], is_superuser=True, is_active=True)
            except get_user_model().DoesNotExist:
                raise CommandError("The additional user must be an existing active platform superuser.")
        self.new_files = []
        try:
            with transaction.atomic():
                created = self.seed(tenant, actor, viewer, include_projects=not options["skip_projects"])
        except Exception:
            for field in self.new_files:
                field.delete(save=False)
            raise
        self.stdout.write(self.style.SUCCESS(f"{created} demo documents created for {tenant.name}; existing examples and edits preserved."))
        self.stdout.write("Open /records and /records/registry. Search EDMS-DEMO to isolate the examples.")

    def seed(self, tenant, actor, viewer, *, include_projects=True):
        call_command("seed_records", tenant=tenant.code, stdout=self.stdout)
        now, today = timezone.now(), timezone.localdate()
        branch = tenant.branches.order_by("pk").first()
        if branch is None:
            branch = TenantBranch.objects.create(tenant=tenant, name="[DEMO] Head Office")
        if viewer:
            OrganizationMembership.objects.get_or_create(user=viewer, tenant=tenant,
                defaults={"branch": branch, "is_active": True, "role": "member", "is_default": False})
        archive, _ = RetentionSchedule.objects.get_or_create(tenant=tenant, name="[DEMO] Preserve for one year",
            defaults={"retention_days": 365, "final_action": "archive", "description": "Testing example only; replace with an approved policy."})
        disposal, _ = RetentionSchedule.objects.get_or_create(tenant=tenant, name="[DEMO] Review after 30 days",
            defaults={"retention_days": 30, "final_action": "dispose", "description": "Testing controlled disposition, not a prescribed retention period."})
        classes = {item.code: item for item in DataClass.objects.filter(tenant=tenant)}
        root, _ = Classification.objects.get_or_create(tenant=tenant, code="DEMO",
            defaults={"name": "[DEMO] Organization file plan", "level": "organization", "data_class": classes["general"]})
        classifications = {}
        for code, name, category in [("CON", "Contracts", "contracts"), ("OPS", "Operations", "general"),
                                      ("HR", "Human resources", "hr"), ("REG", "Correspondence", "correspondence"),
                                      ("PRJ", "Project delivery", "projects")]:
            classifications[category], _ = Classification.objects.get_or_create(tenant=tenant, code=f"DEMO-{code}",
                defaults={"name": f"[DEMO] {name}", "level": "department", "parent": root, "data_class": classes[category]})
        region, _ = Descriptor.objects.get_or_create(tenant=tenant, code="demo_country", defaults={
            "name": "Country (demo)", "field_type": "lookup", "is_global": True,
            "options": [{"value": "KE", "label": "Kenya"}, {"value": "UG", "label": "Uganda"}]})
        office, _ = Descriptor.objects.get_or_create(tenant=tenant, code="demo_office", defaults={
            "name": "Office (demo)", "field_type": "lookup", "parent": region, "is_global": True,
            "options": [{"value": "nairobi", "label": "Nairobi", "parent_value": "KE"},
                        {"value": "nakuru", "label": "Nakuru", "parent_value": "KE"},
                        {"value": "kampala", "label": "Kampala", "parent_value": "UG"}]})
        for position, descriptor in enumerate((region, office), 20):
            MetadataField.objects.get_or_create(tenant=tenant, data_class=classes["general"], descriptor=descriptor,
                defaults={"position": position})
        for code, name, language, category, direction in [
            ("demo-scan-english", "[DEMO] English correspondence intake", "eng", "correspondence", "incoming"),
            ("demo-scan-bilingual", "[DEMO] English and Swahili intake", "eng+swa", "general", ""),
        ]:
            CaptureProfile.objects.get_or_create(tenant=tenant, code=code, defaults={
                "name": name, "description": "Example filing/OCR settings only. Install the language data and provision a private folder before device intake.",
                "branch": branch, "data_class": classes[category], "classification": classifications[category],
                "department": "Registry", "direction": direction, "ocr_enabled": True, "ocr_language": language,
                "max_pages": 25, "folder_alias": "",
            })
        project = task = None
        if include_projects:
            project, _ = Project.objects.get_or_create(tenant=tenant, code="EDMS-DEMO", defaults={
                "branch": branch, "name": "[DEMO] Digital records rollout", "status": "active", "owner": actor,
                "manager": actor, "created_by": actor, "description": "Sample project linked to the EDMS test documents."})
            task, _ = ProjectTask.objects.get_or_create(tenant=tenant, number="EDMS-DEMO-01", defaults={
                "branch": branch, "project": project, "title": "[DEMO] Review the file plan and handover evidence",
                "status": "in_progress", "primary_assignee": actor, "created_by": actor, "due_date": today + timedelta(days=7)})
        workflow, made = WorkflowDefinition.objects.get_or_create(tenant=tenant, code="edms-demo-review", defaults={
            "name": "[DEMO] Records review", "entity_type": "document", "status": "published", "is_active": True})
        review, _ = WorkflowNodeDefinition.objects.get_or_create(workflow=workflow, code="review", defaults={
            "name": "Records administrator review", "node_type": "approval", "is_initial": True, "assigned_user": actor})
        end, _ = WorkflowNodeDefinition.objects.get_or_create(workflow=workflow, code="complete", defaults={
            "name": "Approved", "node_type": "end", "step_order": 99})
        if made:
            WorkflowEntityBinding.objects.create(workflow=workflow, module_slug="records", entity_type="document",
                entity_label="Document", route_path="/records", trigger_events=["submit"],
                is_primary=not WorkflowEntityBinding.objects.filter(workflow__tenant=tenant, module_slug="records", is_primary=True).exists())
            WorkflowTransitionDefinition.objects.create(workflow=workflow, from_node=review, to_node=end,
                name="Approve", transition_key="approve", decision="approve", is_default=True)
        specs = [
            ("001", "Supplier service agreement", "contracts", "Procurement", "draft", "versions"),
            ("002", "Document control policy", "general", "Operations", "registered", "approved"),
            ("003", "Purchase contract awaiting review", "contracts", "Procurement", "registered", "review"),
            ("004", "Board-approved records policy", "general", "Governance", "record", "official"),
            ("005", "Incoming supplier clarification", "correspondence", "Procurement", "registered", "overdue"),
            ("006", "Incoming inspection request", "correspondence", "Operations", "registered", "incoming"),
            ("007", "Outgoing acknowledgement", "correspondence", "Operations", "registered", "outgoing"),
            ("008", "Internal file-plan memo", "correspondence", "Governance", "draft", "internal"),
            ("009", "Personnel retention guidance", "hr", "Human Resources", "registered", "confidential"),
            ("010", "Contract dispute evidence", "contracts", "Legal", "record", "hold"),
            ("011", "Historic correspondence ready for review", "general", "Registry", "archived", "retention"),
            ("012", "Project handover checklist", "projects", "Projects", "draft", "project"),
        ]
        created = 0
        for number, title, category, department, status, scenario in specs:
            metadata = {"demo_country": "KE", "demo_office": "nairobi", "external_reference": f"DEMO-{number}"}
            if category == "contracts":
                metadata.update(contract_number=f"SAMPLE-CON-{number}", supplier="Sample Supplier Limited", contract_value=125000, expiry_date=(today + timedelta(days=90)).isoformat())
            document, made = Document.objects.get_or_create(tenant=tenant, reference=f"EDMS-DEMO-{number}", defaults={
                "title": f"[DEMO] {title}", "description": f"Synthetic test document: {scenario}. Safe to edit for testing.",
                "branch": branch, "owner": actor, "custodian": actor, "created_by": actor, "data_class": classes[category],
                "classification": classifications[category], "department": department, "originator": "Example Records Office",
                "document_type": "Agreement" if category == "contracts" else "Policy" if scenario in {"approved", "official"} else "Correspondence" if category == "correspondence" else "Checklist",
                "document_date": today - timedelta(days=int(number)), "review_date": today + timedelta(days=30),
                "metadata": metadata, "keywords": ["EDMS-DEMO", "sample", scenario],
                "confidentiality": "confidential" if scenario == "confidential" else "restricted" if scenario == "hold" else "internal",
                "retention_schedule": disposal if scenario == "retention" else archive,
            })
            if not made:
                continue
            created += 1
            event(document, actor, "captured", "Created synthetic EDMS demonstration data.")
            for version_number in range(1, 3 if scenario == "versions" else 2):
                text = f"[DEMO] {title}\nReference: {document.reference}\nVersion: {version_number}\nOrganization: {tenant.name}\nScenario: {scenario}\n\nSynthetic content for testing search, download, versioning and approval. No real personal or commercial data."
                pdf = scenario in {"versions", "official", "hold"}
                body = self.pdf(text) if pdf else text.encode()
                version = add_version(document, SimpleUploadedFile(f"{document.reference}-v{version_number}.{'pdf' if pdf else 'txt'}", body,
                    content_type="application/pdf" if pdf else "text/plain"), actor,
                    reason="Initial example capture" if version_number == 1 else "[DEMO] Revised agreement and signed example",
                    is_signed=scenario == "versions" and version_number == 2)
                self.new_files.append(version.file)
                if pdf:
                    version.extracted_text, version.extraction_status = text, "complete"
                    version.save(update_fields=["extracted_text", "extraction_status"])
            document.refresh_from_db()
            if status != "draft":
                document.record_status, document.registered_at = "registered", now - timedelta(days=10)
                document.save()
                event(document, actor, "register", "[DEMO] Registered example.")
            if scenario in {"approved", "official", "hold", "retention"}:
                document.workflow_status, document.workflow_stage = "approved", "Approved"
                document.versions.filter(number=document.current_version).update(approval_status="approved")
                document.save()
                event(document, actor, "workflow_approved", "[DEMO] Completed review history.")
            if status in {"record", "archived"}:
                document.record_status, document.declared_at = "record", now - timedelta(days=400 if scenario == "retention" else 7)
                document.retention_due = document.declared_at.date() + timedelta(days=document.retention_schedule.retention_days)
                document.save()
                event(document, actor, "declare", "[DEMO] Official record lifecycle example.")
                if status == "archived":
                    document.record_status = "archived"
                    document.save()
                    event(document, actor, "archive", "[DEMO] Archived example, ready for retention review.")
            if scenario == "review":
                item = WorkflowInboxItem.objects.create(tenant=tenant, workflow=workflow, node_definition=review,
                    module_slug="records", entity_type="document", entity_id=document.pk, reference=document.reference,
                    title=document.title, route_path=f"/records/{document.pk}", assigned_user=actor,
                    quick_actions=["approve", "reject"], metadata={"records_version": document.current_version, "submitted_by": actor.pk,
                        **approval_metadata(review, tenant)})
                sync_workflow(item, "in_progress", actor)
            if scenario in {"overdue", "incoming", "outgoing", "internal"}:
                direction = "outgoing" if scenario == "outgoing" else "internal" if scenario == "internal" else "incoming"
                RegistryEntry.objects.create(document=document, direction=direction, assigned_to=actor, assigned_department=department,
                    due_date=today - timedelta(days=3) if scenario == "overdue" else today + timedelta(days=7),
                    dispatched_at=now - timedelta(days=2) if scenario == "outgoing" else None,
                    completed_at=now - timedelta(days=1) if scenario == "outgoing" else None)
                document.sender = "Example Supplier" if direction == "incoming" else "Example Records Office"
                document.recipient, document.received_date = "Example Operations Office", today - timedelta(days=5)
                document.save()
                event(document, actor, "registry_route", "[DEMO] Correspondence routing example.")
            if scenario == "hold":
                LegalHold.objects.create(document=document, placed_by=actor, reason="[DEMO] Preserve evidence while a fictional dispute is reviewed.")
                event(document, actor, "hold", "[DEMO] Active legal hold example.")
            if project and scenario in {"project", "versions"}:
                DocumentLink.objects.create(document=document, project=project, task=task if scenario == "project" else None, purpose="[DEMO] Project handover evidence")
                event(document, actor, "link", "[DEMO] Linked to the implemented Projects & Tasks module.")
        for user in {actor, viewer} - {None}:
            SavedSearch.objects.get_or_create(tenant=tenant, user=user, name="EDMS demo documents", defaults={"filters": {"q": "EDMS-DEMO"}})
            SavedSearch.objects.get_or_create(tenant=tenant, user=user, name="Overdue demo correspondence", defaults={"filters": {"q": "EDMS-DEMO", "overdue": "true"}})
        return created

    @staticmethod
    def pdf(text):
        from reportlab.pdfgen import canvas
        output = BytesIO()
        document = canvas.Canvas(output, pagesize=(595, 842), invariant=1)
        document.setTitle("Synthetic EDMS test document")
        document.setFont("Helvetica", 11)
        y = 780
        import textwrap
        for line in text.splitlines():
            for part in textwrap.wrap(line, 85) or [""]:
                document.drawString(44, y, part)
                y -= 18
        document.save()
        return output.getvalue()
