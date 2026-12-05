
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from usuario.permissions import is_administrator
from django.db.models import Sum
from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
import json

from .models import Viagem
from .forms import ViagemForm, IniciarViagemForm, ConcluirViagemForm, RecalcularRotaForm
from .routing import (
    calculate_route, city_suggestions, city_match_is_exact,
    sign_city_selection, sign_saved_city_selection, resolve_city_selection,
    InvalidCitySelection, RouteServiceError,
)


def _atualizar_rota(objeto):
    try:
        origem = _coordenada_salva(objeto, 'origem')
        destino = _coordenada_salva(objeto, 'destino')
        objeto.rota_cache = calculate_route(
            objeto.origem, objeto.destino,
            origin_location=origem, destination_location=destino,
        )
        objeto.save(update_fields=['rota_cache'])
        return None
    except RouteServiceError as error:
        return str(error)


def _coordenada_salva(viagem, prefixo):
    latitude = getattr(viagem, f'{prefixo}_latitude', None)
    longitude = getattr(viagem, f'{prefixo}_longitude', None)
    if latitude is None or longitude is None:
        return None
    return {
        'label': getattr(viagem, prefixo),
        'latitude': latitude,
        'longitude': longitude,
    }


def _cidade_selecionada(label, token):
    try:
        cidade = resolve_city_selection(token)
    except InvalidCitySelection as error:
        raise ValueError('Selecione uma cidade brasileira na lista de sugestões.') from error
    if ' '.join((label or '').split()).casefold() != ' '.join(cidade['label'].split()).casefold():
        raise ValueError('O texto precisa corresponder à cidade selecionada nas sugestões.')
    return cidade


def _route_preview_payload(route):
    return {
        'origin': {
            'name': route.origem_nome,
            'lat': route.origem_latitude,
            'lon': route.origem_longitude,
        },
        'destination': {
            'name': route.destino_nome,
            'lat': route.destino_latitude,
            'lon': route.destino_longitude,
        },
        'distance_km': route.distancia_km,
        'geometry': route.geometria,
    }


@login_required
def viagem_route_preview(request):
    if not is_administrator(request.user):
        raise PermissionDenied
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST para calcular a prévia da rota.'}, status=405)
    try:
        payload = json.loads(request.body.decode('utf-8'))
        origem = _cidade_selecionada(
            payload.get('origem'), payload.get('origem_localizacao'),
        )
        destino = _cidade_selecionada(
            payload.get('destino'), payload.get('destino_localizacao'),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, ValueError) as error:
        return JsonResponse({'error': str(error) or 'Selecione origem e destino.'}, status=400)

    try:
        route = calculate_route(
            origem['label'], destino['label'],
            origin_location=origem, destination_location=destino,
        )
    except RouteServiceError as error:
        return JsonResponse({'error': str(error)}, status=503)
    return JsonResponse(_route_preview_payload(route))


@login_required
def viagem_city_suggestions(request):
    if not is_administrator(request.user):
        raise PermissionDenied
    query = request.GET.get('q', '')
    if len(query.strip()) < 3:
        return JsonResponse({'suggestions': [], 'auto_select': False})
    try:
        candidates = city_suggestions(query)
    except RouteServiceError as error:
        return JsonResponse({'suggestions': [], 'auto_select': False, 'error': str(error)}, status=503)
    suggestions = [
        {'label': candidate['label'], 'token': sign_city_selection(candidate)}
        for candidate in candidates
    ]
    return JsonResponse({
        'suggestions': suggestions,
        'auto_select': len(candidates) == 1 and city_match_is_exact(query, candidates[0]),
    })


@login_required
@permission_required('viagem.view_viagem', raise_exception=True)
def viagem_list(request):
    objetos = Viagem.objects.all()
    if not is_administrator(request.user):
        objetos = objetos.filter(usuario_id=request.user.pk)

    quantidade_viagens = objetos.count()

    viagens_em_andamento = objetos.filter(
        status__iexact='Em andamento'
    ).count()

    total_fretes = objetos.aggregate(
        total=Sum('valor_frete')
    )['total'] or 0

    total_resultado = objetos.aggregate(
        total=Sum('valor_resultado')
    )['total'] or 0

    return render(request, 'viagem/viagem_list.html', {
        'objetos': objetos,
        'quantidade_viagens': quantidade_viagens,
        'viagens_em_andamento': viagens_em_andamento,
        'total_fretes': total_fretes,
        'total_resultado': total_resultado
    })


