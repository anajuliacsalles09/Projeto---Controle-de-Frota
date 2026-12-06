from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from usuario.models import Usuario
from veiculo.models import Veiculo
from viagem.models import Viagem
from .forms import CargaForm
from .models import Carga
from .models import resumo_capacidade_viagem


class CargoWeightUnitTests(TestCase):
    def setUp(self):
        driver = Usuario.objects.create(username='cargo-driver', numero=22)
        vehicle = Veiculo.objects.create(
            placa='LOAD123', modelo='Caminhão', marca='Marca', ano=2025,
            quilometragem_inicial=0, capacidade_carga=30000,
        )
        self.trip = Viagem.objects.create(
            usuario=driver, veiculo=vehicle, origem='A', destino='B', valor_frete=100,
        )

    def test_form_converts_tons_to_kg_and_preserves_edit_precision(self):
        form = CargaForm(data={
            'viagem': self.trip.pk,
            'descricao': 'Carga de teste',
            'peso_t': '18.5005',
            'valor': '1500.00',
            'frete': '3500.00',
            'observacao': 'Teste',
        })
        self.assertTrue(form.is_valid(), form.errors)
        carga = form.save()
        self.assertEqual(carga.peso, 18500.5)

        edit_form = CargaForm(instance=carga)
        self.assertEqual(
            Decimal(str(edit_form['peso_t'].value())), Decimal('18.5005')
        )

    def test_contextual_load_creation_returns_to_trip_and_allows_continuing_without_load(self):
        from django.contrib.auth.models import User
        from django.urls import reverse
        self.client.force_login(User.objects.create_superuser(username='cargo-flow-admin'))
        url = f"{reverse('carga_create')}?viagem={self.trip.pk}"
        initial = self.client.get(url)
        self.assertContains(initial, 'Continuar sem carga')
        self.assertEqual(initial.context['form'].initial['viagem'], self.trip.pk)
        self.assertEqual(self.trip.carga_set.count(), 0)
        response = self.client.post(url, {
            'viagem': self.trip.pk, 'descricao': 'Carga do novo fluxo',
            'peso_t': '18', 'valor': '10000', 'frete': '3500', 'observacao': 'Teste',
        })
        self.assertRedirects(response, reverse('viagem_detail', args=[self.trip.pk]))
        detail = self.client.get(response.url)
        self.assertContains(detail, 'Carga do novo fluxo')
        self.assertContains(detail, 'Adicionar carga a esta viagem')
        self.assertEqual(self.trip.carga_set.get().frete, Decimal('3500.00'))

    def test_form_accepts_brazilian_decimal_separator(self):
        form = CargaForm(data={
            'viagem': self.trip.pk,
            'descricao': 'Carga com vírgula',
            'peso_t': '18,5005',
            'valor': '1.500,00',
            'frete': '3.500,00',
            'observacao': 'Teste',
        })
        self.assertTrue(form.is_valid(), form.errors)
        carga = form.save()
        self.assertEqual(carga.peso, 18500.5)
        self.assertEqual(carga.valor, 1500.0)

    def test_trip_can_have_multiple_loads_and_contextual_form_limits_trip(self):
        another_trip = Viagem.objects.create(
            usuario=self.trip.usuario, veiculo=self.trip.veiculo,
            origem='B', destino='C', valor_frete=50,
        )
        form = CargaForm(viagem=self.trip)
        self.assertEqual(list(form.fields['viagem'].queryset), [self.trip])
        self.assertEqual(form.initial['viagem'], self.trip.pk)

        for description in ('Carga 1', 'Carga 2'):
            carga_form = CargaForm(data={
                'viagem': self.trip.pk, 'descricao': description,
                'peso_t': '1', 'valor': '10', 'observacao': 'Teste',
                'frete': '100.00',
            }, viagem=self.trip)
            self.assertTrue(carga_form.is_valid(), carga_form.errors)
            carga_form.save()
        self.assertEqual(self.trip.carga_set.count(), 2)
        self.assertNotEqual(another_trip.pk, self.trip.pk)

    def test_capacity_summary_uses_kilograms_and_reports_tons_and_occupancy(self):
        for description, tons in (('Carga 1', '18'), ('Carga 2', '9')):
            form = CargaForm(data={
                'viagem': self.trip.pk, 'descricao': description,
                'peso_t': tons, 'valor': '10', 'observacao': 'Teste',
                'frete': '3500.00' if description == 'Carga 1' else '2000.00',
            })
            self.assertTrue(form.is_valid(), form.errors)
            form.save()

        summary = resumo_capacidade_viagem(self.trip)
        self.assertEqual(summary.capacidade_kg, Decimal('30000.0'))
        self.assertEqual(summary.peso_total_kg, Decimal('27000.0'))
        self.assertEqual(summary.disponivel_kg, Decimal('3000.0'))
        self.assertEqual(summary.ocupacao_percentual, Decimal('90.0'))

    def test_backend_rejects_over_capacity_load_and_weight_or_trip_changes(self):
        first = Carga.objects.create(
            viagem=self.trip, descricao='Carga 1', peso=18000,
            valor=10, observacao='Teste',
        )
        second = Carga.objects.create(
            viagem=self.trip, descricao='Carga 2', peso=9000,
            valor=10, observacao='Teste',
        )
        with self.assertRaises(ValidationError):
            Carga.objects.create(
                viagem=self.trip, descricao='Excedente', peso=3000.01,
                valor=10, observacao='Teste',
            )

        first.peso = 22000
        with self.assertRaises(ValidationError):
            first.save()

        other_vehicle = Veiculo.objects.create(
            placa='SMALL01', modelo='Van', marca='Marca', ano=2025,
            quilometragem_inicial=0, capacidade_carga=15000,
        )
        other_trip = Viagem.objects.create(
            usuario=self.trip.usuario, veiculo=other_vehicle,
            origem='B', destino='C', valor_frete=50,
        )
        first.refresh_from_db()
        first.viagem = other_trip
        with self.assertRaises(ValidationError):
            first.save()

    def test_vehicle_capacity_reduction_and_trip_vehicle_change_are_validated(self):
        Carga.objects.create(
            viagem=self.trip, descricao='Carga', peso=18000,
            valor=10, observacao='Teste',
        )
        smaller = Veiculo.objects.create(
            placa='SMALL02', modelo='Van', marca='Marca', ano=2025,
            quilometragem_inicial=0, capacidade_carga=15000,
        )
        self.trip.veiculo = smaller
        with self.assertRaises(ValidationError):
            self.trip.save()

        self.trip.refresh_from_db()
        self.trip.veiculo.capacidade_carga = 17000
        with self.assertRaises(ValidationError):
            self.trip.veiculo.save()
