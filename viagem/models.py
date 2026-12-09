import hashlib, json, math, re, unicodedata
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from django.conf import settings
from django.core.cache import cache
from django.core import signing
from django.db import IntegrityError, transaction, models
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Q
from controle_frota.valores import arredondar_moeda as _moeda, decimal_de_valor as _decimal, somar_valores
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db.models.signals import pre_delete
from django.dispatch import receiver


class Viagem(models.Model):

    PENDENTE = 'Pendente'
    EM_ANDAMENTO = 'Em andamento'
    CONCLUIDA = 'Concluída'
    CANCELADA = 'Cancelada'
    IDA = 'IDA'
    VOLTA = 'VOLTA'
    TIPO_CHOICES = [(IDA, 'Ida'), (VOLTA, 'Volta')]
    STATUS_CHOICES = [(PENDENTE, 'Pendente'), (EM_ANDAMENTO, 'Em andamento'), (CONCLUIDA, 'Concluída'), (CANCELADA, 'Cancelada')]

    usuario = models.ForeignKey(
        'usuario.Usuario',
        on_delete=models.PROTECT
    )

    veiculo = models.ForeignKey(
        'veiculo.Veiculo',
        on_delete=models.PROTECT
    )

    tipo = models.CharField(max_length=5, choices=TIPO_CHOICES, default=IDA)
    viagem_relacionada = models.OneToOneField(
        'self', null=True, blank=True, on_delete=models.PROTECT,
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
    valor_frete = models.FloatField(default=0)
    frete_legado = models.BooleanField(default=False, editable=False)
    valor_resultado = models.FloatField(default=0, editable=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDENTE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['usuario'], condition=models.Q(status='Em andamento'), name='viagem_funcionario_uma_em_andamento'),
            models.UniqueConstraint(fields=['veiculo'], condition=models.Q(status='Em andamento'), name='viagem_veiculo_uma_em_andamento'),
        ]

    def calcular_resultado(self):
        return resumo_financeiro_viagem(self)['resultado_financeiro']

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

    def save(self, *args, _quilometragem_auditada=False, **kwargs):
        update_fields = kwargs.get('update_fields')
        veiculo_pode_mudar = update_fields is None or bool({'veiculo', 'veiculo_id'} & set(update_fields))
        with transaction.atomic():
            anterior = None
            if self.pk:
                anterior = Viagem.objects.select_for_update().filter(pk=self.pk).values(
                    'status', 'usuario_id', 'veiculo_id', 'viagem_relacionada_id', 'distancia', 'km_saida', 'km_chegada', 'concluida_em',
                ).first()
            if anterior:
                vinculo_mudou = (
                    anterior['usuario_id'] != self.usuario_id
                    or anterior['veiculo_id'] != self.veiculo_id
                    or anterior['viagem_relacionada_id'] != self.viagem_relacionada_id
                )
                if vinculo_mudou and anterior['status'] != self.PENDENTE:
                    raise ValidationError('Não é possível alterar os vínculos de uma viagem já iniciada, concluída ou cancelada.')
                if anterior['status'] == self.CANCELADA and self.status != self.CANCELADA:
                    raise ValidationError('Uma viagem cancelada não pode ser reiniciada ou concluída.')
                if anterior['veiculo_id'] != self.veiculo_id:
                    if self.abastecimentos.exclude(veiculo_id=self.veiculo_id).exists():
                        raise ValidationError('O veículo não pode ser trocado: há abastecimentos vinculados ao veículo anterior.')
                    if Viagem.objects.filter(viagem_relacionada_id=self.pk).exclude(veiculo_id=self.veiculo_id).exists():
                        raise ValidationError('O veículo deve permanecer compatível com a viagem de volta relacionada.')
            if self.status == self.EM_ANDAMENTO and (not anterior or anterior['status'] != self.EM_ANDAMENTO):
                from veiculo.models import Veiculo
                from manutencao.models import Manutencao
                veiculo = Veiculo.objects.select_for_update().get(pk=self.veiculo_id)
                if Manutencao.objects.filter(veiculo=veiculo, status=Manutencao.ATIVA).exists():
                    raise ValidationError('Não é possível iniciar uma viagem com o veículo em manutenção.')
            if anterior and anterior['status'] == self.CONCLUIDA and not _quilometragem_auditada:
                alterou_quilometragem = (
                    anterior['distancia'] != self.distancia
                    or anterior['km_saida'] != self.km_saida
                    or anterior['km_chegada'] != self.km_chegada
                    or anterior['veiculo_id'] != self.veiculo_id
                    or anterior['status'] != self.status
                    or anterior['concluida_em'] != self.concluida_em
                )
                if alterou_quilometragem:
                    raise ValidationError('A quilometragem de uma viagem concluída só pode ser alterada pelo ajuste administrativo com justificativa.')
            if anterior and veiculo_pode_mudar and anterior['veiculo_id'] != self.veiculo_id:
                if anterior['veiculo_id'] is not None:
                    from carga.models import validar_capacidade_viagem
                    from veiculo.models import Veiculo
                    veiculo = Veiculo.objects.get(pk=self.veiculo_id)
                    validar_capacidade_viagem(self, veiculo)
            self.valor_resultado = self.calcular_resultado()
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'valor_resultado'}
            super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.origem} - {self.destino}'

    @property
    def distancia_prevista_km(self):
        return self.rota_cache.distancia_km if self.rota_cache_id else None

    @property
    def rota_valida(self):
        if not self.rota_cache_id:
            return False
        rota = self.rota_cache
        geometria = rota.geometria or {}
        coordenadas = geometria.get('coordinates') if geometria.get('type') == 'LineString' else None
        return (
            rota.distancia_km is not None and rota.distancia_km > 0
            and isinstance(coordenadas, list) and len(coordenadas) >= 2
        )


