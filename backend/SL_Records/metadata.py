"""Resolve inherited templates and validate values without per-field migrations."""
from datetime import date
from decimal import Decimal, InvalidOperation

from rest_framework.exceptions import ValidationError


def lineage(node):
    result, seen = [], set()
    while node:
        if node.pk in seen:
            raise ValidationError("A metadata or classification hierarchy cannot contain a cycle.")
        seen.add(node.pk)
        result.append(node)
        node = node.parent
    return list(reversed(result))


def effective_class(document):
    if document.data_class_id:
        return document.data_class
    if document.classification_id:
        from .classification import ClassificationGraph
        from .models import DataClass
        tenant_id = document.classification.tenant_id
        class_id = ClassificationGraph(tenant_id).defaults().get(document.classification_id)
        if class_id:
            return DataClass.objects.get(pk=class_id, tenant_id=tenant_id)
    return None


def template(data_class):
    fields = {}
    for category in lineage(data_class):
        for binding in category.fields.select_related("descriptor__parent").filter(descriptor__is_active=True):
            d = binding.descriptor
            fields[d.code] = {
                "descriptor": d.pk, "code": d.code, "name": d.name,
                "field_type": d.field_type, "options": d.options,
                "validation": d.validation, "required": binding.required,
                "condition": binding.condition, "parent": d.parent.code if d.parent_id else None,
                "revision": d.revision, "data_class": category.pk,
                "position": binding.position,
            }
    return sorted(fields.values(), key=lambda f: (f["position"], f["code"]))


def condition_matches(values, condition, definitions):
    for code, expected in condition.items():
        actual = values.get(code)
        kind = definitions.get(code, {}).get("field_type")
        if kind in {"number", "currency"}:
            try:
                if isinstance(actual, bool) or isinstance(expected, bool) or Decimal(str(actual)) != Decimal(str(expected)):
                    return False
            except (InvalidOperation, ValueError):
                return False
        elif kind == "boolean":
            if not isinstance(actual, bool) or not isinstance(expected, bool) or actual is not expected:
                return False
        elif actual != expected:
            return False
    return True


def validate_metadata(document, *, complete=False):
    values = document.metadata
    if not isinstance(values, dict):
        raise ValidationError({"metadata": "Expected an object of descriptor codes and values."})
    fields = template(effective_class(document))
    missing = {}
    if complete:
        requirements = {}
        for category in lineage(effective_class(document)):
            requirements.update(category.standard_requirements)
        missing = {key: "This field is mandatory for this data class." for key, required in requirements.items() if required and not getattr(document, key, None)}
    definitions = {f["code"]: f for f in fields}
    errors = {key: "This descriptor is not in the selected data class." for key in values if key not in definitions}
    for f in fields:
        key, value = f["code"], values.get(f["code"])
        active = condition_matches(values, f["condition"], definitions)
        empty = value is None or value == "" or value == []
        if empty:
            if complete and active and f["required"]:
                errors[key] = "This field is mandatory before registration or submission."
            continue
        kind = f["field_type"]
        try:
            if kind == "text":
                if not isinstance(value, str):
                    raise ValueError("Enter text.")
                if len(value) > f["validation"].get("max_length", 10000):
                    raise ValueError("Text is too long.")
            elif kind == "boolean":
                if not isinstance(value, bool):
                    raise ValueError("Choose true or false.")
            elif kind == "date":
                date.fromisoformat(value)
            elif kind in {"number", "currency"}:
                if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                    raise ValueError("Enter a number.")
                number = Decimal(str(value))
                if not number.is_finite():
                    raise ValueError("Enter a finite number.")
                if "min" in f["validation"] and number < Decimal(str(f["validation"]["min"])):
                    raise ValueError("Value is below the minimum.")
                if "max" in f["validation"] and number > Decimal(str(f["validation"]["max"])):
                    raise ValueError("Value exceeds the maximum.")
            elif kind == "lookup":
                choices = [o["value"] for o in f["options"] if not f["parent"] or o.get("parent_value") == values.get(f["parent"])]
                if value not in choices:
                    raise ValueError("Choose a valid value for the selected parent.")
        except (TypeError, ValueError, InvalidOperation) as exc:
            errors[key] = str(exc) or "Invalid value."
    if errors or missing:
        raise ValidationError({**missing, **({"metadata": errors} if errors else {})})
    return fields
