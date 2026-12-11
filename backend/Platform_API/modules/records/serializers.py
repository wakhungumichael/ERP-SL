from django.contrib.auth import get_user_model
from rest_framework import serializers

from Platform_Core.models import OrganizationMembership
from SL_Records import models as m
from SL_Records.metadata import lineage, validate_metadata


def same_tenant(tenant, obj, field):
    if obj is None:
        return
    if isinstance(obj, get_user_model()):
        valid = OrganizationMembership.objects.filter(tenant=tenant, user=obj, is_active=True).exists()
    else:
        valid = obj.tenant_id == tenant.pk
    if not valid:
        raise serializers.ValidationError({field: "Choose an item from the active organization."})


class ScopedSerializer(serializers.ModelSerializer):
    def validate(self, attrs):
        tenant = self.context["tenant"]
        for key, value in attrs.items():
            if hasattr(value, "tenant_id") or isinstance(value, get_user_model()):
                same_tenant(tenant, value, key)
        if "parent" in attrs:
            ancestors = lineage(attrs["parent"])
            if self.instance and any(x.pk == self.instance.pk for x in ancestors):
                raise serializers.ValidationError({"parent": "A hierarchy cannot contain a cycle."})
        # tenant is server-owned, so DRF cannot automatically validate these composites.
        model = self.Meta.model
        for fields in model._meta.unique_together:
            values = {key: tenant if key == "tenant" else attrs.get(key, getattr(self.instance, key, None)) for key in fields}
            if any(value is None for value in values.values()):
                continue
            duplicates = model.objects.filter(**values)
            if self.instance:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise serializers.ValidationError("An entry with these identifiers already exists.")
        return attrs


class DataClassSerializer(ScopedSerializer):
    class Meta:
        model = m.DataClass
        exclude = ["tenant"]
        read_only_fields = ["revision", "created_at", "updated_at"]

    def validate_standard_requirements(self, value):
        supported = {"document_type", "department", "business_function", "subject", "description", "originator", "sender", "recipient", "document_date", "received_date", "review_date", "custodian", "classification", "retention_schedule", "keywords"}
        if not isinstance(value, dict) or set(value) - supported or any(not isinstance(v, bool) for v in value.values()):
            raise serializers.ValidationError("Choose standard metadata fields with true/false requirements.")
        return value


class DescriptorSerializer(ScopedSerializer):
    class Meta:
        model = m.Descriptor
        exclude = ["tenant"]
        read_only_fields = ["revision", "created_at", "updated_at"]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance and attrs.get("code", self.instance.code) != self.instance.code:
            raise serializers.ValidationError({"code": "Descriptor codes are permanent; create a new descriptor instead."})
        options = attrs.get("options", self.instance.options if self.instance else [])
        if not isinstance(options, list) or len(options) > 1000:
            raise serializers.ValidationError({"options": "Provide up to 1000 lookup options."})
        seen = set()
        for option in options:
            if not isinstance(option, dict) or not isinstance(option.get("value"), str) or not isinstance(option.get("label"), str):
                raise serializers.ValidationError({"options": "Each option needs a text value and label."})
            identity = (option["value"], str(option.get("parent_value", "")))
            if identity in seen:
                raise serializers.ValidationError({"options": "Lookup values must be unique within each parent."})
            seen.add(identity)
        rules = attrs.get("validation", self.instance.validation if self.instance else {})
        if not isinstance(rules, dict) or set(rules) - {"min", "max", "max_length"}:
            raise serializers.ValidationError({"validation": "Supported rules: min, max, max_length."})
        for key, value in rules.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise serializers.ValidationError({"validation": "Validation limits must be numbers."})
            if key == "max_length" and (not isinstance(value, int) or not 1 <= value <= 10000):
                raise serializers.ValidationError({"validation": "max_length must be 1 to 10000."})
        if "min" in rules and "max" in rules and rules["min"] > rules["max"]:
            raise serializers.ValidationError({"validation": "Minimum cannot exceed maximum."})
        return attrs


