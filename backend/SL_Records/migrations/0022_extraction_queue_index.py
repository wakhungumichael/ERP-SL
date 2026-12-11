from django.db import migrations, models


INDEX = models.Index(fields=["extraction_status", "id"], name="records_extract_queue_idx")


def create_index(apps, schema_editor):
    model = apps.get_model("SL_Records", "DocumentVersion")
    if schema_editor.connection.vendor == "postgresql":
        name = schema_editor.quote_name(INDEX.name)
        table = schema_editor.quote_name(model._meta.db_table)
        schema_editor.execute(f'CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} ("extraction_status", "id")')
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(%s)", [INDEX.name])
            result = cursor.fetchone()
        if not result or not result[0]:
            raise RuntimeError(f"Index {INDEX.name} is invalid. Drop it concurrently and rerun this migration.")
    else:
        schema_editor.add_index(model, INDEX)


def drop_index(apps, schema_editor):
    model = apps.get_model("SL_Records", "DocumentVersion")
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(f'DROP INDEX CONCURRENTLY IF EXISTS {schema_editor.quote_name(INDEX.name)}')
    else:
        schema_editor.remove_index(model, INDEX)


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("SL_Records", "0021_document_browse_indexes")]
    operations = [migrations.SeparateDatabaseAndState(
        database_operations=[migrations.RunPython(create_index, drop_index)],
        state_operations=[migrations.AddIndex(model_name="documentversion", index=INDEX)],
    )]
