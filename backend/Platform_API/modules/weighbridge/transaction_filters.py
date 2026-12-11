"""Allowlisted transaction column filters shared by the log and CSV export."""
from decimal import Decimal, InvalidOperation

from django.db.models import Q, F, Value, CharField
from django.db.models.functions import Coalesce, Concat, NullIf, Trim
from rest_framework.exceptions import ValidationError


TEXT_FIELDS = {
    'vehicle_plate': 'vehicle__number_plate', 'customer_name': 'customer__name',
    'branch_name': 'branch__name', 'item_name': 'item__name',
    'vehicle_type_name': 'vehicle_type__name', 'weight_type': 'weight_type',
    'destination': 'destination', 'payment_mode': 'payment_mode',
    'payment_status': 'payment_status', 'status': 'status', 'operator': '_display_operator',
    'driver_name': 'driver_name', 'driver_phone': 'driver_phone',
    'payment_reference': 'payment_reference', 'weight_reason': 'weight_reason',
}
NUMBER_FIELDS = {key: key for key in ('id', 'gross_weight', 'tare_weight', 'net_weight', 'charge')}
DATE_FIELDS = {key: key for key in ('created_at', 'updated_at', 'gross_weight_date', 'tare_weight_date', 'payment_received_at')}
BOOL_FIELDS = {key: key for key in ('discounted', 'approval_status', 'manual_weight_capture', 'invoiced', 'paired')}
FIELDS = {**TEXT_FIELDS, **NUMBER_FIELDS, **DATE_FIELDS, **BOOL_FIELDS}


def apply_column_filters(qs, params):
    """Combine column predicates with AND; search covers the displayed text fields."""
    # Match the Operator column's actor display name, including older tickets
    # that have only a legacy operator string.
    qs = qs.annotate(_display_operator=Coalesce(
        NullIf(Trim(Concat('created_by__first_name', Value(' '), 'created_by__last_name')), Value('')),
        F('created_by__username'),
        NullIf(Trim(Concat('last_modified_by__first_name', Value(' '), 'last_modified_by__last_name')), Value('')),
        F('last_modified_by__username'), F('operator'), Value(''), output_field=CharField(),
    ))
    if search := params.get('search', '').strip():
        query = Q()
        for field in TEXT_FIELDS.values():
            query |= Q(**{f'{field}__icontains': search})
        query |= Q(created_by__username__icontains=search) | Q(last_modified_by__username__icontains=search)
        if search.isdecimal():
            query |= Q(pk=int(search))
        qs = qs.filter(query)
    for key, raw in params.items():
        if not key.startswith('column.') or raw == '':
            continue
        parts = key.split('.')
        if len(parts) != 3 or parts[1] not in FIELDS:
            raise ValidationError({key: 'Unknown transaction column.'})
        _, column, lookup = parts
        allowed = ('icontains', 'exact') if column in TEXT_FIELDS else ('exact', 'gte', 'lte')
        if column in BOOL_FIELDS:
            allowed = ('exact',)
        if lookup not in allowed:
            raise ValidationError({key: 'Unsupported column comparison.'})
        value = raw
        if column in NUMBER_FIELDS:
            try:
                value = Decimal(raw)
                if not value.is_finite():
                    raise InvalidOperation
            except InvalidOperation:
                raise ValidationError({key: 'Enter a finite number.'})
        elif column in BOOL_FIELDS:
            if raw.lower() not in ('true', 'false'):
                raise ValidationError({key: 'Choose true or false.'})
            value = raw.lower() == 'true'
        elif column in DATE_FIELDS:
            from django.utils.dateparse import parse_datetime
            from django.utils.timezone import is_naive, make_aware
            try:
                value = parse_datetime(raw)
            except ValueError:
                value = None
            if value is None:
                raise ValidationError({key: 'Enter a date and time.'})
            if is_naive(value):
                value = make_aware(value)
        qs = qs.filter(**{f'{FIELDS[column]}__{lookup}': value})
    ordering = params.get('ordering', '-created_at')
    column = ordering.removeprefix('-')
    if column not in FIELDS:
        raise ValidationError({'ordering': 'Unknown transaction sort column.'})
    order = ('-' if ordering.startswith('-') else '') + FIELDS[column]
    return qs.order_by(order, '-pk') if column != 'id' else qs.order_by(order)
