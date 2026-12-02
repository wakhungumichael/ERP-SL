from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("SL_Records", "0002_documentidentity_externaldocumentreference")]
    operations = [migrations.AddField(
        model_name="classification", name="additional_parents",
        field=models.ManyToManyField(blank=True, related_name="shared_children", symmetrical=False, to="SL_Records.classification"),
    )]
