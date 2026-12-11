import csv
import json
from io import StringIO
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient
from Platform_Core.models import Tenant, TenantUserProfile, ModuleDefinition, PricingRule, PricingRuleType
from SL_Weighbridge.models import Branch, Company, Customer, CustomerVehicleTypeDiscount, Item, Transaction, Vehicle, VehicleType
from SL_Weighbridge.pricing_review import review_charge


class PricingVisibilityTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name='Pricing Review', code='pricing-review')
        self.user = User.objects.create_user('discount-admin')
        TenantUserProfile.objects.create(user=self.user, tenant=self.tenant, is_tenant_admin=True)
        self.client = APIClient(); self.client.force_authenticate(self.user)
        self.customer = Customer.objects.create(tenant=self.tenant, name='Test Customer', phone_number='0700123123')
        self.type = VehicleType.objects.create(tenant=self.tenant, name='10 Wheeler', charge=800)
        company = Company.objects.create(tenant=self.tenant, name='Test Company')
        self.branch = Branch.objects.create(tenant=self.tenant, company=company, name='Test Branch')
        self.vehicle = Vehicle.objects.create(tenant=self.tenant, customer=self.customer, vehicle_type=self.type, number_plate='TEST 123')
        self.item = Item.objects.create(tenant=self.tenant, name='Ballast')
        self.tx = Transaction.objects.create(tenant=self.tenant, customer=self.customer, vehicle=self.vehicle,
            vehicle_type=self.type, branch=self.branch, item=self.item, weight_type='First Weight', operator='Operator', gross_weight=10000)
        self.legacy_url = '/api/commercial-weighbridge/discounts/legacy/'

    def discount(self):
        return CustomerVehicleTypeDiscount.objects.create(customer=self.customer, vehicle_type=self.type, discounted_charge=500)

    def upload(self, content, apply=False, filename='discounts.csv'):
        file = SimpleUploadedFile(filename, content.encode(), content_type='text/plain')
        return self.client.post(self.legacy_url, {'file': file, 'apply': str(apply).lower()}, format='multipart')

    def csv(self, charge=500):
        return f'customer_phone,vehicle_type,discounted_charge\n{self.customer.phone_number},10 Wheeler,{charge}\n'

    def test_unlisted_customer_uses_800_standard_rate(self):
        self.assertEqual(self.tx.charge, 800)
        self.assertEqual(review_charge(self.tx)['expected_charge_now'], '800')

    def test_legacy_type_discount_applies_with_general_flag_off_and_is_visible(self):
        discount = self.discount()
        self.tx.save(); self.tx.refresh_from_db()
        self.assertFalse(self.customer.discounted)
        self.assertEqual(self.tx.charge, 500)
        response = self.client.get(self.legacy_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data[0]['id'], discount.pk)
        self.assertEqual(response.data[0]['charge'], '500.00')
        review = review_charge(self.tx)
        self.assertEqual(review['source_id'], discount.pk)
        self.assertTrue(review['matches_current_configuration'])

    def test_charge_review_does_not_rewrite_historical_ticket(self):
        self.discount()
        result = self.client.get(f'/api/commercial-weighbridge/transactions/{self.tx.pk}/')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertFalse(result.data['pricing_review']['matches_current_configuration'])
        self.tx.refresh_from_db(); self.assertEqual(self.tx.charge, 800)

    def test_pricing_rule_precedes_legacy_discount(self):
        self.discount()
        module, _ = ModuleDefinition.objects.get_or_create(slug='weighbridge', defaults={'name': 'Weighbridge'})
        kind, _ = PricingRuleType.objects.get_or_create(slug='pricing-review-customer', defaults={'module': module, 'name': 'Customer'})
        PricingRule.objects.create(tenant=self.tenant, module=module, rule_type=kind, name='Current rule', amount=600,
            adjustment_mode='override', conditions={'customer_id': self.customer.pk}, is_active=True)
        self.assertEqual(Decimal(review_charge(self.tx)['expected_charge_now']), Decimal('600'))

    def test_preview_is_read_only_and_apply_is_idempotent(self):
        preview = self.upload(self.csv())
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertFalse(CustomerVehicleTypeDiscount.objects.exists())
        for _ in range(2):
            result = self.upload(self.csv(), apply=True)
            self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(CustomerVehicleTypeDiscount.objects.count(), 1)
        self.tx.refresh_from_db(); self.assertEqual(self.tx.charge, 800)

    def test_invalid_row_prevents_the_entire_import(self):
        result = self.upload(self.csv() + 'missing,10 Wheeler,600\n', apply=True)
        self.assertEqual(result.status_code, 400, result.data)
        self.assertFalse(CustomerVehicleTypeDiscount.objects.exists())

    def test_legacy_json_resolves_source_ids_by_phone_and_type_name(self):
        payload = {'format': 'sl-erp-legacy-metrix-v1', 'tables': {
            'SL_Weighbridge_customer': [{'id': 9999, 'name': self.customer.name, 'phone_number': self.customer.phone_number, 'discounted': False}],
            'SL_Weighbridge_vehicletype': [{'id': 8888, 'name': '10 Wheeler'}],
            'SL_Weighbridge_customervehicletypediscount': [{'customer_id': 9999, 'vehicle_type_id': 8888, 'discounted_charge': '500.00'}]}}
        result = self.upload(json.dumps(payload), apply=True, filename='legacy.json')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(CustomerVehicleTypeDiscount.objects.get().customer_id, self.customer.pk)

    def test_global_customer_discount_import_and_removal(self):
        result = self.upload(f'customer_name,vehicle_type,discounted_charge\nTest Customer,,450\n', apply=True)
        self.assertEqual(result.status_code, 200, result.data)
        self.customer.refresh_from_db(); self.assertTrue(self.customer.discounted)
        self.assertEqual(self.customer.charge, 450)
        result = self.client.delete(f'{self.legacy_url}customer/{self.customer.pk}/')
        self.assertEqual(result.status_code, 204)
        self.customer.refresh_from_db(); self.assertFalse(self.customer.discounted)

    def test_remove_discount_restores_standard_for_new_charge_calculation(self):
        row = self.discount()
        result = self.client.delete(f'{self.legacy_url}vehicle/{row.pk}/')
        self.assertEqual(result.status_code, 204)
        self.assertEqual(review_charge(self.tx)['expected_charge_now'], '800')

    def test_invalid_charges_and_duplicate_file_rows_are_rejected(self):
        for value in ('NaN', '-1', '500.001', 'Infinity'):
            self.assertEqual(self.upload(self.csv(value), apply=True).status_code, 400)
        self.assertEqual(self.upload(self.csv() + f'{self.customer.phone_number},10 Wheeler,400\n', apply=True).status_code, 400)
        self.assertFalse(CustomerVehicleTypeDiscount.objects.exists())

    def test_cross_organization_customer_is_not_imported_or_exposed(self):
        other = Tenant.objects.create(name='Other', code='pricing-review-other')
        foreign = Customer.objects.create(tenant=other, name='Foreign', phone_number='0700999999')
        row = CustomerVehicleTypeDiscount.objects.create(customer=foreign, vehicle_type=self.type, discounted_charge=100)
        self.assertEqual(self.client.get(self.legacy_url).data, [])
        self.assertEqual(self.client.delete(f'{self.legacy_url}vehicle/{row.pk}/').status_code, 404)
        result = self.upload('customer_phone,vehicle_type,discounted_charge\n0700999999,10 Wheeler,400\n', apply=True)
        self.assertEqual(result.status_code, 400)

    def test_viewer_cannot_manage_or_import_discounts(self):
        TenantUserProfile.objects.filter(user=self.user).update(is_tenant_admin=False)
        self.client.force_authenticate(User.objects.get(pk=self.user.pk))
        self.assertEqual(self.client.get(self.legacy_url).status_code, 403)
        self.assertEqual(self.upload(self.csv(), apply=True).status_code, 403)

    def test_transaction_list_and_csv_share_column_filters(self):
        params = {'column.vehicle_type_name.icontains': '10 Wheel', 'column.charge.gte': '700', 'column.item_name.icontains': 'Ballast', 'ordering': 'charge'}
        result = self.client.get('/api/commercial-weighbridge/transactions/', params)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual([row['id'] for row in result.data['results']], [self.tx.pk])
        result = self.client.get('/api/commercial-weighbridge/transactions/export/csv/', params)
        self.assertEqual(result.status_code, 200)
        rows = list(csv.DictReader(StringIO(result.content.decode())))
        self.assertEqual([int(row['TX ID']) for row in rows], [self.tx.pk])
        params['column.charge.lte'] = '500'
        result = self.client.get('/api/commercial-weighbridge/transactions/', params)
        self.assertEqual(result.data['count'], 0)

    def test_search_includes_vehicle_type_item_and_id(self):
        for search in ('10 Wheeler', 'Ballast', str(self.tx.pk)):
            result = self.client.get('/api/commercial-weighbridge/transactions/', {'search': search})
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(result.data['count'], 1)

    def test_operator_column_filters_the_displayed_actor_name(self):
        self.user.first_name = 'Actual'; self.user.last_name = 'Cashier'
        self.user.save(update_fields=['first_name', 'last_name'])
        Transaction.objects.filter(pk=self.tx.pk).update(created_by=self.user)
        result = self.client.get('/api/commercial-weighbridge/transactions/', {'column.operator.icontains': 'Actual Cashier', 'ordering': 'operator'})
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data['count'], 1)
        result = self.client.get('/api/commercial-weighbridge/transactions/', {'column.operator.icontains': 'Operator'})
        self.assertEqual(result.data['count'], 0)

    def test_unsafe_or_invalid_filter_parameters_are_rejected(self):
        for params in ({'ordering': 'customer__phone_number'}, {'column.customer_name.regex': '.*'}, {'column.charge.gte': 'nan'}, {'column.created_at.gte': 'wrong'}):
            result = self.client.get('/api/commercial-weighbridge/transactions/', params)
            self.assertEqual(result.status_code, 400, result.data)
