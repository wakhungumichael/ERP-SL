from rest_framework import serializers
from .models import FIELD_TYPES, METHODS, Provider, ProviderConfig, SignatureProfile, SigningPolicy, Package


class ParticipantInput(serializers.Serializer):
    user_id = serializers.IntegerField(required=False, allow_null=True)
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True)
    organization = serializers.CharField(max_length=200, required=False, allow_blank=True)
    designation = serializers.CharField(max_length=120, required=False, allow_blank=True)
    role = serializers.CharField(max_length=80, required=False, allow_blank=True)
    kind = serializers.ChoiceField(choices=["signer", "approver", "witness"], default="signer")
    order = serializers.IntegerField(min_value=1, max_value=100, default=1)

    def validate_phone(self, value):
        import re
        value = value.replace(" ", "").replace("-", "")
        if value and not re.fullmatch(r"\+[1-9][0-9]{7,14}", value):
            raise serializers.ValidationError("Use international format, for example +254712345678.")
        return value


class FieldInput(serializers.Serializer):
    signatory_index = serializers.IntegerField(min_value=0)
    field_type = serializers.ChoiceField(choices=FIELD_TYPES)
    page = serializers.IntegerField(min_value=1)
    x = serializers.FloatField(min_value=0, max_value=1)
    y = serializers.FloatField(min_value=0, max_value=1)
    width = serializers.FloatField(min_value=0.01, max_value=1, default=0.25)
    height = serializers.FloatField(min_value=0.01, max_value=1, default=0.05)
    required = serializers.BooleanField(default=True)

    def validate(self, attrs):
        import math
        if not all(math.isfinite(attrs[key]) for key in ("x", "y", "width", "height")):
            raise serializers.ValidationError("Field positions must be finite numbers.")
        if attrs["x"] + attrs["width"] > 1 or attrs["y"] + attrs["height"] > 1:
            raise serializers.ValidationError("Place the entire field inside the page.")
        return attrs


class RequestInput(serializers.Serializer):
    document_version_id = serializers.UUIDField()
    profile_id = serializers.UUIDField(required=False)
    workflow_id = serializers.UUIDField(required=False)
    external_reference = serializers.CharField(max_length=120, required=False, allow_blank=True)
    method = serializers.ChoiceField(choices=METHODS, default="click_to_sign")
    mode = serializers.ChoiceField(choices=["sequential", "parallel"], default="sequential")
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    expires_at = serializers.DateTimeField(required=False)
    due_at = serializers.DateTimeField(required=False, allow_null=True)
    signatories = ParticipantInput(many=True, min_length=1, max_length=100)
    fields = FieldInput(many=True, required=False, max_length=500, default=list)

    def validate(self, attrs):
        for field in attrs["fields"]:
            if field["signatory_index"] >= len(attrs["signatories"]):
                raise serializers.ValidationError("Every field must belong to a signatory in this request.")
        return attrs


class ProviderSerializer(serializers.ModelSerializer):
    capabilities = serializers.SlugRelatedField(many=True, read_only=True, slug_field="operation")

    class Meta:
        model = Provider
        fields = "__all__"


class ConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProviderConfig
        exclude = ["tenant", "branch", "created_at"]
        read_only_fields = ["id"]

    def validate(self, attrs):
        import re
        config = self.instance
        adapter = attrs.get("adapter", config.adapter if config else "")
        if adapter == "generic_http_sms":
            from .messaging import validate_endpoint
            validate_endpoint(attrs.get("api_base_url", config.api_base_url if config else ""))
            for key in ("recipient_field", "message_field", "sender_field"):
                value = attrs.get(key, getattr(config, key, "") if config else {"recipient_field": "to", "message_field": "message", "sender_field": "from"}[key])
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", value):
                    raise serializers.ValidationError({key: "Use a plain API field name."})
            payload = attrs.get("static_payload", config.static_payload if config else {})
            if not isinstance(payload, dict) or len(str(payload)) > 8192:
                raise serializers.ValidationError({"static_payload": "Provide a small JSON object containing non-secret provider options."})
            if any(any(marker in str(key).lower() for marker in ("secret", "password", "token", "key", "credential", "username")) for key in payload):
                raise serializers.ValidationError({"static_payload": "Store authentication fields in encrypted credentials, under payload or headers."})
            header = attrs.get("idempotency_header", config.idempotency_header if config else "")
            if header and (not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,79}", header) or header.lower() in {"host", "authorization", "content-length", "connection", "transfer-encoding"}):
                raise serializers.ValidationError({"idempotency_header": "Choose a valid provider idempotency header."})
            if attrs.get("supports_idempotency", config.supports_idempotency if config else False) and not header:
                raise serializers.ValidationError({"idempotency_header": "An idempotency header is required for automatic SMS retries."})
        return attrs


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = SignatureProfile
        exclude = ["tenant", "branch", "created_at"]
        read_only_fields = ["id"]


class PolicySerializer(serializers.ModelSerializer):
    class Meta:
        model = SigningPolicy
        exclude = ["tenant", "branch", "created_at"]
        read_only_fields = ["id"]

    def validate_permitted_methods(self, value):
        if not isinstance(value, list) or any(x not in dict(METHODS) for x in value):
            raise serializers.ValidationError("Choose supported signing methods.")
        return list(dict.fromkeys(value))

    def validate_max_document_bytes(self, value):
        if not 1 <= value <= 50 * 1024 * 1024:
            raise serializers.ValidationError("The document limit must be between 1 byte and 50 MB.")
        return value

    def validate_default_expiry_days(self, value):
        if not 1 <= value <= 365:
            raise serializers.ValidationError("Choose an expiry between 1 and 365 days.")
        return value

    def validate_reminder_days(self, value):
        if value > 365:
            raise serializers.ValidationError("Choose a reminder interval up to 365 days.")
        return value


class PackageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Package
        fields = "__all__"
