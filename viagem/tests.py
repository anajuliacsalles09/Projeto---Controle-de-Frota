from django.test import TestCase, override_settings
from datetime import date
from unittest.mock import patch
import json
from viagem.forms import ViagemForm, IniciarViagemForm, ConcluirViagemForm
from viagem.models import Viagem
from usuario.models import Usuario
from veiculo.models import Veiculo


class TripOdometerTests(TestCase):
    def setUp(self):
        self.driver = Usuario.objects.create(username='driver', numero=1)
        self.vehicle = Veiculo.objects.create(
            placa='ABC1234', modelo='Teste', marca='Teste', ano=2024,
            quilometragem_inicial=0, status='Ativo', capacidade_carga=1000,
        )
        self.driver.veiculo = self.vehicle
        self.driver.save(update_fields=['veiculo'])

    def test_saves_difference_ignoring_submitted_distance(self):
        trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='Salvador',
            destino='Feira de Santana', valor_frete=1000,
        )
        start = IniciarViagemForm(data={
            'data_saida': '2026-11-17', 'km_saida': '1000.10',
        })
        self.assertTrue(start.is_valid(), start.errors)
        trip.data_saida = start.cleaned_data['data_saida']
        trip.km_saida = start.cleaned_data['km_saida']
        trip.status = Viagem.EM_ANDAMENTO
        trip.save()

        finish = ConcluirViagemForm(
            data={'data_retorno': '2026-11-18', 'km_chegada': '1231.25'},
            viagem=trip,
        )
        self.assertTrue(finish.is_valid(), finish.errors)
        trip.data_retorno = finish.cleaned_data['data_retorno']
        trip.km_chegada = finish.cleaned_data['km_chegada']
        trip.status = Viagem.CONCLUIDA
        trip.save()
        trip.refresh_from_db()
        self.assertEqual(trip.distancia, 231.15)
        self.assertEqual(float(trip.km_saida), 1000.10)
        self.assertEqual(float(trip.km_chegada), 1231.25)

    def test_rejects_arrival_before_departure(self):
        trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='A', destino='B',
            data_saida=date(2026, 11, 17), km_saida=1000, valor_frete=1,
            status=Viagem.EM_ANDAMENTO,
        )
        by_date = ConcluirViagemForm(
            data={'data_retorno': '2026-11-16', 'km_chegada': '1001'},
            viagem=trip,
        )
        self.assertFalse(by_date.is_valid())
        self.assertIn('data_retorno', by_date.errors)

        by_odometer = ConcluirViagemForm(
            data={'data_retorno': '2026-11-18', 'km_chegada': '999'},
            viagem=trip,
        )
        self.assertFalse(by_odometer.is_valid())
        self.assertIn('km_chegada', by_odometer.errors)

    def test_rejects_negative_odometer(self):
        form = IniciarViagemForm(data={
            'data_saida': '2026-11-17', 'km_saida': '-1',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('km_saida', form.errors)

    def test_start_and_finish_require_their_operational_readings(self):
        self.assertFalse(IniciarViagemForm(data={'data_saida': '2026-11-17'}).is_valid())
        trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='A', destino='B',
            data_saida=date(2026, 11, 17), km_saida=1000, valor_frete=1,
            status=Viagem.EM_ANDAMENTO,
        )
        finish = ConcluirViagemForm(
            data={'data_retorno': '2026-11-18'}, viagem=trip,
        )
        self.assertFalse(finish.is_valid())
        self.assertIn('km_chegada', finish.errors)

    def test_legacy_distance_is_preserved_and_can_be_recalculated(self):
        trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='Salvador',
            destino='Feira de Santana', data_saida=date(2026, 11, 17),
            data_retorno=date(2026, 11, 18), distancia=230, valor_frete=1000,
            valor_resultado=500, status=Viagem.CONCLUIDA,
        )
        self.assertEqual(trip.distancia, 230)
        trip.km_saida = 1000
        trip.km_chegada = 1240
        trip.save()
        self.assertEqual(trip.distancia, 240)


