from django.test import Client, TestCase, TransactionTestCase, override_settings
from datetime import date
from decimal import Decimal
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

    def test_start_and_finish_forms_do_not_require_manual_odometer_values(self):
        trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='Salvador',
            destino='Feira de Santana', valor_frete=1000,
        )
        start = IniciarViagemForm(data={
            'data_saida': '2026-11-17',
        })
        self.assertTrue(start.is_valid(), start.errors)
        self.assertNotIn('km_saida', start.fields)

        finish = ConcluirViagemForm(
            data={'data_retorno': '2026-11-18'},
            viagem=trip,
        )
        self.assertTrue(finish.is_valid(), finish.errors)
        self.assertNotIn('km_chegada', finish.fields)

    def test_finish_still_rejects_a_date_before_departure(self):
        trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='A', destino='B',
            data_saida=date(2026, 11, 17), km_saida=1000, valor_frete=1,
            status=Viagem.EM_ANDAMENTO,
        )
        by_date = ConcluirViagemForm(
            data={'data_retorno': '2026-11-16'},
            viagem=trip,
        )
        self.assertFalse(by_date.is_valid())
        self.assertIn('data_retorno', by_date.errors)

    def test_legacy_distance_is_not_overwritten_from_odometer_fields(self):
        trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='A', destino='B',
            data_saida=date(2026, 11, 17), km_saida=1000, km_chegada=1240,
            distancia=230, valor_frete=1, status=Viagem.CONCLUIDA,
        )
        self.assertEqual(trip.distancia, 230)
        trip.save()
        self.assertEqual(trip.distancia, 230)

    def route(self, trip, distance):
        from viagem.models import RotaCache
        route = RotaCache.objects.create(
            cache_key=f'odometer-{trip.pk}-{distance}',
            origem_consulta=trip.origem, destino_consulta=trip.destino,
            origem_nome=trip.origem, destino_nome=trip.destino,
            origem_latitude=-14.2, origem_longitude=-42.7,
            destino_latitude=-19.9, destino_longitude=-43.9,
            distancia_km=distance,
            geometria={'type': 'LineString', 'coordinates': [[-42.7, -14.2], [-43.9, -19.9]]},
        )
        trip.rota_cache = route
        trip.save(update_fields=['rota_cache'])
        return trip

    def test_completed_outbound_and_return_trips_accumulate_once(self):
        from django.urls import reverse

        self.vehicle = Veiculo.objects.create(
            placa='ODO1234', modelo='Teste', marca='Teste', ano=2024,
            quilometragem_inicial=500000, capacidade_carga=1000,
        )
        self.driver.veiculo = self.vehicle
        self.driver.save(update_fields=['veiculo'])
        self.client.force_login(self.driver)
        distances = (800, 1200, 2500, 3500)
        ida = None
        for index, distance in enumerate(distances):
            trip = Viagem.objects.create(
                usuario=self.driver, veiculo=self.vehicle,
                origem='A', destino='B', valor_frete=100,
                tipo=Viagem.VOLTA if index % 2 else Viagem.IDA,
                viagem_relacionada=ida if index % 2 else None,
            )
            if not index % 2:
                ida = trip
            self.route(trip, distance)
            response = self.client.post(
                reverse('viagem_iniciar', args=[trip.pk]),
                {'data_saida': '2026-12-01'},
            )
            self.assertEqual(response.status_code, 302)
            trip.refresh_from_db()
            self.assertEqual(trip.km_saida, 500000 + sum(distances[:index]))
            self.assertEqual(trip.km_chegada, 500000 + sum(distances[:index + 1]))
            self.assertEqual(self.vehicle.quilometragem_atual_estimada, 500000 + sum(distances[:index]))

            response = self.client.post(
                reverse('viagem_concluir', args=[trip.pk]),
                {'data_retorno': '2026-12-02'},
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(self.vehicle.quilometragem_atual_estimada, 500000 + sum(distances[:index + 1]))
            self.client.post(
                reverse('viagem_concluir', args=[trip.pk]),
                {'data_retorno': '2026-12-02'},
            )
            self.assertEqual(self.vehicle.quilometragem_atual_estimada, 500000 + sum(distances[:index + 1]))

        self.assertEqual(self.vehicle.quilometragem_rodada_sistema, 8000)
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, 508000)

    def test_trip_without_valid_route_cannot_start_or_change_mileage(self):
        from django.urls import reverse

        trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle,
            origem='A', destino='B', valor_frete=100,
        )
        self.client.force_login(self.driver)
        response = self.client.post(
            reverse('viagem_iniciar', args=[trip.pk]),
            {'data_saida': '2026-12-01'},
        )
        self.assertEqual(response.status_code, 302)
        trip.refresh_from_db()
        self.assertEqual(trip.status, Viagem.PENDENTE)
        self.assertIsNone(trip.km_saida)
        self.assertEqual(self.vehicle.quilometragem_rodada_sistema, 0)
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, 0)


