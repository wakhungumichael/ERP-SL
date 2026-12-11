"""Review legacy pricing and import discounts without replacing customer data."""
import csv
import json
from decimal import Decimal, InvalidOperation
from io import StringIO

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from Platform_API.modules.mixins import has_active_permission, tenant_or_403
from SL_Weighbridge.models import Customer, CustomerVehicleTypeDiscount, VehicleType


def amount(value):
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result < 0 or result > Decimal('99999999.99') or result != result.quantize(Decimal('.01')):
            raise InvalidOperation
        return result
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError('Charge must be a nonnegative amount with at most two decimal places.')


def parse_rows(upload):
    if upload.size > 5 * 1024 * 1024:
        raise ValidationError('Upload a file smaller than 5 MB.')
    try:
        content = upload.read().decode('utf-8-sig')
        if upload.name.lower().endswith('.json'):
            payload = json.loads(content)
            if payload.get('format') != 'sl-erp-legacy-metrix-v1':
                raise ValidationError('Unsupported legacy export format.')
            tables = payload['tables']
            customers = {str(row['id']): row for row in tables['SL_Weighbridge_customer']}
            types = {str(row['id']): row for row in tables['SL_Weighbridge_vehicletype']}
            rows = []
            for discount in tables.get('SL_Weighbridge_customervehicletypediscount', []):
                customer = customers[str(discount['customer_id'])]
                vehicle_type = types[str(discount['vehicle_type_id'])]
                rows.append({'customer_phone': customer.get('phone_number', ''), 'customer_name': customer['name'], 'vehicle_type': vehicle_type['name'], 'discounted_charge': discount['discounted_charge']})
            for customer in customers.values():
                if customer.get('discounted'):
                    rows.append({'customer_phone': customer.get('phone_number', ''), 'customer_name': customer['name'], 'vehicle_type': '', 'discounted_charge': customer['charge']})
        else:
            reader = csv.DictReader(StringIO(content))
            if not reader.fieldnames or not {'vehicle_type', 'discounted_charge'}.issubset(reader.fieldnames) or not {'customer_phone', 'customer_name'}.intersection(reader.fieldnames):
                raise ValidationError('CSV requires customer_phone or customer_name, vehicle_type, discounted_charge.')
            rows = list(reader)
    except (UnicodeError, json.JSONDecodeError, KeyError, TypeError, AttributeError, csv.Error):
        raise ValidationError('Invalid file or missing legacy customer/vehicle references.')
    if not rows or len(rows) > 5000:
        raise ValidationError('Import between 1 and 5000 discount rows. Use CSV for a discounts-only transfer.')
    return rows


def prepare_rows(tenant, rows):
    prepared, errors, seen = [], [], set()
    for index, row in enumerate(rows, 2):
        try:
            phone = str(row.get('customer_phone') or '').strip()
            name = str(row.get('customer_name') or '').strip()
            candidates = Customer.objects.filter(tenant=tenant, is_deleted=False)
            if phone:
                candidates = candidates.filter(phone_number=phone)
            elif name:
                candidates = candidates.filter(name__iexact=name)
            else:
                raise ValidationError('A customer phone or name is required.')
            matches = list(candidates[:2])
            if len(matches) != 1:
                raise ValidationError('Customer was not found uniquely in this organization. Match by phone where names repeat.')
            customer = matches[0]
            type_name = str(row.get('vehicle_type') or '').strip()
            vehicle_type = None
            if type_name:
                types = list(VehicleType.objects.filter(tenant=tenant, name__iexact=type_name)[:2])
                if len(types) != 1:
                    raise ValidationError('Vehicle type was not found uniquely in this organization.')
                vehicle_type = types[0]
            charge = amount(row.get('discounted_charge'))
            key = (customer.pk, getattr(vehicle_type, 'pk', None))
            if key in seen:
                raise ValidationError('Duplicate customer/vehicle-type combination in the file.')
            seen.add(key)
            if vehicle_type and CustomerVehicleTypeDiscount.objects.filter(customer=customer, vehicle_type=vehicle_type).count() > 1:
                raise ValidationError('Duplicate existing discounts need review before importing this combination.')
            prepared.append((customer, vehicle_type, charge))
        except ValidationError as exc:
            errors.append({'row': index, 'error': exc.detail})
    if errors:
        raise ValidationError({'rows': errors})
    return prepared


