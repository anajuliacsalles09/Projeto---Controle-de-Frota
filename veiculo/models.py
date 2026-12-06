
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models, transaction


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
    quilometragem_base_atual = models.DecimalField(
        'Referência de quilometragem atual (km)', max_digits=18, decimal_places=2,
        null=True, blank=True,
    )
    quilometragem_base_em = models.DateTimeField(null=True, blank=True)
    quilometragem_acumulada_base = models.DecimalField(
        'Quilometragem histórica acumulada (km)', max_digits=18, decimal_places=2,
        default=0,
    )
    quilometragem_acumulada_desde = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=50, blank=True, default='Parado')
    capacidade_carga = models.FloatField()

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError

        if self.capacidade_carga < 0:
            raise ValidationError('A capacidade do veículo não pode ser negativa.')
        update_fields = kwargs.get('update_fields')
        quilometragem_inicial_pode_mudar = update_fields is None or 'quilometragem_inicial' in update_fields
        capacidade_pode_mudar = update_fields is None or 'capacidade_carga' in update_fields
        with transaction.atomic():
            if self.pk and quilometragem_inicial_pode_mudar:
                inicial_anterior = Veiculo.objects.filter(pk=self.pk).values_list(
                    'quilometragem_inicial', flat=True,
                ).first()
                if inicial_anterior is not None and float(inicial_anterior) != float(self.quilometragem_inicial):
                    raise ValidationError(
                        'A quilometragem inicial é a leitura de entrada na frota e não pode ser alterada. '
                        'Use a correção administrativa baseada no hodômetro real.'
                    )
            if self._state.adding:
                from django.utils import timezone
                agora = timezone.now()
                if self.quilometragem_base_atual is None:
                    self.quilometragem_base_atual = Decimal(str(self.quilometragem_inicial))
                if self.quilometragem_base_em is None:
                    self.quilometragem_base_em = agora
                if self.quilometragem_acumulada_desde is None:
                    self.quilometragem_acumulada_desde = agora
            capacidade_alterada = False
            if self.pk and capacidade_pode_mudar:
                anterior = Veiculo.objects.filter(pk=self.pk).values_list('capacidade_carga', flat=True).first()
                capacidade_alterada = anterior is not None and float(anterior) != float(self.capacidade_carga)
            if capacidade_alterada:
                from viagem.models import Viagem
                list(Viagem.objects.select_for_update().filter(veiculo_id=self.pk).order_by('pk'))
                from carga.capacidade import validar_capacidade_veiculo
                validar_capacidade_veiculo(self, self.capacidade_carga)
            super().save(*args, **kwargs)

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

        trips = Viagem.objects.filter(
            veiculo_id=self.pk,
            status=Viagem.CONCLUIDA,
            concluida_em__isnull=False,
            distancia__gt=0,
        )
        if self.quilometragem_acumulada_desde:
            trips = trips.filter(concluida_em__gt=self.quilometragem_acumulada_desde)
        distances = trips.values_list('distancia', flat=True)
        base = self.quilometragem_acumulada_base or Decimal('0')
        return base + sum((Decimal(str(value)) for value in distances), Decimal('0'))

    @property
    def quilometragem_atual_estimada(self):
        baseline = self.quilometragem_base_atual
        if baseline is None:
            baseline = Decimal(str(self.quilometragem_inicial))
        cutoff = self.quilometragem_base_em
        latest_correction = self.quilometragem_historico.filter(
            tipo=HistoricoQuilometragem.CORRECAO,
            criada_em__gt=cutoff,
        ).first() if cutoff else None
        if latest_correction:
            baseline = latest_correction.valor_novo
            cutoff = latest_correction.criada_em
        from viagem.models import Viagem

        trips = Viagem.objects.filter(
            veiculo_id=self.pk,
            status=Viagem.CONCLUIDA,
            concluida_em__isnull=False,
        )
        if cutoff:
            trips = trips.filter(concluida_em__gt=cutoff)
        trips = trips.filter(distancia__gt=0)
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