class TripFinancialTests(TestCase):
    def setUp(self):
        from despesa.models import Despesa
        self.Despesa = Despesa
        driver = Usuario.objects.create(username='finance-driver', numero=1)
        vehicle = Veiculo.objects.create(placa='DEF1234', modelo='Teste', marca='Teste', ano=2024, quilometragem_inicial=0, status='Ativo', capacidade_carga=1000)
        self.trip = Viagem.objects.create(usuario=driver, veiculo=vehicle, origem='A', destino='B', data_saida='2026-11-17', data_retorno='2026-11-18', distancia=100, valor_frete=1000, frete_legado=True, valor_resultado=0, status=Viagem.PENDENTE)
        self.other = Viagem.objects.create(usuario=driver, veiculo=vehicle, origem='C', destino='D', data_saida='2026-11-17', data_retorno='2026-11-18', distancia=100, valor_frete=500, frete_legado=True, valor_resultado=0, status=Viagem.PENDENTE)

    def expense(self, value, trip=None):
        return self.Despesa.objects.create(viagem=trip or self.trip, tipo='Pedagio', descricao='Teste', valor=value, data='2026-11-17')

    def test_empty_totals_and_new_trip_result(self):
        self.assertEqual(self.Despesa.calcular_total(), 0)
        self.assertEqual(self.trip.calcular_resultado(), 1000)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.valor_resultado, 1000)

    def test_new_trip_ignores_legacy_value_and_sums_only_known_freight(self):
        from carga.models import Carga
        from viagem.models import resumo_financeiro_viagem

        trip = Viagem.objects.create(
            usuario=self.trip.usuario, veiculo=self.trip.veiculo,
            origem='A', destino='B', valor_frete=9999,
        )
        self.assertNotIn('valor_frete', ViagemForm().fields)
        self.assertEqual(resumo_financeiro_viagem(trip)['receita_fretes'], Decimal('0.00'))
        Carga.objects.create(viagem=trip, peso=1, valor=1, frete=Decimal('0.10'))
        pendente = Carga.objects.create(viagem=trip, peso=1, valor=1)
        self.expense(0.1, trip)
        self.expense(0.2, trip)
        resumo = resumo_financeiro_viagem(trip)
        self.assertEqual(resumo['receita_fretes'], Decimal('0.10'))
        self.assertEqual(resumo['outras_despesas'], Decimal('0.30'))
        self.assertEqual(resumo['resultado_financeiro'], Decimal('-0.20'))
        self.assertTrue(resumo['receita_parcial'])
        self.assertIsNone(resumo['margem_financeira_percentual'])
        pendente.frete = Decimal('0.30')
        pendente.save()
        resumo = resumo_financeiro_viagem(trip)
        self.assertFalse(resumo['receita_parcial'])
        self.assertEqual(resumo['receita_fretes'], Decimal('0.40'))
        trip.refresh_from_db()
        self.assertEqual(Decimal(str(trip.valor_resultado)), Decimal('0.10'))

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
        self.assertEqual(list(detail.context['despesas']), list(self.Despesa.objects.filter(viagem=self.trip)))
        listing = self.client.get(reverse('viagem_list'))
        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, f'href="{reverse("viagem_detail", args=[self.trip.pk])}" aria-label="Ver detalhes da viagem #{self.trip.pk}"')
        self.assertContains(listing, '· Detalhes')
        self.assertNotIn('total_resultado', listing.context)
        self.assertNotIn('total_fretes', listing.context)
        self.assertNotContains(listing, 'Resultado financeiro')
        self.assertNotContains(listing, 'Receita total dos fretes')
        form = self.client.get(reverse('viagem_create'))
        self.assertNotContains(form, 'name="valor_resultado"')
        self.assertContains(form, 'name="origem_localizacao"')
        self.assertContains(form, 'data-city-suggestions-url="/viagens/sugestoes-cidades/"')
        self.assertContains(form, 'viagem-autocomplete.js')
        self.assertContains(form, 'viagem-form-mapa.js')
        self.assertContains(form, 'trip-form-route-distance')
        self.assertContains(form, 'trip-route-preview-distance')
        self.assertContains(form, 'trip-route-preview-retry')


class TripFinancialSummaryTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        from abastecimento.models import Abastecimento
        from carga.models import Carga
        from despesa.models import Despesa
        from viagem.models import resumo_financeiro_viagem
        self.User = User
        self.Abastecimento = Abastecimento
        self.Carga = Carga
        self.Despesa = Despesa
        self.resumo_financeiro_viagem = resumo_financeiro_viagem
        self.driver = Usuario.objects.create(username='summary-driver', numero=91)
        self.vehicle = Veiculo.objects.create(
            placa='SUM1234', modelo='Teste', marca='Teste', ano=2025,
            quilometragem_inicial=500000, capacidade_carga=30000,
        )
        from viagem.models import RotaCache
        route = RotaCache.objects.create(
            cache_key='financial-summary-route', origem_consulta='A', destino_consulta='B',
            origem_nome='A', destino_nome='B', origem_latitude=-14, origem_longitude=-42,
            destino_latitude=-19, destino_longitude=-43, distancia_km=200,
            geometria={'type': 'LineString', 'coordinates': [[-42, -14], [-43, -19]]},
        )
        self.trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle,
            origem='A', destino='B', distancia=200, valor_frete=9999, rota_cache=route,
        )
        self.Carga.objects.create(
            viagem=self.trip, descricao='Carga 1', peso=18000,
            valor=1, frete='3500.00', observacao='Teste',
        )
        self.Carga.objects.create(
            viagem=self.trip, descricao='Carga 2', peso=9000,
            valor=1, frete='2000.00', observacao='Teste',
        )
        self.Abastecimento.objects.create(
            viagem=self.trip, veiculo=self.vehicle, litros=100,
            valor=1500, data='2026-12-01', tipo_combustivel='Diesel',
        )
        self.Despesa.objects.create(
            viagem=self.trip, tipo='Pedágio', descricao='Pedágios da rota',
            valor=500, data='2026-12-01',
        )

    def test_financial_summary_uses_load_freight_and_includes_fuel_once(self):
        summary = self.resumo_financeiro_viagem(self.trip)
        self.assertEqual(summary['receita_fretes'], Decimal('5500.00'))
        self.assertEqual(summary['gastos_abastecimento'], Decimal('1500.00'))
        self.assertEqual(summary['outras_despesas'], Decimal('500.00'))
        self.assertEqual(summary['total_despesas'], Decimal('2000.00'))
        self.assertEqual(summary['resultado_financeiro'], Decimal('3500.00'))
        self.assertEqual(summary['margem_financeira_percentual'], Decimal('63.64'))
        self.assertEqual(summary['custo_por_km_previsto'], Decimal('10.00'))
        self.assertEqual(summary['litros_abastecidos'], Decimal('100.0'))
        self.assertEqual(summary['peso_total_kg'], Decimal('27000.0'))
        self.assertEqual(summary['ocupacao_percentual'], Decimal('90.0'))
        self.trip.refresh_from_db()
        self.assertEqual(Decimal(str(self.trip.valor_resultado)), Decimal('3500.0'))

    def test_legacy_trip_freight_is_used_when_load_freights_are_unset(self):
        from carga.models import Carga
        Carga.objects.filter(viagem=self.trip).update(frete=None)
        self.trip.frete_legado = True
        self.trip.valor_frete = 4200
        self.trip.save()
        summary = self.resumo_financeiro_viagem(self.trip)
        self.assertEqual(summary['receita_fretes'], Decimal('4200.00'))

    def test_legacy_freight_remains_authoritative_until_all_load_freights_are_set(self):
        from carga.models import Carga
        Carga.objects.filter(viagem=self.trip).update(frete=None)
        carga = Carga.objects.filter(viagem=self.trip).order_by('pk').first()
        carga.frete = Decimal('100.00')
        carga.save(update_fields=['frete'])
        self.trip.frete_legado = True
        self.trip.valor_frete = 4200
        self.trip.save()
        self.assertEqual(
            self.resumo_financeiro_viagem(self.trip)['receita_fretes'],
            Decimal('4200.00'),
        )

    def test_employee_trip_detail_does_not_show_freight_or_financial_result(self):
        from django.contrib.auth.models import Permission
        from django.urls import reverse
        employee = self.driver
        employee.user_permissions.add(Permission.objects.get(
            content_type__app_label='viagem', codename='view_viagem',
        ))
        self.client.force_login(employee)
        response = self.client.get(reverse('viagem_detail', args=[self.trip.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Receita total dos fretes')
        self.assertNotContains(response, 'Resultado financeiro')
        self.assertNotContains(response, 'Valor da carga')
        self.assertNotContains(response, 'Frete legado')
        self.assertNotIn('financeiro', response.context)
        self.assertContains(response, 'Resumo operacional')
        self.assertContains(response, 'R$ 15,00/L')

    def test_admin_detail_keeps_current_financial_summary_below_operational_records(self):
        from django.urls import reverse
        from django.conf import settings
        admin = self.User.objects.create_superuser(username='detail-summary-admin')
        self.client.force_login(admin)
        for status in (Viagem.PENDENTE, Viagem.EM_ANDAMENTO, Viagem.CONCLUIDA):
            self.trip.status = status
            self.trip.save()
            response = self.client.get(reverse('viagem_detail', args=[self.trip.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context['financeiro']['resultado_financeiro'], Decimal('3500.00'))
            self.assertFalse(response.context['financeiro']['usa_frete_legado'])
            self.assertEqual(response.context['rota_mapa']['tile_url'], settings.OPENSTREETMAP_TILE_URL)
            html = response.content.decode('utf-8')
            self.assertLess(html.index('id="trip-expenses"'), html.index('id="trip-financial-summary"'))
            self.assertContains(response, 'Preço por litro')
            self.assertContains(response, 'R$ 15,00/L')
            self.assertNotContains(response, 'Frete legado da viagem:')

    def test_general_company_expense_is_excluded_from_trip_finances(self):
        self.Despesa.objects.create(
            viagem=None, tipo='Administrativa', descricao='Despesa geral da empresa',
            valor=9000, data='2026-12-01',
        )
        summary = self.resumo_financeiro_viagem(self.trip)
        self.assertEqual(summary['total_despesas'], Decimal('2000.00'))
        self.assertEqual(summary['resultado_financeiro'], Decimal('3500.00'))

    def test_zero_revenue_and_missing_route_have_no_margin_or_cost_per_km(self):
        self.Carga.objects.filter(viagem=self.trip).update(frete=0)
        self.trip.rota_cache = None
        self.trip.save(update_fields=['rota_cache'])
        summary = self.resumo_financeiro_viagem(self.trip)
        self.assertEqual(summary['receita_fretes'], Decimal('0.00'))
        self.assertEqual(summary['resultado_financeiro'], Decimal('-2000.00'))
        self.assertIsNone(summary['margem_financeira_percentual'])
        self.assertIsNone(summary['custo_por_km_previsto'])


class RoundTripFinancialTests(TestCase):
    def setUp(self):
        from carga.models import Carga
        from abastecimento.models import Abastecimento
        from despesa.models import Despesa

        self.driver = Usuario.objects.create(username='round-trip-driver', numero=95)
        vehicle = Veiculo.objects.create(
            placa='ROUND01', modelo='Teste', marca='Teste', ano=2025,
            quilometragem_inicial=1000, capacidade_carga=30000,
        )
        self.driver.veiculo = vehicle
        self.driver.save(update_fields=['veiculo'])
        self.ida = Viagem.objects.create(
            usuario=self.driver, veiculo=vehicle, origem='A', destino='B', valor_frete=9999,
        )
        self.volta = Viagem.objects.create(
            usuario=self.driver, veiculo=vehicle, origem='B', destino='A',
            tipo=Viagem.VOLTA, viagem_relacionada=self.ida, valor_frete=8888,
        )
        for trip, freight, fuel, expense, description in (
            (self.ida, '3500.00', 1000, 200, 'Carga exclusiva da ida'),
            (self.volta, '2000.00', 500, 300, 'Carga exclusiva da volta'),
        ):
            Carga.objects.create(
                viagem=trip, descricao=description, peso=10000,
                valor=1, frete=freight, observacao='Teste',
            )
            Abastecimento.objects.create(
                viagem=trip, veiculo=vehicle, litros=100, valor=fuel,
                data='2026-12-01', tipo_combustivel='Diesel',
            )
            Despesa.objects.create(
                viagem=trip, tipo='Pedágio', descricao=description,
                valor=expense, data='2026-12-01',
            )

    def test_consolidation_is_the_same_from_either_leg_and_counts_each_once(self):
        from viagem.models import resumo_financeiro_ida_volta, resumo_financeiro_viagem

        for trip in (self.ida, self.volta):
            consolidated = resumo_financeiro_ida_volta(trip)
            self.assertEqual([item['viagem'].pk for item in consolidated['trechos']], [self.ida.pk, self.volta.pk])
            self.assertEqual(consolidated['totais']['receita_fretes'], Decimal('5500.00'))
            self.assertEqual(consolidated['totais']['gastos_abastecimento'], Decimal('1500.00'))
            self.assertEqual(consolidated['totais']['outras_despesas'], Decimal('500.00'))
            self.assertEqual(consolidated['totais']['total_despesas'], Decimal('2000.00'))
            self.assertEqual(consolidated['totais']['resultado_financeiro'], Decimal('3500.00'))
        self.assertEqual(resumo_financeiro_viagem(self.ida)['resultado_financeiro'], Decimal('2300.00'))
        self.assertEqual(resumo_financeiro_viagem(self.volta)['resultado_financeiro'], Decimal('1200.00'))
        # A terceira viagem do mesmo veículo não pertence ao par.
        Viagem.objects.create(usuario=self.driver, veiculo=self.ida.veiculo, origem='C', destino='D', valor_frete=10000)
        self.assertEqual(resumo_financeiro_ida_volta(self.ida)['totais']['receita_fretes'], Decimal('5500.00'))

    def test_return_can_have_no_loads_and_unrelated_trip_has_no_consolidation(self):
        from viagem.models import resumo_financeiro_ida_volta
        self.volta.carga_set.all().delete()
        self.volta.valor_frete = 0
        self.volta.save()
        self.assertEqual(self.ida.carga_set.count(), 1)
        self.assertEqual(resumo_financeiro_ida_volta(self.ida)['totais']['receita_fretes'], Decimal('3500.00'))
        unrelated = Viagem.objects.create(usuario=self.driver, veiculo=self.ida.veiculo, origem='C', destino='D', valor_frete=0)
        self.assertIsNone(resumo_financeiro_ida_volta(unrelated))

    def test_consolidation_flags_pending_freight_on_either_leg(self):
        from viagem.models import resumo_financeiro_ida_volta

        self.volta.carga_set.update(frete=None)
        resumo = resumo_financeiro_ida_volta(self.ida)
        self.assertTrue(resumo['receita_parcial'])
        self.assertEqual(resumo['totais']['receita_fretes'], Decimal('3500.00'))
        self.assertEqual(resumo['totais']['resultado_financeiro'], Decimal('1500.00'))

    def test_admin_sees_consolidation_and_driver_only_sees_own_leg_records(self):
        from django.contrib.auth.models import User, Permission
        from django.urls import reverse

        admin = User.objects.create_superuser(username='round-trip-admin')
        self.client.force_login(admin)
        for trip in (self.ida, self.volta):
            response = self.client.get(reverse('viagem_detail', args=[trip.pk]))
            self.assertContains(response, 'Resultado consolidado de ida e volta')
            self.assertEqual(response.context['consolidado_ida_volta']['totais']['resultado_financeiro'], Decimal('3500.00'))
            self.assertEqual({load.viagem_id for load in response.context['cargas']}, {trip.pk})
            self.assertEqual({fuel.viagem_id for fuel in response.context['abastecimentos']}, {trip.pk})
            self.assertEqual({expense.viagem_id for expense in response.context['despesas']}, {trip.pk})

        response = self.client.get(reverse('viagem_create'), {'volta_de': self.ida.pk})
        self.assertNotIn('valor_frete', response.context['form'].fields)
        self.driver.user_permissions.add(Permission.objects.get(content_type__app_label='viagem', codename='view_viagem'))
        self.client.force_login(self.driver)
        response = self.client.get(reverse('viagem_detail', args=[self.ida.pk]))
        self.assertNotContains(response, 'Resultado consolidado de ida e volta')
        self.assertNotIn('consolidado_ida_volta', response.context)
        self.assertContains(response, 'Carga exclusiva da ida')
        self.assertNotContains(response, 'Carga exclusiva da volta')


class BusinessRuleTests(TestCase):
    def test_employee_actions_follow_status_and_keep_confirmation_forms(self):
        from django.urls import reverse
        self.client.force_login(self.driver)
        detail_url = reverse('viagem_detail', args=[self.trip.pk])
        for page in ('dashboard', 'viagem_list'):
            response = self.client.get(reverse(page))
            self.assertContains(response, f'href="{detail_url}#trip-start"')
            self.assertContains(response, '>Iniciar viagem</a>')
            self.assertContains(response, '>Ver detalhes</a>')
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.status, Viagem.PENDENTE)

        self.start()
        for page in ('dashboard', 'viagem_list'):
            response = self.client.get(reverse(page))
            self.assertContains(response, '>Acompanhar viagem</a>')
            self.assertNotContains(response, '>Iniciar viagem</a>')
        response = self.client.get(detail_url)
        html = response.content.decode('utf-8')
        self.assertLess(html.index('id="trip-finish"'), html.index('id="trip-general"'))
        self.assertContains(response, f'action="{reverse("viagem_concluir", args=[self.trip.pk])}"', count=1)

        pending = Viagem.objects.create(usuario=self.driver, veiculo=self.vehicle, origem='C', destino='D', valor_frete=0, rota_cache=self.route)
        for page in ('dashboard', 'viagem_list'):
            response = self.client.get(reverse(page))
            self.assertContains(response, f'aria-describedby="trip-start-block-{pending.pk}"')
            self.assertContains(response, 'Conclua a viagem em andamento antes de iniciar outra.')
            self.assertNotContains(response, f'href="{reverse("viagem_detail", args=[pending.pk])}#trip-start"')
        self.finish()
        pending.status = Viagem.CANCELADA
        pending.save()
        for page in ('dashboard', 'viagem_list'):
            response = self.client.get(reverse(page))
            self.assertContains(response, '>Visualizar viagem</a>')
            self.assertContains(response, '>Visualizar detalhes</a>')
            self.assertNotContains(response, '>Acompanhar viagem</a>')

    def setUp(self):
        from django.contrib.auth.models import User
        from viagem.models import RotaCache
        self.admin = User.objects.create_superuser(username='rules-admin')
        self.driver = Usuario.objects.create_user(username='rules-driver', numero=1)
        self.vehicle = Veiculo.objects.create(
            placa='RULE001', modelo='Teste', marca='Teste', ano=2025,
            quilometragem_inicial=1000, capacidade_carga=30000,
        )
        self.other_vehicle = Veiculo.objects.create(
            placa='RULE002', modelo='Outro', marca='Teste', ano=2025,
            quilometragem_inicial=2000, capacidade_carga=30000,
        )
        self.driver.veiculo = self.vehicle
        self.driver.save()
        self.route = RotaCache.objects.create(
            cache_key='rules-route', origem_consulta='A', destino_consulta='B',
            origem_nome='A', destino_nome='B', origem_latitude=-14, origem_longitude=-42,
            destino_latitude=-19, destino_longitude=-43, distancia_km=100,
            geometria={'type': 'LineString', 'coordinates': [[-42, -14], [-43, -19]]},
        )
        self.trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='A', destino='B',
            valor_frete=1000, rota_cache=self.route,
        )

    def start(self):
        from django.urls import reverse
        self.client.force_login(self.driver)
        self.assertEqual(self.client.post(reverse('viagem_iniciar', args=[self.trip.pk]), {'data_saida': '2026-12-01'}).status_code, 302)
        self.trip.refresh_from_db()

    def finish(self):
        from django.urls import reverse
        self.client.post(reverse('viagem_concluir', args=[self.trip.pk]), {'data_retorno': '2026-12-02'})
        self.trip.refresh_from_db()

    def test_maintenance_blocks_start_in_view_and_model_and_status_is_automatic(self):
        from manutencao.models import Manutencao
        from django.core.exceptions import ValidationError
        maintenance = Manutencao.objects.create(
            veiculo=self.vehicle, tipo='Revisão', descricao='Freios', valor=100, data='2026-12-01',
        )
        self.assertEqual(self.vehicle.situacao_operacional, 'Em manutenção')
        from django.urls import reverse
        self.client.force_login(self.driver)
        for page in ('dashboard', 'viagem_list'):
            response = self.client.get(reverse(page))
            self.assertContains(response, f'aria-describedby="trip-start-block-{self.trip.pk}"')
            self.assertNotContains(response, f'href="{reverse("viagem_detail", args=[self.trip.pk])}#trip-start"')
        response = self.client.get(reverse('viagem_detail', args=[self.trip.pk]))
        self.assertTrue(response.context['form_iniciar'].fields['data_saida'].disabled)
        self.assertContains(response, 'Veículo indisponível: há uma manutenção ativa.')
        self.assertContains(response, 'disabled aria-disabled="true" aria-describedby="trip-maintenance-notice"')
        self.start()
        self.assertEqual(self.trip.status, Viagem.PENDENTE)
        self.trip.status = Viagem.EM_ANDAMENTO
        with self.assertRaises(ValidationError):
            self.trip.save()
        maintenance.status = Manutencao.CONCLUIDA
        maintenance.save()
        response = self.client.get(reverse('viagem_detail', args=[self.trip.pk]))
        self.assertFalse(response.context['form_iniciar'].fields['data_saida'].disabled)
        self.assertNotContains(response, 'trip-maintenance-notice')
        self.start()
        self.assertEqual(self.vehicle.situacao_operacional, 'Em viagem')
        maintenance.status = Manutencao.ATIVA
        with self.assertRaises(ValidationError):
            maintenance.save()
        self.finish()
        self.assertEqual(self.vehicle.situacao_operacional, 'Parado')

    def test_cancelled_trip_keeps_records_and_does_not_add_mileage_or_restart(self):
        from django.urls import reverse
        self.start()
        self.client.force_login(self.admin)
        for _ in range(2):
            self.assertEqual(self.client.post(reverse('viagem_cancelar', args=[self.trip.pk])).status_code, 302)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.status, Viagem.CANCELADA)
        self.assertIsNotNone(self.trip.km_saida)
        self.assertEqual(self.vehicle.quilometragem_rodada_sistema, 0)
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, 1000)
        self.assertEqual(self.vehicle.situacao_operacional, 'Parado')
        self.client.force_login(self.driver)
        self.assertEqual(self.client.post(reverse('viagem_iniciar', args=[self.trip.pk]), {'data_saida': '2026-12-01'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('viagem_concluir', args=[self.trip.pk]), {'data_retorno': '2026-12-02'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('viagem_cancelar', args=[self.trip.pk])).status_code, 403)

    def test_driver_vehicle_assignment_cannot_change_during_trip_but_history_stays_afterward(self):
        from django.core.exceptions import ValidationError
        self.start()
        self.driver.veiculo = self.other_vehicle
        with self.assertRaises(ValidationError):
            self.driver.save()
        self.driver.refresh_from_db()
        self.assertEqual(self.driver.veiculo_id, self.vehicle.pk)
        self.finish()
        self.driver.veiculo = self.other_vehicle
        self.driver.save()
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.veiculo_id, self.vehicle.pk)
        self.assertEqual(self.trip.usuario_id, self.driver.pk)
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, 1100)

    def test_history_links_and_related_deletions_are_protected_including_bulk_delete(self):
        from django.core.exceptions import ValidationError
        from django.db.models.deletion import ProtectedError
        from carga.models import Carga
        from despesa.models import Despesa
        from abastecimento.models import Abastecimento
        from django.urls import reverse
        cargo = Carga.objects.create(viagem=self.trip, descricao='Carga', peso=1000, valor=1, frete=1000)
        fuel = Abastecimento.objects.create(viagem=self.trip, veiculo=self.vehicle, litros=10, valor=100, data='2026-12-01', tipo_combustivel='Diesel')
        expense = Despesa.objects.create(viagem=self.trip, tipo='Pedágio', descricao='Teste', valor=50, data='2026-12-01')
        self.start()
        self.finish()
        other = Viagem.objects.create(usuario=self.driver, veiculo=self.vehicle, origem='B', destino='C', valor_frete=0)
        for record in (cargo, fuel, expense):
            record.viagem = other
            with self.assertRaises(ValidationError):
                record.save()
            record.refresh_from_db()
            self.assertEqual(record.viagem_id, self.trip.pk)
        self.trip.usuario = Usuario.objects.create_user(username='rules-other', numero=2)
        with self.assertRaises(ValidationError):
            self.trip.save()
        self.trip.refresh_from_db()
        for record in (self.trip, self.vehicle, self.driver):
            with self.assertRaises(ProtectedError):
                type(record).objects.filter(pk=record.pk).delete()
        self.client.force_login(self.admin)
        response = self.client.post(reverse('viagem_delete', args=[self.trip.pk]), follow=True)
        self.assertContains(response, 'não pode ser excluído')
        self.client.post(reverse('viagem_cancelar', args=[self.trip.pk]))
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.status, Viagem.CONCLUIDA)

    def test_employee_can_view_only_own_cargo_and_cannot_write_administrative_records(self):
        from carga.models import Carga
        from django.urls import reverse
        own = Carga.objects.create(viagem=self.trip, descricao='Própria', peso=100, valor=1)
        other = Usuario.objects.create_user(username='foreign-rules-driver', numero=3)
        foreign_trip = Viagem.objects.create(usuario=other, veiculo=self.other_vehicle, origem='C', destino='D', valor_frete=0)
        foreign = Carga.objects.create(viagem=foreign_trip, descricao='De outro motorista', peso=100, valor=1)
        self.client.force_login(self.driver)
        listing = self.client.get(reverse('carga_list'))
        self.assertContains(listing, 'Própria')
        self.assertNotContains(listing, 'De outro motorista')
        self.assertEqual(self.client.get(reverse('carga_detail', args=[own.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('carga_detail', args=[foreign.pk])).status_code, 404)
        for name, args in (('carga_create', []), ('carga_update', [own.pk]), ('carga_delete', [own.pk]), ('veiculo_update', [self.vehicle.pk]), ('usuario_update', [self.driver.pk])):
            self.assertEqual(self.client.post(reverse(name, args=args), {}).status_code, 403)

    def test_completed_trip_without_related_records_is_preserved_and_delete_returns_message(self):
        from django.urls import reverse
        from django.db.models.deletion import ProtectedError
        from django.db import transaction
        self.start()
        self.finish()
        with self.assertRaises(ProtectedError), transaction.atomic():
            Viagem.objects.filter(pk=self.trip.pk).delete()
        self.client.force_login(self.admin)
        response = self.client.post(reverse('viagem_delete', args=[self.trip.pk]), follow=True)
        self.assertContains(response, 'não pode ser excluído')
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, 1100)

    def test_pending_trip_vehicle_change_cannot_invalidate_registered_fuel(self):
        from django.core.exceptions import ValidationError
        from abastecimento.models import Abastecimento
        fuel = Abastecimento.objects.create(viagem=self.trip, veiculo=self.vehicle, litros=10, valor=100, data='2026-12-01', tipo_combustivel='Diesel')
        self.trip.veiculo = self.other_vehicle
        with self.assertRaises(ValidationError):
            self.trip.save()
        self.trip.refresh_from_db()
        fuel.refresh_from_db()
        self.assertEqual(fuel.veiculo_id, self.trip.veiculo_id)

    def test_audited_distance_adjustment_updates_later_completed_trip_readings(self):
        from django.urls import reverse
        from viagem.models import HistoricoQuilometragemViagem
        self.start()
        self.finish()
        first = self.trip
        self.trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='B', destino='C',
            valor_frete=0, rota_cache=self.route,
        )
        self.start()
        self.finish()
        self.client.force_login(self.admin)
        response = self.client.post(reverse('viagem_ajustar_quilometragem', args=[first.pk]), {
            'distancia_km': '150.00', 'motivo': 'Correção autorizada da distância da rota',
        })
        self.assertEqual(response.status_code, 302)
        first.refresh_from_db()
        self.trip.refresh_from_db()
        self.assertEqual(first.km_saida, 1000)
        self.assertEqual(first.km_chegada, 1150)
        self.assertEqual(self.trip.km_saida, 1150)
        self.assertEqual(self.trip.km_chegada, 1250)
        self.assertEqual(self.vehicle.quilometragem_atual_estimada, 1250)
        self.assertEqual(self.vehicle.quilometragem_rodada_sistema, 250)
        audit = HistoricoQuilometragemViagem.objects.get(viagem=first)
        self.assertEqual(audit.responsavel_id, self.admin.pk)
        self.assertEqual(audit.distancia_anterior, 100)
        self.assertEqual(audit.distancia_nova, 150)
        self.assertTrue(audit.motivo)
        self.assertIsNotNone(audit.criada_em)
        self.assertEqual(HistoricoQuilometragemViagem.objects.get(viagem=self.trip).tipo, HistoricoQuilometragemViagem.REPROCESSAMENTO)

    def test_mileage_corrections_wait_until_active_trip_ends(self):
        from django.urls import reverse
        from veiculo.models import HistoricoQuilometragem
        from viagem.models import HistoricoQuilometragemViagem
        self.start()
        self.finish()
        first = self.trip
        self.trip = Viagem.objects.create(
            usuario=self.driver, veiculo=self.vehicle, origem='B', destino='C',
            valor_frete=0, rota_cache=self.route,
        )
        self.start()
        self.client.force_login(self.admin)
        response = self.client.post(reverse('viagem_ajustar_quilometragem', args=[first.pk]), {
            'distancia_km': '150.00', 'motivo': 'Revisão da distância da rota',
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form_ajuste_quilometragem'].errors)
        response = self.client.post(reverse('veiculo_corrigir_quilometragem', args=[self.vehicle.pk]), {
            'quilometragem_atual': '1500', 'motivo': 'Conferência do hodômetro',
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['quilometragem_form'].errors)
        self.assertFalse(HistoricoQuilometragem.objects.filter(veiculo=self.vehicle).exists())
        self.assertFalse(HistoricoQuilometragemViagem.objects.filter(viagem=first).exists())
        first.refresh_from_db()
        self.assertEqual(first.distancia, 100)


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
        from viagem.models import sign_city_selection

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
        from viagem.models import sign_city_selection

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


@override_settings(OPENROUTESERVICE_API_KEY='', ROUTE_PROVIDER='valhalla')
class KeylessRouteTests(TestCase):
    def response(self, body):
        from io import BytesIO
        return BytesIO(json.dumps(body).encode('utf-8'))

    def test_local_city_search_needs_no_api_and_filters_state(self):
        from viagem.models import city_suggestions, sign_city_selection, resolve_city_selection
        with patch('viagem.models.urlopen', side_effect=AssertionError('A busca deve ser local')):
            cities = city_suggestions('guanambi ba')
            self.assertEqual(cities[0]['label'], 'Guanambi – BA')
            self.assertEqual(cities[0]['state'], 'BA')
            self.assertEqual(resolve_city_selection(sign_city_selection(cities[0]))['latitude'], cities[0]['latitude'])
            self.assertEqual(city_suggestions('Cidade totalmente inexistente XYZ'), [])

    def test_truck_route_requires_no_authentication_and_is_cached(self):
        from viagem.models import city_suggestions, calculate_route
        start = city_suggestions('Guanambi BA')[0]
        end = city_suggestions('Salvador BA')[0]
        result = {'code': 'Ok', 'routes': [{'distance': 700091.125, 'geometry': {
            'type': 'LineString', 'coordinates': [[start['longitude'], start['latitude']], [end['longitude'], end['latitude']]],
        }}]}
        with patch('viagem.models.urlopen', return_value=self.response(result)) as request:
            first = calculate_route(start['label'], end['label'], origin_location=start, destination_location=end)
            second = calculate_route(start['label'], end['label'], origin_location=start, destination_location=end)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(first.perfil, 'valhalla-truck')
        self.assertEqual(first.distancia_km, 700.091)
        sent = request.call_args.args[0]
        self.assertFalse(sent.has_header('Authorization'))
        self.assertEqual(sent.get_method(), 'POST')
        self.assertEqual(json.loads(sent.data)['costing'], 'truck')
        self.assertEqual(json.loads(sent.data)['shape_format'], 'geojson')

    def test_public_route_failure_does_not_invent_or_persist_distance(self):
        from viagem.models import RotaCache, RouteServiceUnavailable, calculate_route, city_suggestions
        start, end = city_suggestions('Guanambi BA')[0], city_suggestions('Salvador BA')[0]
        with patch('viagem.models.urlopen', return_value=self.response({'code': 'NoRoute', 'routes': []})):
            with self.assertRaises(RouteServiceUnavailable):
                calculate_route(start['label'], end['label'], origin_location=start, destination_location=end)
        self.assertFalse(RotaCache.objects.exists())

    def test_admin_can_preview_and_save_trip_with_local_cities_without_api_key(self):
        from django.contrib.auth.models import User
        from django.urls import reverse
        from viagem.models import city_suggestions
        admin = User.objects.create_superuser(username='keyless-admin')
        self.client.force_login(admin)
        start_response = self.client.get(reverse('viagem_city_suggestions'), {'q': 'Guanambi BA'})
        end_response = self.client.get(reverse('viagem_city_suggestions'), {'q': 'Salvador BA'})
        self.assertEqual(start_response.status_code, 200)
        start = start_response.json()['suggestions'][0]
        end = end_response.json()['suggestions'][0]
        driver = Usuario.objects.create(username='keyless-driver', numero=99)
        driver.veiculo = Veiculo.objects.create(placa='KEYLESS', modelo='Teste', marca='Teste', ano=2025, quilometragem_inicial=0, capacidade_carga=30000)
        driver.save()
        payload = {'origem': start['label'], 'destino': end['label'], 'origem_localizacao': start['token'], 'destino_localizacao': end['token']}
        result = {'code': 'Ok', 'routes': [{'distance': 700000, 'geometry': {'type': 'LineString', 'coordinates': [[-42.77, -14.22], [-38.5, -12.97]]}}]}
        with patch('viagem.models.urlopen', return_value=self.response(result)) as request:
            preview = self.client.post(reverse('viagem_route_preview'), data=json.dumps(payload), content_type='application/json')
            self.assertEqual(preview.status_code, 200)
            self.assertEqual(preview.json()['distance_km'], 700)
            saved = self.client.post(reverse('viagem_create'), {**payload, 'usuario': driver.pk, 'valor_frete': '0', 'tipo': Viagem.IDA})
        self.assertEqual(saved.status_code, 302)
        self.assertTrue(Viagem.objects.get().rota_valida)
        self.assertEqual(request.call_count, 1)


@override_settings(OPENROUTESERVICE_API_KEY='test-key', ROUTE_PROVIDER='openrouteservice')
class RouteCacheServiceTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def response(self, body):
        from io import BytesIO
        return BytesIO(json.dumps(body).encode('utf-8'))

    def selected_cities(self):
        from viagem.models import sign_city_selection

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
        from viagem.models import PROFILE, _cache_key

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
        with patch('viagem.models.urlopen', side_effect=AssertionError('cache should avoid API')):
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
        from viagem.models import RouteServiceUnavailable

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
        with patch('viagem.models.urlopen', side_effect=AssertionError('cache should avoid API')):
            response = self.client.post(reverse('viagem_create'), data)

        trip = Viagem.objects.get()
        self.assertRedirects(response, f"{reverse('carga_create')}?viagem={trip.pk}")
        carga_form = self.client.get(response.url)
        self.assertEqual(carga_form.context['form'].initial['viagem'], trip.pk)
        self.assertContains(carga_form, 'Continuar sem carga')
        self.assertEqual(trip.rota_cache_id, route.pk)
        self.assertEqual(trip.distancia_prevista_km, 793.144)

    def test_city_geocoding_ignores_neighborhood_and_business_results(self):
        from urllib.parse import parse_qs, urlparse
        from viagem.models import _geocode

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
        with patch('viagem.models.urlopen', return_value=self.response(response)) as request:
            place = _geocode('Guanambi')

        query = parse_qs(urlparse(request.call_args.args[0].full_url).query)
        self.assertEqual(query.get('boundary.country'), ['BR'])
        self.assertEqual(query.get('layers'), ['locality,localadmin'])
        self.assertEqual((place['longitude'], place['latitude']), (-42.78, -14.22))

    def test_explicit_state_filters_city_results_and_merges_locality_duplicates(self):
        from urllib.parse import parse_qs, urlparse
        from viagem.models import _geocode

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
        with patch('viagem.models.urlopen', return_value=self.response(response)) as request:
            place = _geocode('Belo Horizonte - MG Brasil')

        query = parse_qs(urlparse(request.call_args.args[0].full_url).query)
        self.assertEqual(query['text'], ['belo horizonte'])
        self.assertEqual((place['longitude'], place['latitude']), (-43.94, -19.92))
        self.assertEqual(place['label'], 'Belo Horizonte – MG')

    def test_city_query_parser_only_treats_a_trailing_state_as_a_filter(self):
        from viagem.models import _parse_city_query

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
        with patch('viagem.models.urlopen', return_value=self.response({'features': [feature]})) as request:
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
        with patch('viagem.models.urlopen', return_value=self.response({'features': [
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
        from viagem.models import sign_city_selection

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
        with patch('viagem.models.urlopen', return_value=self.response(route)) as request:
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
        from viagem.models import calculate_route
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
        with patch('viagem.models.urlopen', side_effect=[self.response(geocode_a), self.response(geocode_b), self.response(route)]) as request:
            first = calculate_route('Guanambi', 'Belo Horizonte')
            second = calculate_route(' Guanambi ', 'Belo Horizonte')
        self.assertEqual(request.call_count, 3)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.distancia_km, 500)
        self.assertEqual(first.perfil, 'driving-hgv')

    def test_route_uses_selected_city_coordinates_without_geocoding_again(self):
        import json
        from viagem.models import calculate_route

        route = {'type': 'Feature', 'properties': {'summary': {'distance': 500000}},
                 'geometry': {'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]}}
        origin = {'label': 'Guanambi – BA, Brasil', 'latitude': -14.22, 'longitude': -42.78}
        destination = {'label': 'Belo Horizonte – MG, Brasil', 'latitude': -19.92, 'longitude': -43.94}
        with patch('viagem.models.urlopen', return_value=self.response(route)) as request:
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
        from viagem.models import calculate_route

        guanambi = {'label': 'Guanambi – BA', 'latitude': -14.22, 'longitude': -42.78}
        belo_horizonte = {'label': 'Belo Horizonte – MG', 'latitude': -19.92, 'longitude': -43.94}
        route = {'type': 'Feature', 'properties': {'summary': {'distance': 500000}},
                 'geometry': {'type': 'LineString', 'coordinates': [[-42.78, -14.22], [-43.94, -19.92]]}}
        with patch('viagem.models.urlopen', side_effect=[self.response(route), self.response(route)]) as request:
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
        with patch('viagem.models.urlopen', side_effect=response_error):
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
        from viagem.models import RouteServiceUnavailable, _api_get

        events = []
        url = 'https://api.heigit.org/pelias/v1/autocomplete?api_key=test-key&text=guanambi'
        ssl_error = ssl.SSLCertVerificationError('certificate verify failed')
        with patch('viagem.models.urlopen', side_effect=URLError(ssl_error)):
            with self.assertRaises(RouteServiceUnavailable):
                _api_get(url, stage='Geocodificação da origem', diagnostic=events.append)

        event = events[0]
        self.assertEqual(event['http_status'], None)
        self.assertIn('SSLCertVerificationError', event['exception_type'])
        self.assertIn('certificate verify failed', event['api_message'])
        self.assertNotIn('test-key', event['endpoint'])
        self.assertNotIn('test-key', event['api_message'])

    def test_geocoder_reports_missing_or_ambiguous_places_without_straight_line_fallback(self):
        from viagem.models import calculate_route, RouteNotFound, AmbiguousPlace
        missing = {'features': []}
        ambiguous = {'features': [
            {'type': 'Feature', 'properties': {'layer': 'locality', 'name': 'Santa Maria', 'region': 'Rio Grande do Sul', 'region_a': 'RS', 'country_a': 'BRA', 'label': 'Santa Maria, RS', 'confidence': 0.8}, 'geometry': {'type': 'Point', 'coordinates': [-53, -29]}},
            {'type': 'Feature', 'properties': {'layer': 'locality', 'name': 'Santa Maria', 'region': 'Distrito Federal', 'region_a': 'DF', 'country_a': 'BRA', 'label': 'Santa Maria, DF', 'confidence': 0.8}, 'geometry': {'type': 'Point', 'coordinates': [-47, -16]}},
        ]}
        with patch('viagem.models.urlopen', side_effect=[self.response(missing)]):
            with self.assertRaises(RouteNotFound):
                calculate_route('Lugar inexistente', 'Belo Horizonte')
        with patch('viagem.models.urlopen', side_effect=[self.response(ambiguous)]):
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


class TripConcurrentCompletionTests(TransactionTestCase):
    def test_simultaneous_and_repeated_completion_counts_distance_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from django.contrib.messages import get_messages
        from django.db import connections
        from django.urls import reverse

        vehicle = Veiculo.objects.create(
            placa='AUD1234', modelo='Teste', marca='Teste', ano=2024,
            quilometragem_inicial=500000, capacidade_carga=1000,
        )
        driver = Usuario.objects.create(username='concurrent-driver', numero=1, veiculo=vehicle)
        trip = Viagem.objects.create(
            usuario=driver, veiculo=vehicle, origem='A', destino='B',
            status=Viagem.EM_ANDAMENTO, data_saida=date(2026, 12, 1),
            km_saida=500000, km_chegada=500800, distancia=800,
        )
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(driver)
        url = reverse('viagem_concluir', args=[trip.pk])
        data = {'data_retorno': '2026-12-02'}
        barrier = Barrier(2)

        def concluir(client):
            try:
                barrier.wait(timeout=5)
                response = client.post(url, data)
                return response.status_code, [message.level_tag for message in get_messages(response.wsgi_request)]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            completions = list(pool.map(concluir, clients))
        self.assertEqual([status for status, _ in completions], [302, 302])
        self.assertEqual(sum('success' in levels for _, levels in completions), 1)
        self.assertTrue(any('info' in levels or 'warning' in levels for _, levels in completions))
        trip.refresh_from_db()
        self.assertEqual(trip.status, Viagem.CONCLUIDA)
        completed_at = trip.concluida_em
        self.assertEqual(clients[0].post(url, data).status_code, 302)
        trip.refresh_from_db()
        self.assertEqual(trip.concluida_em, completed_at)
        self.assertEqual(vehicle.quilometragem_rodada_sistema, 800)
        self.assertEqual(vehicle.quilometragem_atual_estimada, 500800)


class LegacyFreightMigrationTests(TransactionTestCase):
    def test_forward_and_rollback_preserve_trip_values_and_related_freight(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        initial = ('viagem', '0011_alter_viagem_status_alter_viagem_usuario_and_more')
        latest = ('viagem', '0012_viagem_frete_legado')

        def migrate(target):
            executor = MigrationExecutor(connection)
            targets = [leaf for leaf in executor.loader.graph.leaf_nodes() if leaf[0] != 'viagem']
            targets.append(target)
            return executor.migrate(targets).apps

        self.addCleanup(migrate, latest)
        old_apps = migrate(initial)
        old_trip = old_apps.get_model('viagem', 'Viagem')
        driver = old_apps.get_model('usuario', 'Usuario').objects.create(
            username='legacy-migration-driver', numero=1,
        )
        vehicle = old_apps.get_model('veiculo', 'Veiculo').objects.create(
            placa='LEG001', modelo='Teste', marca='Teste', ano=2024,
            quilometragem_inicial=0, capacidade_carga=1000,
        )
        legacy = old_trip.objects.create(
            usuario_id=driver.pk, veiculo_id=vehicle.pk, origem='A', destino='B',
            valor_frete=123.45, valor_resultado=67.89,
        )
        load = old_apps.get_model('carga', 'Carga').objects.create(
            viagem_id=legacy.pk, descricao='Carga histórica', peso=100, valor=300,
            frete=Decimal('42.75'), observacao='Teste',
        )

        current_apps = migrate(latest)
        current_trip = current_apps.get_model('viagem', 'Viagem')
        migrated = current_trip.objects.get(pk=legacy.pk)
        self.assertTrue(migrated.frete_legado)
        self.assertEqual((migrated.valor_frete, migrated.valor_resultado), (123.45, 67.89))

        new = Viagem.objects.create(
            usuario_id=driver.pk, veiculo_id=vehicle.pk, origem='B', destino='C',
        )
        self.assertFalse(new.frete_legado)
        self.assertEqual((new.valor_frete, new.valor_resultado), (0, 0))

        reverted_apps = migrate(initial)
        reverted_trips = reverted_apps.get_model('viagem', 'Viagem')
        legacy_after_rollback = reverted_trips.objects.get(pk=legacy.pk)
        new_after_rollback = reverted_trips.objects.get(pk=new.pk)
        self.assertEqual((legacy_after_rollback.valor_frete, legacy_after_rollback.valor_resultado), (123.45, 67.89))
        self.assertEqual((new_after_rollback.valor_frete, new_after_rollback.valor_resultado), (0, 0))
        reverted_load = reverted_apps.get_model('carga', 'Carga').objects.get(pk=load.pk)
        self.assertEqual((reverted_load.viagem_id, reverted_load.frete), (legacy.pk, Decimal('42.75')))
