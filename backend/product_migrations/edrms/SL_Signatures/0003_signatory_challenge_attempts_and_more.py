from importlib import import_module


class Migration(import_module("SL_Signatures.migrations.0003_signatory_challenge_attempts_and_more").Migration):
    dependencies = [("SL_Signatures", "0002_directory_and_packages"), ("auth", "0012_alter_user_first_name_max_length")]
