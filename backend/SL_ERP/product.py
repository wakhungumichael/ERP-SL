"""Product assembly. This selects installed code, independently of tenant licensing."""
import json
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def default_product_profile():
    distribution = Path(__file__).with_name("distribution.json")
    return json.loads(distribution.read_text(encoding="utf-8"))["profile"] if distribution.exists() else "erp"


def default_product_license_required():
    distribution = Path(__file__).with_name("distribution.json")
    return bool(json.loads(distribution.read_text(encoding="utf-8")).get("license_required", False)) if distribution.exists() else False


def is_standalone_product():
    """An exported product has installation-level capabilities, even for ERP."""
    from django.conf import settings
    return settings.SL_PRODUCT_PROFILE != "erp" or Path(__file__).with_name("distribution.json").exists()


def load_product(name):
    manifest = json.loads(Path(__file__).with_name("products.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1:
        raise ImproperlyConfigured("Unsupported product manifest version.")
    try:
        profile = manifest["profiles"][name]
    except KeyError:
        raise ImproperlyConfigured(f"Unknown product profile: {name}.") from None
    selected, visiting = [], set()

    def include(slug):
        if slug in visiting:
            raise ImproperlyConfigured(f"Cyclic product dependency at {slug}.")
        if slug in selected:
            return
        if slug not in manifest["modules"]:
            raise ImproperlyConfigured(f"Unknown product module: {slug}.")
        visiting.add(slug)
        for dependency in manifest["modules"][slug]["requires"]:
            include(dependency)
        visiting.remove(slug)
        selected.append(slug)

    for slug in profile["modules"]:
        include(slug)
    return {**profile, "id": name, "modules": tuple(selected),
            "definitions": {slug: manifest["modules"][slug] for slug in selected}}


def includes_app(label):
    from django.conf import settings
    return label in settings.SL_PRODUCT_APPS


def includes_module(slug):
    from django.conf import settings
    return settings.SL_PRODUCT_PROFILE == "erp" or slug in settings.SL_PRODUCT_MODULES
