from decimal import Decimal, InvalidOperation

from django import template


register = template.Library()


def _number(value, decimal_places=4, trim=True):
    if value is None or value == '':
        return ''
    try:
        number = Decimal(str(value))
        quantum = Decimal('1').scaleb(-decimal_places)
        rounded = number.quantize(quantum)
    except (InvalidOperation, ValueError, TypeError):
        return ''
    formatted = f'{rounded:,.{decimal_places}f}'
    if trim and '.' in formatted:
        formatted = formatted.rstrip('0').rstrip('.')
    return formatted.replace(',', '\0').replace('.', ',').replace('\0', '.')


@register.filter(name='br_number')
def br_number(value, decimal_places=None):
    if decimal_places is None:
        return _number(value, decimal_places=4, trim=True)
    try:
        places = min(max(int(decimal_places), 0), 8)
    except (TypeError, ValueError):
        places = 2
    return _number(value, decimal_places=places, trim=False)


@register.filter(name='br_currency')
def br_currency(value):
    formatted = _number(value, decimal_places=2, trim=False)
    return f'R$ {formatted}' if formatted else 'R$ 0,00'


@register.filter(name='kg_to_tons')
def kg_to_tons(value):
    try:
        tons = Decimal(str(value)) / Decimal('1000')
    except (InvalidOperation, ValueError, TypeError):
        return ''
    return _number(tons, decimal_places=4, trim=True)
