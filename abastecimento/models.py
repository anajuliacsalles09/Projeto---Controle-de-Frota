from django.db import models


class Abastecimento(models.Model):

    veiculo = models.ForeignKey(
        'veiculo.Veiculo',
        on_delete=models.CASCADE
    )

    viagem = models.ForeignKey(
        'viagem.Viagem', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='abastecimentos',
    )

    litros = models.FloatField()
    valor = models.FloatField()
    data = models.DateField()
    tipo_combustivel = models.CharField(max_length=50)
    nome_posto = models.CharField(max_length=100, blank=True, default='', verbose_name='Nome do posto')