class LegacyDiscountsView(APIView):
    permission_classes = [IsAuthenticated]

    def tenant(self, request):
        from .views import _is_weighbridge_tenant_admin
        if not (request.user.is_superuser or _is_weighbridge_tenant_admin(request.user) or has_active_permission(request.user, 'SL_Weighbridge.can_manage_weighbridge_settings')):
            raise PermissionDenied('You need permission to manage weighbridge settings.')
        tenant = tenant_or_403(request.user)
        if tenant is None:
            raise ValidationError('Select an organization before managing discounts.')
        return tenant

    def get(self, request):
        tenant = self.tenant(request)
        discounts = CustomerVehicleTypeDiscount.objects.filter(customer__tenant=tenant, vehicle_type__tenant=tenant).select_related('customer', 'vehicle_type').order_by('customer__name', 'id')
        rows = [{'id': row.pk, 'kind': 'vehicle', 'customer_name': row.customer.name, 'vehicle_type_name': row.vehicle_type.name, 'charge': str(row.discounted_charge)} for row in discounts]
        rows += [{'id': row.pk, 'kind': 'customer', 'customer_name': row.name, 'vehicle_type_name': 'All vehicle types (fallback)', 'charge': str(row.charge)} for row in Customer.objects.filter(tenant=tenant, discounted=True).order_by('name')]
        return Response(rows)

    def post(self, request):
        tenant = self.tenant(request)
        upload = request.FILES.get('file')
        if upload is None:
            raise ValidationError({'file': 'Choose a CSV or legacy JSON file.'})
        apply = serializers.BooleanField().run_validation(request.data.get('apply', False))
        with transaction.atomic():
            # Serialize concurrent imports for the same organization.
            if apply:
                type(tenant).objects.select_for_update().get(pk=tenant.pk)
            prepared = prepare_rows(tenant, parse_rows(upload))
            preview = [{'customer_name': customer.name, 'vehicle_type_name': vehicle_type.name if vehicle_type else 'All vehicle types (fallback)', 'charge': str(charge)} for customer, vehicle_type, charge in prepared]
            if apply:
                for customer, vehicle_type, charge in prepared:
                    if vehicle_type:
                        CustomerVehicleTypeDiscount.objects.update_or_create(customer=customer, vehicle_type=vehicle_type, defaults={'discounted_charge': charge})
                    else:
                        Customer.objects.filter(pk=customer.pk, tenant=tenant).update(discounted=True, charge=charge)
        return Response({'applied': apply, 'count': len(preview), 'rows': preview})


class LegacyDiscountDetailView(LegacyDiscountsView):
    http_method_names = ['patch', 'delete', 'options']

    def patch(self, request, kind, pk):
        tenant = self.tenant(request)
        if kind not in ('vehicle', 'customer'):
            raise ValidationError({'kind': 'Choose vehicle or customer.'})
        charge = amount(request.data.get('charge'))
        if kind == 'vehicle':
            row = get_object_or_404(CustomerVehicleTypeDiscount, pk=pk, customer__tenant=tenant, vehicle_type__tenant=tenant)
            row.discounted_charge = charge
            row.save(update_fields=['discounted_charge'])
        else:
            row = get_object_or_404(Customer, pk=pk, tenant=tenant, discounted=True)
            row.charge = charge
            row.save(update_fields=['charge'])
        return Response({'charge': str(charge)})

    def delete(self, request, kind, pk):
        tenant = self.tenant(request)
        if kind not in ('vehicle', 'customer'):
            raise ValidationError({'kind': 'Choose vehicle or customer.'})
        if kind == 'vehicle':
            get_object_or_404(CustomerVehicleTypeDiscount, pk=pk, customer__tenant=tenant, vehicle_type__tenant=tenant).delete()
        else:
            row = get_object_or_404(Customer, pk=pk, tenant=tenant, discounted=True)
            row.discounted = False
            row.save(update_fields=['discounted'])
        return Response(status=204)