class HistoricoQuilometragemViagem(models.Model):
    AJUSTE = 'AJUSTE'
    REPROCESSAMENTO = 'REPROCESSAMENTO'
    TIPOS = [
        (AJUSTE, 'Ajuste administrativo da distância'),
        (REPROCESSAMENTO, 'Reprocessamento da sequência'),
    ]

    viagem = models.ForeignKey(
        Viagem, on_delete=models.CASCADE, related_name='historico_quilometragem',
    )
    tipo = models.CharField(max_length=20, choices=TIPOS)
    distancia_anterior = models.FloatField()
    distancia_nova = models.FloatField()
    km_saida_anterior = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    km_saida_nova = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    km_chegada_anterior = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    km_chegada_nova = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    motivo = models.TextField()
    responsavel = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='ajustes_quilometragem_viagem',
    )
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-criada_em', '-pk']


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


@receiver(pre_delete, sender=Viagem)
def preservar_historico_viagem(sender, instance, **kwargs):
    if instance.status != Viagem.PENDENTE or instance.km_saida is not None:
        raise models.ProtectedError('Viagens iniciadas, concluídas ou canceladas devem ser preservadas no histórico.', [instance])


def validar_alteracao_vinculo_viagem(viagem_anterior_id, viagem_nova_id):
    if viagem_anterior_id != viagem_nova_id and Viagem.objects.filter(
        pk__in=[viagem_anterior_id, viagem_nova_id],
    ).exclude(status=Viagem.PENDENTE).exists():
        raise ValidationError('Não é possível transferir registros de ou para uma viagem já iniciada, concluída ou cancelada.')


CENTAVO = Decimal('0.01')


def resumo_financeiro_ida_volta(viagem):
    if viagem.tipo == Viagem.VOLTA:
        ida_id = viagem.viagem_relacionada_id
    else:
        ida_id = viagem.pk
    if not ida_id:
        return None
    ida = Viagem.objects.filter(pk=ida_id, tipo=Viagem.IDA).first()
    volta = Viagem.objects.filter(viagem_relacionada_id=ida_id, tipo=Viagem.VOLTA).exclude(pk=ida_id).first()
    if ida is None or volta is None:
        return None

    trechos = [
        {'viagem': trecho, 'financeiro': resumo_financeiro_viagem(trecho)}
        for trecho in (ida, volta)
    ]
    totais = {
        campo: sum((trecho['financeiro'][campo] for trecho in trechos), Decimal('0'))
        for campo in (
            'receita_fretes', 'gastos_abastecimento', 'outras_despesas',
            'total_despesas', 'resultado_financeiro',
        )
    }
    return {
        'trechos': trechos,
        'totais': totais,
        'receita_parcial': any(trecho['financeiro']['receita_parcial'] for trecho in trechos),
    }