@login_required
@permission_required('viagem.add_viagem', raise_exception=True)
def viagem_create(request):
    if not is_administrator(request.user):
        raise PermissionDenied
    if request.method == 'POST':
        form = ViagemForm(request.POST)

        if form.is_valid():
            objeto = form.save(commit=False)
            try:
                objeto.rota_cache = calculate_route(
                    objeto.origem, objeto.destino,
                    origin_location=_coordenada_salva(objeto, 'origem'),
                    destination_location=_coordenada_salva(objeto, 'destino'),
                )
            except RouteServiceError as error:
                form.add_error(None, f'Não foi possível confirmar a rota. {error} Tente novamente.')
                return render(request, 'viagem/viagem_form.html', {
                    'form': form,
                    'route_preview_url': reverse('viagem_route_preview'),
                    'tile_url': settings.OPENSTREETMAP_TILE_URL,
                })
            objeto.save()
            messages.success(request, 'Viagem cadastrada com sucesso!')
            return redirect('viagem_list')
        else:
            messages.error(request, 'Não foi possível cadastrar. Verifique os campos.')
    else:
        form = ViagemForm()
        volta_de = request.GET.get('volta_de')
        if volta_de and volta_de.isdecimal():
            ida = get_object_or_404(Viagem, pk=volta_de, tipo=Viagem.IDA)
            form = ViagemForm(initial={
                'usuario': ida.usuario_id,
                'origem': ida.destino,
                'destino': ida.origem,
                'origem_localizacao': sign_saved_city_selection(
                    ida.destino, ida.destino_latitude, ida.destino_longitude,
                ) if ida.destino_latitude is not None and ida.destino_longitude is not None else '',
                'destino_localizacao': sign_saved_city_selection(
                    ida.origem, ida.origem_latitude, ida.origem_longitude,
                ) if ida.origem_latitude is not None and ida.origem_longitude is not None else '',
                'tipo': Viagem.VOLTA,
                'viagem_relacionada': ida.pk,
                'valor_frete': ida.valor_frete,
            })

    return render(request, 'viagem/viagem_form.html', {
        'form': form,
        'route_preview_url': reverse('viagem_route_preview'),
        'tile_url': settings.OPENSTREETMAP_TILE_URL,
    })


@login_required
@permission_required('viagem.view_viagem', raise_exception=True)
def viagem_detail(request, pk):
    objetos = Viagem.objects.all()
    if not is_administrator(request.user):
        objetos = objetos.filter(usuario_id=request.user.pk)
    objeto = get_object_or_404(objetos, pk=pk)
    contexto = _contexto_detalhe_viagem(objeto, is_administrator(request.user))
    if not is_administrator(request.user):
        if objeto.status == Viagem.PENDENTE:
            contexto['form_iniciar'] = IniciarViagemForm()
        elif objeto.status == Viagem.EM_ANDAMENTO:
            contexto['form_concluir'] = ConcluirViagemForm(viagem=objeto)
    return render(request, 'viagem/viagem_detail.html', contexto)


def _contexto_detalhe_viagem(objeto, administrador, form_rota=None):
    from despesa.models import Despesa
    objeto.total_despesas = Despesa.calcular_total(objeto)
    contexto = {'objeto': objeto}
    from carga.models import Carga
    contexto['abastecimentos'] = objeto.abastecimentos.select_related('veiculo').order_by('data', 'pk')
    if administrador:
        contexto['cargas'] = Carga.objects.filter(viagem=objeto)
        contexto['form_rota'] = form_rota or RecalcularRotaForm(viagem=objeto)
    contexto['rota_mapa'] = None
    if objeto.rota_cache_id:
        rota = objeto.rota_cache
        contexto['rota_mapa'] = {
            'geometry': rota.geometria,
            'origin': {'name': rota.origem_nome, 'lat': rota.origem_latitude, 'lon': rota.origem_longitude},
            'destination': {'name': rota.destino_nome, 'lat': rota.destino_latitude, 'lon': rota.destino_longitude},
            'distance_km': rota.distancia_km,
            'tile_url': settings.OPENSTREETMAP_TILE_URL,
        }
    return contexto


