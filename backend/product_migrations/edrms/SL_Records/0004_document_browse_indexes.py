from django.db import migrations, models


INDEXES = [
    models.Index(fields=["tenant", "-created_at", "-id"], name="records_tenant_browse_idx"),
    models.Index(fields=["tenant", "record_status", "-created_at", "-id"], name="records_status_browse_idx"),
]


def create_indexes(apps, schema_editor):
    model = apps.get_model("SL_Records", "Document")
    if schema_editor.connection.vendor == "postgresql":
        table = schema_editor.quote_name(model._meta.db_table)
        for index, columns in zip(INDEXES, ['"tenant_id", "created_at" DESC, "id" DESC',
                                             '"tenant_id", "record_status", "created_at" DESC, "id" DESC']):
            schema_editor.execute(f'CREATE INDEX CONCURRENTLY IF NOT EXISTS {schema_editor.quote_name(index.name)} ON {table} ({columns})')
            with schema_editor.connection.cursor() as cursor:
                cursor.execute("SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(%s)", [index.name])
                result = cursor.fetchone()
            if not result or not result[0]:
                raise RuntimeError(f"Index {index.name} is invalid. Drop it concurrently and rerun this migration.")
    else:
        for index in INDEXES:
            schema_editor.add_index(model, index)


def drop_indexes(apps, schema_editor):
    model = apps.get_model("SL_Records", "Document")
    for index in INDEXES:
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(f'DROP INDEX CONCURRENTLY IF EXISTS {schema_editor.quote_name(index.name)}')
        else:
            schema_editor.remove_index(model, index)


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("SL_Records", "0003_classification_additional_parents")]
    operations = [migrations.SeparateDatabaseAndState(
        database_operations=[migrations.RunPython(create_indexes, drop_indexes)],
        state_operations=[migrations.AddIndex(model_name="document", index=index) for index in INDEXES],
    )]
