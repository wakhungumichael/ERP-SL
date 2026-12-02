from django.db import migrations


def create_indexes(apps, schema_editor):
    connection = schema_editor.connection
    table = connection.ops.quote_name(apps.get_model("SL_Records", "DocumentSearchIndex")._meta.db_table)
    if connection.vendor == "sqlite":
        schema_editor.execute("CREATE VIRTUAL TABLE records_search_fts USING fts5(document_id UNINDEXED, text)")
        schema_editor.execute(f"INSERT INTO records_search_fts(document_id, text) SELECT document_id, text FROM {table}")
        schema_editor.execute(f"CREATE TRIGGER records_search_insert AFTER INSERT ON {table} BEGIN INSERT INTO records_search_fts(document_id, text) VALUES (new.document_id, new.text); END")
        schema_editor.execute(f"CREATE TRIGGER records_search_delete AFTER DELETE ON {table} BEGIN DELETE FROM records_search_fts WHERE document_id = old.document_id; END")
        schema_editor.execute(f"CREATE TRIGGER records_search_update AFTER UPDATE ON {table} BEGIN DELETE FROM records_search_fts WHERE document_id = old.document_id; INSERT INTO records_search_fts(document_id, text) VALUES (new.document_id, new.text); END")
    elif connection.vendor == "postgresql":
        schema_editor.execute(f"CREATE INDEX records_search_gin ON {table} USING gin (to_tsvector('simple', text))")


def drop_indexes(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for name in ("records_search_insert", "records_search_delete", "records_search_update"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")
        schema_editor.execute("DROP TABLE IF EXISTS records_search_fts")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP INDEX IF EXISTS records_search_gin")


class Migration(migrations.Migration):
    dependencies = [("SL_Records", "0004_documentsearchindex")]
    operations = [migrations.RunPython(create_indexes, drop_indexes)]