class MetadataFieldSerializer(ScopedSerializer):
    class Meta:
        model = m.MetadataField
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        condition = attrs.get("condition", {})
        if not isinstance(condition, dict) or any(not isinstance(k, str) for k in condition):
            raise serializers.ValidationError({"condition": "Use descriptor codes with expected values."})
        return attrs


class ClassificationSerializer(ScopedSerializer):
    parent_label = serializers.CharField(source="parent.name", read_only=True, default=None)
    parents = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=100, required=False, write_only=True)
    effective_data_class = serializers.SerializerMethodField()
    class Meta:
        model = m.Classification
        exclude = ["tenant", "additional_parents"]
        read_only_fields = ["created_at", "updated_at"]

    def get_effective_data_class(self, obj):
        from SL_Records.classification import ClassificationGraph
        key = ("classification_defaults", obj.tenant_id)
        if key not in self.context:
            self.context[key] = ClassificationGraph(obj.tenant_id).defaults()
        return self.context[key].get(obj.pk)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        parents = list(instance.additional_parents.all())
        if instance.parent_id:
            parents.insert(0, instance.parent)
        data["parents"] = list(dict.fromkeys(parent.pk for parent in parents))
        data["parent_labels"] = [{"id": parent.pk, "name": parent.name, "code": parent.code} for parent in parents]
        return data

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from SL_Records.classification import ClassificationGraph
        graph = ClassificationGraph(self.context["tenant"])
        pk = self.instance.pk if self.instance else -1
        if "parents" in attrs:
            ids = attrs["parents"]
            if len(ids) != len(set(ids)):
                raise serializers.ValidationError({"parents": "Select each parent only once."})
            if set(ids) - graph.nodes.keys():
                raise serializers.ValidationError({"parents": "Choose parents from the active organization."})
            if "parent" in attrs and attrs["parent"] and attrs["parent"].pk not in ids:
                raise serializers.ValidationError({"parents": "The primary parent must be included in the selected parents."})
            preferred = attrs.get("parent", self.instance.parent if self.instance else None)
            primary = preferred.pk if preferred and preferred.pk in ids else next(iter(ids), None)
            attrs["parent"] = m.Classification.objects.get(pk=primary) if primary else None
        elif "parent" in attrs:
            ids = [attrs["parent"].pk] if attrs["parent"] else []
            attrs["parents"] = ids
        else:
            ids = list(graph.parents.get(pk, set()))
        graph.nodes[pk] = {"id": pk, "name": attrs.get("name", self.instance.name if self.instance else "New classification"),
                           "data_class_id": getattr(attrs.get("data_class", self.instance.data_class if self.instance else None), "pk", None)}
        graph.parents[pk] = set(ids)
        graph.defaults()
        return attrs

    def create(self, validated_data):
        parents = validated_data.pop("parents", [])
        instance = super().create(validated_data)
        instance.additional_parents.set(pk for pk in parents if pk != instance.parent_id)
        return instance

    def update(self, instance, validated_data):
        parents = validated_data.pop("parents", None)
        instance = super().update(instance, validated_data)
        if parents is not None:
            instance.additional_parents.set(pk for pk in parents if pk != instance.parent_id)
        return instance


class RetentionSerializer(ScopedSerializer):
    class Meta:
        model = m.RetentionSchedule
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class SequenceSerializer(ScopedSerializer):
    padding = serializers.IntegerField(min_value=1, max_value=10, required=False)
    prefix = serializers.RegexField(r"^[A-Za-z0-9_-]{1,30}$", required=False)

    class Meta:
        model = m.NumberingSequence
        exclude = ["tenant"]
        read_only_fields = ["year", "next_number", "created_at", "updated_at"]


class CaptureProfileSerializer(ScopedSerializer):
    ocr_language = serializers.RegexField(r"^[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*$", max_length=80, required=False)
    max_pages = serializers.IntegerField(min_value=1, max_value=50, required=False)

    class Meta:
        model = m.CaptureProfile
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]

    def validate_folder_alias(self, value):
        from SL_Records.capture import scan_sources
        if value and value not in scan_sources(self.context["tenant"]):
            raise serializers.ValidationError("Choose a folder alias provisioned for this organization by the server operator.")
        return value