def resumo_financeiro_viagem(viagem):
    from abastecimento.models import Abastecimento
    from carga.models import Carga
    from despesa.models import Despesa

    fretes = list(Carga.objects.filter(viagem_id=viagem.pk).values_list('frete', flat=True))
    fretes_pendentes = fretes.count(None)
    usa_frete_legado = viagem.frete_legado and (not fretes or fretes_pendentes > 0)
    receita_parcial = fretes_pendentes > 0 and not usa_frete_legado
    receita = _moeda(viagem.valor_frete if usa_frete_legado else somar_valores(fretes))

    abastecimentos = (
        list(Abastecimento.objects.filter(viagem_id=viagem.pk).values_list('valor', 'litros'))
        if viagem.pk is not None else []
    )
    gastos_abastecimento = _moeda(somar_valores(valor for valor, _ in abastecimentos))
    litros = somar_valores(litros for _, litros in abastecimentos)
    outras_despesas = Despesa.calcular_total(viagem)
    total_despesas = _moeda(gastos_abastecimento + outras_despesas)
    resultado = _moeda(receita - total_despesas)
    margem = (resultado * Decimal('100') / receita).quantize(CENTAVO, rounding=ROUND_HALF_UP) if receita and not receita_parcial else None
    distancia = _decimal(viagem.distancia_prevista_km)
    custo_km = (total_despesas / distancia).quantize(CENTAVO, rounding=ROUND_HALF_UP) if distancia > 0 else None

    from carga.models import resumo_capacidade_viagem
    capacidade = resumo_capacidade_viagem(viagem)
    return {
        'receita_fretes': receita,
        'usa_frete_legado': usa_frete_legado,
        'fretes_pendentes': fretes_pendentes,
        'receita_parcial': receita_parcial,
        'gastos_abastecimento': gastos_abastecimento,
        'outras_despesas': outras_despesas,
        'total_despesas': total_despesas,
        'resultado_financeiro': resultado,
        'margem_financeira_percentual': margem,
        'custo_por_km_previsto': custo_km,
        'litros_abastecidos': litros,
        'peso_total_kg': capacidade.peso_total_kg,
        'capacidade_kg': capacidade.capacidade_kg,
        'capacidade_disponivel_kg': capacidade.disponivel_kg,
        'ocupacao_percentual': capacidade.ocupacao_percentual,
        'distancia_prevista_km': distancia if distancia > 0 else None,
    }


API_BASE = 'https://api.heigit.org'
PROFILE = 'driving-hgv'
TIMEOUT_SECONDS = 10
USER_AGENT = 'ControleFrota/1.0 (route lookup)'
CITY_CACHE_SECONDS = 6 * 60 * 60
CITY_TOKEN_MAX_AGE = 24 * 60 * 60
CITY_LAYERS = {'locality', 'localadmin'}

_BRAZIL_STATES = {
    'ac': 'Acre', 'al': 'Alagoas', 'ap': 'Amapá', 'am': 'Amazonas',
    'ba': 'Bahia', 'ce': 'Ceará', 'df': 'Distrito Federal',
    'es': 'Espírito Santo', 'go': 'Goiás', 'ma': 'Maranhão',
    'mt': 'Mato Grosso', 'ms': 'Mato Grosso do Sul', 'mg': 'Minas Gerais',
    'pa': 'Pará', 'pb': 'Paraíba', 'pr': 'Paraná', 'pe': 'Pernambuco',
    'pi': 'Piauí', 'rj': 'Rio de Janeiro', 'rn': 'Rio Grande do Norte',
    'rs': 'Rio Grande do Sul', 'ro': 'Rondônia', 'rr': 'Roraima',
    'sc': 'Santa Catarina', 'sp': 'São Paulo', 'se': 'Sergipe',
    'to': 'Tocantins',
}


