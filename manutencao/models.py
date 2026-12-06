from django.db import models, transaction
from django.core.exceptions import ValidationError


class Manutencao(models.Model):

    ATIVA = 'ATIVA'
    CONCLUIDA = 'CONCLUIDA'
    STATUS_CHOICES = [(ATIVA, 'Ativa'), (CONCLUIDA, 'Concluída')]

    veiculo = models.ForeignKey(
        'veiculo.Veiculo',
        on_delete=models.PROTECT
    )

    tipo = models.CharField(max_length=100)
    descricao = models.CharField(max_length=255)
    data = models.DateField()
    valor = models.FloatField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=ATIVA)

    def save(self, *args, **kwargs):
        from veiculo.models import Veiculo
        from viagem.models import Viagem
        with transaction.atomic():
            Veiculo.objects.select_for_update().get(pk=self.veiculo_id)
            if self.pk:
                anterior = Manutencao.objects.filter(pk=self.pk).values_list('veiculo_id', flat=True).first()
                if anterior != self.veiculo_id:
                    raise ValidationError('O veículo de uma manutenção registrada não pode ser trocado. Cadastre outra manutenção.')
            if self.status == self.ATIVA and Viagem.objects.filter(veiculo_id=self.veiculo_id, status=Viagem.EM_ANDAMENTO).exists():
                raise ValidationError('Não é possível ativar manutenção enquanto o veículo está em viagem.')
            super().save(*args, **kwargs)

    @classmethod
    def consultar_historico(cls, veiculo=None):
        historico = cls.objects.all()
        if veiculo is not None:
            historico = historico.filter(veiculo=veiculo)
        return historico.order_by('-data', '-pk')