class TripFinancialTests(TestCase):
    def setUp(self):
        from despesa.models import Despesa
        self.Despesa = Despesa
        driver = Usuario.objects.create(username='finance-driver', numero=1)
        vehicle = Veiculo.objects.create(placa='DEF1234', modelo='Teste', marca='Teste', ano=2024, quilometragem_inicial=0, status='Ativo', capacidade_carga=1000)
        self.trip = Viagem.objects.create(usuario=driver, veiculo=vehicle, origem='A', destino='B', data_saida='2026-11-17', data_retorno='2026-11-18', distancia=100, valor_frete=1000, valor_resultado=0, status='Concluida')
        self.other = Viagem.objects.create(usuario=driver, veiculo=vehicle, origem='C', destino='D', data_saida='2026-11-17', data_retorno='2026-11-18', distancia=100, valor_frete=500, valor_resultado=0, status='Concluida')

    def expense(self, value, trip=None):
        return self.Despesa.objects.create(viagem=trip or self.trip, tipo='Pedagio', descricao='Teste', valor=value, data='2026-11-17')

    def test_empty_totals_and_new_trip_result(self):
        self.assertEqual(self.Despesa.calcular_total(), 0)
        self.assertEqual(self.trip.calcular_resultado(), 1000)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.valor_resultado, 1000)

    def test_expenses_are_scoped_to_trip_and_totaled(self):
        self.expense(100)
        self.expense(50)
        self.expense(20, self.other)
        self.assertEqual(self.Despesa.calcular_total(self.trip), 150)
        self.assertEqual(self.Despesa.calcular_total(), 170)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.valor_resultado, 850)

    def test_update_move_and_bulk_delete_refresh_results(self):
        expense = self.expense(100)
        expense.valor = 200
        expense.save()
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.valor_resultado, 800)
        expense.viagem = self.other
        expense.save()
        self.trip.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.trip.valor_resultado, 1000)
        self.assertEqual(self.other.valor_resultado, 300)
        self.Despesa.objects.filter(pk=expense.pk).delete()
        self.other.refresh_from_db()
        self.assertEqual(self.other.valor_resultado, 500)

    def test_negative_result_and_freight_update(self):
        self.expense(1100)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.valor_resultado, -100)
        self.trip.valor_frete = 1500
        self.trip.save()
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.valor_resultado, 400)

    def test_trip_pages_show_automatic_financial_values(self):
        from django.contrib.auth.models import User
        from django.urls import reverse
        admin = User.objects.create_superuser(username='finance-admin', password='Test-admin-941!')
        self.client.force_login(admin)
        self.expense(100)
        detail = self.client.get(reverse('viagem_detail', args=[self.trip.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.context['objeto'].total_despesas, 100)
        self.assertEqual(detail.context['objeto'].valor_resultado, 900)
        listing = self.client.get(reverse('viagem_list'))
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.context['total_resultado'], 1400)
        form = self.client.get(reverse('viagem_create'))
        self.assertNotContains(form, 'name="valor_resultado"')
        self.assertContains(form, 'name="origem_localizacao"')
        self.assertContains(form, 'data-city-suggestions-url="/viagens/sugestoes-cidades/"')
        self.assertContains(form, 'viagem-autocomplete.js')
        self.assertContains(form, 'viagem-form-mapa.js')
        self.assertContains(form, 'trip-form-route-distance')
        self.assertContains(form, 'trip-route-preview-distance')
        self.assertContains(form, 'trip-route-preview-retry')


class ReturnTripSelectionTests(TestCase):
    def setUp(self):
        self.driver = Usuario.objects.create(username='return-driver', nome='Léo', numero=1)
        self.vehicle = Veiculo.objects.create(placa='RET1234', modelo='Teste', marca='Teste', ano=2025, quilometragem_inicial=0, capacidade_carga=1000)
        self.driver.veiculo = self.vehicle
        self.driver.save(update_fields=['veiculo'])
        self.other_driver = Usuario.objects.create(username='return-other', nome='Jardel', numero=2)
        self.other_vehicle = Veiculo.objects.create(placa='OUT1234', modelo='Outro', marca='Teste', ano=2025, quilometragem_inicial=0, capacidade_carga=1000)
        self.other_driver.veiculo = self.other_vehicle
        self.other_driver.save(update_fields=['veiculo'])

    def ida(self, usuario, veiculo, origem='Guanambi', destino='Belo Horizonte'):
        return Viagem.objects.create(usuario=usuario, veiculo=veiculo, origem=origem, destino=destino, valor_frete=500, tipo=Viagem.IDA)

    def test_new_trip_requires_server_signed_city_selections(self):
        form = ViagemForm(data={
            'usuario': self.driver.pk, 'origem': 'Guanambi', 'destino': 'Belo Horizonte',
            'valor_frete': '500', 'tipo': Viagem.IDA,
        })

        self.assertFalse(form.is_valid())
        self.assertIn('origem', form.errors)
        self.assertIn('destino', form.errors)

    def test_selected_city_tokens_save_canonical_labels_and_coordinates(self):
        from viagem.routing import sign_city_selection

        origin = {'city': 'Guanambi', 'state': 'BA', 'label': 'Guanambi – BA, Brasil', 'latitude': -14.22, 'longitude': -42.78}
        destination = {'city': 'Belo Horizonte', 'state': 'MG', 'label': 'Belo Horizonte – MG, Brasil', 'latitude': -19.92, 'longitude': -43.94}
        form = ViagemForm(data={
            'usuario': self.driver.pk, 'origem': origin['label'], 'destino': destination['label'],
            'origem_localizacao': sign_city_selection(origin),
            'destino_localizacao': sign_city_selection(destination),
            'valor_frete': '500', 'tipo': Viagem.IDA,
        })

        self.assertTrue(form.is_valid(), form.errors)
        trip = form.save()
        self.assertEqual(trip.origem, origin['label'])
        self.assertEqual(trip.destino, destination['label'])
        self.assertEqual((trip.origem_latitude, trip.origem_longitude), (-14.22, -42.78))
        self.assertEqual((trip.destino_latitude, trip.destino_longitude), (-19.92, -43.94))

    def test_city_selection_token_cannot_be_used_for_another_label(self):
        from viagem.routing import sign_city_selection

        origin = {'city': 'Guanambi', 'state': 'BA', 'label': 'Guanambi – BA, Brasil', 'latitude': -14.22, 'longitude': -42.78}
        destination = {'city': 'Belo Horizonte', 'state': 'MG', 'label': 'Belo Horizonte – MG, Brasil', 'latitude': -19.92, 'longitude': -43.94}
        form = ViagemForm(data={
            'usuario': self.driver.pk, 'origem': 'Salvador – BA, Brasil', 'destino': destination['label'],
            'origem_localizacao': sign_city_selection(origin),
            'destino_localizacao': sign_city_selection(destination),
            'valor_frete': '500', 'tipo': Viagem.IDA,
        })

        self.assertFalse(form.is_valid())
        self.assertIn('origem', form.errors)

    def test_return_choices_are_same_vehicle_unlinked_idas_and_label_code_and_driver(self):
        available = self.ida(self.driver, self.vehicle)
        self.ida(self.other_driver, self.other_vehicle)
        already_linked = self.ida(self.driver, self.vehicle, 'Salvador', 'Vitória')
        Viagem.objects.create(usuario=self.driver, veiculo=self.vehicle, origem='Vitória', destino='Salvador', valor_frete=300, tipo=Viagem.VOLTA, viagem_relacionada=already_linked)

        form = ViagemForm(data={
            'usuario': self.driver.pk, 'origem': 'Belo Horizonte', 'destino': 'Guanambi',
            'valor_frete': '500', 'tipo': Viagem.VOLTA, 'viagem_relacionada': available.pk,
        })
        self.assertEqual(list(form.fields['viagem_relacionada'].queryset), [available])
        self.assertEqual(str(form.fields['viagem_relacionada'].label_from_instance(available)), f'Viagem #{available.pk:03d} – Léo')

    def test_return_cannot_reference_a_different_vehicle_or_already_linked_ida(self):
        ida_other_vehicle = self.ida(self.other_driver, self.other_vehicle)
        ida_already_linked = self.ida(self.driver, self.vehicle, 'A', 'B')
        Viagem.objects.create(usuario=self.driver, veiculo=self.vehicle, origem='B', destino='A', valor_frete=300, tipo=Viagem.VOLTA, viagem_relacionada=ida_already_linked)

        for ida in (ida_other_vehicle, ida_already_linked):
            form = ViagemForm(data={
                'usuario': self.driver.pk, 'origem': 'Belo Horizonte', 'destino': 'Guanambi',
                'valor_frete': '500', 'tipo': Viagem.VOLTA, 'viagem_relacionada': ida.pk,
            })
            self.assertFalse(form.is_valid())
            self.assertIn('viagem_relacionada', form.errors)


@override_settings(OPENROUTESERVICE_API_KEY='test-key')
class RouteCacheServiceTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def response(self, body):
        from io import BytesIO
        return BytesIO(json.dumps(body).encode('utf-8'))

    def selected_cities(self):
        from viagem.routing import sign_city_selection

        origin = {
            'city': 'Guanambi', 'state': 'BA', 'label': 'Guanambi – BA, Brasil',
            'latitude': -14.22, 'longitude': -42.78,
        }
        destination = {
            'city': 'Belo Horizonte', 'state': 'MG', 'label': 'Belo Horizonte – MG, Brasil',
            'latitude': -19.92, 'longitude': -43.94,
        }
        return origin, destination, sign_city_selection(origin), sign_city_selection(destination)

    def cached_route(self, origin, destination, distance=793.144):
        from viagem.models import RotaCache
        from viagem.routing import PROFILE, _cache_key

        return RotaCache.objects.create(
            cache_key=_cache_key(origin['label'], destination['label'], PROFILE, origin, destination),
            origem_consulta=origin['label'], destino_consulta=destination['label'],
            perfil=PROFILE, origem_nome=origin['label'], destino_nome=destination['label'],
            origem_latitude=origin['latitude'], origem_longitude=origin['longitude'],
            destino_latitude=destination['latitude'], destino_longitude=destination['longitude'],
            distancia_km=distance,
            geometria={'type': 'LineString', 'coordinates': [
                [origin['longitude'], origin['latitude']],
                [destination['longitude'], destination['latitude']],
            ]},
        )

    def trip_form_data(self):
        from django.contrib.auth.models import User

        driver = Usuario.objects.create(username='route-preview-driver', nome='Motorista', numero=50)
        vehicle = Veiculo.objects.create(
            placa='PRE1234', modelo='Teste', marca='Teste', ano=2025,
            quilometragem_inicial=500000, capacidade_carga=30000,
        )
        driver.veiculo = vehicle
        driver.save(update_fields=['veiculo'])
        admin = User.objects.create_superuser(username='route-preview-admin', password='Route-admin-138!')
        origin, destination, origin_token, destination_token = self.selected_cities()
        data = {
            'usuario': driver.pk, 'origem': origin['label'], 'destino': destination['label'],
            'origem_localizacao': origin_token, 'destino_localizacao': destination_token,
            'valor_frete': '500', 'tipo': Viagem.IDA,
        }
        return admin, driver, origin, destination, data

    def test_route_preview_uses_selected_coordinates_and_cached_route_during_api_outage(self):
        from django.contrib.auth.models import User
        from django.urls import reverse

        origin, destination, origin_token, destination_token = self.selected_cities()
        route = self.cached_route(origin, destination)
        admin = User.objects.create_superuser(username='preview-cache-admin', password='Route-admin-139!')
        self.client.force_login(admin)
        with patch('viagem.routing.urlopen', side_effect=AssertionError('cache should avoid API')):
            response = self.client.post(
                reverse('viagem_route_preview'),
                data=json.dumps({
                    'origem': origin['label'], 'destino': destination['label'],
                    'origem_localizacao': origin_token, 'destino_localizacao': destination_token,
                }),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['distance_km'], 793.144)
        self.assertEqual(response.json()['geometry'], route.geometria)
        self.assertEqual(response.json()['origin']['name'], origin['label'])

    def test_employee_cannot_call_route_preview(self):
        from django.urls import reverse

        employee = Usuario.objects.create(username='route-preview-employee', numero=51)
        self.client.force_login(employee)
        response = self.client.post(reverse('viagem_route_preview'), data='{}', content_type='application/json')

        self.assertEqual(response.status_code, 403)

    def test_trip_is_not_saved_when_route_is_unavailable_and_bound_values_are_kept(self):
        from django.contrib.auth.models import User
        from django.urls import reverse
        from viagem.routing import RouteServiceUnavailable

        admin, _driver, _origin, _destination, data = self.trip_form_data()
        self.client.force_login(admin)
        with patch('viagem.views.calculate_route', side_effect=RouteServiceUnavailable('API indisponível')):
            response = self.client.post(reverse('viagem_create'), data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Viagem.objects.count(), 0)
        self.assertContains(response, data['origem'])
        self.assertContains(response, data['destino'])
        self.assertContains(response, 'API indisponível')

    def test_trip_save_uses_cached_route_when_api_is_unavailable(self):
        from django.urls import reverse

        admin, _driver, origin, destination, data = self.trip_form_data()
        route = self.cached_route(origin, destination)
        self.client.force_login(admin)
        with patch('viagem.routing.urlopen', side_effect=AssertionError('cache should avoid API')):
            response = self.client.post(reverse('viagem_create'), data)

        self.assertRedirects(response, reverse('viagem_list'))
        trip = Viagem.objects.get()
        self.assertEqual(trip.rota_cache_id, route.pk)
        self.assertEqual(trip.distancia_prevista_km, 793.144)

    def test_city_geocoding_ignores_neighborhood_and_business_results(self):
        from urllib.parse import parse_qs, urlparse
        from viagem.routing import _geocode

        feature = lambda layer, name, coords: {
            'type': 'Feature',
            'properties': {
                'layer': layer, 'name': name, 'locality': 'Guanambi',
                'region': 'Bahia', 'region_a': 'BA', 'country': 'Brasil',
                'country_a': 'BRA', 'label': name, 'confidence': 0.99,
            },
            'geometry': {'type': 'Point', 'coordinates': coords},
        }
        response = {'features': [
            feature('venue', 'Guanambi Transportes', [-43, -14]),
            feature('neighbourhood', 'Guanambi', [-42.7, -14.1]),
            feature('locality', 'Guanambi', [-42.78, -14.22]),
        ]}
        with patch('viagem.routing.urlopen', return_value=self.response(response)) as request:
            place = _geocode('Guanambi')

        query = parse_qs(urlparse(request.call_args.args[0].full_url).query)
        self.assertEqual(query.get('boundary.country'), ['BR'])
        self.assertEqual(query.get('layers'), ['locality,localadmin'])
        self.assertEqual((place['longitude'], place['latitude']), (-42.78, -14.22))

    def test_explicit_state_filters_city_results_and_merges_locality_duplicates(self):
        from urllib.parse import parse_qs, urlparse
        from viagem.routing import _geocode

        def feature(layer, name, locality, localadmin, region, state, coords):
            return {
                'type': 'Feature',
                'properties': {
                    'layer': layer, 'name': name, 'locality': locality,
                    'localadmin': localadmin, 'region': region, 'region_a': state,
                    'country_a': 'BRA', 'confidence': 0.99,
                },
                'geometry': {'type': 'Point', 'coordinates': coords},
            }

        response = {'features': [
            feature('locality', 'Belo Horizonte', 'Belo Horizonte', '', 'Minas Gerais', 'MG', [-43.94, -19.92]),
            feature('localadmin', 'Administração de Belo Horizonte', '', 'Belo Horizonte', 'Minas Gerais', 'MG', [-43.95, -19.91]),
            feature('locality', 'Belo Horizonte', 'Belo Horizonte', '', 'Santa Catarina', 'SC', [-49.1, -26.3]),
        ]}
        with patch('viagem.routing.urlopen', return_value=self.response(response)) as request:
            place = _geocode('Belo Horizonte - MG Brasil')

        query = parse_qs(urlparse(request.call_args.args[0].full_url).query)
        self.assertEqual(query['text'], ['belo horizonte'])
        self.assertEqual((place['longitude'], place['latitude']), (-43.94, -19.92))
        self.assertEqual(place['label'], 'Belo Horizonte – MG')

    def test_city_query_parser_only_treats_a_trailing_state_as_a_filter(self):
        from viagem.routing import _parse_city_query

        self.assertEqual(_parse_city_query('Belo Horizonte - MG Brasil'), ('belo horizonte', 'MG'))
        self.assertEqual(_parse_city_query('Belo Horizonte, Minas Gerais, Brasil'), ('belo horizonte', 'MG'))
        self.assertEqual(_parse_city_query('Rio de Janeiro'), ('rio de janeiro', None))

    def test_city_suggestions_endpoint_formats_and_selects_a_unique_municipality(self):
        from urllib.parse import parse_qs, urlparse
        from django.contrib.auth.models import User
        from django.core.cache import cache
        from django.urls import reverse

        cache.clear()
        admin = User.objects.create_superuser(username='city-admin', password='City-admin-829!')
        self.client.force_login(admin)
        feature = {
            'type': 'Feature',
            'properties': {
                'layer': 'locality', 'name': 'Guanambi', 'locality': 'Guanambi',
                'region': 'Bahia', 'region_a': 'BA', 'country': 'Brasil',
                'country_a': 'BRA', 'confidence': 0.99,
            },
            'geometry': {'type': 'Point', 'coordinates': [-42.78, -14.22]},
        }
        with patch('viagem.routing.urlopen', return_value=self.response({'features': [feature]})) as request:
            response = self.client.get(reverse('viagem_city_suggestions'), {'q': 'Guanambi'})
            repeated = self.client.get(reverse('viagem_city_suggestions'), {'q': 'Guanambi'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['auto_select'], True)
        candidate = response.json()['suggestions'][0]
        self.assertEqual(candidate['label'], 'Guanambi – BA')
        self.assertTrue(candidate['token'])
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(request.call_count, 1)
        query = parse_qs(urlparse(request.call_args.args[0].full_url).query)
        self.assertEqual(query.get('boundary.country'), ['BR'])
        self.assertEqual(query.get('layers'), ['locality,localadmin'])

    def test_city_suggestions_present_choices_when_name_matches_multiple_cities(self):
        from django.contrib.auth.models import User
        from django.core.cache import cache
        from django.urls import reverse

        cache.clear()
        admin = User.objects.create_superuser(username='ambiguous-city-admin', password='City-admin-842!')
        self.client.force_login(admin)
        feature = lambda state, region, coords: {
            'type': 'Feature',
            'properties': {
                'layer': 'locality', 'name': 'Santa Maria', 'region': region,
                'region_a': state, 'country_a': 'BRA', 'confidence': 0.9,
            },
            'geometry': {'type': 'Point', 'coordinates': coords},
        }
        with patch('viagem.routing.urlopen', return_value=self.response({'features': [
            feature('RS', 'Rio Grande do Sul', [-53, -29]),
            feature('DF', 'Distrito Federal', [-47, -16]),
        ]})):
            response = self.client.get(reverse('viagem_city_suggestions'), {'q': 'Santa Maria'})

        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(data['auto_select'])
        self.assertEqual(
            [item['label'] for item in data['suggestions']],
            ['Santa Maria – DF', 'Santa Maria – RS'],
        )

    def test_city_suggestions_are_not_available_to_employees(self):
        from django.urls import reverse

        employee = Usuario.objects.create(username='city-employee', numero=20)
        self.client.force_login(employee)
        response = self.client.get(reverse('viagem_city_suggestions'), {'q': 'Guanambi'})

        self.assertEqual(response.status_code, 403)

    def test_admin_can_add_selected_coordinates_and_route_to_a_legacy_trip(self):
        from django.contrib.auth.models import User
        from django.urls import reverse
        from viagem.routing import sign_city_selection

        driver = Usuario.objects.create(username='legacy-route-driver', nome='Motorista', numero=21)
        vehicle = Veiculo.objects.create(placa='LEG1234', modelo='Teste', marca='Teste', ano=2025, quilometragem_inicial=0, capacidade_carga=1000)
        trip = Viagem.objects.create(
            usuario=driver, veiculo=vehicle, origem='Guanambi', destino='Belo Horizonte',
            distancia=250, km_saida=1000, km_chegada=1250, valor_frete=1000,
            status=Viagem.CONCLUIDA,
        )
        admin = User.objects.create_superuser(username='legacy-route-admin', password='Route-admin-584!')
        self.client.force_login(admin)
        origin = {'city': 'Guanambi', 'state': 'BA', 'label': 'Guanambi – BA, Brasil', 'latitude': -14.22, 'longitude': -42.78}
        destination = {'city': 'Belo Horizonte', 'state': 'MG', 'label': 'Belo Horizonte – MG, Brasil', 'latitude': -19.92, 'longitude': -43.94}
        route = {'type': 'Feature', 'properties': {'summary': {'distance': 500000}},
                 'geometry': {'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]}}
        with patch('viagem.routing.urlopen', return_value=self.response(route)) as request:
            response = self.client.post(reverse('viagem_recalcular_rota', args=[trip.pk]), {
                'origem': origin['label'], 'destino': destination['label'],
                'origem_localizacao': sign_city_selection(origin),
                'destino_localizacao': sign_city_selection(destination),
            })

        self.assertRedirects(response, reverse('viagem_detail', args=[trip.pk]))
        trip.refresh_from_db()
        self.assertEqual((trip.origem_latitude, trip.origem_longitude), (-14.22, -42.78))
        self.assertEqual((trip.destino_latitude, trip.destino_longitude), (-19.92, -43.94))
        self.assertEqual(trip.distancia_prevista_km, 500)
        self.assertEqual(trip.distancia, 250)
        self.assertEqual(request.call_count, 1)

    def test_geocoding_and_hgv_route_are_cached_and_distance_is_predicted(self):
        from viagem.routing import calculate_route
        feature = lambda label, coords, name, region, state: {
            'type': 'Feature',
            'properties': {
                'layer': 'locality', 'label': label, 'name': name,
                'locality': name, 'region': region, 'region_a': state,
                'country': 'Brasil', 'country_a': 'BRA', 'confidence': 1,
            },
            'geometry': {'type': 'Point', 'coordinates': coords},
        }
        geocode_a = {'features': [feature('Guanambi, Bahia, Brasil', [-42.78, -14.22], 'Guanambi', 'Bahia', 'BA')]}
        geocode_b = {'features': [feature('Belo Horizonte, Minas Gerais, Brasil', [-43.94, -19.92], 'Belo Horizonte', 'Minas Gerais', 'MG')]}
        route = {'type': 'Feature', 'properties': {'summary': {'distance': 500000}}, 'geometry': {'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]}}
        with patch('viagem.routing.urlopen', side_effect=[self.response(geocode_a), self.response(geocode_b), self.response(route)]) as request:
            first = calculate_route('Guanambi', 'Belo Horizonte')
            second = calculate_route(' Guanambi ', 'Belo Horizonte')
        self.assertEqual(request.call_count, 3)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.distancia_km, 500)
        self.assertEqual(first.perfil, 'driving-hgv')

    def test_route_uses_selected_city_coordinates_without_geocoding_again(self):
        import json
        from viagem.routing import calculate_route

        route = {'type': 'Feature', 'properties': {'summary': {'distance': 500000}},
                 'geometry': {'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]}}
        origin = {'label': 'Guanambi – BA, Brasil', 'latitude': -14.22, 'longitude': -42.78}
        destination = {'label': 'Belo Horizonte – MG, Brasil', 'latitude': -19.92, 'longitude': -43.94}
        with patch('viagem.routing.urlopen', return_value=self.response(route)) as request:
            calculated = calculate_route(
                origin['label'], destination['label'],
                origin_location=origin, destination_location=destination,
            )

        self.assertEqual(request.call_count, 1)
        api_request = request.call_args.args[0]
        self.assertEqual(api_request.get_method(), 'POST')
        self.assertTrue(api_request.full_url.endswith('/openrouteservice/v2/directions/driving-hgv/geojson'))
        self.assertEqual(json.loads(api_request.data), {
            'coordinates': [[-42.78, -14.22], [-43.94, -19.92]],
        })
        self.assertEqual(api_request.get_header('Authorization'), 'test-key')
        self.assertEqual(api_request.get_header('Content-type'), 'application/json')
        self.assertEqual(calculated.origem_latitude, -14.22)
        self.assertEqual(calculated.destino_latitude, -19.92)

    def test_requested_guanambi_belo_horizonte_routes_work_in_both_directions(self):
        import json
        from viagem.routing import calculate_route

        guanambi = {'label': 'Guanambi – BA', 'latitude': -14.22, 'longitude': -42.78}
        belo_horizonte = {'label': 'Belo Horizonte – MG', 'latitude': -19.92, 'longitude': -43.94}
        route = {'type': 'Feature', 'properties': {'summary': {'distance': 500000}},
                 'geometry': {'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]}}
        with patch('viagem.routing.urlopen', side_effect=[self.response(route), self.response(route)]) as request:
            calculate_route(
                guanambi['label'], belo_horizonte['label'],
                origin_location=guanambi, destination_location=belo_horizonte,
            )
            calculate_route(
                belo_horizonte['label'], guanambi['label'],
                origin_location=belo_horizonte, destination_location=guanambi,
            )

        directions = [json.loads(call.args[0].data)['coordinates'] for call in request.call_args_list]
        self.assertEqual(directions[0], [[-42.78, -14.22], [-43.94, -19.92]])
        self.assertEqual(directions[1], [[-43.94, -19.92], [-42.78, -14.22]])

    def test_route_diagnostic_reports_http_error_without_exposing_key(self):
        from io import StringIO, BytesIO
        from urllib.error import HTTPError
        from django.core.management import call_command, CommandError

        output = StringIO()
        body = json.dumps({'error': {'message': 'Invalid API key test-key'}}).encode('utf-8')
        response_error = HTTPError(
            'https://api.heigit.org/pelias/v1/autocomplete?text=guanambi',
            403, 'Forbidden', {}, BytesIO(body),
        )
        with patch('viagem.routing.urlopen', side_effect=response_error):
            with self.assertRaises(CommandError):
                call_command(
                    'diagnosticar_rota', origin='Guanambi', destination='Belo Horizonte',
                    stdout=output, stderr=output,
                )

        report = output.getvalue()
        self.assertIn('Geocodificação da origem', report)
        self.assertIn('api.heigit.org/pelias/v1/autocomplete', report)
        self.assertIn('HTTP: 403', report)
        self.assertIn('HTTPError', report)
        self.assertIn('[REDACTED]', report)
        self.assertNotIn('test-key', report)

    def test_api_diagnostic_reports_ssl_failure_without_an_http_status(self):
        import ssl
        from urllib.error import URLError
        from viagem.routing import RouteServiceUnavailable, _api_get

        events = []
        url = 'https://api.heigit.org/pelias/v1/autocomplete?api_key=test-key&text=guanambi'
        ssl_error = ssl.SSLCertVerificationError('certificate verify failed')
        with patch('viagem.routing.urlopen', side_effect=URLError(ssl_error)):
            with self.assertRaises(RouteServiceUnavailable):
                _api_get(url, stage='Geocodificação da origem', diagnostic=events.append)

        event = events[0]
        self.assertEqual(event['http_status'], None)
        self.assertIn('SSLCertVerificationError', event['exception_type'])
        self.assertIn('certificate verify failed', event['api_message'])
        self.assertNotIn('test-key', event['endpoint'])
        self.assertNotIn('test-key', event['api_message'])

    def test_geocoder_reports_missing_or_ambiguous_places_without_straight_line_fallback(self):
        from viagem.routing import calculate_route, RouteNotFound, AmbiguousPlace
        missing = {'features': []}
        ambiguous = {'features': [
            {'type': 'Feature', 'properties': {'layer': 'locality', 'name': 'Santa Maria', 'region': 'Rio Grande do Sul', 'region_a': 'RS', 'country_a': 'BRA', 'label': 'Santa Maria, RS', 'confidence': 0.8}, 'geometry': {'type': 'Point', 'coordinates': [-53, -29]}},
            {'type': 'Feature', 'properties': {'layer': 'locality', 'name': 'Santa Maria', 'region': 'Distrito Federal', 'region_a': 'DF', 'country_a': 'BRA', 'label': 'Santa Maria, DF', 'confidence': 0.8}, 'geometry': {'type': 'Point', 'coordinates': [-47, -16]}},
        ]}
        with patch('viagem.routing.urlopen', side_effect=[self.response(missing)]):
            with self.assertRaises(RouteNotFound):
                calculate_route('Lugar inexistente', 'Belo Horizonte')
        with patch('viagem.routing.urlopen', side_effect=[self.response(ambiguous)]):
            with self.assertRaises(AmbiguousPlace):
                calculate_route('Santa Maria', 'Belo Horizonte')

    def test_route_map_uses_cached_geometry_and_does_not_change_odometer_distance(self):
        from django.contrib.auth.models import User
        from django.urls import reverse
        from viagem.models import RotaCache
        driver = Usuario.objects.create(username='map-driver', nome='Motorista', numero=1)
        vehicle = Veiculo.objects.create(placa='MAP1234', modelo='Teste', marca='Teste', ano=2025, quilometragem_inicial=0, capacidade_carga=1000)
        trip = Viagem.objects.create(
            usuario=driver, veiculo=vehicle, origem='Guanambi', destino='BH',
            data_saida=date(2026, 12, 1), km_saida=1000, km_chegada=1250,
            distancia=250, valor_frete=1, status=Viagem.CONCLUIDA,
        )
        route = RotaCache.objects.create(
            cache_key='a' * 64, origem_consulta=trip.origem, destino_consulta=trip.destino,
            perfil='driving-hgv', origem_nome='Guanambi, BA', destino_nome='Belo Horizonte, MG',
            origem_latitude=-14.22, origem_longitude=-42.78,
            destino_latitude=-19.92, destino_longitude=-43.94,
            distancia_km=500, geometria={'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]},
        )
        trip.rota_cache = route
        trip.save(update_fields=['rota_cache'])
        trip.refresh_from_db()
        self.assertEqual(trip.distancia, 250)
        self.assertEqual(trip.distancia_prevista_km, 500)

        admin = User.objects.create_superuser(username='map-admin', password='Test-map-138!')
        self.client.force_login(admin)
        response = self.client.get(reverse('viagem_detail', args=[trip.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Distância prevista')
        self.assertContains(response, 'Guanambi, BA')
        self.assertContains(response, 'OpenStreetMap contributors')
        self.assertEqual(
            response.headers.get('Referrer-Policy'),
            'strict-origin-when-cross-origin',
        )
        self.assertContains(response, 'id="trip-route-map-status"')
        self.assertContains(response, 'carregar o mapa de fundo')
        self.assertNotContains(response, 'test-key')

        self.client.force_login(driver)
        denied = self.client.post(reverse('viagem_recalcular_rota', args=[trip.pk]))
        self.assertEqual(denied.status_code, 403)
