# Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu.
"""
Tests for TransactionReceivePaymentView idempotency guard.

Verifies that a second POST to receive-payment on an already-Paid
transaction returns HTTP 400 instead of silently succeeding.
"""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient


def _create_base_objects():
    from SL_Weighbridge.models import Company, Branch, Currency, VehicleType

    company = Company.objects.create(
        name="Test Co", address="1 Road", email="co@test.com", phone="0700000000"
    )
    branch = Branch.objects.create(
        company=company,
        name="Main",
        address="1 Road",
        email="branch@test.com",
        phone="0700000001",
    )
    currency = Currency.objects.create(name="Kenya Shilling", code="KES", symbol="KSh")
    vehicle_type = VehicleType.objects.create(
        name="Lorry",
        charge=500,
        currency=currency,
        max_tare_weight=10000,
    )
    return dict(branch=branch, vehicle_type=vehicle_type, currency=currency)


def _make_completed_transaction(branch, vehicle_type):
    from SL_Weighbridge.models import Customer, Vehicle, Item, Transaction

    customer = Customer.objects.create(
        name="Test Customer",
        phone_number="+254700000001",
        email="customer@test.com",
    )
    vehicle = Vehicle.objects.create(
        customer=customer,
        vehicle_type=vehicle_type,
        number_plate="KBB123A",
    )
    item, _ = Item.objects.get_or_create(name="Gravel")
    return Transaction.objects.create(
        branch=branch,
        customer=customer,
        vehicle=vehicle,
        operator="op1",
        item=item,
        vehicle_type=vehicle_type,
        status="Completed",
        approval_status=True,
        payment_mode="Cash",
        payment_status="Pending",
        charge=1000.00,
        destination="Mombasa",
        weight_type="First Weight",
    )


