from decimal import Decimal

from django.test import TestCase

from usuario.models import Usuario
from veiculo.models import Veiculo
from viagem.models import Viagem
from .forms import CargaForm
from .models import Carga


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
            'observacao': 'Teste',
        })
        self.assertTrue(form.is_valid(), form.errors)
        carga = form.save()
        self.assertEqual(carga.peso, 18500.5)

        edit_form = CargaForm(instance=carga)
        self.assertEqual(
            Decimal(str(edit_form['peso_t'].value())), Decimal('18.5005')
        )

    def test_form_accepts_brazilian_decimal_separator(self):
        form = CargaForm(data={
            'viagem': self.trip.pk,
            'descricao': 'Carga com vírgula',
            'peso_t': '18,5005',
            'valor': '1.500,00',
            'observacao': 'Teste',
        })
        self.assertTrue(form.is_valid(), form.errors)
        carga = form.save()
        self.assertEqual(carga.peso, 18500.5)
        self.assertEqual(carga.valor, 1500.0)
