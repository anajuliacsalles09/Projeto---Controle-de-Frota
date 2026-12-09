from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.signals import pre_save, post_save, post_delete
from django.dispatch import receiver
from controle_frota.valores import valor_valido


class Abastecimento(models.Model):

    veiculo = models.ForeignKey(
        'veiculo.Veiculo',
        on_delete=models.PROTECT
    )

    viagem = models.ForeignKey(
        'viagem.Viagem', on_delete=models.PROTECT,
        null=True, blank=True, related_name='abastecimentos',
    )

    litros = models.FloatField()
    valor = models.FloatField()
    data = models.DateField()
    tipo_combustivel = models.CharField(max_length=50)
    nome_posto = models.CharField(max_length=100, blank=True, default='', verbose_name='Nome do posto')

    @property
    def preco_por_litro(self):
        try:
            litros = Decimal(str(self.litros))
            valor = Decimal(str(self.valor))
            if not litros.is_finite() or litros <= 0 or not valor.is_finite() or valor <= 0:
                return None
            return (valor / litros).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError, TypeError):
            return None

    def validar_quantidade_e_valor(self):
        erros = {}
        if self.litros is not None and not valor_valido(self.litros, aceita_zero=False):
            erros['litros'] = 'Informe uma quantidade de combustível maior que zero.'
        if self.valor is not None and not valor_valido(self.valor, aceita_zero=False):
            erros['valor'] = 'Informe um valor de abastecimento maior que zero.'
        if erros:
            raise ValidationError(erros)

    def clean(self):
        super().clean()
        self.validar_quantidade_e_valor()
        if self.viagem_id and self.veiculo_id and self.viagem.veiculo_id != self.veiculo_id:
            raise ValidationError({'veiculo': 'O veículo deve corresponder ao veículo da viagem.'})

    def save(self, *args, **kwargs):
        from viagem.models import validar_alteracao_vinculo_viagem

        self.validar_quantidade_e_valor()
        if self.pk:
            anterior = Abastecimento.objects.filter(pk=self.pk).values('viagem_id', 'veiculo_id').first()
            if anterior:
                validar_alteracao_vinculo_viagem(anterior['viagem_id'], self.viagem_id)
                if anterior['veiculo_id'] != self.veiculo_id and anterior['viagem_id']:
                    from viagem.models import Viagem
                    if Viagem.objects.filter(pk=anterior['viagem_id']).exclude(status=Viagem.PENDENTE).exists():
                        raise ValidationError('Não é possível trocar o veículo de um abastecimento de viagem já iniciada.')

        if self.viagem_id and self.veiculo_id:
            from viagem.models import Viagem
            viagem_veiculo_id = Viagem.objects.filter(pk=self.viagem_id).values_list('veiculo_id', flat=True).first()
            if viagem_veiculo_id != self.veiculo_id:
                raise ValidationError({'veiculo': 'O veículo deve corresponder ao veículo da viagem.'})
        super().save(*args, **kwargs)


@receiver(pre_save, sender=Abastecimento)
def guardar_viagem_anterior(sender, instance, **kwargs):
    instance._viagem_anterior_id = sender.objects.filter(pk=instance.pk).values_list('viagem_id', flat=True).first()


def _atualizar_resultados_abastecimento(instance):
    from viagem.models import Viagem
    ids = {instance.viagem_id, getattr(instance, '_viagem_anterior_id', None)}
    for viagem in Viagem.objects.filter(pk__in=ids):
        viagem.save(update_fields=['valor_resultado'])


@receiver(post_save, sender=Abastecimento)
def atualizar_resultado_apos_abastecimento(sender, instance, **kwargs):
    _atualizar_resultados_abastecimento(instance)


@receiver(post_delete, sender=Abastecimento)
def atualizar_resultado_apos_exclusao_abastecimento(sender, instance, **kwargs):
    _atualizar_resultados_abastecimento(instance)
