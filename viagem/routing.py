"""Geocodificação e cache de rotas rodoviárias da frota."""

import hashlib
import json
import math
import re
import unicodedata
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.core import signing
from django.db import IntegrityError, transaction

from .models import RotaCache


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


def _api_request(url, *, method, payload=None, stage='API', diagnostic=None):
    api_key = getattr(settings, 'OPENROUTESERVICE_API_KEY', '')
    if not api_key:
        _emit_diagnostic(
            diagnostic, stage=stage, method=method, url=url,
            api_message='OPENROUTESERVICE_API_KEY não está disponível no processo Django.',
            exception_type='MissingAPIKey',
        )
        raise RouteServiceUnavailable('A chave OpenRouteService não está configurada no servidor.')

    headers = {
        'Authorization': api_key,
        'Accept': 'application/geo+json' if payload is not None else 'application/json',
        'User-Agent': USER_AGENT,
    }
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
        if distance is None or distance <= 0:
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


def calculate_route(
    origin, destination, profile=PROFILE,
    origin_location=None, destination_location=None,
):
    """Retorna uma rota persistida; só consulta serviços se ainda não estiver em cache."""
    origin, destination = origin.strip(), destination.strip()
    if not origin or not destination:
        raise RouteNotFound('Informe a origem e o destino para calcular a rota.')

    key = _cache_key(origin, destination, profile, origin_location, destination_location)
    cached = RotaCache.objects.filter(cache_key=key).first()
    if cached:
        return cached

    start = origin_location or _geocode(origin)
    end = destination_location or _geocode(destination)
    endpoint = _directions_url(profile)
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
