from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from usuario.models import Usuario
from viagem.models import RotaCache, Viagem
from .forms import VeiculoForm
from .models import HistoricoQuilometragem, Veiculo


class VehicleMileageTests(TestCase):
    def test_historical_correction_does_not_override_preserved_mileage_reference(self):
        cutoff = timezone.now()
        correction = HistoricoQuilometragem.objects.create(
            veiculo=self.vehicle, tipo=HistoricoQuilometragem.CORRECAO,
            valor_anterior=1000, valor_novo=1200, responsavel=self.admin,
            motivo='Correção anterior à referência consolidada',
        )
        HistoricoQuilometragem.objects.filter(pk=correction.pk).update(criada_em=cutoff - timedelta(days=2))
        self.vehicle.quilometragem_base_em = cutoff
        self.vehicle.quilometragem_base_atual = Decimal('1500')
        self.vehicle.save(update_fields=['quilometragem_base_em', 'quilometragem_base_atual'])
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, Decimal('1500'))

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='mileage-admin', password='Secure-pass-872!'
        )
        self.driver = Usuario.objects.create_user(
            username='mileage-driver', password='Secure-pass-872!',
            nome='Motorista', numero=17,
        )
        self.vehicle = Veiculo.objects.create(
            placa='KM12345', modelo='Caminhão', marca='Marca', ano=2025,
            quilometragem_inicial=1000, capacidade_carga=18500.5,
        )
        self.driver.veiculo = self.vehicle
        self.driver.save(update_fields=['veiculo'])

    def add_completed_trip(self, distance, completed_at=None, route_distance=None):
        cache = RotaCache.objects.create(
            cache_key=f'route-{Viagem.objects.count()}-{distance}',
            origem_consulta='Origem', destino_consulta='Destino',
            origem_nome='Origem', destino_nome='Destino',
            origem_latitude=-14.2, origem_longitude=-42.7,
            destino_latitude=-19.9, destino_longitude=-43.9,
            distancia_km=route_distance if route_distance is not None else distance,
            geometria={'type': 'LineString', 'coordinates': [[-42.7, -14.2], [-43.9, -19.9]]},
        )
        return Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle,
            origem='Origem', destino='Destino', valor_frete=100,
            status=Viagem.CONCLUIDA, concluida_em=completed_at or timezone.now(),
            rota_cache=cache, distancia=float(distance),
        )

    def test_vehicle_mileage_uses_initial_and_only_new_completed_routes(self):
        historical = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='Antiga', destino='Rota',
            valor_frete=100, status=Viagem.CONCLUIDA, distancia=500,
        )
        self.add_completed_trip(Decimal('793.144'), route_distance=Decimal('950.500'))

        self.assertEqual(self.vehicle.quilometragem_inicial, 1000)
        self.assertEqual(self.vehicle.quilometragem_rodada_sistema, Decimal('793.144'))
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, Decimal('1793.144'))
        self.assertIsNone(historical.concluida_em)

    def test_correction_becomes_new_baseline_and_trip_deletion_is_not_counted_twice(self):
        earlier = timezone.now() - timedelta(days=2)
        before_correction = self.add_completed_trip(100, earlier)
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('veiculo_corrigir_quilometragem', args=[self.vehicle.pk]),
            {'quilometragem_atual': '1050.000', 'motivo': 'Conferência presencial'},
        )
        self.assertEqual(response.status_code, 302)
        audit = HistoricoQuilometragem.objects.get(tipo=HistoricoQuilometragem.CORRECAO)
        self.assertEqual(audit.valor_anterior, Decimal('1100.000'))
        self.assertEqual(audit.valor_novo, Decimal('1050.000'))
        self.assertEqual(audit.responsavel, self.admin)
        self.assertTrue(audit.motivo)

        from django.db.models.deletion import ProtectedError
        from django.db import transaction
        with self.assertRaises(ProtectedError), transaction.atomic():
            before_correction.delete()
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, Decimal('1050.000'))
        self.add_completed_trip(Decimal('20.125'))
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, Decimal('1070.125'))

    def test_initial_mileage_edit_requires_reason_and_creates_audit(self):
        data = {
            'funcionario': self.driver.pk,
            'placa': self.vehicle.placa,
            'modelo': self.vehicle.modelo,
            'marca': self.vehicle.marca,
            'cor': self.vehicle.cor,
            'ano': self.vehicle.ano,
            'quilometragem_inicial': '1200',
            'capacidade_carga_t': '18.5005',
            'observacoes': self.vehicle.observacoes,
        }
        form = VeiculoForm(data=data, instance=self.vehicle)
        self.assertFalse(form.is_valid())
        self.assertIn('motivo_quilometragem_inicial', form.errors)

        self.vehicle.refresh_from_db()
        data['motivo_quilometragem_inicial'] = 'Aferição do hodômetro'
        form = VeiculoForm(data=data, instance=self.vehicle)
        self.assertTrue(form.is_valid(), form.errors)
        form.save(responsavel=self.admin)
        self.vehicle.refresh_from_db()
        audit = HistoricoQuilometragem.objects.get(tipo=HistoricoQuilometragem.INICIAL)
        self.assertEqual(audit.valor_anterior, Decimal('1000'))
        self.assertEqual(audit.valor_novo, Decimal('1200'))
        self.assertEqual(audit.responsavel, self.admin)
        self.assertEqual(self.vehicle.capacidade_carga, 18500.5)
        self.assertEqual(Decimal(str(form['capacidade_carga_t'].value())), Decimal('18.5005'))

    def test_employee_can_view_metrics_but_cannot_correct_current_mileage(self):
        self.client.force_login(self.driver)
        detail = self.client.get(reverse('veiculo_detail', args=[self.vehicle.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, 'Quilometragem inicial')
        self.assertContains(detail, 'Quilometragem rodada no sistema')
        self.assertContains(detail, 'Quilometragem atual estimada')
        response = self.client.post(
            reverse('veiculo_corrigir_quilometragem', args=[self.vehicle.pk]),
            {'quilometragem_atual': '900', 'motivo': 'Tentativa'},
        )
        self.assertEqual(response.status_code, 403)
