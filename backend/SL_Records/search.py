"""Permission-filtered full text search with SQLite FTS5 / PostgreSQL GIN indexes."""
import json
import re

from django.db import connection
from django.db.models import Q, FloatField
from django.db.models.expressions import RawSQL
from django.db.models.functions import Coalesce

from .models import DocumentSearchIndex


def update_search(document):
    version = document.versions.filter(number=document.current_version).first()
    parts = [document.reference, document.title, document.subject, document.description,
             json.dumps(document.keywords, ensure_ascii=False), json.dumps(document.metadata, ensure_ascii=False)]
    from .inspection import inspection_blocker
    if version and version.extraction_status in {"complete", "partial"} and document.record_status != "disposed" and not inspection_blocker(version):
        parts.append(version.extracted_text)
    DocumentSearchIndex.objects.update_or_create(document=document, defaults={
        "text": "\n".join(parts), "version": document.current_version, "revision": document.revision,
    })


def full_text_filter(qs, query, fallback):
    # Parameterized plain terms: do not accept a query-language expression from users.
    terms = re.findall(r"[^\W_]+", query, flags=re.UNICODE)[:32]
    if not terms or connection.vendor not in {"sqlite", "postgresql"}:
        return qs.filter(fallback)
    document_table = connection.ops.quote_name(qs.model._meta.db_table)
    if connection.vendor == "sqlite":
        expression = " AND ".join('"' + term + '"*' for term in terms)
        ids = RawSQL("SELECT document_id FROM records_search_fts WHERE records_search_fts MATCH %s", [expression])
        score = RawSQL(f"(SELECT bm25(records_search_fts) FROM records_search_fts WHERE records_search_fts MATCH %s AND document_id = {document_table}.id)", [expression], output_field=FloatField())
    else:
        table = connection.ops.quote_name(DocumentSearchIndex._meta.db_table)
        ids = RawSQL(f"SELECT document_id FROM {table} WHERE to_tsvector('simple', text) @@ plainto_tsquery('simple', %s)", [" ".join(terms)])
        score = RawSQL(f"(SELECT -ts_rank(to_tsvector('simple', text), plainto_tsquery('simple', %s)) FROM {table} WHERE document_id = {document_table}.id)", [" ".join(terms)], output_field=FloatField())
    # Legacy/unindexed records remain searchable until the explicit rebuild runs.
    return qs.filter(Q(pk__in=ids) | (Q(search_index__isnull=True) & fallback)).annotate(records_relevance=Coalesce(score, 0.0))
