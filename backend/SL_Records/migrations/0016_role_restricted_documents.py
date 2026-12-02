from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("SL_Records", "0015_scanner_connection_details")]
    operations = [
        migrations.AddField(model_name="document", name="role_restricted", field=models.BooleanField(default=False)),
        migrations.AlterModelOptions(name="document", options={"ordering": ["-created_at"], "permissions": [
            ("manage_record_configuration", "Can configure metadata and file plans"),
            ("register_document", "Can register documents"),
            ("declare_document", "Can declare official records"),
            ("manage_document_access", "Can grant document access"),
            ("view_classified_document", "Can view role-restricted classified documents"),
            ("manage_legal_hold", "Can manage records legal holds"),
            ("dispose_document", "Can approve controlled disposition"),
        ]}),
    ]