class RouteServiceError(Exception):
    """Erro seguro para exibição quando o serviço de rotas falha."""


class RouteNotFound(RouteServiceError):
    pass


class AmbiguousPlace(RouteServiceError):
    pass


class RouteServiceUnavailable(RouteServiceError):
    pass


class InvalidCitySelection(ValueError):
    """Token de cidade ausente, adulterado ou expirado."""


def _normalize(value):
    decomposed = unicodedata.normalize('NFKD', ' '.join(value.split()))
    without_marks = ''.join(char for char in decomposed if not unicodedata.combining(char))
    return without_marks.casefold()


def _cache_key(origin, destination, profile, origin_location=None, destination_location=None):
    parts = [_normalize(origin), _normalize(destination), profile]
    for location in (origin_location, destination_location):
        if location:
            parts.extend((
                f"{float(location['latitude']):.6f}",
                f"{float(location['longitude']):.6f}",
            ))
    normalized = '\x1f'.join(parts)
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


def _state_code(properties):
    region_code = (properties.get('region_a') or '').strip().casefold()
    if region_code in _BRAZIL_STATES:
        return region_code.upper()
    region_name = _normalize(properties.get('region') or '')
    return next((code.upper() for code, name in _BRAZIL_STATES.items() if _normalize(name) == region_name), None)


def _parse_city_query(query):
    """Remove país/UF digitados ao final e retorna a cidade com a UF opcional."""
    normalized = _normalize(query)
    without_country = re.sub(r'(?:[\s,–—-]+)?(?:brasil|brazil)$', '', normalized).strip(' ,–—-')

    for code, name in _BRAZIL_STATES.items():
        state_name = _normalize(name)
        suffix = rf'(?:^|[\s,–—-]+){re.escape(state_name)}$'
        match = re.search(suffix, without_country)
        if match and match.start() > 0:
            return without_country[:match.start()].strip(' ,–—-'), code.upper()

    for code in _BRAZIL_STATES:
        suffix = rf'(?:^|[\s,–—-]+){re.escape(code)}$'
        match = re.search(suffix, without_country)
        if match and match.start() > 0:
            return without_country[:match.start()].strip(' ,–—-'), code.upper()

    return without_country, None


def _safe_endpoint(url):
    parts = urlsplit(url)
    safe_query = []
    secret_terms = ('key', 'token', 'secret', 'authorization', 'credential')
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        if any(term in name.casefold() for term in secret_terms):
            value = '[REDACTED]'
        safe_query.append((name, value))
    host = parts.hostname or ''
    if parts.port:
        host = f'{host}:{parts.port}'
    return urlunsplit((parts.scheme, host, parts.path, urlencode(safe_query), ''))


def _safe_message(message):
    message = str(message or '').strip()
    api_key = getattr(settings, 'OPENROUTESERVICE_API_KEY', '')
    if api_key:
        message = message.replace(api_key, '[REDACTED]')
    message = re.sub(
        r'(?i)(authorization\s*[:=]\s*)[^\s,;]+', r'\1[REDACTED]', message,
    )
    message = re.sub(
        r'(?i)((?:api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*)[^\s,;]+',
        r'\1[REDACTED]', message,
    )
    return message[:500] or 'A API não retornou uma mensagem de erro.'


def _api_error_message(response_body):
    try:
        payload = json.loads(response_body.decode('utf-8', errors='replace'))
    except (AttributeError, json.JSONDecodeError):
        payload = None
    if isinstance(payload, dict):
        error = payload.get('error')
        if isinstance(error, dict):
            message = error.get('message') or error.get('description') or error.get('details')
        elif error:
            message = error
        else:
            message = payload.get('message') or payload.get('detail')
        if message:
            return _safe_message(message)

    text = response_body.decode('utf-8', errors='replace') if response_body else ''
    text = re.sub(r'<[^>]*>', ' ', text)
    return _safe_message(' '.join(text.split()))


