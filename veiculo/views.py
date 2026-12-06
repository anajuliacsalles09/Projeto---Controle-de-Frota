from django.db.models.deletion import ProtectedError
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.views.decorators.http import require_POST
from usuario.models import is_administrator

from .models import HistoricoQuilometragem, ObservacaoVeiculo, Veiculo
from .forms import CorrigirQuilometragemForm, VeiculoForm, ObservacaoVeiculoForm


@login_required
@permission_required('veiculo.view_veiculo', raise_exception=True)
def veiculo_list(request):
    objetos = Veiculo.objects.all()
    if not is_administrator(request.user):
        try:
            objetos = objetos.filter(pk=request.user.usuario.veiculo_id)
        except Exception:
            objetos = objetos.none()

    return render(
        request,
        'veiculo/veiculo_list.html',
        {'objetos': objetos, 'quantidade_veiculos': objetos.count()}
    )


@login_required
@permission_required('veiculo.add_veiculo', raise_exception=True)
def veiculo_create(request):
    if not is_administrator(request.user):
        raise PermissionDenied
    if request.method == 'POST':
        form = VeiculoForm(request.POST)

        if form.is_valid():
            form.save()
            messages.success(request, 'Veículo cadastrado com sucesso!')
            return redirect('veiculo_list')
        else:
            messages.error(request, 'Não foi possível cadastrar. Verifique os campos.')

    else:
        form = VeiculoForm()

    return render(
        request,
        'veiculo/veiculo_form.html',
        {'form': form}
    )


@login_required
@permission_required('veiculo.view_veiculo', raise_exception=True)
def veiculo_detail(request, pk):
    objetos = Veiculo.objects.all()
    if not is_administrator(request.user):
        objetos = objetos.filter(pk=getattr(getattr(request.user, 'usuario', None), 'veiculo_id', None))
    objeto = get_object_or_404(objetos, pk=pk)

    administrador = is_administrator(request.user)
    return render(request, 'veiculo/veiculo_detail.html', {
        'objeto': objeto,
        'observacoes': objeto.observacoes_historico,
        'observacao_form': ObservacaoVeiculoForm(),
        'quilometragem_historico': objeto.quilometragem_historico.select_related('responsavel'),
        'quilometragem_form': (
            CorrigirQuilometragemForm(initial={
                'quilometragem_atual': objeto.quilometragem_atual_estimada,
            }) if administrador else None
        ),
    })


@login_required
@require_POST
def veiculo_corrigir_quilometragem(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    with transaction.atomic():
        objeto = get_object_or_404(Veiculo.objects.select_for_update(), pk=pk)
        form = CorrigirQuilometragemForm(request.POST)
        if form.is_valid():
            from viagem.models import Viagem
            anterior = objeto.quilometragem_atual_estimada
            novo = form.cleaned_data['quilometragem_atual']
            if Viagem.objects.filter(veiculo=objeto, status=Viagem.EM_ANDAMENTO).exists():
                form.add_error(None, 'Conclua ou cancele a viagem em andamento antes de corrigir a quilometragem deste veículo.')
            elif novo == anterior:
                form.add_error('quilometragem_atual', 'Informe um valor diferente da quilometragem atual estimada.')
            else:
                HistoricoQuilometragem.objects.create(
                    veiculo=objeto,
                    tipo=HistoricoQuilometragem.CORRECAO,
                    valor_anterior=anterior,
                    valor_novo=novo,
                    responsavel=request.user,
                    motivo=form.cleaned_data['motivo'].strip(),
                )
                messages.success(request, 'Quilometragem atual corrigida e registrada no histórico.')
                return redirect('veiculo_detail', pk=objeto.pk)
    return render(request, 'veiculo/veiculo_detail.html', {
        'objeto': objeto,
        'observacoes': objeto.observacoes_historico,
        'observacao_form': ObservacaoVeiculoForm(),
        'quilometragem_historico': objeto.quilometragem_historico.select_related('responsavel'),
        'quilometragem_form': form,
    })


@login_required
@require_POST
def veiculo_observacao_create(request, pk):
    objeto = get_object_or_404(Veiculo, pk=pk)
    if not is_administrator(request.user):
        perfil = getattr(request.user, 'usuario', None)
        if perfil is None or perfil.veiculo_id != objeto.pk:
            raise PermissionDenied
    form = ObservacaoVeiculoForm(request.POST)
    if form.is_valid():
        observacao = form.save(commit=False)
        observacao.veiculo = objeto
        perfil = getattr(request.user, 'usuario', None)
        if perfil is None:
            raise PermissionDenied
        observacao.usuario = perfil
        observacao.save()
        messages.success(request, 'Observação registrada no histórico do veículo.')
    else:
        messages.error(request, 'Não foi possível registrar a observação.')
    return redirect('veiculo_detail', pk=objeto.pk)


@login_required
@permission_required('veiculo.change_veiculo', raise_exception=True)
def veiculo_update(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    objeto = get_object_or_404(Veiculo, pk=pk)

    if request.method == 'POST':
        form = VeiculoForm(request.POST, instance=objeto)

        if form.is_valid():
            try:
                with transaction.atomic():
                    form.save(responsavel=request.user)
            except ValidationError as error:
                form.add_error('capacidade_carga_t', error)
            else:
                messages.success(request, 'Veículo atualizado com sucesso!')
                return redirect('veiculo_detail', pk=objeto.pk)
        else:
            messages.error(request, 'Não foi possível atualizar. Verifique os campos.')

    else:
        form = VeiculoForm(instance=objeto)

    return render(
        request,
        'veiculo/veiculo_update.html',
        {
            'form': form,
            'objeto': objeto
        }
    )


@login_required
@permission_required('veiculo.delete_veiculo', raise_exception=True)
def veiculo_delete(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    objeto = get_object_or_404(Veiculo, pk=pk)

    if request.method == 'POST':
        try:
            with transaction.atomic():
                objeto.delete()
        except ProtectedError:
            messages.error(request, 'Este registro possui vínculos ou histórico operacional e não pode ser excluído.')
            return redirect('veiculo_detail', pk=objeto.pk)
        messages.success(request, 'Veículo excluído com sucesso!')
        return redirect('veiculo_list')

    return render(
        request,
        'veiculo/veiculo_delete.html',
        {'objeto': objeto}
    )
