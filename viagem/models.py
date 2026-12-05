
from django.db import models
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator


class Viagem(models.Model):

    PENDENTE = 'Pendente'
    EM_ANDAMENTO = 'Em andamento'
    CONCLUIDA = 'Concluída'
    IDA = 'IDA'
    VOLTA = 'VOLTA'
    TIPO_CHOICES = [(IDA, 'Ida'), (VOLTA, 'Volta')]
    STATUS_CHOICES = [(PENDENTE, 'Pendente'), (EM_ANDAMENTO, 'Em andamento'), (CONCLUIDA, 'Concluída')]

    usuario = models.ForeignKey(
        'usuario.Usuario',
        on_delete=models.CASCADE
    )

    veiculo = models.ForeignKey(
        'veiculo.Veiculo',
        on_delete=models.CASCADE
    )

    tipo = models.CharField(max_length=5, choices=TIPO_CHOICES, default=IDA)
    viagem_relacionada = models.OneToOneField(
        'self', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='viagem_de_volta', verbose_name='Viagem de ida relacionada',
    )

    rota_cache = models.ForeignKey(
        'viagem.RotaCache', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='viagens', verbose_name='Rota prevista',
    )

    origem = models.CharField(max_length=100)
    origem_latitude = models.FloatField(null=True, blank=True)
    origem_longitude = models.FloatField(null=True, blank=True)
    data_saida = models.DateField(null=True, blank=True)
    data_retorno = models.DateField(null=True, blank=True, verbose_name='Data de chegada')
    concluida_em = models.DateTimeField(null=True, blank=True, db_index=True)
    destino = models.CharField(max_length=100)
    destino_latitude = models.FloatField(null=True, blank=True)
    destino_longitude = models.FloatField(null=True, blank=True)
    distancia = models.FloatField(default=0)
    km_saida = models.DecimalField('Quilometragem de saída (km)', max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    km_chegada = models.DecimalField('Quilometragem de chegada (km)', max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    valor_frete = models.FloatField()
    valor_resultado = models.FloatField(default=0, editable=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDENTE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['usuario'], condition=models.Q(status='Em andamento'), name='viagem_funcionario_uma_em_andamento'),
            models.UniqueConstraint(fields=['veiculo'], condition=models.Q(status='Em andamento'), name='viagem_veiculo_uma_em_andamento'),
        ]

    def calcular_resultado(self):
        from despesa.models import Despesa
        total_despesas = Despesa.calcular_total(self) if self.pk else 0
        return round(self.valor_frete - total_despesas, 2)

    def clean(self):
        super().clean()
        if self.tipo == self.VOLTA:
            if self.viagem_relacionada_id is None:
                raise ValidationError({'viagem_relacionada': 'Selecione uma viagem de ida.'})
            ida = self.viagem_relacionada
            if ida.tipo != self.IDA:
                raise ValidationError({'viagem_relacionada': 'A viagem relacionada precisa ser do tipo Ida.'})
            if self.veiculo_id and ida.veiculo_id != self.veiculo_id:
                raise ValidationError({'viagem_relacionada': 'A viagem de ida precisa utilizar o mesmo veículo.'})
            if Viagem.objects.filter(viagem_relacionada_id=ida.pk).exclude(pk=self.pk).exists():
                raise ValidationError({'viagem_relacionada': 'Esta viagem de ida já possui uma viagem de volta.'})
        elif self.viagem_relacionada_id is not None:
            raise ValidationError({'viagem_relacionada': 'Somente uma viagem de volta pode se relacionar a uma ida.'})
        if self.status == self.CONCLUIDA and self.km_saida is not None and self.km_chegada is None:
            raise ValidationError({'km_chegada': 'Informe a quilometragem de chegada.'})
        if self.status == self.CONCLUIDA and self.km_chegada is not None and self.km_saida is None:
            raise ValidationError({'km_saida': 'Informe a quilometragem de saída.'})
        if self.km_saida is not None and self.km_chegada is not None:
            if self.km_chegada < self.km_saida:
                raise ValidationError({'km_chegada': 'A quilometragem de chegada deve ser maior ou igual à de saída.'})
            self.distancia = float(self.km_chegada - self.km_saida)

    def save(self, *args, **kwargs):
        self.valor_resultado = self.calcular_resultado()
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'valor_resultado'}
        if self.km_saida is not None and self.km_chegada is not None:
            self.distancia = float(self.km_chegada - self.km_saida)
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'distancia'}
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.origem} - {self.destino}'

    @property
    def distancia_prevista_km(self):
        return self.rota_cache.distancia_km if self.rota_cache_id else None


class RotaCache(models.Model):
    cache_key = models.CharField(max_length=64, unique=True)
    origem_consulta = models.CharField(max_length=255)
    destino_consulta = models.CharField(max_length=255)
    perfil = models.CharField(max_length=30, default='driving-hgv')
    origem_nome = models.CharField(max_length=255)
    destino_nome = models.CharField(max_length=255)
    origem_latitude = models.FloatField()
    origem_longitude = models.FloatField()
    destino_latitude = models.FloatField()
    destino_longitude = models.FloatField()
    distancia_km = models.FloatField()
    geometria = models.JSONField()
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-criada_em', '-pk']
