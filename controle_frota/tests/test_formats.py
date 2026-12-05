from django.test import SimpleTestCase
from decimal import Decimal

from controle_frota.templatetags.formatos import br_currency, br_number, kg_to_tons
from controle_frota.forms import BrazilianDecimalField, BrazilianFloatField


class BrazilianFormattingTests(SimpleTestCase):
    def test_numbers_and_currency_use_brazilian_separators(self):
        self.assertEqual(br_currency(1500), 'R$ 1.500,00')
        self.assertEqual(br_number(500000), '500.000')
        self.assertEqual(br_number(793.14), '793,14')
        self.assertEqual(br_number(6.2), '6,2')

    def test_kilograms_convert_to_tons_without_rounding_away_precision(self):
        self.assertEqual(kg_to_tons(18000), '18')
        self.assertEqual(kg_to_tons('18500.5'), '18,5005')

    def test_form_fields_accept_brazilian_decimal_and_thousands_separators(self):
        self.assertEqual(BrazilianFloatField().clean('1.500,00'), 1500.0)
        self.assertEqual(BrazilianFloatField().clean('500.000'), 500000.0)
        self.assertEqual(BrazilianFloatField().clean('3,5'), 3.5)
        self.assertEqual(BrazilianDecimalField(max_digits=8, decimal_places=4).clean('18,5005'), Decimal('18.5005'))
