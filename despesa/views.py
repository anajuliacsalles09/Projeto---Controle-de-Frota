from django.db import transaction
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib import messages

from .models import Despesa
from .forms import DespesaForm


@login_required
@permission_required('despesa.view_despesa', raise_exception=True)
def despesa_list(request):
    objetos = Despesa.objects.all()

    total_despesas = Despesa.calcular_total()

    quantidade_despesas = objetos.count()

    return render(request, 'despesa/despesa_list.html', {
        'objetos': objetos,
        'total_despesas': total_despesas,
        'quantidade_despesas': quantidade_despesas,
    })


@login_required
@permission_required('despesa.add_despesa', raise_exception=True)
def despesa_create(request):
    if request.method == 'POST':
        form = DespesaForm(request.POST)

        if form.is_valid():
            try:
                form.save()
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, 'Despesa cadastrada com sucesso!')
                return redirect('despesa_list')
        else:
            messages.error(request, 'Não foi possível cadastrar. Verifique os campos.')
    else:
        form = DespesaForm()

    return render(request, 'despesa/despesa_form.html', {
        'form': form
    })


@login_required
@permission_required('despesa.view_despesa', raise_exception=True)
def despesa_detail(request, pk):
    objeto = get_object_or_404(Despesa, pk=pk)

    return render(request, 'despesa/despesa_detail.html', {
        'objeto': objeto
    })


@login_required
@permission_required('despesa.change_despesa', raise_exception=True)
def despesa_update(request, pk):
    objeto = get_object_or_404(Despesa, pk=pk)

    if request.method == 'POST':
        form = DespesaForm(request.POST, instance=objeto)

        if form.is_valid():
            try:
                form.save()
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, 'Despesa atualizada com sucesso!')
                return redirect('despesa_detail', pk=objeto.pk)
        else:
            messages.error(request, 'Não foi possível atualizar. Verifique os campos.')
    else:
        form = DespesaForm(instance=objeto)

    return render(request, 'despesa/despesa_update.html', {
        'form': form,
        'objeto': objeto
    })


@login_required
@permission_required('despesa.delete_despesa', raise_exception=True)
def despesa_delete(request, pk):
    objeto = get_object_or_404(Despesa, pk=pk)

    if request.method == 'POST':
        try:
            with transaction.atomic():
                objeto.delete()
        except ProtectedError:
            messages.error(request, 'Este registro possui vínculos ou histórico operacional e não pode ser excluído.')
            return redirect('despesa_detail', pk=objeto.pk)
        messages.success(request, 'Despesa excluída com sucesso!')
        return redirect('despesa_list')

    return render(request, 'despesa/despesa_delete.html', {
        'objeto': objeto
    })
