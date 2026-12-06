from django.db import transaction
from django.db.models.deletion import ProtectedError

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib import messages
from django.db.models import Sum
from django.core.exceptions import PermissionDenied, ValidationError

from .models import Carga
from .forms import CargaForm
from usuario.models import is_administrator


def _cargas_visiveis(request):
    if is_administrator(request.user):
        return Carga.objects.select_related('viagem', 'viagem__usuario')
    perfil = getattr(request.user, 'usuario', None)
    if perfil is None or perfil.tipo != 'FUNCIONARIO':
        raise PermissionDenied
    return Carga.objects.filter(viagem__usuario=perfil).select_related('viagem', 'viagem__usuario')


@login_required
def carga_list(request):
    objetos = _cargas_visiveis(request)

    quantidade_cargas = objetos.count()

    peso_total = objetos.aggregate(total=Sum('peso'))['total'] or 0

    administrador = is_administrator(request.user)
    valor_total = objetos.aggregate(total=Sum('valor'))['total'] or 0 if administrador else None

    return render(request, 'carga/carga_list.html', {
        'objetos': objetos,
        'quantidade_cargas': quantidade_cargas,
        'peso_total': peso_total,
        'valor_total': valor_total,
        'administrador': administrador,
    })


@login_required
def carga_create(request):
    if not is_administrator(request.user) or not request.user.has_perm('carga.add_carga'):
        raise PermissionDenied
    viagem_id = request.GET.get('viagem') or request.POST.get('viagem')
    viagem = None
    if viagem_id:
        from viagem.models import Viagem
        viagem = get_object_or_404(Viagem, pk=viagem_id)
    if request.method == 'POST':
        form = CargaForm(request.POST, viagem=viagem)

        if form.is_valid():
            try:
                form.save()
            except ValidationError as error:
                form.add_error('peso_t', error)
            else:
                messages.success(request, 'Carga cadastrada com sucesso!')
                if viagem is not None:
                    return redirect('viagem_detail', pk=viagem.pk)
                return redirect('carga_list')
        else:
            messages.error(request, 'Não foi possível cadastrar. Verifique os campos.')
    else:
        form = CargaForm(viagem=viagem)

    return render(request, 'carga/carga_form.html', {
        'form': form,
        'viagem': viagem,
    })


@login_required
def carga_detail(request, pk):
    objeto = get_object_or_404(_cargas_visiveis(request), pk=pk)

    return render(request, 'carga/carga_detail.html', {
        'objeto': objeto
    })


@login_required
@permission_required('carga.change_carga', raise_exception=True)
def carga_update(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    objeto = get_object_or_404(_cargas_visiveis(request), pk=pk)

    if request.method == 'POST':
        form = CargaForm(request.POST, instance=objeto)

        if form.is_valid():
            try:
                form.save()
            except ValidationError as error:
                form.add_error('peso_t', error)
            else:
                messages.success(request, 'Carga atualizada com sucesso!')
                return redirect('carga_detail', pk=objeto.pk)
        else:
            messages.error(request, 'Não foi possível atualizar. Verifique os campos.')
    else:
        form = CargaForm(instance=objeto)

    return render(request, 'carga/carga_update.html', {
        'form': form,
        'objeto': objeto
    })


@login_required
@permission_required('carga.delete_carga', raise_exception=True)
def carga_delete(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied
    objeto = get_object_or_404(_cargas_visiveis(request), pk=pk)

    if request.method == 'POST':
        try:
            with transaction.atomic():
                objeto.delete()
        except ProtectedError:
            messages.error(request, 'Este registro possui vínculos ou histórico operacional e não pode ser excluído.')
            return redirect('carga_detail', pk=objeto.pk)
        messages.success(request, 'Carga excluída com sucesso!')
        return redirect('carga_list')

    return render(request, 'carga/carga_delete.html', {
        'objeto': objeto
    })
