from django.test import SimpleTestCase, TestCase
from django.template import Context, Template
from decimal import Decimal
from controle_frota.templatetags.formatos import br_currency, br_number, kg_to_tons
from controle_frota.forms import BrazilianDecimalField, BrazilianFloatField
from datetime import date
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.urls import reverse
from unittest.mock import patch
from abastecimento.models import Abastecimento
from carga.models import Carga
from manutencao.models import Manutencao
from usuario.forms import UsuarioForm
from usuario.models import Usuario
from veiculo.models import ObservacaoVeiculo, Veiculo
from viagem.forms import ViagemForm
from viagem.models import RotaCache, Viagem, sign_city_selection
from despesa.models import Despesa


class CompleteCrudTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(username='audit-admin', password='Audit-admin-753!')
        self.driver = Usuario.objects.create(username='audit-driver', nome='Motorista', numero=1, tipo='FUNCIONARIO')
        self.vehicle = Veiculo.objects.create(placa='ABC1234', modelo='Caminhao', marca='Teste', ano=2024, quilometragem_inicial=1000, status='Ativo', capacidade_carga=1000)
        self.driver.veiculo = self.vehicle
        self.driver.save(update_fields=['veiculo'])
        self.trip = Viagem.objects.create(usuario=self.driver, veiculo=self.vehicle, origem='Salvador', destino='Feira', data_saida='2026-11-17', data_retorno='2026-11-18', distancia=100, valor_frete=1000, status=Viagem.CONCLUIDA)
        self.route_cache = RotaCache.objects.create(
            cache_key='crud-route', origem_consulta='Origem teste', destino_consulta='Destino teste',
            origem_nome='Origem teste', destino_nome='Destino teste',
            origem_latitude=-14.22, origem_longitude=-42.78,
            destino_latitude=-19.92, destino_longitude=-43.94,
            distancia_km=500, geometria={'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]},
        )
        origin = {'city': 'Origem teste', 'state': 'BA', 'label': 'Origem teste – BA, Brasil', 'latitude': -14.22, 'longitude': -42.78}
        destination = {'city': 'Destino teste', 'state': 'MG', 'label': 'Destino teste – MG, Brasil', 'latitude': -19.92, 'longitude': -43.94}
        self.trip_payload = {
            'usuario': self.driver.pk, 'origem': origin['label'], 'destino': destination['label'],
            'origem_localizacao': sign_city_selection(origin),
            'destino_localizacao': sign_city_selection(destination),
            'valor_frete': 1000, 'tipo': Viagem.IDA,
        }
        self.cases = [
            ('usuario', Usuario, {'username': 'audit-new-user', 'nome': 'Novo usuario', 'email': 'audit@example.com', 'cpf': '12345678901', 'telefone': '71999999999', 'rua': 'Rua A', 'bairro': 'Centro', 'cep': '40000000', 'numero': 10, 'logradouro': 'Rua', 'tipo': 'FUNCIONARIO', 'password1': 'K7!vQ2#rL9@xZ4', 'password2': 'K7!vQ2#rL9@xZ4'}, 'nome', 'Usuario editado'),
            ('veiculo', Veiculo, {'placa': 'DEF5678', 'modelo': 'Novo veiculo', 'marca': 'Teste', 'ano': 2024, 'quilometragem_inicial': 1000, 'status': 'Ativo', 'capacidade_carga_t': '1'}, 'modelo', 'Veiculo editado'),
            ('viagem', Viagem, self.trip_payload, 'origem', 'Origem editada – BA, Brasil'),
            ('carga', Carga, {'viagem': self.trip.pk, 'descricao': 'Nova carga', 'peso_t': '0.1', 'valor': 500, 'frete': '100.00', 'observacao': 'Teste'}, 'descricao', 'Carga editada'),
            ('despesa', Despesa, {'viagem': self.trip.pk, 'tipo': 'Pedagio', 'descricao': 'Nova despesa', 'valor': 50, 'data': '2026-11-17'}, 'descricao', 'Despesa editada'),
            ('abastecimento', Abastecimento, {'veiculo': self.vehicle.pk, 'litros': 100, 'valor': 600, 'data': '2026-11-17', 'tipo_combustivel': 'Diesel'}, 'tipo_combustivel', 'Diesel S10'),
            ('manutencao', Manutencao, {'veiculo': self.vehicle.pk, 'tipo': 'Revisao', 'descricao': 'Nova manutencao', 'data': '2026-11-17', 'valor': 200, 'status': Manutencao.ATIVA}, 'descricao', 'Manutencao editada'),
        ]

    @patch('viagem.views.calculate_route')
    def test_seven_complete_cruds_and_invalid_submissions(self, calculate_route):
        calculate_route.return_value = self.route_cache
        self.client.force_login(self.admin)
        for name, model, payload, changed_field, changed_value in self.cases:
            with self.subTest(module=name):
                create_url = reverse(name + '_create')
                response = self.client.get(create_url)
                self.assertEqual(response.status_code, 200)
                before = set(model.objects.values_list('pk', flat=True))
                invalid = self.client.post(create_url, {})
                self.assertEqual(invalid.status_code, 200)
                self.assertTrue(invalid.context['form'].errors)
                self.assertEqual(set(model.objects.values_list('pk', flat=True)), before)
                response = self.client.post(create_url, payload)
                self.assertEqual(response.status_code, 302, response.context['form'].errors if response.status_code == 200 else '')
                item = model.objects.exclude(pk__in=before).get()
                self.assertEqual(getattr(item, changed_field), payload[changed_field])
                self.assertEqual(self.client.get(reverse(name + '_list')).status_code, 200)
                detail = self.client.get(reverse(name + '_detail', args=[item.pk]))
                self.assertEqual(detail.status_code, 200)
                self.assertContains(detail, str(payload[changed_field]))
                edit_url = reverse(name + '_update', args=[item.pk])
                self.assertEqual(self.client.get(edit_url).status_code, 200)
                edit_payload = {**payload, changed_field: changed_value}
                if name == 'viagem':
                    edited_origin = {
                        'city': 'Origem editada', 'state': 'BA', 'label': changed_value,
                        'latitude': -14.3, 'longitude': -42.8,
                    }
                    edit_payload['origem_localizacao'] = sign_city_selection(edited_origin)
                response = self.client.post(edit_url, edit_payload)
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertEqual(getattr(item, changed_field), changed_value)
                delete_url = reverse(name + '_delete', args=[item.pk])
                self.assertEqual(self.client.get(delete_url).status_code, 200)
                self.assertTrue(model.objects.filter(pk=item.pk).exists())
                response = self.client.post(delete_url)
                self.assertEqual(response.status_code, 302)
                self.assertFalse(model.objects.filter(pk=item.pk).exists())
                self.assertEqual(self.client.get(reverse(name + '_detail', args=[item.pk])).status_code, 404)

    def test_anonymous_and_unprivileged_accounts_cannot_access_cruds(self):
        restricted = User.objects.create_user(username='audit-restricted')
        for authenticated in (False, True):
            if authenticated:
                self.client.force_login(restricted)
            for name, model, payload, changed_field, changed_value in self.cases:
                for action in ('list', 'create', 'detail', 'update', 'delete'):
                    with self.subTest(authenticated=authenticated, module=name, action=action):
                        args = [999999] if action in ('detail', 'update', 'delete') else []
                        url = reverse(name + '_' + action, args=args)
                        self.assertEqual(self.client.get(url).status_code, 403 if authenticated else 302)
                        if action in ('create', 'update', 'delete'):
                            self.assertEqual(self.client.post(url, payload).status_code, 403 if authenticated else 302)

    def test_login_logout_and_employee_restrictions(self):
        self.admin.set_password('Audit-admin-753!')
        self.admin.save()
        response = self.client.post(reverse('login'), {'username': self.admin.username, 'password': 'Audit-admin-753!'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        self.assertEqual(self.client.post(reverse('logout')).status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.client.force_login(self.driver)
        for name in ('veiculo', 'viagem', 'abastecimento'):
            self.assertEqual(self.client.get(reverse(name + '_list')).status_code, 200)
        for name in ('despesa', 'manutencao'):
            self.assertEqual(self.client.get(reverse(name + '_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('usuario_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('veiculo_create')).status_code, 403)
        self.assertEqual(self.client.get(reverse('usuario_create')).status_code, 403)
        self.assertEqual(self.client.post(reverse('viagem_delete', args=[self.trip.pk])).status_code, 403)


class FleetWorkflowTests(TestCase):
    def test_status_badges_are_shared_by_admin_and_employee_pages(self):
        trips = [self.make_trip(status=status) for status in (
            Viagem.PENDENTE, Viagem.CONCLUIDA, Viagem.CANCELADA, Viagem.EM_ANDAMENTO,
        )]
        maintenance_vehicle = self.make_vehicle('MAINT99')
        maintenances = [Manutencao.objects.create(
            veiculo=maintenance_vehicle, tipo=kind, descricao='Revisão de teste',
            data='2026-12-06', valor=100, status=status,
        ) for kind, status in (
            ('Preventiva', Manutencao.ATIVA), ('Corretiva', Manutencao.CONCLUIDA),
            ('Preditiva', Manutencao.CONCLUIDA), ('Revisão especial', Manutencao.CONCLUIDA),
        )]
        for account in (self.admin, self.driver):
            self.client.force_login(account)
            for page in ('dashboard', 'viagem_list'):
                response = self.client.get(reverse(page))
                for text, tone in (
                    ('Pendente', 'danger'), ('Em andamento', 'info'),
                    ('Concluída', 'success'), ('Cancelada', 'neutral'),
                ):
                    self.assertContains(response, f'status-badge--{tone}')
                    self.assertContains(response, f'>{text}</span>')
            for trip in trips:
                response = self.client.get(reverse('viagem_detail', args=[trip.pk]))
                self.assertContains(response, f'>{trip.status}</span>')
            for page, args in (('veiculo_list', []), ('veiculo_detail', [self.vehicle.pk])):
                self.assertContains(self.client.get(reverse(page, args=args)),
                                    '<span class="status-badge status-badge--info">Em viagem</span>', html=True)
        self.client.force_login(self.admin)
        listing = self.client.get(reverse('manutencao_list'))
        for maintenance, tone in zip(maintenances, ('info', 'danger', 'yellow', 'neutral')):
            badge = f'<span class="status-badge status-badge--{tone}">{maintenance.tipo}</span>'
            self.assertContains(listing, badge, html=True)
            detail = self.client.get(reverse('manutencao_detail', args=[maintenance.pk]))
            self.assertContains(detail, badge, html=True)
            status_tone = 'info' if maintenance.status == Manutencao.ATIVA else 'success'
            self.assertContains(detail, f'<span class="status-badge status-badge--{status_tone}">{maintenance.get_status_display()}</span>', html=True)
        self.client.force_login(self.driver)
        self.assertEqual(self.client.get(reverse('manutencao_list')).status_code, 403)

    def test_employee_dashboard_shows_own_vehicle_metrics_and_handles_optional_data(self):
        from django.utils import timezone
        self.make_trip(status=Viagem.CONCLUIDA, concluida_em=timezone.now(), distancia=150)
        self.make_vehicle('OTHER99')
        self.client.force_login(self.driver)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        for label in ('Marca', 'Modelo', 'Placa', 'Cor', 'Capacidade', 'Quilometragem inicial', 'Quilometragem acumulada no sistema', 'Quilometragem atual estimada'):
            self.assertContains(response, f'<dt>{label}</dt>')
        self.assertContains(response, self.vehicle.placa)
        self.assertNotContains(response, 'OTHER99')
        self.assertContains(response, '10 t')
        self.assertContains(response, '1.000 km')
        self.assertContains(response, '150 km')
        self.assertContains(response, '1.150 km')
        self.assertContains(response, 'status-badge--success')
        self.assertContains(response, 'Disponível')

        self.vehicle.cor = ''
        self.vehicle.save(update_fields=['cor'])
        response = self.client.get(reverse('dashboard'))
        self.assertNotContains(response, '<dt>Cor</dt>')
        self.assertContains(response, self.vehicle.placa)

        self.driver.veiculo = None
        self.driver.save(update_fields=['veiculo'])
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'Nenhum veículo foi associado ao seu cadastro.')

    def test_vehicle_status_indicator_follows_maintenance_and_active_trip(self):
        self.client.force_login(self.driver)
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'status-badge--success')
        self.assertContains(response, 'Disponível')
        maintenance = Manutencao.objects.create(
            veiculo=self.vehicle, tipo='Revisão', descricao='Teste de indisponibilidade',
            data='2026-12-06', valor=100,
        )
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'status-badge--warning')
        self.assertContains(response, 'Em manutenção')
        self.assertContains(response, 'Veículo indisponível durante a manutenção.')
        maintenance.status = Manutencao.CONCLUIDA
        maintenance.save()
        trip = self.make_trip(status=Viagem.EM_ANDAMENTO)
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'status-badge--info')
        self.assertContains(response, 'Em viagem')
        self.assertNotContains(response, 'Veículo indisponível durante a manutenção.')
        trip.status = Viagem.CONCLUIDA
        trip.save()
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'status-badge--success')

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
        self.assertEqual(self.client.get(reverse('carga_list')).status_code, 200)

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


class StatusBadgeTests(SimpleTestCase):
    def render_badge(self, value, kind):
        return Template('{% load formatos %}{% status_badge value kind %}').render(
            Context({'value': value, 'kind': kind}),
        )

    def test_existing_statuses_and_free_text_types_use_the_expected_colors(self):
        cases = [
            ('viagem', Viagem.PENDENTE, 'Pendente', 'danger'),
            ('viagem', Viagem.EM_ANDAMENTO, 'Em andamento', 'info'),
            ('viagem', Viagem.CONCLUIDA, 'Concluída', 'success'),
            ('viagem', Viagem.CANCELADA, 'Cancelada', 'neutral'),
            ('veiculo', 'Parado', 'Disponível', 'success'),
            ('veiculo', 'Em viagem', 'Em viagem', 'info'),
            ('veiculo', 'Em manutenção', 'Em manutenção', 'warning'),
            ('manutencao', Manutencao.ATIVA, 'Ativa', 'info'),
            ('manutencao', Manutencao.CONCLUIDA, 'Concluída', 'success'),
            ('tipo_manutencao', 'Preventiva', 'Preventiva', 'info'),
            ('tipo_manutencao', 'CORRETIVA', 'CORRETIVA', 'danger'),
            ('tipo_manutencao', ' preditiva ', 'preditiva', 'yellow'),
        ]
        for kind, value, label, tone in cases:
            with self.subTest(kind=kind, value=value):
                self.assertHTMLEqual(self.render_badge(value, kind),
                                     f'<span class="status-badge status-badge--{tone}">{label}</span>')

    def test_unknown_or_missing_values_stay_neutral_and_text_is_escaped(self):
        for kind, value, label in (
            ('tipo_manutencao', 'Revisão especial', 'Revisão especial'),
            ('manutencao', 'Pendente', 'Pendente'),
            ('viagem', None, 'Não informado'),
            ('veiculo', '', 'Não informado'),
        ):
            with self.subTest(kind=kind, value=value):
                self.assertHTMLEqual(self.render_badge(value, kind),
                                     f'<span class="status-badge status-badge--neutral">{label}</span>')
        rendered = self.render_badge('<script>alert(1)</script>', 'tipo_manutencao')
        self.assertNotIn('<script>', rendered)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', rendered)
