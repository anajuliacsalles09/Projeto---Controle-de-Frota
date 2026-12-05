from django import forms

from controle_frota.forms import BrazilianFloatField, BrazilianNumberInput
from .models import Manutencao


class ManutencaoForm(forms.ModelForm):
    valor = BrazilianFloatField(
        label='Valor (R$)',
        widget=BrazilianNumberInput(
            attrs={'class': 'form-control', 'step': '0.01', 'placeholder': '0,00'},
            decimal_places=2,
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['status'].required = False
        if not self.instance.pk:
            self.fields['status'].initial = Manutencao.ATIVA

    def clean_status(self):
        return self.cleaned_data.get('status') or Manutencao.ATIVA

    class Meta:
        model = Manutencao

        fields = [
            'veiculo',
            'tipo',
            'descricao',
            'data',
            'valor',
            'status',
        ]
        labels = {'valor': 'Valor (R$)'}

        widgets = {
            'veiculo': forms.Select(attrs={
                'class': 'form-control'
            }),

            'tipo': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Tipo de manutenção'
            }),

            'descricao': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Descrição da manutenção'
            }),

            'data': forms.DateInput(format='%Y-%m-%d', attrs={
                'class': 'form-control',
                'type': 'date'
            }),

            'valor': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'placeholder': 'Valor da manutenção'
            }),
            'status': forms.Select(attrs={'class': 'form-control'}),
        }
