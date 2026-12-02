from pathlib import Path
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.module_loading import import_string


def private_storage():
    # Outside MEDIA_ROOT: neither development static serving nor Nginx can expose files.
    root = getattr(settings, "RECORDS_STORAGE_ROOT", Path(settings.MEDIA_ROOT).parent / "private_records")
    backend = getattr(settings, "RECORDS_STORAGE_CLASS", "django.core.files.storage.FileSystemStorage")
    options = getattr(settings, "RECORDS_STORAGE_OPTIONS", {})
    if backend == "django.core.files.storage.FileSystemStorage":
        return FileSystemStorage(location=root, **options)
    return import_string(backend)(**options)
