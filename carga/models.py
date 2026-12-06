from django.db import models
from django.db import transaction


class Carga(models.Model):

    viagem = models.ForeignKey(
        'viagem.Viagem',
        on_delete=models.CASCADE
    )

    descricao = models.CharField(max_length=255)
    peso = models.FloatField()
    valor = models.FloatField()
    observacao = models.CharField(max_length=255)

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError
        from viagem.models import Viagem

        if self.peso < 0:
            raise ValidationError('O peso da carga não pode ser negativo.')
        update_fields = kwargs.get('update_fields')
        peso_ou_viagem_pode_mudar = update_fields is None or bool(
            {'peso', 'viagem', 'viagem_id'} & set(update_fields)
        )
        with transaction.atomic():
            anterior = None
            if self.pk:
                anterior = Carga.objects.filter(pk=self.pk).values('viagem_id', 'peso').first()
            mudou_capacidade = peso_ou_viagem_pode_mudar and (
                anterior is None
                or anterior['viagem_id'] != self.viagem_id
                or float(anterior['peso']) != float(self.peso)
            )
            if mudou_capacidade:
                ids_viagem = {self.viagem_id}
                if anterior:
                    ids_viagem.add(anterior['viagem_id'])
                list(Viagem.objects.select_for_update().filter(pk__in=ids_viagem).order_by('pk'))
                viagem = Viagem.objects.select_related('veiculo').get(pk=self.viagem_id)
                from .capacidade import validar_peso_carga
                validar_peso_carga(
                    viagem, self.peso,
                    excluir_carga_id=self.pk if anterior else None,
                )
            super().save(*args, **kwargs)
