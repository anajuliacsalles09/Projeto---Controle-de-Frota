from datetime import date

from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from abastecimento.forms import AbastecimentoForm
from abastecimento.models import Abastecimento
from usuario.models import Usuario
from veiculo.models import Veiculo
from viagem.models import Viagem


class AbastecimentoTripLinkTests(TestCase):
    def test_price_per_liter_is_decimal_and_handles_missing_or_zero_quantities(self):
        from decimal import Decimal
        fuel = self.abastecimento()
        fuel.valor = 10
        fuel.litros = 3
        self.assertEqual(fuel.preco_por_litro, Decimal('3.33'))
        for liters in (0, -1, None, float('nan')):
            fuel.litros = liters
            self.assertIsNone(fuel.preco_por_litro)

    def setUp(self):
        self.driver = Usuario.objects.create(username='fuel-driver', numero=87)
        self.vehicle = Veiculo.objects.create(
            placa='FUEL001', modelo='Caminhão', marca='Marca', ano=2025,
            quilometragem_inicial=0, capacidade_carga=30000,
        )
        self.other_vehicle = Veiculo.objects.create(
            placa='FUEL002', modelo='Van', marca='Marca', ano=2025,
            quilometragem_inicial=0, capacidade_carga=1000,
        )
        self.trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle,
            origem='A', destino='B', valor_frete=100,
        )

    def abastecimento(self, *, viagem=None, veiculo=None):
        return Abastecimento(
            viagem=viagem or self.trip, veiculo=veiculo or self.vehicle,
            litros=100, valor=700, data=date(2026, 12, 1),
            tipo_combustivel='Diesel', nome_posto='Posto teste',
        )

    def test_multiple_fuel_records_link_to_trip_and_model_rejects_mismatched_vehicle(self):
        self.abastecimento().save()
        self.abastecimento().save()
        self.assertEqual(self.trip.abastecimentos.count(), 2)
        with self.assertRaises(ValidationError):
            self.abastecimento(veiculo=self.other_vehicle).save()
        form = AbastecimentoForm(data={
            'viagem': self.trip.pk, 'veiculo': self.other_vehicle.pk,
            'litros': '50', 'valor': '350', 'data': '2026-12-01',
            'tipo_combustivel': 'Diesel', 'nome_posto': 'Outro posto',
        })
        self.assertFalse(form.is_valid())

    def test_rejects_nonpositive_fuel_on_create_edit_and_save(self):
        self.client.force_login(User.objects.create_superuser(username='fuel-validator'))
        registro = self.abastecimento()
        registro.save()
        dados = {
            'veiculo': self.vehicle.pk, 'viagem': self.trip.pk, 'litros': '10,00',
            'valor': '62,50', 'data': '2026-12-01', 'tipo_combustivel': 'Diesel',
        }
        for url in (reverse('abastecimento_create'), reverse('abastecimento_update', args=[registro.pk])):
            for campo in ('litros', 'valor'):
                for valor in ('0', '-1,25'):
                    response = self.client.post(url, {**dados, campo: valor})
                    self.assertIn(campo, response.context['form'].errors)
        self.assertEqual(Abastecimento.objects.count(), 1)
        registro.refresh_from_db()
        self.assertEqual((registro.litros, registro.valor), (100, 700))
        registro.valor = float('inf')
        with self.assertRaises(ValidationError):
            registro.save()

    def test_fuel_without_trip_is_not_added_to_trip_expenses(self):
        from despesa.models import Despesa

        self.abastecimento().save()
        self.assertEqual(self.trip.abastecimentos.count(), 1)
        self.assertEqual(Despesa.calcular_total(self.trip), 0)
