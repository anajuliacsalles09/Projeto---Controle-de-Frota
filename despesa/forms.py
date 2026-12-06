
from django import forms

from controle_frota.forms import BrazilianFloatField, BrazilianNumberInput
from .models import Despesa


class DespesaForm(forms.ModelForm):
    valor = BrazilianFloatField(
        label='Valor (R$)',
        widget=BrazilianNumberInput(
            attrs={'class': 'form-control', 'placeholder': '0,00', 'step': '0.01', 'min': '0'},
            decimal_places=2,
        ),
    )
    class Meta:
        model = Despesa

        fields = [
            'viagem',
            'tipo',
            'descricao',
            'valor',
            'data',
        ]
        labels = {'valor': 'Valor (R$)'}
        help_texts = {'viagem': 'Deixe em branco para uma despesa geral da empresa.'}

        widgets = {
            'viagem': forms.Select(attrs={
                'class': 'form-control',
            }),

            'tipo': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ex.: Pedágio, alimentação, hospedagem...',
            }),

            'descricao': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Informe os detalhes da despesa',
            }),

            'valor': forms.NumberInput(attrs={
                'class': 'form-control',
                'placeholder': '0,00',
                'step': '0.01',
                'min': '0',
            }),

            'data': forms.DateInput(format='%Y-%m-%d', attrs={
                'class': 'form-control',
                'type': 'date',
            }),
        }
