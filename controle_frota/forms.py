import re
from decimal import Decimal, InvalidOperation

from django import forms


def _normalize_brazilian_number(value):
    if not isinstance(value, str):
        return value
    text = value.strip().replace('R$', '').replace(' ', '')
    if ',' in text:
        return text.replace('.', '').replace(',', '.')
    if re.fullmatch(r'[+-]?\d{1,3}(?:\.\d{3})+', text):
        return text.replace('.', '')
    return text


class BrazilianNumberInput(forms.TextInput):
    def __init__(self, *args, decimal_places=2, trim=False, **kwargs):
        self.decimal_places = decimal_places
        self.trim = trim
        super().__init__(*args, **kwargs)

    def format_value(self, value):
        if value is None or isinstance(value, str):
            return value
        try:
            number = Decimal(str(value))
            formatted = f'{number:,.{self.decimal_places}f}'
        except (InvalidOperation, ValueError, TypeError):
            return value
        if self.trim:
            formatted = formatted.rstrip('0').rstrip('.')
        return formatted.replace(',', '\0').replace('.', ',').replace('\0', '.')


class BrazilianFloatField(forms.FloatField):
    widget = BrazilianNumberInput

    def to_python(self, value):
        return super().to_python(_normalize_brazilian_number(value))


class BrazilianDecimalField(forms.DecimalField):
    widget = BrazilianNumberInput

    def to_python(self, value):
        return super().to_python(_normalize_brazilian_number(value))