class DocumentListSerializer(serializers.ListSerializer):
    def to_representation(self, data):
        rows = list(data.all() if hasattr(data, "all") else data)
        request = self.context.get("request")
        if request and not self.context.get("records_summary"):
            from SL_Records.access import visible_documents
            related_ids = {related.pk for row in rows for related in row.related_documents.all()}
            related_ids.update(row.parent_id for row in rows if row.parent_id)
            related_ids.update(row.registry.response_document_id for row in rows if hasattr(row, "registry") and row.registry.response_document_id)
            self.context["visible_related_ids"] = set(visible_documents(request.user).filter(pk__in=related_ids).values_list("pk", flat=True)) if related_ids else set()
        return super().to_representation(rows)


class DocumentSerializer(ScopedSerializer):
    current_file_name = serializers.CharField(read_only=True, default="", allow_null=True)
    direction = serializers.ChoiceField(choices=["incoming", "outgoing", "internal"], required=False, write_only=True)
    classification_code = serializers.CharField(source="classification.code", read_only=True, default="")
    owner_name = serializers.CharField(source="owner.username", read_only=True)
    legal_hold = serializers.SerializerMethodField()
    data_class_name = serializers.CharField(source="data_class.name", read_only=True, default="")
    registry = serializers.SerializerMethodField()

    def get_fields(self):
        fields = super().get_fields()
        if self.context.get("records_summary"):
            fields.pop("related_documents", None)
        return fields

    class Meta:
        model = m.Document
        list_serializer_class = DocumentListSerializer
        exclude = ["tenant"]
        read_only_fields = [
            "reference", "record_status", "workflow_status", "workflow_stage", "created_by",
            "registered_at", "declared_at", "retention_due", "current_version", "revision", "capture_settings",
            "checked_out_by", "checked_out_at", "project_access_only", "created_at", "updated_at",
        ]
        extra_kwargs = {"owner": {"required": False}}

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if "related_documents" in data or data.get("parent"):
            request = self.context.get("request")
            visible = self.context.get("visible_related_ids")
            if visible is None and request:
                from SL_Records.access import visible_documents
                candidates = list(data.get("related_documents", [])) + ([data["parent"]] if data.get("parent") else [])
                visible = set(visible_documents(request.user).filter(pk__in=candidates).values_list("pk", flat=True))
            if "related_documents" in data:
                data["related_documents"] = [pk for pk in data["related_documents"] if pk in (visible or set())]
            if data.get("parent") not in (visible or set()):
                data["parent"] = None
        return data

    def get_legal_hold(self, obj):
        if hasattr(obj, "has_active_legal_hold"):
            return obj.has_active_legal_hold
        return obj.legal_holds.filter(released_at__isnull=True).exists()

    def get_registry(self, obj):
        return RegistrySerializer(obj.registry, context=self.context).data if hasattr(obj, "registry") else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        restricted = attrs.get("role_restricted", self.instance.role_restricted if self.instance else False)
        if "role_restricted" in attrs and attrs["role_restricted"] != (self.instance.role_restricted if self.instance else False):
            from SL_Records.access import can_view_classified
            if not can_view_classified(self.context["request"].user):
                raise serializers.ValidationError({"role_restricted": "Your selected role needs the classified document permission to set or change this policy."})
            if self.instance:
                from Platform_API.modules.mixins import has_active_permission
                if not has_active_permission(self.context["request"].user, "SL_Records.manage_document_access"):
                    raise serializers.ValidationError({"role_restricted": "Changing this policy also requires document access management permission."})
        if restricted and attrs.get("confidentiality", self.instance.confidentiality if self.instance else "internal") != "restricted":
            raise serializers.ValidationError({"confidentiality": "Role-restricted documents must use Restricted confidentiality."})
        if self.instance and "direction" in attrs:
            raise serializers.ValidationError({"direction": "Change correspondence through the registry action."})
        if "related_documents" in attrs:
            for document in attrs["related_documents"]:
                same_tenant(self.context["tenant"], document, "related_documents")
                from SL_Records.access import visible_documents
                if not visible_documents(self.context["request"].user).filter(pk=document.pk).exists():
                    raise serializers.ValidationError({"related_documents": "Choose a document you can access."})
        if "parent" in attrs and attrs["parent"]:
            from SL_Records.access import visible_documents
            if not visible_documents(self.context["request"].user).filter(pk=attrs["parent"].pk).exists():
                raise serializers.ValidationError({"parent": "Choose a document you can access."})
        keywords = attrs.get("keywords", [])
        if not isinstance(keywords, list) or any(not isinstance(x, str) for x in keywords) or len(keywords) > 100:
            raise serializers.ValidationError({"keywords": "Provide up to 100 text keywords."})
        candidate = m.Document()
        if self.instance:
            for field in m.Document._meta.fields:
                setattr(candidate, field.attname, getattr(self.instance, field.attname))
        for key, value in attrs.items():
            if key not in {"related_documents", "direction"}:
                setattr(candidate, key, value)
        validate_metadata(candidate)
        return attrs

    def create(self, validated_data):
        direction = validated_data.pop("direction", None)
        document = super().create(validated_data)
        if direction:
            m.RegistryEntry.objects.create(document=document, direction=direction)
        return document

    def update(self, instance, validated_data):
        if instance.parent_id and "parent" in validated_data:
            from SL_Records.access import visible_documents
            if not visible_documents(self.context["request"].user).filter(pk=instance.parent_id).exists():
                if validated_data["parent"] is not None:
                    raise serializers.ValidationError({"parent": "You cannot replace a parent document outside your access scope."})
                validated_data.pop("parent")
        related = validated_data.pop("related_documents", None)
        if related is not None:
            from SL_Records.access import visible_documents
            visible_ids = visible_documents(self.context["request"].user).values("pk")
            hidden_ids = list(instance.related_documents.exclude(pk__in=visible_ids).values_list("pk", flat=True))
            instance = super().update(instance, validated_data)
            instance.related_documents.set(hidden_ids + [document.pk for document in related])
            return instance
        return super().update(instance, validated_data)


class VersionSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()
    uploaded_by_name = serializers.CharField(source="uploaded_by.username", read_only=True)
    superseded = serializers.SerializerMethodField()

    class Meta:
        model = m.DocumentVersion
        exclude = ["file", "extracted_text"]

    def get_download_url(self, obj):
        return f"/api/records/documents/{obj.document_id}/versions/{obj.number}/download/"

    def get_superseded(self, obj):
        return obj.number != obj.document.current_version


class RegistrySerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.CharField(source="assigned_to.username", read_only=True, default="")
    class Meta:
        model = m.RegistryEntry
        exclude = ["document"]
        read_only_fields = ["dispatched_at", "completed_at"]

    response_document_label = serializers.SerializerMethodField()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.response_document_id:
            visible = self.context.get("visible_related_ids")
            if visible is None:
                request = self.context.get("request")
                from SL_Records.access import visible_documents
                visible = set(visible_documents(request.user).filter(pk=instance.response_document_id).values_list("pk", flat=True)) if request else set()
            if instance.response_document_id not in visible:
                data["response_document"] = None
        return data

    def get_response_document_label(self, obj):
        request = self.context.get("request")
        if obj.response_document_id and request:
            from SL_Records.access import visible_documents
            doc = visible_documents(request.user).filter(pk=obj.response_document_id).first()
            return f"{doc.reference} ? {doc.title}" if doc else "Unavailable document"
        return ""

    def validate_response_document(self, value):
        if value:
            from SL_Records.access import visible_documents
            if not visible_documents(self.context["request"].user).filter(pk=value.pk).exists():
                raise serializers.ValidationError("Choose a response document you can access.")
        return value

    def validate_assigned_to(self, value):
        same_tenant(self.context["tenant"], value, "assigned_to")
        return value

    def update(self, instance, validated_data):
        if instance.response_document_id and "response_document" in validated_data:
            from SL_Records.access import visible_documents
            if not visible_documents(self.context["request"].user).filter(pk=instance.response_document_id).exists():
                if validated_data["response_document"] is not None:
                    raise serializers.ValidationError({"response_document": "You cannot replace a response document outside your access scope."})
                validated_data.pop("response_document")
        return super().update(instance, validated_data)
