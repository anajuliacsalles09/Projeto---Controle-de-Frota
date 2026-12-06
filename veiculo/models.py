from decimal import Decimal, ROUND_HALF_UP
from django.core.exceptions import ValidationError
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

    def save(self, *args, _quilometragem_auditada=False, **kwargs):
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
                if (inicial_anterior is not None and float(inicial_anterior) != float(self.quilometragem_inicial)
                        and not _quilometragem_auditada):
                    raise ValidationError(
                        'A quilometragem inicial é a leitura de entrada na frota e não pode ser alterada. '
                        'Use a correção administrativa baseada no hodômetro real.'
                    )
            if self._state.adding:
                from django.utils import timezone
                agora = timezone.now()
                if self.quilometragem_base_atual is None:
                    self.quilometragem_base_atual = Decimal(str(self.quilometragem_inicial))
                if self.quilometragem_acumulada_desde is None:
                    self.quilometragem_acumulada_desde = agora
            capacidade_alterada = False
            if self.pk and capacidade_pode_mudar:
                anterior = Veiculo.objects.filter(pk=self.pk).values_list('capacidade_carga', flat=True).first()
                capacidade_alterada = anterior is not None and float(anterior) != float(self.capacidade_carga)
            if capacidade_alterada:
                from viagem.models import Viagem
                list(Viagem.objects.select_for_update().filter(veiculo_id=self.pk).order_by('pk'))
                from carga.models import validar_capacidade_veiculo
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
        correcoes = self.quilometragem_historico.filter(
            tipo=HistoricoQuilometragem.CORRECAO,
        )
        if self.quilometragem_base_em:
            correcoes = correcoes.filter(criada_em__gt=self.quilometragem_base_em)
        latest_correction = correcoes.first()
        if latest_correction:
            baseline = latest_correction.valor_novo
            cutoff = latest_correction.criada_em
        else:
            cutoff = self.quilometragem_base_em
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
    from viagem.models import HistoricoQuilometragemViagem, Viagem

    if Viagem.objects.filter(veiculo=veiculo, status=Viagem.EM_ANDAMENTO).exists():
        raise ValidationError('Conclua ou cancele a viagem em andamento antes de ajustar a quilometragem deste veículo.')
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
    viagens = Viagem.objects.select_for_update().filter(
        veiculo_id=veiculo.pk, status=Viagem.CONCLUIDA, concluida_em__isnull=False,
    )
    if veiculo_base_em:
        viagens = viagens.filter(concluida_em__gt=veiculo_base_em)
    viagens_base = list(viagens.order_by('concluida_em', 'pk'))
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
    if veiculo_base_em is None or viagem_ajustada.concluida_em > veiculo_base_em:
        viagens_apos_corte.append(viagem_ajustada)
    viagens_apos_corte.sort(key=lambda viagem: (viagem.concluida_em, viagem.pk))

    if veiculo.quilometragem_acumulada_desde and viagem_ajustada.concluida_em <= veiculo.quilometragem_acumulada_desde:
        veiculo.save(update_fields=['quilometragem_acumulada_base'])
    if veiculo_base_em and viagem_ajustada.concluida_em <= veiculo_base_em:
        veiculo.save(update_fields=['quilometragem_base_atual'])

    correcoes = HistoricoQuilometragem.objects.filter(
        veiculo=veiculo,
        tipo=HistoricoQuilometragem.CORRECAO,
    )
    if veiculo_base_em:
        correcoes = correcoes.filter(criada_em__gt=veiculo_base_em)
    correcoes = list(correcoes.order_by('criada_em', 'pk'))
    eventos = [(correcao.criada_em, 0, correcao.pk, 'correcao', correcao) for correcao in correcoes]
    eventos.extend(
        (viagem.concluida_em, 1, viagem.pk, 'viagem', viagem)
        for viagem in viagens_apos_corte
    )
    eventos.sort(key=lambda evento: (evento[0], evento[1], evento[2]))

    referencia = veiculo.quilometragem_base_atual
    atual = _km(veiculo.quilometragem_inicial if referencia is None else referencia)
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