@login_required
@permission_required('viagem.change_viagem', raise_exception=True)
def viagem_update(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    objeto = get_object_or_404(Viagem, pk=pk)
    if objeto.status != Viagem.PENDENTE:
        raise PermissionDenied

    if request.method == 'POST':
        form = ViagemForm(request.POST, instance=objeto)

        if form.is_valid():
            objeto = form.save(commit=False)
            try:
                objeto.rota_cache = calculate_route(
                    objeto.origem, objeto.destino,
                    origin_location=_coordenada_salva(objeto, 'origem'),
                    destination_location=_coordenada_salva(objeto, 'destino'),
                )
            except RouteServiceError as error:
                form.add_error(None, f'Não foi possível confirmar a rota. {error} Tente novamente.')
                return render(request, 'viagem/viagem_form.html', {
                    'form': form,
                    'objeto': objeto,
                    'route_preview_url': reverse('viagem_route_preview'),
                    'tile_url': settings.OPENSTREETMAP_TILE_URL,
                })
            objeto.save()
            messages.success(request, 'Viagem atualizada com sucesso!')
            return redirect('viagem_detail', pk=objeto.pk)
        else:
            messages.error(request, 'Não foi possível atualizar. Verifique os campos.')
    else:
        form = ViagemForm(instance=objeto)

    return render(request, 'viagem/viagem_form.html', {
        'form': form,
        'objeto': objeto,
        'route_preview_url': reverse('viagem_route_preview'),
        'tile_url': settings.OPENSTREETMAP_TILE_URL,
    })


@login_required
@permission_required('viagem.delete_viagem', raise_exception=True)
def viagem_delete(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    objeto = get_object_or_404(Viagem, pk=pk)

    if request.method == 'POST':
        objeto.delete()
        messages.success(request, 'Viagem excluída com sucesso!')
        return redirect('viagem_list')

    return render(request, 'viagem/viagem_confirm_delete.html', {
        'objeto': objeto
    })


@login_required
def viagem_recalcular_rota(request, pk):
    if not is_administrator(request.user) or request.method != 'POST':
        raise PermissionDenied
    objeto = get_object_or_404(Viagem, pk=pk)
    form = RecalcularRotaForm(request.POST, viagem=objeto)
    if not form.is_valid():
        messages.error(request, 'Selecione a origem e o destino na lista de municípios brasileiros.')
        contexto = _contexto_detalhe_viagem(objeto, True, form_rota=form)
        return render(request, 'viagem/viagem_detail.html', contexto)
    try:
        selections = form.city_selections
        rota = calculate_route(
            selections['origem']['label'], selections['destino']['label'],
            origin_location=selections['origem'],
            destination_location=selections['destino'],
        )
    except RouteServiceError as error:
        messages.warning(request, str(error))
        contexto = _contexto_detalhe_viagem(objeto, True, form_rota=form)
        return render(request, 'viagem/viagem_detail.html', contexto)
    else:
        with transaction.atomic():
            form.save_locations()
            objeto.rota_cache = rota
            objeto.save(update_fields=['rota_cache'])
        messages.success(request, 'Rota rodoviária atualizada.')
    return redirect('viagem_detail', pk=objeto.pk)


@login_required
def viagem_iniciar(request, pk):
    perfil = getattr(request.user, 'usuario', None)
    if is_administrator(request.user) or perfil is None:
        raise PermissionDenied
    viagem = get_object_or_404(Viagem, pk=pk, usuario=perfil)
    if viagem.status != Viagem.PENDENTE or viagem.veiculo_id != perfil.veiculo_id:
        raise PermissionDenied
    if request.method != 'POST':
        raise PermissionDenied
    form = IniciarViagemForm(request.POST)
    if form.is_valid():
        from manutencao.models import Manutencao
        if Manutencao.objects.filter(veiculo=viagem.veiculo, status=Manutencao.ATIVA).exists():
            messages.error(request, 'Não é possível iniciar a viagem enquanto o veículo estiver em manutenção.')
            return redirect('viagem_detail', pk=viagem.pk)
        try:
            with transaction.atomic():
                viagem = Viagem.objects.select_for_update().get(pk=viagem.pk)
                if viagem.status != Viagem.PENDENTE or viagem.veiculo_id != perfil.veiculo_id:
                    raise PermissionDenied
                viagem.data_saida = form.cleaned_data['data_saida']
                viagem.km_saida = form.cleaned_data['km_saida']
                viagem.status = Viagem.EM_ANDAMENTO
                viagem.save()
            messages.success(request, 'Viagem iniciada.')
        except IntegrityError:
            messages.error(request, 'Você ou o veículo já possui uma viagem em andamento.')
    return redirect('viagem_detail', pk=viagem.pk)


@login_required
def viagem_concluir(request, pk):
    perfil = getattr(request.user, 'usuario', None)
    if is_administrator(request.user) or perfil is None:
        raise PermissionDenied
    viagem = get_object_or_404(Viagem, pk=pk, usuario=perfil)
    if viagem.status != Viagem.EM_ANDAMENTO or request.method != 'POST':
        raise PermissionDenied
    form = ConcluirViagemForm(request.POST, viagem=viagem)
    if form.is_valid():
        with transaction.atomic():
            viagem = Viagem.objects.select_for_update().get(pk=viagem.pk)
            if viagem.status != Viagem.EM_ANDAMENTO:
                raise PermissionDenied
            viagem.data_retorno = form.cleaned_data['data_retorno']
            viagem.km_chegada = form.cleaned_data['km_chegada']
            viagem.status = Viagem.CONCLUIDA
            viagem.concluida_em = timezone.now()
            viagem.save(update_fields=[
                'data_retorno', 'km_chegada', 'status', 'concluida_em', 'distancia',
            ])
        messages.success(request, 'Viagem concluída.')
        return redirect('viagem_detail', pk=viagem.pk)
    contexto = _contexto_detalhe_viagem(viagem, False)
    contexto['form_concluir'] = form
    return render(request, 'viagem/viagem_detail.html', contexto)
