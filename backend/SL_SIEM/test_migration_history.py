"""Keep the already deployed SIEM graph independent of later signing changes."""
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase


class DeployedMigrationHistoryTests(SimpleTestCase):
    def test_existing_siem_migrations_do_not_require_later_core_migrations(self):
        loader = MigrationLoader(None)
        ancestors = loader.graph.forwards_plan(
            ("SL_SIEM", "0007_wazuhimportstate_attempts_and_more")
        )
        self.assertIn(("Platform_Core", "0001_initial"), ancestors)
        self.assertFalse(
            [node for node in ancestors
             if node[0] == "Platform_Core" and node[1][:4] >= "0084"],
            "Already deployed SIEM migrations must not gain dependencies on later Core changes.",
        )
