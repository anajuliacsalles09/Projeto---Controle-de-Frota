from dataclasses import dataclass
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.db import models, transaction
from django.core.validators import MinValueValidator
from django.db.models.signals import post_delete
from django.dispatch import receiver


class Carga(models.Model):

    viagem = models.ForeignKey(
        'viagem.Viagem',
        on_delete=models.PROTECT
    )

    descricao = models.CharField(max_length=255)
    peso = models.FloatField()
    valor = models.FloatField()
    frete = models.DecimalField(
        'Frete da carga (R$)', max_digits=14, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(Decimal('0'))],
    )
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
            if anterior:
                from viagem.models import validar_alteracao_vinculo_viagem
                validar_alteracao_vinculo_viagem(anterior['viagem_id'], self.viagem_id)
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
                from .models import validar_peso_carga
                validar_peso_carga(
                    viagem, self.peso,
                    excluir_carga_id=self.pk if anterior else None,
                )
            super().save(*args, **kwargs)
            viagem_ids = {self.viagem_id}
            if anterior:
                viagem_ids.add(anterior['viagem_id'])
            for viagem in Viagem.objects.filter(pk__in=viagem_ids):
                viagem.save(update_fields=['valor_resultado'])


@receiver(post_delete, sender=Carga)
def atualizar_resultado_apos_exclusao_carga(sender, instance, **kwargs):
    from viagem.models import Viagem
    for viagem in Viagem.objects.filter(pk=instance.viagem_id):
        viagem.save(update_fields=['valor_resultado'])


TONELADAS_EM_KG = Decimal('1000')


def _decimal(value):
    return Decimal(str(value or 0))


@dataclass(frozen=True)
class ResumoCapacidade:
    peso_total_kg: Decimal
    capacidade_kg: Decimal
    disponivel_kg: Decimal
    ocupacao_percentual: Decimal | None


def resumo_capacidade_viagem(viagem, *, capacidade_kg=None):
    total = Carga.objects.filter(viagem_id=viagem.pk).aggregate(total=Sum('peso'))['total'] or 0
    capacidade = capacidade_kg
    if capacidade is None:
        capacidade = viagem.veiculo.capacidade_carga
    total = _decimal(total)
    capacidade = _decimal(capacidade)
    percentual = (total * Decimal('100') / capacidade) if capacidade > 0 else None
    return ResumoCapacidade(
        peso_total_kg=total,
        capacidade_kg=capacidade,
        disponivel_kg=max(capacidade - total, Decimal('0')),
        ocupacao_percentual=percentual,
    )


def validar_peso_carga(viagem, peso_kg, *, excluir_carga_id=None):
    cargas = Carga.objects.filter(viagem_id=viagem.pk)
    if excluir_carga_id is not None:
        cargas = cargas.exclude(pk=excluir_carga_id)
    existente = cargas.aggregate(total=Sum('peso'))['total'] or 0
    peso_total = _decimal(existente) + _decimal(peso_kg)
    capacidade = _decimal(viagem.veiculo.capacidade_carga)
    if peso_total > capacidade:
        disponivel = max(capacidade - _decimal(existente), Decimal('0'))
        raise ValidationError(
            'Capacidade do veículo excedida: esta viagem ficaria com '
            f'{peso_total / TONELADAS_EM_KG:.4f} t de cargas, mas o veículo suporta '
            f'{capacidade / TONELADAS_EM_KG:.4f} t. Restam '
            f'{disponivel / TONELADAS_EM_KG:.4f} t para esta viagem.'
        )


def validar_capacidade_viagem(viagem, veiculo):
    total = Carga.objects.filter(viagem_id=viagem.pk).aggregate(total=Sum('peso'))['total'] or 0
    total = _decimal(total)
    capacidade = _decimal(veiculo.capacidade_carga)
    if total > capacidade:
        raise ValidationError(
            'Não é possível trocar o veículo: as cargas desta viagem totalizam '
            f'{total / TONELADAS_EM_KG:.4f} t e excedem a capacidade de '
            f'{capacidade / TONELADAS_EM_KG:.4f} t do veículo selecionado.'
        )


def validar_capacidade_veiculo(veiculo, capacidade_kg):
    from viagem.models import Viagem

    capacidade = _decimal(capacidade_kg)
    viagens = Viagem.objects.filter(veiculo_id=veiculo.pk).annotate(
        peso_total=Sum('carga__peso'),
    ).filter(peso_total__gt=capacidade)
    viagem_incompativel = viagens.order_by('pk').first()
    if viagem_incompativel:
        total = _decimal(viagem_incompativel.peso_total)
        raise ValidationError(
            'Não é possível reduzir a capacidade do veículo: a viagem '
            f'#{viagem_incompativel.pk:03d} possui cargas de '
            f'{total / TONELADAS_EM_KG:.4f} t; a nova capacidade seria '
            f'{capacidade / TONELADAS_EM_KG:.4f} t.'
        )
