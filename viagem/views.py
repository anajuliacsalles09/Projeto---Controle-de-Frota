from django.db.models.deletion import ProtectedError

from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, OperationalError, connection, transaction
from usuario.models import is_administrator
from django.db.models import F, Q
from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP
import json
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED
from time import sleep

from .models import Viagem
from .forms import (
    ViagemForm, IniciarViagemForm, ConcluirViagemForm, RecalcularRotaForm,
    AjustarDistanciaViagemForm,
)
from .models import (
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


def preparar_acoes_viagens_funcionario(viagens, perfil):
    from manutencao.models import Manutencao
    viagens = list(viagens)
    veiculos = {viagem.veiculo_id for viagem in viagens}
    em_manutencao = set(Manutencao.objects.filter(
        veiculo_id__in=veiculos, status=Manutencao.ATIVA,
    ).values_list('veiculo_id', flat=True))
    ativas = list(Viagem.objects.filter(
        Q(usuario_id=getattr(perfil, 'pk', None)) | Q(veiculo_id__in=veiculos),
        status=Viagem.EM_ANDAMENTO,
    ).values('usuario_id', 'veiculo_id'))
    motorista_ocupado = any(viagem['usuario_id'] == getattr(perfil, 'pk', None) for viagem in ativas)
    veiculos_ocupados = {viagem['veiculo_id'] for viagem in ativas}
    for viagem in viagens:
        motivo = ''
        if viagem.status == Viagem.PENDENTE:
            if perfil is None or viagem.veiculo_id != perfil.veiculo_id:
                motivo = 'Esta viagem não utiliza o veículo atualmente associado ao seu cadastro.'
            elif viagem.veiculo_id in em_manutencao:
                motivo = 'Veículo indisponível: há uma manutenção ativa.'
            elif motorista_ocupado or viagem.veiculo_id in veiculos_ocupados:
                motivo = 'Conclua a viagem em andamento antes de iniciar outra.'
            elif not viagem.rota_valida:
                motivo = 'Aguardando uma rota rodoviária válida para iniciar.'
        viagem.bloqueio_inicio = motivo
    return viagens


@login_required
@permission_required('viagem.view_viagem', raise_exception=True)
def viagem_list(request):
    administrador = is_administrator(request.user)
    objetos = Viagem.objects.select_related('usuario', 'veiculo')
    if not administrador:
        objetos = objetos.filter(usuario_id=request.user.pk)

    quantidade_viagens = objetos.count()

    viagens_em_andamento = objetos.filter(
        status=Viagem.EM_ANDAMENTO,
    ).count()
    viagens_pendentes = objetos.filter(status=Viagem.PENDENTE).count()
    if not administrador:
        objetos = preparar_acoes_viagens_funcionario(
            objetos.select_related('veiculo', 'rota_cache'), getattr(request.user, 'usuario', None),
        )
    return render(request, 'viagem/viagem_list.html', {
        'objetos': objetos,
        'administrador': administrador,
        'quantidade_viagens': quantidade_viagens,
        'viagens_em_andamento': viagens_em_andamento,
        'viagens_pendentes': viagens_pendentes,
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
            try:
                objeto.save()
            except ValidationError as error:
                form.add_error('usuario', error)
                return render(request, 'viagem/viagem_form.html', {
                    'form': form,
                    'route_preview_url': reverse('viagem_route_preview'),
                    'tile_url': settings.OPENSTREETMAP_TILE_URL,
                })
            messages.success(request, 'Viagem cadastrada com sucesso!')
            if request.user.has_perm('carga.add_carga'):
                return redirect(f"{reverse('carga_create')}?viagem={objeto.pk}")
            return redirect('viagem_detail', pk=objeto.pk)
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
            })

    return render(request, 'viagem/viagem_form.html', {
        'form': form,
        'route_preview_url': reverse('viagem_route_preview'),
        'tile_url': settings.OPENSTREETMAP_TILE_URL,
    })


@login_required
@permission_required('viagem.view_viagem', raise_exception=True)
def viagem_detail(request, pk):
    administrador = is_administrator(request.user)
    objetos = Viagem.objects.select_related('usuario', 'veiculo', 'rota_cache')
    if not administrador:
        objetos = objetos.filter(usuario_id=request.user.pk)
    objeto = get_object_or_404(objetos, pk=pk)
    contexto = _contexto_detalhe_viagem(objeto, administrador)
    if not administrador:
        if objeto.status == Viagem.PENDENTE:
            preparar_acoes_viagens_funcionario([objeto], getattr(request.user, 'usuario', None))
            contexto['bloqueio_inicio'] = objeto.bloqueio_inicio
            contexto['form_iniciar'] = IniciarViagemForm()
            if contexto['bloqueio_inicio']:
                for field in contexto['form_iniciar'].fields.values():
                    field.disabled = True
        elif objeto.status == Viagem.EM_ANDAMENTO:
            contexto['form_concluir'] = ConcluirViagemForm(viagem=objeto)
    elif objeto.status == Viagem.CONCLUIDA:
        contexto['form_ajuste_quilometragem'] = AjustarDistanciaViagemForm(initial={
            'distancia_km': objeto.distancia,
        })
    return render(request, 'viagem/viagem_detail.html', contexto)


def _contexto_detalhe_viagem(objeto, administrador, form_rota=None):
    from .models import resumo_financeiro_viagem
    from despesa.models import Despesa
    financeiro = resumo_financeiro_viagem(objeto)
    objeto.total_despesas = financeiro['total_despesas']
    objeto.valor_resultado = financeiro['resultado_financeiro']
    contexto = {
        'objeto': objeto,
        'administrador': administrador,
        'veiculo_em_manutencao': objeto.veiculo.situacao_operacional == 'Em manutenção',
        'pode_editar_viagem': administrador and objeto.status == Viagem.PENDENTE,
        'pode_excluir_viagem': administrador and objeto.status == Viagem.PENDENTE and objeto.km_saida is None,
    }
    contexto['resumo_operacional'] = {
        campo: financeiro[campo] for campo in (
            'distancia_prevista_km', 'peso_total_kg', 'ocupacao_percentual', 'litros_abastecidos',
        )
    }
    relacionada = objeto.viagem_relacionada if objeto.viagem_relacionada_id else getattr(objeto, 'viagem_de_volta', None)
    contexto['tem_viagem_relacionada'] = relacionada is not None
    contexto['viagem_relacionada_visivel'] = (
        relacionada if relacionada and (administrador or relacionada.usuario_id == objeto.usuario_id) else None
    )
    contexto['despesas'] = Despesa.objects.filter(viagem=objeto).order_by('data', 'pk')
    from carga.models import Carga
    contexto['abastecimentos'] = objeto.abastecimentos.select_related('veiculo').order_by('data', 'pk')
    contexto['cargas'] = Carga.objects.filter(viagem=objeto).order_by('pk')
    from carga.models import resumo_capacidade_viagem
    contexto['capacidade'] = resumo_capacidade_viagem(objeto)
    if administrador:
        from .models import resumo_financeiro_ida_volta
        contexto['financeiro'] = financeiro
        contexto['consolidado_ida_volta'] = resumo_financeiro_ida_volta(objeto)
        contexto['form_rota'] = form_rota or RecalcularRotaForm(viagem=objeto)
        contexto['historico_quilometragem_viagem'] = objeto.historico_quilometragem.select_related('responsavel')
    contexto['rota_mapa'] = None
    if objeto.rota_cache_id:
        rota = objeto.rota_cache
        contexto['rota_mapa'] = {
            'tile_url': settings.OPENSTREETMAP_TILE_URL,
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
            try:
                objeto.save()
            except ValidationError as error:
                form.add_error('usuario', error)
                return render(request, 'viagem/viagem_form.html', {
                    'form': form,
                    'objeto': objeto,
                    'route_preview_url': reverse('viagem_route_preview'),
                    'tile_url': settings.OPENSTREETMAP_TILE_URL,
                })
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
        try:
            with transaction.atomic():
                objeto.delete()
        except ProtectedError:
            messages.error(request, 'Este registro possui vínculos ou histórico operacional e não pode ser excluído.')
            return redirect('viagem_detail', pk=objeto.pk)
        messages.success(request, 'Viagem excluída com sucesso!')
        return redirect('viagem_list')

    return render(request, 'viagem/viagem_confirm_delete.html', {
        'objeto': objeto
    })


@login_required
@permission_required('viagem.change_viagem', raise_exception=True)
def viagem_cancelar(request, pk):
    if not is_administrator(request.user) or request.method != 'POST':
        raise PermissionDenied
    from veiculo.models import Veiculo
    objeto = get_object_or_404(Viagem, pk=pk)
    with transaction.atomic():
        Veiculo.objects.select_for_update().get(pk=objeto.veiculo_id)
        objeto = Viagem.objects.select_for_update().get(pk=pk)
        if objeto.status == Viagem.CONCLUIDA:
            messages.error(request, 'Uma viagem concluída deve permanecer no histórico e não pode ser cancelada.')
        elif objeto.status == Viagem.CANCELADA:
            messages.info(request, 'Esta viagem já foi cancelada.')
        else:
            objeto.status = Viagem.CANCELADA
            objeto.save(update_fields=['status'])
            messages.success(request, 'Viagem cancelada. A distância não será contabilizada na quilometragem.')
    return redirect('viagem_detail', pk=pk)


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
    if viagem.veiculo_id != perfil.veiculo_id or request.method != 'POST':
        raise PermissionDenied

    form = IniciarViagemForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Informe uma data de saída válida.')
        return redirect('viagem_detail', pk=viagem.pk)

    from manutencao.models import Manutencao
    from veiculo.models import Veiculo
    try:
        with transaction.atomic():
            veiculo = Veiculo.objects.select_for_update().get(pk=viagem.veiculo_id)
            viagem = Viagem.objects.select_for_update().get(pk=viagem.pk)
            if viagem.status == Viagem.EM_ANDAMENTO:
                messages.info(request, 'Esta viagem já foi iniciada.')
                return redirect('viagem_detail', pk=viagem.pk)
            if viagem.status != Viagem.PENDENTE or viagem.veiculo_id != perfil.veiculo_id:
                raise PermissionDenied
            if Manutencao.objects.filter(veiculo=veiculo, status=Manutencao.ATIVA).exists():
                messages.error(request, 'Não é possível iniciar: o veículo está em manutenção.')
                return redirect('viagem_detail', pk=viagem.pk)
            if not viagem.rota_valida:
                messages.error(request, 'Não é possível iniciar: a viagem precisa de uma rota rodoviária válida.')
                return redirect('viagem_detail', pk=viagem.pk)

            distancia = Decimal(str(viagem.distancia_prevista_km)).quantize(
                Decimal('0.01'), rounding=ROUND_HALF_UP,
            )
            if distancia <= 0:
                messages.error(request, 'A rota não possui uma distância válida para iniciar a viagem.')
                return redirect('viagem_detail', pk=viagem.pk)
            saida = Decimal(str(veiculo.quilometragem_atual_estimada)).quantize(
                Decimal('0.01'), rounding=ROUND_HALF_UP,
            )
            viagem.data_saida = form.cleaned_data['data_saida']
            viagem.km_saida = saida
            viagem.distancia = float(distancia)
            viagem.km_chegada = saida + distancia
            viagem.status = Viagem.EM_ANDAMENTO
            viagem.save()
        messages.success(request, 'Viagem iniciada. A quilometragem de saída foi estimada pelo sistema.')
    except IntegrityError:
        messages.error(request, 'Você ou o veículo já possui uma viagem em andamento.')
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    return redirect('viagem_detail', pk=viagem.pk)


@login_required
def viagem_concluir(request, pk):
    perfil = getattr(request.user, 'usuario', None)
    if is_administrator(request.user) or perfil is None or request.method != 'POST':
        raise PermissionDenied

    for espera in (0.02, 0.05, 0.10, None):
        try:
            return _concluir_viagem(request, pk, perfil)
        except OperationalError as error:
            codigo = getattr(error.__cause__, 'sqlite_errorcode', None)
            if connection.vendor != 'sqlite' or codigo is None or (codigo & 0xFF) not in (SQLITE_BUSY, SQLITE_LOCKED):
                raise
            if espera is None:
                messages.warning(request, 'O banco está ocupado. Tente concluir a viagem novamente.')
                return redirect('viagem_detail', pk=pk)
            sleep(espera)


def _concluir_viagem(request, pk, perfil):
    viagens = Viagem.objects.filter(pk=pk, usuario=perfil)
    viagem = get_object_or_404(viagens)
    form = ConcluirViagemForm(request.POST, viagem=viagem)
    if not form.is_valid():
        contexto = _contexto_detalhe_viagem(viagem, False)
        contexto['form_concluir'] = form
        return render(request, 'viagem/viagem_detail.html', contexto)

    from veiculo.models import Veiculo
    with transaction.atomic():
        if connection.vendor == 'sqlite':
            # Adquire a reserva de escrita antes da primeira leitura na transação.
            viagens.filter(status=Viagem.EM_ANDAMENTO).update(status=F('status'))
        else:
            Veiculo.objects.select_for_update().get(pk=viagem.veiculo_id)
        viagem = get_object_or_404(viagens.select_for_update())
        if viagem.status == Viagem.CONCLUIDA:
            messages.info(request, 'Esta viagem já foi concluída; a quilometragem não foi contabilizada novamente.')
            return redirect('viagem_detail', pk=viagem.pk)
        if viagem.status != Viagem.EM_ANDAMENTO:
            raise PermissionDenied
        if viagem.km_saida is None or viagem.distancia <= 0:
            messages.error(request, 'Não é possível concluir sem uma distância válida registrada ao iniciar a viagem.')
            return redirect('viagem_detail', pk=viagem.pk)

        viagem.data_retorno = form.cleaned_data['data_retorno']
        viagem.km_chegada = (
            Decimal(str(viagem.km_saida)) + Decimal(str(viagem.distancia))
        ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        viagem.status = Viagem.CONCLUIDA
        viagem.concluida_em = timezone.now()
        viagem.save(update_fields=[
            'data_retorno', 'km_chegada', 'status', 'concluida_em',
        ])
    messages.success(request, 'Viagem concluída. A quilometragem estimada foi atualizada pela distância da rota.')
    return redirect('viagem_detail', pk=viagem.pk)


@login_required
def viagem_ajustar_quilometragem(request, pk):
    if not is_administrator(request.user) or request.method != 'POST':
        raise PermissionDenied
    viagem = get_object_or_404(Viagem, pk=pk, status=Viagem.CONCLUIDA)
    form = AjustarDistanciaViagemForm(request.POST)
    if form.is_valid():
        from veiculo.models import Veiculo
        from veiculo.models import reprocessar_leituras_apos_ajuste
        try:
            with transaction.atomic():
                veiculo = Veiculo.objects.select_for_update().get(pk=viagem.veiculo_id)
                viagem = Viagem.objects.select_for_update().get(pk=viagem.pk)
                reprocessar_leituras_apos_ajuste(
                    veiculo,
                    viagem,
                    nova_distancia=form.cleaned_data['distancia_km'],
                    motivo=form.cleaned_data['motivo'].strip(),
                    responsavel=request.user,
                )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'A distância e as leituras posteriores foram atualizadas e registradas no histórico.')
            return redirect('viagem_detail', pk=viagem.pk)

    contexto = _contexto_detalhe_viagem(viagem, True)
    contexto['form_ajuste_quilometragem'] = form
    return render(request, 'viagem/viagem_detail.html', contexto)
