from django.db import transaction
from django.db.models.deletion import ProtectedError

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib import messages
from django.db.models import Sum
from controle_frota.valores import arredondar_moeda, somar_valores
from django.core.exceptions import PermissionDenied, ValidationError
from usuario.models import is_administrator
from viagem.models import Viagem

from .models import Abastecimento
from .forms import AbastecimentoForm


@login_required
@permission_required('abastecimento.view_abastecimento', raise_exception=True)
def abastecimento_list(request):
    objetos = Abastecimento.objects.all()
    if not is_administrator(request.user):
        objetos = objetos.filter(viagem__usuario_id=request.user.pk)

    quantidade_abastecimentos = objetos.count()

    total_litros = objetos.aggregate(
        total=Sum('litros')
    )['total'] or 0

    valor_total = arredondar_moeda(somar_valores(objetos.values_list('valor', flat=True).iterator()))

    return render(request, 'abastecimento/abastecimento_list.html', {
        'objetos': objetos,
        'quantidade_abastecimentos': quantidade_abastecimentos,
        'total_litros': total_litros,
        'valor_total': valor_total
    })


@login_required
@permission_required('abastecimento.add_abastecimento', raise_exception=True)
def abastecimento_create(request):
    administrador = is_administrator(request.user)
    viagem_ativa = None
    if not administrador:
        perfil = getattr(request.user, 'usuario', None)
        viagem_ativa = Viagem.objects.filter(
            usuario=perfil, veiculo_id=getattr(perfil, 'veiculo_id', None),
            status=Viagem.EM_ANDAMENTO,
        ).select_related('veiculo').first() if perfil else None
        if viagem_ativa is None:
            messages.error(request, 'O abastecimento só pode ser registrado durante uma viagem em andamento.')
            return redirect('abastecimento_list')
    if request.method == 'POST':
        form = AbastecimentoForm(request.POST, funcionario=None if administrador else request.user.usuario)

        if form.is_valid():
            objeto = form.save(commit=False)
            if not administrador:
                objeto.viagem = viagem_ativa
                objeto.veiculo = viagem_ativa.veiculo
            try:
                objeto.save()
            except ValidationError as error:
                form.add_error(None, ' '.join(error.messages))
            else:
                messages.success(request, 'Abastecimento cadastrado com sucesso!')
                return redirect('abastecimento_list')
        else:
            messages.error(request, 'Não foi possível cadastrar. Verifique os campos.')
    else:
        form = AbastecimentoForm(funcionario=None if administrador else request.user.usuario)

    return render(request, 'abastecimento/abastecimento_form.html', {
        'form': form
    })


@login_required
@permission_required('abastecimento.view_abastecimento', raise_exception=True)
def abastecimento_detail(request, pk):
    objetos = Abastecimento.objects.all()
    if not is_administrator(request.user):
        objetos = objetos.filter(viagem__usuario_id=request.user.pk)
    objeto = get_object_or_404(objetos, pk=pk)

    return render(request, 'abastecimento/abastecimento_detail.html', {
        'objeto': objeto
    })


@login_required
@permission_required('abastecimento.change_abastecimento', raise_exception=True)
def abastecimento_update(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    objeto = get_object_or_404(Abastecimento, pk=pk)

    if request.method == 'POST':
        form = AbastecimentoForm(request.POST, instance=objeto)

        if form.is_valid():
            try:
                form.save()
            except ValidationError as error:
                form.add_error(None, ' '.join(error.messages))
            else:
                messages.success(request, 'Abastecimento atualizado com sucesso!')
                return redirect('abastecimento_detail', pk=objeto.pk)
        else:
            messages.error(request, 'Não foi possível atualizar. Verifique os campos.')
    else:
        form = AbastecimentoForm(instance=objeto)

    return render(request, 'abastecimento/abastecimento_update.html', {
        'form': form,
        'objeto': objeto
    })


@login_required
@permission_required('abastecimento.delete_abastecimento', raise_exception=True)
def abastecimento_delete(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    objeto = get_object_or_404(Abastecimento, pk=pk)

    if request.method == 'POST':
        try:
            with transaction.atomic():
                objeto.delete()
        except ProtectedError:
            messages.error(request, 'Este registro possui vínculos ou histórico operacional e não pode ser excluído.')
            return redirect('abastecimento_detail', pk=objeto.pk)
        messages.success(request, 'Abastecimento excluído com sucesso!')
        return redirect('abastecimento_list')

    return render(request, 'abastecimento/abastecimento_delete.html', {
        'objeto': objeto
    })
