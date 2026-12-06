from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from unittest.mock import patch

from abastecimento.models import Abastecimento
from carga.models import Carga
from manutencao.models import Manutencao
from usuario.forms import UsuarioForm
from usuario.models import Usuario
from veiculo.models import ObservacaoVeiculo, Veiculo
from viagem.forms import ViagemForm
from viagem.models import RotaCache, Viagem
from viagem.routing import sign_city_selection


class FleetWorkflowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(username='workflow-admin', password='Test-pass-938!')
        self.driver = Usuario.objects.create_user(
            username='workflow-driver', password='Test-pass-938!', nome='Motorista', numero=1,
            tipo='FUNCIONARIO',
        )
        self.vehicle = self.make_vehicle('AAA1234')
        self.driver.veiculo = self.vehicle
        self.driver.save(update_fields=['veiculo'])

    def make_vehicle(self, plate):
        return Veiculo.objects.create(
            placa=plate, modelo='Caminhão', marca='Marca', cor='Azul', ano=2025,
            quilometragem_inicial=1000, capacidade_carga=10000,
        )

    def make_trip(self, driver=None, vehicle=None, **kwargs):
        driver = driver or self.driver
        vehicle = vehicle or driver.veiculo
        values = dict(
            usuario=driver, veiculo=vehicle, origem='Guanambi', destino='Belo Horizonte',
            valor_frete=500,
        )
        values.update(kwargs)
        return Viagem.objects.create(**values)

    def test_employee_vehicle_selection_is_available_only_once_and_create_form_loads(self):
        form = UsuarioForm()
        self.assertNotIn(self.vehicle, form.fields['veiculo'].queryset)
        data = {
            'username': 'another-driver', 'nome': 'Outro', 'numero': 10,
            'tipo': Usuario.TIPOS_USUARIO[1][0], 'veiculo': self.vehicle.pk,
            'password1': 'Strong-test-pass-93!', 'password2': 'Strong-test-pass-93!',
        }
        self.assertFalse(UsuarioForm(data=data).is_valid())

    def test_employee_lists_only_assigned_vehicle_and_trips(self):
        trip = self.make_trip()
        other = Usuario.objects.create_user(username='other-driver', password='Pass-934!', nome='Outro', numero=2)
        other_vehicle = self.make_vehicle('BBB1234')
        other.veiculo = other_vehicle
        other.save(update_fields=['veiculo'])
        other_trip = self.make_trip(other)

        self.client.force_login(self.driver)
        vehicles = self.client.get(reverse('veiculo_list'))
        trips = self.client.get(reverse('viagem_list'))
        self.assertEqual(list(vehicles.context['objetos']), [self.vehicle])
        self.assertEqual(list(trips.context['objetos']), [trip])
        self.assertEqual(self.client.get(reverse('veiculo_detail', args=[other_vehicle.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('viagem_detail', args=[other_trip.pk])).status_code, 404)
        own_fuel = Abastecimento.objects.create(viagem=trip, veiculo=self.vehicle, litros=10, valor=20, data=date(2026, 12, 1), tipo_combustivel='Diesel')
        foreign_fuel = Abastecimento.objects.create(viagem=other_trip, veiculo=other_vehicle, litros=10, valor=20, data=date(2026, 12, 1), tipo_combustivel='Diesel')
        fuel_list = self.client.get(reverse('abastecimento_list'))
        self.assertEqual(list(fuel_list.context['objetos']), [own_fuel])
        self.assertEqual(self.client.get(reverse('abastecimento_detail', args=[foreign_fuel.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('viagem_update', args=[trip.pk]), {'origem': 'Alterada'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('carga_list')).status_code, 403)

    def test_admin_creates_pending_trip_and_employee_starts_fuels_and_finishes(self):
        self.client.force_login(self.admin)
        route = RotaCache.objects.create(
            cache_key='workflow-route', origem_consulta='Guanambi', destino_consulta='Belo Horizonte',
            origem_nome='Guanambi', destino_nome='Belo Horizonte',
            origem_latitude=-14.22, origem_longitude=-42.78,
            destino_latitude=-19.92, destino_longitude=-43.94,
            distancia_km=793.144,
            geometria={'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]},
        )
        origin = {'city': 'Guanambi', 'state': 'BA', 'label': 'Guanambi – BA, Brasil', 'latitude': -14.22, 'longitude': -42.78}
        destination = {'city': 'Belo Horizonte', 'state': 'MG', 'label': 'Belo Horizonte – MG, Brasil', 'latitude': -19.92, 'longitude': -43.94}
        with patch('viagem.views.calculate_route', return_value=route):
            response = self.client.post(reverse('viagem_create'), {
                'usuario': self.driver.pk, 'origem': origin['label'], 'destino': destination['label'],
                'origem_localizacao': sign_city_selection(origin),
                'destino_localizacao': sign_city_selection(destination),
                'valor_frete': '600', 'tipo': Viagem.IDA,
            })
        self.assertEqual(response.status_code, 302)
        trip = Viagem.objects.latest('pk')
        self.assertEqual(trip.status, Viagem.PENDENTE)
        self.assertEqual(trip.veiculo, self.vehicle)

        self.client.force_login(self.driver)
        response = self.client.get(reverse('abastecimento_create'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.post(reverse('viagem_iniciar', args=[trip.pk]), {
            'data_saida': '2026-12-01',
        }).status_code, 302)
        trip.refresh_from_db()
        self.assertEqual(trip.status, Viagem.EM_ANDAMENTO)
        self.assertEqual(float(trip.km_saida), 1000)
        self.assertEqual(trip.distancia, 793.14)
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, Decimal('1000'))

        for station in ('Posto Norte', 'Posto Sul'):
            response = self.client.post(reverse('abastecimento_create'), {
                'litros': '50', 'valor': '300', 'data': '2026-12-01',
                'tipo_combustivel': 'Diesel', 'nome_posto': station,
            })
            self.assertEqual(response.status_code, 302)
        records = Abastecimento.objects.filter(viagem=trip)
        self.assertEqual(records.count(), 2)
        self.assertSetEqual(set(records.values_list('nome_posto', flat=True)), {'Posto Norte', 'Posto Sul'})

        self.assertEqual(self.client.post(reverse('viagem_concluir', args=[trip.pk]), {
            'data_retorno': '2026-12-02',
        }).status_code, 302)
        trip.refresh_from_db()
        self.assertEqual(trip.status, Viagem.CONCLUIDA)
        self.assertIsNotNone(trip.concluida_em)
        self.assertEqual(trip.distancia, 793.14)
        self.assertEqual(float(trip.km_chegada), 1793.14)
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.quilometragem_rodada_sistema, Decimal('793.14'))
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, Decimal('1793.14'))
        self.assertEqual(self.client.post(reverse('viagem_concluir', args=[trip.pk]), {
            'data_retorno': '2026-12-02',
        }).status_code, 302)
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.quilometragem_rodada_sistema, Decimal('793.14'))
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, Decimal('1793.14'))

    def test_trip_without_valid_route_cannot_start_or_advance_mileage(self):
        trip = self.make_trip()
        self.client.force_login(self.driver)
        response = self.client.post(reverse('viagem_iniciar', args=[trip.pk]), {
            'data_saida': '2026-12-01',
        })
        self.assertEqual(response.status_code, 302)
        trip.refresh_from_db()
        self.vehicle.refresh_from_db()
        self.assertEqual(trip.status, Viagem.PENDENTE)
        self.assertIsNone(trip.km_saida)
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, Decimal('1000'))

    def test_employee_cannot_bind_fueling_to_foreign_trip_or_vehicle(self):
        active = self.make_trip(status=Viagem.EM_ANDAMENTO, data_saida=date(2026, 12, 1), km_saida=1000)
        other = Usuario.objects.create_user(username='foreign-driver', password='Pass-934!', nome='Outro', numero=2)
        foreign_vehicle = self.make_vehicle('CCC1234')
        other.veiculo = foreign_vehicle
        other.save(update_fields=['veiculo'])
        foreign_trip = self.make_trip(other, foreign_vehicle, status=Viagem.EM_ANDAMENTO, data_saida=date(2026, 12, 1))
        self.client.force_login(self.driver)
        response = self.client.post(reverse('abastecimento_create'), {
            'viagem': foreign_trip.pk, 'veiculo': foreign_vehicle.pk, 'litros': 10,
            'valor': 20, 'data': '2026-12-01', 'tipo_combustivel': 'Diesel', 'nome_posto': 'Posto X',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Abastecimento.objects.filter(viagem=active).count(), 1)
        self.assertFalse(Abastecimento.objects.filter(viagem=foreign_trip).exists())

    def test_database_rejects_simultaneous_trips_per_driver_or_vehicle(self):
        self.make_trip(status=Viagem.EM_ANDAMENTO, data_saida=date(2026, 12, 1))
        other = Usuario.objects.create_user(username='second-driver', nome='Segundo', numero=3)
        other_vehicle = self.make_vehicle('DDD1234')
        other.veiculo = other_vehicle
        other.save(update_fields=['veiculo'])
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_trip(other, self.vehicle, status=Viagem.EM_ANDAMENTO, data_saida=date(2026, 12, 1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_trip(self.driver, other_vehicle, status=Viagem.EM_ANDAMENTO, data_saida=date(2026, 12, 1))

    def test_trip_detail_shows_its_cargo_and_fuel_to_admin(self):
        trip = self.make_trip()
        Carga.objects.create(viagem=trip, descricao='Peças', peso=20, valor=100, observacao='Frágil')
        Abastecimento.objects.create(viagem=trip, veiculo=self.vehicle, litros=20, valor=100, data=date(2026, 12, 1), tipo_combustivel='Diesel', nome_posto='Posto Central')
        self.client.force_login(self.admin)
        response = self.client.get(reverse('viagem_detail', args=[trip.pk]))
        self.assertContains(response, 'Peças')
        self.assertContains(response, 'Posto Central')

    def test_return_trip_suggests_same_driver_and_reversed_route(self):
        ida = self.make_trip(tipo=Viagem.IDA)
        self.client.force_login(self.admin)
        response = self.client.get(reverse('viagem_create'), {'volta_de': ida.pk})
        form = response.context['form']
        self.assertEqual(form.initial['usuario'], ida.usuario_id)
        self.assertEqual(form.initial['origem'], ida.destino)
        self.assertEqual(form.initial['destino'], ida.origem)
        self.assertEqual(form.initial['tipo'], Viagem.VOLTA)
        self.assertEqual(form.initial['viagem_relacionada'], ida.pk)

    def test_return_relationship_keeps_records_and_status_independent(self):
        ida = self.make_trip(tipo=Viagem.IDA)
        volta = self.make_trip(origem=ida.destino, destino=ida.origem, tipo=Viagem.VOLTA, viagem_relacionada=ida)
        volta.status = Viagem.CONCLUIDA
        volta.save()
        self.assertEqual(ida.viagem_de_volta, volta)
        self.assertNotEqual(ida.status, volta.status)

    def test_vehicle_observation_history_and_derived_operational_status(self):
        self.assertEqual(self.vehicle.situacao_operacional, 'Parado')
        trip = self.make_trip(status=Viagem.EM_ANDAMENTO, data_saida=date(2026, 12, 1), km_saida=1000)
        self.assertEqual(self.vehicle.situacao_operacional, 'Em viagem')
        trip.status = Viagem.CONCLUIDA
        trip.save()
        maintenance = Manutencao.objects.create(veiculo=self.vehicle, tipo='Reparo', descricao='Freios', data=date(2026, 12, 1), valor=50)
        self.assertEqual(maintenance.status, Manutencao.ATIVA)
        self.assertEqual(self.vehicle.situacao_operacional, 'Em manutenção')
        maintenance.status = Manutencao.CONCLUIDA
        maintenance.save()
        self.assertEqual(self.vehicle.situacao_operacional, 'Parado')
        self.client.force_login(self.driver)
        response = self.client.post(reverse('veiculo_observacao_create', args=[self.vehicle.pk]), {'texto': 'Ruído no motor'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ObservacaoVeiculo.objects.get().texto, 'Ruído no motor')
        self.assertContains(self.client.get(reverse('veiculo_detail', args=[self.vehicle.pk])), 'Ruído no motor')
