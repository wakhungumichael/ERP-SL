"""Explain current pricing without claiming historical provenance or changing a bill."""
from decimal import Decimal
from Platform_Core.pricing import resolve_pricing_rule
from .models import CustomerVehicleTypeDiscount


def review_charge(tx):
    base = tx.vehicle_type.get_effective_charge()
    source, source_id, expected = 'Vehicle type standard charge', tx.vehicle_type_id, base
    if tx.weight_type == 'Second Weight':
        source, source_id, expected = 'Second weight (charge carried by first ticket)', None, Decimal('0')
    elif tx.weight_type == 'First Weight':
        result = resolve_pricing_rule(tenant=tx.tenant, module_slug='weighbridge', base_amount=base, context={
            'customer_id': tx.customer_id, 'vehicle_type_id': tx.vehicle_type_id,
            'weight_type': tx.weight_type, 'weight_kg': tx.gross_weight,
        })
        if result['matched']:
            source, source_id, expected = f"Pricing rule: {result['rule'].name}", result['rule'].pk, result['amount']
        else:
            discount = CustomerVehicleTypeDiscount.objects.filter(customer=tx.customer, vehicle_type=tx.vehicle_type).order_by('pk').first()
            if discount:
                source, source_id, expected = 'Legacy customer / vehicle type discount', discount.pk, discount.discounted_charge
            elif tx.customer.discounted:
                source, source_id, expected = 'Legacy customer default charge', tx.customer_id, tx.customer.charge
    else:
        return {'source': 'No automatic pricing for this weighing type', 'stored_charge': str(tx.charge), 'historical_provenance_available': False}
    return {'source': source, 'source_id': source_id, 'standard_charge_now': str(base), 'expected_charge_now': str(expected),
            'stored_charge': str(tx.charge), 'matches_current_configuration': Decimal(str(tx.charge)) == Decimal(str(expected)),
            'historical_provenance_available': False}
