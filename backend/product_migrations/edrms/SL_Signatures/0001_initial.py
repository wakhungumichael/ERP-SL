"""Same signing schema, attached to the standalone platform baseline."""
from importlib import import_module


class Migration(import_module("SL_Signatures.migrations.0001_initial").Migration):
    dependencies = [("Platform_Core", "0007_digital_signatures_menu"), ("auth", "0012_alter_user_first_name_max_length")]
