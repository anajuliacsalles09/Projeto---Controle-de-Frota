from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError


CENTESIMO = Decimal('0.01')


def _decimal(valor):
    return Decimal(str(valor or 0))


def _km(valor):
    return _decimal(valor).quantize(CENTESIMO, rounding=ROUND_HALF_UP)


def viagens_concluidas(veiculo, *, depois_de=None):
    from viagem.models import Viagem

    viagens = Viagem.objects.filter(
        veiculo_id=veiculo.pk,
        status=Viagem.CONCLUIDA,
        concluida_em__isnull=False,
        distancia__gt=0,
    )
    if depois_de is not None:
        viagens = viagens.filter(concluida_em__gt=depois_de)
    return viagens


def reprocessar_leituras_apos_ajuste(veiculo, viagem_ajustada, *, nova_distancia, motivo, responsavel):
    from viagem.models import HistoricoQuilometragem, HistoricoQuilometragemViagem, Viagem

    nova_distancia = _km(nova_distancia)
    if nova_distancia <= 0:
        raise ValidationError('A distância estimada da rota precisa ser maior que zero.')
    viagem_ajustada = Viagem.objects.select_for_update().get(pk=viagem_ajustada.pk)
    if viagem_ajustada.status != Viagem.CONCLUIDA or not viagem_ajustada.concluida_em:
        raise ValidationError('Somente uma viagem concluída pode receber ajuste de quilometragem.')
    distancia_anterior = _km(viagem_ajustada.distancia)
    if distancia_anterior == nova_distancia:
        raise ValidationError('A nova distância é igual à distância já registrada.')

    veiculo_base_em = veiculo.quilometragem_base_em
    viagens_base = list(
        Viagem.objects.select_for_update().filter(
            veiculo_id=veiculo.pk,
            status=Viagem.CONCLUIDA,
            concluida_em__isnull=False,
            concluida_em__gt=veiculo_base_em,
        ).order_by('concluida_em', 'pk')
    ) if veiculo_base_em else []
    anteriores = {
        viagem.pk: (viagem.distancia, viagem.km_saida, viagem.km_chegada)
        for viagem in viagens_base
    }
    anteriores.setdefault(
        viagem_ajustada.pk,
        (viagem_ajustada.distancia, viagem_ajustada.km_saida, viagem_ajustada.km_chegada),
    )

    delta = nova_distancia - distancia_anterior
    if veiculo.quilometragem_acumulada_desde and (
        viagem_ajustada.concluida_em <= veiculo.quilometragem_acumulada_desde
    ):
        veiculo.quilometragem_acumulada_base = (
            _decimal(veiculo.quilometragem_acumulada_base) + delta
        )

    if veiculo_base_em and viagem_ajustada.concluida_em <= veiculo_base_em:
        correcao_anterior_ao_corte = HistoricoQuilometragem.objects.filter(
            veiculo=veiculo,
            tipo=HistoricoQuilometragem.CORRECAO,
            criada_em__lt=veiculo_base_em,
        ).order_by('-criada_em', '-pk').first()
        if correcao_anterior_ao_corte is None or viagem_ajustada.concluida_em > correcao_anterior_ao_corte.criada_em:
            veiculo.quilometragem_base_atual = _decimal(veiculo.quilometragem_base_atual) + delta

    viagem_ajustada.distancia = float(nova_distancia)
    viagens_apos_corte = [viagem for viagem in viagens_base if viagem.pk != viagem_ajustada.pk]
    if veiculo_base_em and viagem_ajustada.concluida_em > veiculo_base_em:
        viagens_apos_corte.append(viagem_ajustada)
    viagens_apos_corte.sort(key=lambda viagem: (viagem.concluida_em, viagem.pk))

    if veiculo.quilometragem_acumulada_desde and viagem_ajustada.concluida_em <= veiculo.quilometragem_acumulada_desde:
        veiculo.save(update_fields=['quilometragem_acumulada_base'])
    if veiculo_base_em and viagem_ajustada.concluida_em <= veiculo_base_em:
        veiculo.save(update_fields=['quilometragem_base_atual'])

    correcoes = list(HistoricoQuilometragem.objects.filter(
        veiculo=veiculo,
        tipo=HistoricoQuilometragem.CORRECAO,
        criada_em__gt=veiculo_base_em,
    ).order_by('criada_em', 'pk')) if veiculo_base_em else []
    eventos = [(correcao.criada_em, 0, correcao.pk, 'correcao', correcao) for correcao in correcoes]
    eventos.extend(
        (viagem.concluida_em, 1, viagem.pk, 'viagem', viagem)
        for viagem in viagens_apos_corte
    )
    eventos.sort(key=lambda evento: (evento[0], evento[1], evento[2]))

    atual = _km(veiculo.quilometragem_base_atual or veiculo.quilometragem_inicial)
    alteradas = []
    for _, _, _, tipo, registro in eventos:
        if tipo == 'correcao':
            atual = _km(registro.valor_novo)
            continue
        inicio_novo = atual
        chegada_nova = _km(inicio_novo + _km(registro.distancia))
        anterior = anteriores.get(
            registro.pk,
            (registro.distancia, registro.km_saida, registro.km_chegada),
        )
        distancia_antiga, inicio_antigo, chegada_antiga = anterior
        viagem_distancia_nova = float(nova_distancia) if registro.pk == viagem_ajustada.pk else registro.distancia
        if (
            _km(distancia_antiga) != _km(viagem_distancia_nova)
            or inicio_antigo != inicio_novo
            or chegada_antiga != chegada_nova
        ):
            registro.distancia = viagem_distancia_nova
            registro.km_saida = inicio_novo
            registro.km_chegada = chegada_nova
            registro.save(
                update_fields=['distancia', 'km_saida', 'km_chegada'],
                _quilometragem_auditada=True,
            )
            alteradas.append((
                registro, distancia_antiga, viagem_distancia_nova,
                inicio_antigo, inicio_novo, chegada_antiga, chegada_nova,
            ))
        atual = chegada_nova

    if not any(registro.pk == viagem_ajustada.pk for registro, *_ in alteradas):
        viagem_ajustada.km_chegada = (
            _km(_decimal(viagem_ajustada.km_saida) + nova_distancia)
            if viagem_ajustada.km_saida is not None else None
        )
        viagem_ajustada.save(
            update_fields=['distancia', 'km_chegada'],
            _quilometragem_auditada=True,
        )
        alteradas.append((
            viagem_ajustada, distancia_anterior, float(nova_distancia),
            viagem_ajustada.km_saida, viagem_ajustada.km_saida,
            anteriores[viagem_ajustada.pk][2], viagem_ajustada.km_chegada,
        ))

    for registro, dist_antiga, dist_nova, saida_antiga, saida_nova, chegada_antiga, chegada_nova in alteradas:
        HistoricoQuilometragemViagem.objects.create(
            viagem=registro,
            tipo=(
                HistoricoQuilometragemViagem.AJUSTE
                if registro.pk == viagem_ajustada.pk
                else HistoricoQuilometragemViagem.REPROCESSAMENTO
            ),
            distancia_anterior=dist_antiga,
            distancia_nova=dist_nova,
            km_saida_anterior=saida_antiga,
            km_saida_nova=saida_nova,
            km_chegada_anterior=chegada_antiga,
            km_chegada_nova=chegada_nova,
            motivo=motivo,
            responsavel=responsavel,
        )

    return len(alteradas)
