from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction

from controle_frota.forms import BrazilianDecimalField, BrazilianFloatField, BrazilianNumberInput
from .models import HistoricoQuilometragem, ObservacaoVeiculo, Veiculo
from usuario.models import Usuario


class VeiculoForm(forms.ModelForm):
    quilometragem_inicial = BrazilianFloatField(
        label='Quilometragem inicial (km)',
        min_value=0,
        widget=BrazilianNumberInput(attrs={'class': 'form-control', 'min': '0'}, decimal_places=2, trim=True),
    )
    funcionario = forms.ModelChoiceField(
        queryset=Usuario.objects.filter(tipo='FUNCIONARIO'),
        required=False,
        label='Funcionário responsável',
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    motivo_quilometragem_inicial = forms.CharField(
        required=False,
        label='Motivo da alteração da quilometragem inicial',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
    )
    capacidade_carga_t = BrazilianDecimalField(
        label='Capacidade de carga (t)',
        min_value=0,
        max_digits=15,
        decimal_places=4,
        widget=BrazilianNumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.0001'}, decimal_places=4, trim=True),
    )

    class Meta:
        model = Veiculo
        fields = [
            'funcionario',
            'placa',
            'modelo',
            'marca',
            'cor',
            'ano',
            'quilometragem_inicial',
            'capacidade_carga_t',
            'observacoes',
        ]
        labels = {'quilometragem_inicial': 'Quilometragem inicial (km)'}
        widgets = {
            'observacoes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._original_initial_mileage = (
            Decimal(str(self.instance.quilometragem_inicial))
            if self.instance.pk else None
        )
        if self.instance.pk:
            self.initial.setdefault(
                'capacidade_carga_t',
                Decimal(str(self.instance.capacidade_carga)) / Decimal('1000'),
            )
            try:
                self.fields['funcionario'].initial = self.instance.funcionario
            except Usuario.DoesNotExist:
                pass

    def clean(self):
        cleaned_data = super().clean()
        funcionario = cleaned_data.get('funcionario')
        capacidade_t = cleaned_data.get('capacidade_carga_t')
        if (
            self.instance.pk and capacidade_t is not None
            and capacidade_t * Decimal('1000') != Decimal(str(self.instance.capacidade_carga))
        ):
            from carga.models import validar_capacidade_veiculo
            try:
                validar_capacidade_veiculo(
                    self.instance,
                    capacidade_t * Decimal('1000'),
                )
            except ValidationError as error:
                self.add_error('capacidade_carga_t', error)
        if self.instance.pk:
            current = Decimal(str(self.instance.quilometragem_inicial))
            submitted = cleaned_data.get('quilometragem_inicial')
            if submitted is not None and Decimal(str(submitted)) != current:
                if not cleaned_data.get('motivo_quilometragem_inicial', '').strip():
                    self.add_error(
                        'motivo_quilometragem_inicial',
                        'Informe o motivo da alteração da quilometragem inicial.',
                    )
            from viagem.models import Viagem
            if Viagem.objects.filter(veiculo=self.instance, status=Viagem.EM_ANDAMENTO).exists():
                try:
                    atual = self.instance.funcionario
                except Usuario.DoesNotExist:
                    atual = None
                if funcionario != atual:
                    raise forms.ValidationError(
                        'Não é possível alterar o responsável enquanto o veículo está em viagem.'
                    )
        if funcionario and funcionario.veiculo_id and funcionario.veiculo_id != getattr(self.instance, 'pk', None):
            from viagem.models import Viagem
            if Viagem.objects.filter(veiculo_id=funcionario.veiculo_id, status=Viagem.EM_ANDAMENTO).exists():
                raise forms.ValidationError(
                    'O veículo atual do funcionário está em uma viagem em andamento.'
                )
        return cleaned_data

    @transaction.atomic
    def save(self, commit=True, responsavel=None):
        is_update = bool(self.instance.pk)
        old_mileage = self._original_initial_mileage
        try:
            old_employee = self.instance.funcionario if is_update else None
        except Usuario.DoesNotExist:
            old_employee = None

        veiculo = super().save(commit=False)
        veiculo.capacidade_carga = float(
            self.cleaned_data['capacidade_carga_t'] * Decimal('1000')
        )
        if not commit:
            return veiculo
        initial_changed = bool(
            is_update and old_mileage != Decimal(str(veiculo.quilometragem_inicial))
        )
        if initial_changed and responsavel is None:
            raise ValidationError('A alteração da quilometragem inicial requer um responsável.')
        veiculo.save(_quilometragem_auditada=initial_changed)
        self.save_m2m()

        funcionario = self.cleaned_data['funcionario']
        if old_employee and old_employee != funcionario:
            old_employee.veiculo = None
            old_employee.save(update_fields=['veiculo'])
        if funcionario and funcionario.veiculo_id != veiculo.pk:
            funcionario.veiculo = veiculo
            funcionario.save(update_fields=['veiculo'])

        new_mileage = Decimal(str(veiculo.quilometragem_inicial))
        if is_update and old_mileage != new_mileage:
            if responsavel is None:
                raise ValueError('A alteração da quilometragem inicial requer um responsável.')
            HistoricoQuilometragem.objects.create(
                veiculo=veiculo,
                tipo=HistoricoQuilometragem.INICIAL,
                valor_anterior=old_mileage,
                valor_novo=new_mileage,
                responsavel=responsavel,
                motivo=self.cleaned_data['motivo_quilometragem_inicial'].strip(),
            )
        return veiculo


class ObservacaoVeiculoForm(forms.ModelForm):
    class Meta:
        model = ObservacaoVeiculo
        fields = ['texto']
        labels = {'texto': 'Observação'}
        widgets = {
            'texto': forms.Textarea(
                attrs={'class': 'form-control', 'rows': 4, 'maxlength': 1000}
            ),
        }


class CorrigirQuilometragemForm(forms.Form):
    quilometragem_atual = BrazilianDecimalField(
        label='Quilometragem atual corrigida (km)',
        min_value=0,
        max_digits=15,
        decimal_places=3,
        widget=BrazilianNumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.001'}, decimal_places=3),
    )
    motivo = forms.CharField(
        label='Motivo da correção',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )
