"""Exercise discounts-only export with a synthetic, read-only database connection."""
import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


class LegacyDiscountExportTests(unittest.TestCase):
    def test_csv_preserves_specific_and_global_discounts_without_transactions(self):
        spec = importlib.util.spec_from_file_location('legacy_export', Path(__file__).with_name('export_legacy_metrix.py'))
        exporter = importlib.util.module_from_spec(spec); spec.loader.exec_module(exporter)
        customer_columns = ['id', 'name', 'phone_number', 'discounted', 'charge']
        fixtures = [
            (customer_columns, [(5000, 'Type Discount Customer', '0700000001', False, '0.00'), (6000, 'Global Customer', '0700000002', True, '450.00')]),
            (['id', 'name'], [(8000, '10 Wheeler')]),
            (['id', 'customer_id', 'vehicle_type_id', 'discounted_charge'], [(99, 5000, 8000, '500.00')]),
        ]
        cursor = MagicMock()
        def execute(query):
            columns, records = fixtures.pop(0)
            cursor.description = [SimpleNamespace(name=column) for column in columns]
            cursor.fetchall.return_value = records
        cursor.execute.side_effect = execute
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'discounts.csv'
            with patch.object(exporter.psycopg2, 'connect', return_value=connection), patch('sys.argv', ['export_legacy_metrix.py', '--database-url', 'synthetic-only', '--discounts-only', '--output', str(output)]):
                exporter.main()
            with output.open(encoding='utf-8-sig', newline='') as source:
                rows = list(csv.DictReader(source))
        connection.set_session.assert_called_once_with(readonly=True, isolation_level='REPEATABLE READ')
        self.assertEqual(cursor.execute.call_count, 3)
        self.assertEqual(rows, [
            {'customer_phone': '0700000001', 'customer_name': 'Type Discount Customer', 'vehicle_type': '10 Wheeler', 'discounted_charge': '500.00'},
            {'customer_phone': '0700000002', 'customer_name': 'Global Customer', 'vehicle_type': '', 'discounted_charge': '450.00'},
        ])


if __name__ == '__main__':
    unittest.main()
