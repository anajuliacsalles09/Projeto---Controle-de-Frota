from django import forms
from controle_frota.forms import BrazilianFloatField, BrazilianNumberInput
from .models import Abastecimento


class AbastecimentoForm(forms.ModelForm):
    litros = BrazilianFloatField(
        label='Litros (L)',
        widget=BrazilianNumberInput(
            attrs={'class': 'form-control', 'step': '0.01', 'placeholder': '0,00'},
            decimal_places=2,
        ),
    )
    valor = BrazilianFloatField(
        label='Valor total (R$)',
        widget=BrazilianNumberInput(
            attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': '0,00'},
            decimal_places=2,
        ),
    )

    viagem_codigo = forms.CharField(label='Código da viagem', required=False, disabled=True,
                                    widget=forms.TextInput(attrs={'class': 'form-control'}))

    class Meta:
        model = Abastecimento

        fields = [
            'veiculo',
            'viagem',
            'viagem_codigo',
            'litros',
            'valor',
            'data',
            'tipo_combustivel',
            'nome_posto',
        ]
        labels = {'litros': 'Litros (L)', 'valor': 'Valor total (R$)'}

        widgets = {
            'veiculo': forms.Select(attrs={
                'class': 'form-control'
            }),
            'viagem': forms.Select(attrs={'class': 'form-control'}),

            'litros': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'placeholder': 'Quantidade de litros'
            }),

            'valor': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.01',
                'min': '0',
                'placeholder': '0,00'
            }),

            'data': forms.DateInput(format='%Y-%m-%d', attrs={
                'class': 'form-control',
                'type': 'date'
            }),

            'tipo_combustivel': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ex.: Gasolina, Diesel ou Etanol'
            }),
            'nome_posto': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nome do posto'}),
        }

    def __init__(self, *args, funcionario=None, **kwargs):
        super().__init__(*args, **kwargs)
        if funcionario is not None:
            viagem = funcionario.viagem_set.filter(status='Em andamento').select_related('veiculo').first()
            if viagem:
                self.fields['viagem'].disabled = True
                self.fields['viagem'].initial = viagem.pk
                self.fields['viagem_codigo'].initial = viagem.pk
                self.fields['veiculo'].disabled = True
                self.fields['veiculo'].initial = viagem.veiculo_id
                self.fields['viagem'].queryset = self.fields['viagem'].queryset.filter(pk=viagem.pk)

    def clean(self):
        cleaned = super().clean()
        viagem = cleaned.get('viagem')
        veiculo = cleaned.get('veiculo')
        if viagem and veiculo and viagem.veiculo_id != veiculo.pk:
            raise forms.ValidationError('O veículo deve corresponder ao veículo da viagem.')
        return cleaned