class ReceivePaymentIdempotencyTests(TestCase):
    """
    POST /api/commercial-weighbridge/transactions/<pk>/receive-payment/
    must reject a second submission with HTTP 400 when already Paid.
    """

    def setUp(self):
        from Platform_Core.models import Tenant, TenantUserProfile

        self.client = APIClient()
        self.tenant = Tenant.objects.create(name="Test Tenant", code="test-tenant")
        self.user = User.objects.create_user(
            username="testop", password="pass", is_staff=True
        )
        TenantUserProfile.objects.create(
            user=self.user,
            tenant=self.tenant,
            is_tenant_admin=True,
        )
        self.client.force_authenticate(user=self.user)

        base = _create_base_objects()
        self.tx = _make_completed_transaction(base["branch"], base["vehicle_type"])
        self.tx.tenant = self.tenant
        self.tx.save(update_fields=["tenant"])

    def _post_receive_payment(self, method="Cash", reference="REF001"):
        url = reverse("wb-transaction-receive-payment", kwargs={"pk": self.tx.pk})
        return self.client.post(
            url, {"method": method, "reference": reference}, format="json"
        )

    def test_first_payment_succeeds(self):
        """Payment works when the nullable related rows are absent on PostgreSQL."""
        self.tx.operation_type = None
        self.tx.auto_invoice = None
        self.tx.save(update_fields=['operation_type', 'auto_invoice'])
        response = self._post_receive_payment()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["payment_status"], "Paid")

    def test_completed_legacy_ticket_can_be_paid_without_approval_flag(self):
        self.tx.approval_status = False
        self.tx.save(update_fields=['approval_status'])
        before = (self.tx.status, self.tx.gross_weight, self.tx.tare_weight, self.tx.charge)
        response = self._post_receive_payment(reference='LEGACY-RECEIPT')
        self.assertEqual(response.status_code, 200, response.data)
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.payment_status, 'Paid')
        self.assertEqual(self.tx.payment_reference, 'LEGACY-RECEIPT')
        self.assertFalse(self.tx.approval_status)
        self.assertEqual((self.tx.status, self.tx.gross_weight, self.tx.tare_weight, self.tx.charge), before)
        duplicate = self._post_receive_payment(reference='DUPLICATE')
        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.payment_reference, 'LEGACY-RECEIPT')

    def test_rejected_ticket_cannot_receive_payment(self):
        self.tx.status = 'Rejected'
        self.tx.approval_status = False
        self.tx.save(update_fields=['status', 'approval_status'])
        response = self._post_receive_payment()
        self.assertEqual(response.status_code, 400, response.data)
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.payment_status, 'Pending')

    def test_manual_first_weight_must_be_paid_before_approval(self):
        self.tx.status = 'Draft'
        self.tx.manual_weight_capture = True
        self.tx.approval_status = False
        self.tx.save()
        response = self.client.post(reverse('wb-transaction-approve', kwargs={'pk': self.tx.pk}), {}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('Payment is pending', str(response.data))
        self.tx.refresh_from_db()
        self.assertFalse(self.tx.approval_status)
        self.assertEqual(self.tx.status, 'Draft')
        context = self.client.get(reverse('wb-workflow-context'), {'vehicle_id': self.tx.vehicle_id})
        self.assertEqual(context.status_code, 200, context.data)
        self.assertEqual(context.data['first_weight_blocker']['id'], self.tx.pk)
        paid = self._post_receive_payment()
        self.assertEqual(paid.status_code, 200, paid.data)
        self.tx.refresh_from_db()
        self.assertFalse(self.tx.approval_status)
        self.assertEqual(self.tx.status, 'Draft')
        approved = self.client.post(reverse('wb-transaction-approve', kwargs={'pk': self.tx.pk}), {}, format='json')
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertFalse(approved.data['payment_pending'])
        context = self.client.get(reverse('wb-workflow-context'), {'vehicle_id': self.tx.vehicle_id})
        self.assertIsNone(context.data['first_weight_blocker'])

    def test_each_non_debt_method_blocks_unpaid_first_weight_approval(self):
        for method in ['Cash', 'M-Pesa', 'Cheque', 'Bank Transfer', '']:
            with self.subTest(method=method):
                self.tx.status = 'Draft'
                self.tx.manual_weight_capture = True
                self.tx.approval_status = False
                self.tx.payment_mode = method
                self.tx.save()
                response = self.client.post(reverse('wb-transaction-approve', kwargs={'pk': self.tx.pk}), {}, format='json')
                self.assertEqual(response.status_code, 400, response.data)

    def test_paid_draft_cannot_be_edited_and_lose_its_payment(self):
        self.tx.status = 'Draft'
        self.tx.manual_weight_capture = True
        self.tx.approval_status = False
        self.tx.payment_status = 'Paid'
        self.tx.save()
        response = self.client.patch(reverse('wb-transaction-detail', kwargs={'pk': self.tx.pk}), {'destination': 'Changed'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.payment_status, 'Paid')
        self.assertEqual(self.tx.destination, 'Mombasa')

    def test_edit_cannot_clear_manual_review_and_approve_unpaid_draft(self):
        self.tx.status = 'Draft'
        self.tx.manual_weight_capture = True
        self.tx.approval_status = False
        self.tx.save()
        response = self.client.patch(reverse('wb-transaction-detail', kwargs={'pk': self.tx.pk}), {'manual_weight_capture': False, 'approval_status': True}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.tx.refresh_from_db()
        self.assertFalse(self.tx.approval_status)
        self.assertEqual(self.tx.status, 'Draft')

    def test_workflow_completion_cannot_bypass_unpaid_first_weight(self):
        from types import SimpleNamespace
        from rest_framework.exceptions import ValidationError
        from Platform_API.modules.platform.views import _sync_workflow_entity_state
        self.tx.status = 'In Progress'
        self.tx.approval_status = False
        self.tx.save()
        item = SimpleNamespace(module_slug='weighbridge', entity_type='weighbridge_transaction', entity_id=self.tx.pk, tenant=self.tenant)
        with self.assertRaises(ValidationError):
            _sync_workflow_entity_state(item, 'complete', self.user)
        self.tx.refresh_from_db()
        self.assertFalse(self.tx.approval_status)
        self.assertEqual(self.tx.status, 'In Progress')

    def test_no_charge_operation_does_not_require_payment_before_approval(self):
        from SL_Weighbridge.models import WeighingOperationType
        self.tx.status = 'Draft'
        self.tx.manual_weight_capture = True
        self.tx.approval_status = False
        self.tx.operation_type = WeighingOperationType.objects.create(tenant=self.tenant, code='FREE_FIRST', name='Free first weight', flow_kind='first', requires_payment=False)
        self.tx.save()
        response = self.client.post(reverse('wb-transaction-approve', kwargs={'pk': self.tx.pk}), {}, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_manual_debt_approval_has_no_payment_blocker(self):
        self.tx.status = 'Draft'
        self.tx.manual_weight_capture = True
        self.tx.approval_status = False
        self.tx.payment_mode = 'Debt'
        self.tx.save()
        response = self.client.post(reverse('wb-transaction-approve', kwargs={'pk': self.tx.pk}), {}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data['payment_pending'])
        context = self.client.get(reverse('wb-workflow-context'), {'vehicle_id': self.tx.vehicle_id})
        self.assertIsNone(context.data['first_weight_blocker'])

    def test_second_payment_returns_400(self):
        """Second POST on an already-Paid transaction returns 400."""
        first = self._post_receive_payment()
        self.assertEqual(first.status_code, 200, first.data)

        second = self._post_receive_payment()
        self.assertEqual(second.status_code, 400, second.data)
        self.assertIn("already been recorded", second.data["error"])

    def test_second_payment_does_not_alter_transaction(self):
        """The transaction record is unchanged after a rejected duplicate POST."""
        from SL_Weighbridge.models import Transaction

        self._post_receive_payment(method="Cash", reference="REF001")
        self._post_receive_payment(method="M-Pesa", reference="REF999")

        self.tx.refresh_from_db()
        self.assertEqual(self.tx.payment_status, "Paid")
        self.assertEqual(self.tx.payment_mode, "Cash")  # first write wins

    def test_pending_transaction_cannot_receive_payment(self):
        """A pending weighment must be approved and completed before settlement."""
        self.tx.status = "Pending"
        self.tx.save(update_fields=["status"])

        response = self._post_receive_payment()
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("Approve and complete", response.data["error"])
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.payment_status, "Pending")

    def test_debt_method_keeps_transaction_pending_and_invoice_outstanding(self):
        """Debt should flag the transaction without falsely settling the linked invoice."""
        from Platform_API.modules.payments.views import create_draft_invoice_for_transaction

        invoice = create_draft_invoice_for_transaction(self.tx)
        self.assertIsNotNone(invoice)
        self.assertEqual(invoice.status, "draft")

        response = self._post_receive_payment(method="Debt", reference="DEBT001")
        self.assertEqual(response.status_code, 200, response.data)

        self.tx.refresh_from_db()
        invoice.refresh_from_db()

        self.assertEqual(self.tx.payment_mode, "Debt")
        self.assertEqual(self.tx.payment_status, "Pending")
        self.assertEqual(invoice.status, "issued")
        self.assertEqual(response.data["payment_status"], "Pending")
        self.assertEqual(response.data["invoice_status"], "issued")

    def test_completed_second_weight_can_receive_payment_without_approval_flag(self):
        from SL_Weighbridge.models import WeighingOperationType
        self.tx.operation_type = WeighingOperationType.objects.create(
            tenant=self.tenant, code='PAID_SECOND', name='Paid second weight',
            flow_kind='second', requires_payment=True,
        )
        self.tx.approval_status = False
        self.tx.weight_type = "Second Weight"
        self.tx.save(update_fields=["approval_status", "weight_type", "operation_type"])
        response = self._post_receive_payment()
        self.assertEqual(response.status_code, 200, response.data)
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.payment_status, "Paid")
        self.assertEqual(self.tx.status, "Completed")
        self.assertFalse(self.tx.approval_status)

    def test_no_payment_operation_rejects_payment_collection(self):
        from SL_Weighbridge.models import WeighingOperationType

        self.tx.operation_type = WeighingOperationType.objects.create(
            tenant=self.tenant,
            code="SECOND_WEIGHT_TEST",
            name="Second Weight Test",
            flow_kind="second",
            requires_payment=False,
        )
        self.tx.save(update_fields=["operation_type"])

        response = self._post_receive_payment()

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("not enabled", response.data["error"])