def _emit_diagnostic(diagnostic, *, stage, method, url, http_status=None,
                     api_message=None, exception_type=None):
    if diagnostic is not None:
        diagnostic({
            'stage': stage,
            'method': method,
            'endpoint': _safe_endpoint(url),
            'http_status': http_status,
            'api_message': _safe_message(api_message) if api_message else None,
            'exception_type': exception_type,
        })


def _api_request(url, *, method, payload=None, stage='API', diagnostic=None, authenticated=True):
    api_key = getattr(settings, 'OPENROUTESERVICE_API_KEY', '')
    if authenticated and not api_key:
        _emit_diagnostic(
            diagnostic, stage=stage, method=method, url=url,
            api_message='OPENROUTESERVICE_API_KEY não está disponível no processo Django.',
            exception_type='MissingAPIKey',
        )
        raise RouteServiceUnavailable('A chave OpenRouteService não está configurada no servidor.')

    headers = {
        'Accept': 'application/geo+json' if payload is not None else 'application/json',
        'User-Agent': USER_AGENT,
    }
    if authenticated:
        headers['Authorization'] = api_key
    else:
        headers['X-Client-Id'] = 'controle-frota-local-academic'
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    request = Request(url, data=body, headers=headers, method=method)
    status_code = None
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            status_code = getattr(response, 'status', None)
            if status_code is None and hasattr(response, 'getcode'):
                status_code = response.getcode()
            status_code = status_code or 200
            response_body = response.read()
    except HTTPError as error:
        response_body = error.read(8192)
        _emit_diagnostic(
            diagnostic, stage=stage, method=method, url=url,
            http_status=error.code, api_message=_api_error_message(response_body),
            exception_type=type(error).__name__,
        )
        raise RouteServiceUnavailable('O serviço de mapas está indisponível no momento.') from error
    except (URLError, TimeoutError, OSError, HTTPException) as error:
        reason = error.reason if isinstance(error, URLError) else error
        exception_type = type(error).__name__
        if reason is not error and reason is not None:
            exception_type += f' (reason: {type(reason).__name__})'
        _emit_diagnostic(
            diagnostic, stage=stage, method=method, url=url,
            api_message=_safe_message(reason), exception_type=exception_type,
        )
        raise RouteServiceUnavailable('O serviço de mapas está indisponível no momento.') from error

    try:
        result = json.loads(response_body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        _emit_diagnostic(
            diagnostic, stage=stage, method=method, url=url,
            http_status=status_code,
            api_message='A resposta recebida não contém JSON válido.',
            exception_type=type(error).__name__,
        )
        raise RouteServiceUnavailable('O serviço de mapas retornou uma resposta inválida.') from error

    _emit_diagnostic(
        diagnostic, stage=stage, method=method, url=url,
        http_status=status_code,
    )
    return result


def _api_get(url, *, stage='Geocodificação', diagnostic=None):
    return _api_request(url, method='GET', stage=stage, diagnostic=diagnostic)


def _api_post(url, payload, *, stage='Cálculo da rota', diagnostic=None):
    return _api_request(
        url, method='POST', payload=payload, stage=stage, diagnostic=diagnostic,
    )


def _city_from_feature(feature):
    if not isinstance(feature, dict):
        return None
    properties = feature.get('properties') or {}
    if not isinstance(properties, dict):
        return None
    if properties.get('layer') not in CITY_LAYERS:
        return None
    country_code = (properties.get('country_a') or '').strip().upper()
    if country_code and country_code not in {'BR', 'BRA'}:
        return None
    country_name = _normalize(properties.get('country') or '')
    if country_name and country_name not in {'brasil', 'brazil'}:
        return None

    state = _state_code(properties)
    if properties.get('layer') == 'locality':
        city = (properties.get('locality') or properties.get('name') or properties.get('localadmin') or '').strip()
    else:
        city = (properties.get('localadmin') or properties.get('locality') or properties.get('name') or '').strip()
    if not city or not state:
        return None
    geometry = feature.get('geometry') or {}
    if not isinstance(geometry, dict):
        return None
    coordinates = geometry.get('coordinates') or []
    if len(coordinates) < 2:
        return None
    try:
        longitude, latitude = float(coordinates[0]), float(coordinates[1])
        confidence = float(properties.get('confidence') or 0)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(confidence):
        confidence = 0
    # Reject malformed provider results outside Brazil even when country metadata is missing.
    if not (-74.5 <= longitude <= -34.0 and -34.0 <= latitude <= 6.0):
        return None
    return {
        'city': city,
        'state': state,
        'label': f'{city} – {state}',
        'longitude': longitude,
        'latitude': latitude,
        'confidence': confidence,
    }


def _geocode_url(city_query):
    params = urlencode({
        'text': city_query,
        'size': 10,
        'boundary.country': 'BR',
        'layers': 'locality,localadmin',
    })
    return f'{API_BASE}/pelias/v1/autocomplete?{params}'


def city_suggestions(query, *, diagnostic=None, stage='Geocodificação', use_cache=True):
    """Busca e cacheia municípios brasileiros, sem retornar ruas ou estabelecimentos."""
    query = ' '.join((query or '').split())[:100]
    if len(query) < 3:
        return []
    city_query, state_hint = _parse_city_query(query)
    if len(city_query) < 3:
        return []
    if settings.ROUTE_PROVIDER == 'valhalla':
        query_key = _normalize(city_query)
        candidates = [
            dict(city, confidence=1 if _normalize(city['city']) == query_key else 0)
            for city in _municipios_locais()
            if query_key in _normalize(city['city'])
            and (state_hint is None or city['state'] == state_hint)
        ]
        return sorted(candidates, key=lambda item: (
            _normalize(item['city']) != query_key,
            not _normalize(item['city']).startswith(query_key), item['label'],
        ))[:10]
    cache_value = '\x1f'.join((_normalize(city_query), state_hint or ''))
    key = 'viagem:cidades:' + hashlib.sha256(cache_value.encode('utf-8')).hexdigest()
    cached = cache.get(key) if use_cache else None
    if cached is not None:
        return cached

    result = _api_get(
        _geocode_url(city_query), stage=stage, diagnostic=diagnostic,
    )
    candidates_by_label = {}
    for feature in result.get('features') or []:
        candidate = _city_from_feature(feature)
        if not candidate:
            continue
        if state_hint and candidate['state'] != state_hint:
            continue
        label_key = _normalize(candidate['label'])
        current = candidates_by_label.get(label_key)
        if current is None or candidate['confidence'] > current['confidence']:
            candidates_by_label[label_key] = candidate

    query_key = _normalize(city_query)
    candidates = sorted(
        candidates_by_label.values(),
        key=lambda item: (_normalize(item['city']) != query_key, -item['confidence'], item['label']),
    )
    if use_cache:
        cache.set(key, candidates, CITY_CACHE_SECONDS)
    return candidates


@lru_cache(maxsize=1)
def _municipios_locais():
    try:
        with Path(__file__).with_name('municipios.json').open(encoding='utf-8') as arquivo:
            return json.load(arquivo)['municipios']
    except (OSError, ValueError, KeyError) as error:
        raise RouteServiceUnavailable('Não foi possível carregar a lista local de municípios.') from error


def city_match_is_exact(query, candidate):
    city_query, state_hint = _parse_city_query(query)
    return (
        _normalize(city_query) == _normalize(candidate['city'])
        and (state_hint is None or candidate['state'] == state_hint)
    )


def sign_city_selection(candidate):
    payload = {
        'city': candidate['city'],
        'state': candidate['state'],
        'label': candidate['label'],
        'latitude': candidate['latitude'],
        'longitude': candidate['longitude'],
        'country': 'BR',
    }
    return signing.dumps(payload, salt='viagem.city-selection', compress=True)


def sign_saved_city_selection(label, latitude, longitude):
    city, separator, state_and_country = (label or '').rpartition(' – ')
    state = state_and_country.split(',', 1)[0].strip().upper() if separator else ''
    if not city or state.casefold() not in _BRAZIL_STATES:
        return ''
    candidate = {
        'city': city.strip(),
        'state': state,
        'label': label,
        'latitude': latitude,
        'longitude': longitude,
    }
    token = sign_city_selection(candidate)
    try:
        resolve_city_selection(token)
    except InvalidCitySelection:
        return ''
    return token


def resolve_city_selection(token):
    try:
        payload = signing.loads(token, salt='viagem.city-selection', max_age=CITY_TOKEN_MAX_AGE)
        city = str(payload['city']).strip()
        state = str(payload['state']).strip().upper()
        latitude = float(payload['latitude'])
        longitude = float(payload['longitude'])
        label = str(payload['label']).strip()
    except (signing.BadSignature, signing.SignatureExpired, KeyError, TypeError, ValueError) as error:
        raise InvalidCitySelection('Selecione novamente uma cidade das sugestões exibidas.') from error

    expected_label = f'{city} – {state}'
    legacy_label = f'{expected_label}, Brasil'
    if (
        not city or state.casefold() not in _BRAZIL_STATES or payload.get('country') != 'BR'
        or label not in {expected_label, legacy_label}
        or not math.isfinite(latitude) or not math.isfinite(longitude)
        or not (-34.0 <= latitude <= 6.0 and -74.5 <= longitude <= -34.0)
    ):
        raise InvalidCitySelection('A localização selecionada é inválida. Escolha outra sugestão.')
    return {
        'city': city,
        'state': state,
        'label': label,
        'latitude': latitude,
        'longitude': longitude,
    }


def _select_geocode_candidate(place, candidates):
    if not candidates:
        raise RouteNotFound(f'Não foi possível localizar “{place}” como município brasileiro.')
    if len(candidates) > 1:
        raise AmbiguousPlace(f'“{place}” corresponde a mais de uma cidade. Selecione uma sugestão para continuar.')
    candidate = candidates[0]
    return {key: candidate[key] for key in ('label', 'longitude', 'latitude')}


def _geocode(place, *, diagnostic=None, stage='Geocodificação', use_cache=True):
    candidates = city_suggestions(
        place, diagnostic=diagnostic, stage=stage, use_cache=use_cache,
    )
    return _select_geocode_candidate(place, candidates)


def _directions_url(profile):
    return f'{API_BASE}/openrouteservice/v2/directions/{profile}/geojson'


def _coordinates_payload(start, end):
    return {
        'coordinates': [
            [start['longitude'], start['latitude']],
            [end['longitude'], end['latitude']],
        ],
    }


def _route_feature_and_distance(result, *, diagnostic=None, endpoint=None):
    feature = result if result.get('type') == 'Feature' else next(iter(result.get('features') or []), None)
    message = None
    if not feature or not feature.get('geometry'):
        message = 'A API respondeu, mas não retornou uma geometria de rota válida.'
    else:
        distance = feature.get('properties', {}).get('summary', {}).get('distance')
        try:
            distance = float(distance)
        except (TypeError, ValueError):
            distance = None
        if distance is None or not math.isfinite(distance) or distance <= 0:
            message = 'A API respondeu, mas não retornou uma distância de rota válida.'
    if message:
        _emit_diagnostic(
            diagnostic, stage='Validação da resposta de rotas', method='LOCAL',
            url=endpoint or _directions_url(PROFILE), http_status=200,
            api_message=message, exception_type='RouteResponseValidationError',
        )
        raise RouteServiceUnavailable('O serviço não retornou um percurso rodoviário válido.')
    return feature, distance


def diagnose_route(origin, destination, *, diagnostic, profile=PROFILE):
    """Faz chamadas reais sem cache nem gravação de RotaCache, para diagnóstico local."""
    locations = []
    for label, place in (('origem', origin), ('destino', destination)):
        try:
            candidates = city_suggestions(
                place, diagnostic=diagnostic,
                stage=f'Geocodificação da {label}', use_cache=False,
            )
            location = _select_geocode_candidate(place, candidates)
        except (RouteNotFound, AmbiguousPlace) as error:
            city_query, _state_hint = _parse_city_query(place)
            _emit_diagnostic(
                diagnostic, stage=f'Seleção do município de {label}', method='LOCAL',
                url=_geocode_url(city_query), http_status=200,
                api_message=str(error), exception_type=type(error).__name__,
            )
            raise
        locations.append(location)

    start, end = locations
    if settings.ROUTE_PROVIDER == 'valhalla':
        result = _rota_publica(start, end, diagnostic=diagnostic)
        _feature, distance_meters = _route_feature_and_distance(result, endpoint=settings.VALHALLA_URL + '/route')
        return {'origin': start, 'destination': end, 'profile': 'valhalla-truck', 'distance_km': round(distance_meters / 1000, 3)}
    endpoint = _directions_url(profile)
    route = _api_post(
        endpoint, _coordinates_payload(start, end),
        stage='Cálculo da rota', diagnostic=diagnostic,
    )
    _feature, distance_meters = _route_feature_and_distance(
        route, diagnostic=diagnostic, endpoint=endpoint,
    )
    return {
        'origin': start,
        'destination': end,
        'profile': profile,
        'distance_km': round(distance_meters / 1000, 3),
    }


_public_route_lock = Lock()
_last_public_route_request = 0


def _rota_publica(start, end, *, diagnostic=None):
    global _last_public_route_request
    payload = {
        'locations': [
            {'lat': start['latitude'], 'lon': start['longitude']},
            {'lat': end['latitude'], 'lon': end['longitude']},
        ],
        'costing': 'truck', 'format': 'osrm', 'shape_format': 'geojson',
        'units': 'kilometers', 'directions_type': 'none',
    }
    # O servidor público permite uso moderado; separe chamadas sem cache.
    with _public_route_lock:
        sleep(max(0, 1.1 - (monotonic() - _last_public_route_request)))
        _last_public_route_request = monotonic()
        result = _api_request(
            settings.VALHALLA_URL + '/route', method='POST', payload=payload,
            authenticated=False, diagnostic=diagnostic, stage='Cálculo da rota',
        )
    routes = result.get('routes') if isinstance(result, dict) else None
    if not isinstance(result, dict) or result.get('code') != 'Ok' or not routes:
        raise RouteServiceUnavailable('O serviço não encontrou uma rota rodoviária para as cidades selecionadas.')
    route = routes[0]
    geometry = route.get('geometry') or {}
    coordinates = geometry.get('coordinates')
    if geometry.get('type') != 'LineString' or not isinstance(coordinates, list) or len(coordinates) < 2:
        raise RouteServiceUnavailable('O serviço não retornou um percurso rodoviário válido.')
    return {'type': 'Feature', 'geometry': geometry, 'properties': {'summary': {'distance': route.get('distance')}}}


def calculate_route(
    origin, destination, profile=PROFILE,
    origin_location=None, destination_location=None,
):
    """Retorna uma rota persistida; só consulta serviços se ainda não estiver em cache."""
    origin, destination = origin.strip(), destination.strip()
    if not origin or not destination:
        raise RouteNotFound('Informe a origem e o destino para calcular a rota.')

    if settings.ROUTE_PROVIDER == 'valhalla':
        profile = 'valhalla-truck'
    key = _cache_key(origin, destination, profile, origin_location, destination_location)
    cached = RotaCache.objects.filter(cache_key=key).first()
    if cached:
        return cached

    start = origin_location or _geocode(origin)
    end = destination_location or _geocode(destination)
    endpoint = _directions_url(profile)
    if settings.ROUTE_PROVIDER == 'valhalla':
        endpoint = settings.VALHALLA_URL + '/route'
        result = _rota_publica(start, end)
    else:
        result = _api_post(endpoint, _coordinates_payload(start, end))
    feature, distance_meters = _route_feature_and_distance(result, endpoint=endpoint)

    values = {
        'origem_consulta': origin,
        'destino_consulta': destination,
        'perfil': profile,
        'origem_nome': start['label'],
        'destino_nome': end['label'],
        'origem_latitude': start['latitude'],
        'origem_longitude': start['longitude'],
        'destino_latitude': end['latitude'],
        'destino_longitude': end['longitude'],
        'distancia_km': round(float(distance_meters) / 1000, 3),
        'geometria': feature['geometry'],
    }
    try:
        with transaction.atomic():
            return RotaCache.objects.create(cache_key=key, **values)
    except IntegrityError:
        return RotaCache.objects.get(cache_key=key)
