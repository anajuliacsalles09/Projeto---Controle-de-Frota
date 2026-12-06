from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Sum

from .models import Carga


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
