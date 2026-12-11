from importlib import import_module


class Migration(import_module("SL_Signatures.migrations.0006_providerconfig_idempotency_header_and_more").Migration):
    dependencies = [("SL_Signatures", "0005_accountregistration")]
