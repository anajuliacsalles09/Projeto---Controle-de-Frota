
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class Veiculo(models.Model):
    placa = models.CharField(max_length=10)
    modelo = models.CharField(max_length=100)
    marca = models.CharField(max_length=100)
    cor = models.CharField(max_length=50, blank=True, default='')
    observacoes = models.TextField(blank=True, default='')
    ano = models.IntegerField()
    quilometragem_inicial = models.FloatField(
        'Quilometragem inicial (km)', validators=[MinValueValidator(0)],
    )
    status = models.CharField(max_length=50, blank=True, default='Parado')
    capacidade_carga = models.FloatField()

    @property
    def observacoes_historico(self):
        return self.historico_observacoes.select_related('usuario').order_by('-criada_em', '-pk')

    def __str__(self):
        return f'{self.modelo} - {self.placa}'

    @property
    def situacao_operacional(self):
        from manutencao.models import Manutencao
        from viagem.models import Viagem

        if Manutencao.objects.filter(veiculo=self, status=Manutencao.ATIVA).exists():
            return 'Em manutenção'
        if Viagem.objects.filter(veiculo=self, status=Viagem.EM_ANDAMENTO).exists():
            return 'Em viagem'
        return 'Parado'

    @property
    def quilometragem_rodada_sistema(self):
        from viagem.models import Viagem

        distances = Viagem.objects.filter(
            veiculo_id=self.pk,
            status=Viagem.CONCLUIDA,
            concluida_em__isnull=False,
        ).values_list('distancia', flat=True)
        return sum((Decimal(str(value)) for value in distances), Decimal('0'))

    @property
    def quilometragem_atual_estimada(self):
        latest_correction = self.quilometragem_historico.filter(
            tipo=HistoricoQuilometragem.CORRECAO,
        ).first()
        baseline = (
            latest_correction.valor_novo
            if latest_correction
            else Decimal(str(self.quilometragem_inicial))
        )
        from viagem.models import Viagem

        trips = Viagem.objects.filter(
            veiculo_id=self.pk,
            status=Viagem.CONCLUIDA,
            concluida_em__isnull=False,
        )
        if latest_correction:
            trips = trips.filter(concluida_em__gt=latest_correction.criada_em)
        distances = trips.values_list('distancia', flat=True)
        return baseline + sum((Decimal(str(value)) for value in distances), Decimal('0'))


class ObservacaoVeiculo(models.Model):
    veiculo = models.ForeignKey(Veiculo, on_delete=models.CASCADE, related_name='historico_observacoes')
    usuario = models.ForeignKey('usuario.Usuario', on_delete=models.CASCADE)
    texto = models.TextField(max_length=1000)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-criada_em', '-pk']


class HistoricoQuilometragem(models.Model):
    INICIAL = 'INICIAL'
    CORRECAO = 'CORRECAO'
    TIPOS = [(INICIAL, 'Alteração da quilometragem inicial'), (CORRECAO, 'Correção da quilometragem atual')]

    veiculo = models.ForeignKey(
        Veiculo, on_delete=models.CASCADE, related_name='quilometragem_historico',
    )
    tipo = models.CharField(max_length=10, choices=TIPOS)
    valor_anterior = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    valor_novo = models.DecimalField(max_digits=18, decimal_places=6)
    responsavel = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='correcoes_quilometragem',
    )
    criada_em = models.DateTimeField(auto_now_add=True)
    motivo = models.TextField()

    class Meta:
        ordering = ['-criada_em', '-pk']
