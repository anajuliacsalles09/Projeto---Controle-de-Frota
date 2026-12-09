from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .models import Despesa


class DespesaValorTests(TestCase):
    def test_backend_rejects_negative_expenses_and_accepts_zero(self):
        self.client.force_login(User.objects.create_superuser(username='expense-validator'))
        dados = {'tipo': 'Pedágio', 'descricao': 'Teste', 'data': '2026-12-01'}
        cadastro = reverse('despesa_create')
        self.assertEqual(self.client.post(cadastro, {**dados, 'valor': '0,00'}).status_code, 302)
        despesa = Despesa.objects.get()
        edicao = reverse('despesa_update', args=[despesa.pk])
        for url in (cadastro, edicao):
            response = self.client.post(url, {**dados, 'valor': '-20,50'})
            self.assertFormError(response.context['form'], 'valor', 'Informe um valor de despesa maior ou igual a zero.')
        self.assertEqual(Despesa.objects.count(), 1)
        despesa.refresh_from_db()
        self.assertEqual(despesa.valor, 0)
        despesa.valor = -1
        with self.assertRaises(ValidationError):
            despesa.save()
