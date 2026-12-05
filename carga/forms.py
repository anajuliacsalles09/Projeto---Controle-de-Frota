from decimal import Decimal

from django import forms

from controle_frota.forms import BrazilianDecimalField, BrazilianFloatField, BrazilianNumberInput
from .models import Carga


class CargaForm(forms.ModelForm):
    peso_t = BrazilianDecimalField(
        label='Peso (t)',
        min_value=0,
        max_digits=15,
        decimal_places=4,
        widget=BrazilianNumberInput(attrs={
            'class': 'form-control',
            'step': '0.0001',
            'min': '0',
            'placeholder': 'Peso em toneladas',
        }, decimal_places=4, trim=True),
    )
    valor = BrazilianFloatField(
        label='Valor da carga (R$)',
        widget=BrazilianNumberInput(
            attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': '0,00'},
            decimal_places=2,
        ),
    )

    class Meta:
        model = Carga
        fields = ['viagem', 'descricao', 'peso_t', 'valor', 'observacao']
        labels = {'valor': 'Valor da carga (R$)'}
        widgets = {
            'viagem': forms.Select(attrs={'class': 'form-control'}),
            'descricao': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Descrição da carga',
            }),
            'valor': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0',
                'placeholder': 'Valor da carga',
            }),
            'observacao': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Observações',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial.setdefault(
                'peso_t',
                Decimal(str(self.instance.peso)) / Decimal('1000'),
            )

    def save(self, commit=True):
        carga = super().save(commit=False)
        carga.peso = float(self.cleaned_data['peso_t'] * Decimal('1000'))
        if commit:
            carga.save()
            self.save_m2m()
        return carga
