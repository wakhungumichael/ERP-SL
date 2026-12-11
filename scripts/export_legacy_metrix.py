#!/usr/bin/env python3
"""Export the legacy Metrix weighbridge records into a portable JSON package."""

import argparse
import csv
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg2
from psycopg2 import sql


TABLES = (
    "SL_Weighbridge_company",
    "SL_Weighbridge_branch",
    "SL_Weighbridge_currency",
    "SL_Weighbridge_customer",
    "SL_Weighbridge_vehicletype",
    "SL_Weighbridge_vehicle",
    "SL_Weighbridge_item",
    "SL_Weighbridge_customervehicletypediscount",
    "SL_Weighbridge_transaction",
)


def encode(value):
    if isinstance(value, (datetime, date, Decimal)):
        return str(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True, help="Legacy PostgreSQL connection URL")
    parser.add_argument("--output", required=True, type=Path, help="Destination JSON file, or CSV with --discounts-only")
    parser.add_argument("--discounts-only", action="store_true", help="Export only customer discounts as a CSV for the Discounts screen; excludes transactions.")
    args = parser.parse_args()

    payload = {"format": "sl-erp-legacy-metrix-v1", "tables": {}}
    with psycopg2.connect(args.database_url) as connection:
        connection.set_session(readonly=True, isolation_level='REPEATABLE READ')
        with connection.cursor() as cursor:
            selected_tables = ('SL_Weighbridge_customer', 'SL_Weighbridge_vehicletype', 'SL_Weighbridge_customervehicletypediscount') if args.discounts_only else TABLES
            for table in selected_tables:
                cursor.execute(sql.SQL("SELECT * FROM {} ORDER BY id").format(sql.Identifier(table)))
                columns = [column.name for column in cursor.description]
                payload["tables"][table] = [dict(zip(columns, row)) for row in cursor.fetchall()]

    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.discounts_only:
        tables = payload['tables']
        customers = {row['id']: row for row in tables['SL_Weighbridge_customer']}
        types = {row['id']: row for row in tables['SL_Weighbridge_vehicletype']}
        exported = []
        for row in tables['SL_Weighbridge_customervehicletypediscount']:
            customer, vehicle_type = customers[row['customer_id']], types[row['vehicle_type_id']]
            exported.append([customer.get('phone_number') or '', customer['name'], vehicle_type['name'], row['discounted_charge']])
        for customer in customers.values():
            if customer.get('discounted'):
                exported.append([customer.get('phone_number') or '', customer['name'], '', customer['charge']])
        with args.output.open('w', encoding='utf-8-sig', newline='') as destination:
            writer = csv.writer(destination)
            writer.writerow(['customer_phone', 'customer_name', 'vehicle_type', 'discounted_charge'])
            writer.writerows(exported)
        print(f'Exported {len(exported)} discounts to {args.output}')
        return
    args.output.write_text(json.dumps(payload, default=encode, indent=2), encoding="utf-8")
    print(f"Exported {sum(len(rows) for rows in payload['tables'].values())} records to {args.output}")


if __name__ == "__main__":
    main()
