from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.signals import pre_save, post_save, post_delete
from django.dispatch import receiver
from controle_frota.valores import arredondar_moeda, somar_valores, valor_valido


class Despesa(models.Model):

    viagem = models.ForeignKey(
        'viagem.Viagem',
        on_delete=models.PROTECT,
        null=True, blank=True,
    )

    tipo = models.CharField(max_length=100)
    descricao = models.CharField(max_length=255)
    valor = models.FloatField()
    data = models.DateField()

    def clean(self):
        super().clean()
        self.validar_valor()

    def validar_valor(self):
        if self.valor is not None and not valor_valido(self.valor, aceita_zero=True):
            raise ValidationError({'valor': 'Informe um valor de despesa maior ou igual a zero.'})

    def save(self, *args, **kwargs):
        from viagem.models import validar_alteracao_vinculo_viagem
        self.validar_valor()
        if self.pk:
            anterior = Despesa.objects.filter(pk=self.pk).values_list('viagem_id', flat=True).first()
            validar_alteracao_vinculo_viagem(anterior, self.viagem_id)
        super().save(*args, **kwargs)

    @classmethod
    def calcular_total(cls, viagem=None):
        despesas = cls.objects.all()
        if viagem is not None:
            despesas = despesas.filter(viagem_id=viagem.pk) if viagem.pk is not None else despesas.none()
        return arredondar_moeda(somar_valores(despesas.values_list('valor', flat=True).iterator()))


@receiver(pre_save, sender=Despesa)
def guardar_viagem_anterior(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    instance._viagem_anterior = sender.objects.filter(pk=instance.pk).values_list('viagem_id', flat=True).first()


@receiver(post_save, sender=Despesa)
@receiver(post_delete, sender=Despesa)
def atualizar_resultado_viagens(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    from viagem.models import Viagem
    # Também atualiza a viagem antiga se a despesa mudar de viagem.
    ids = {instance.viagem_id, getattr(instance, '_viagem_anterior', None)}
    for viagem in Viagem.objects.filter(pk__in=ids):
        Viagem.objects.filter(pk=viagem.pk).update(valor_resultado=viagem.calcular_resultado())
