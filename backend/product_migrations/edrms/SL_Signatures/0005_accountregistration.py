from importlib import import_module


class Migration(import_module("SL_Signatures.migrations.0005_accountregistration").Migration):
    dependencies = [("SL_Signatures", "0004_package_allow_white_label_and_more"), ("auth", "0012_alter_user_first_name_max_length")]
