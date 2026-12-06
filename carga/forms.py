from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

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
    frete = BrazilianDecimalField(
        label='Frete desta carga (R$)', required=False, min_value=0,
        max_digits=14, decimal_places=2,
        widget=BrazilianNumberInput(
            attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': '0,00'},
            decimal_places=2,
        ),
    )

    class Meta:
        model = Carga
        fields = ['viagem', 'descricao', 'peso_t', 'valor', 'frete', 'observacao']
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

    def __init__(self, *args, viagem=None, **kwargs):
        super().__init__(*args, **kwargs)
        viagem_contextual = viagem
        if viagem_contextual is not None:
            self.fields['viagem'].queryset = self.fields['viagem'].queryset.filter(pk=viagem_contextual.pk)
            if not self.is_bound:
                self.initial['viagem'] = viagem_contextual.pk
        viagem_referencia = viagem_contextual or (self.instance.viagem if self.instance.pk else None)
        if viagem_referencia is not None:
            from .models import resumo_capacidade_viagem
            resumo = resumo_capacidade_viagem(viagem_referencia)
            peso_atual = Decimal(str(self.instance.peso)) if self.instance.pk and self.instance.viagem_id == viagem_referencia.pk else Decimal('0')
            disponivel = max(resumo.disponivel_kg + peso_atual, Decimal('0')) / Decimal('1000')
            self.fields['peso_t'].help_text = (
                'Capacidade disponível antes desta carga: '
                f'{disponivel:.4f} t. O servidor valida o peso ao salvar.'
            )
        else:
            self.fields['peso_t'].help_text = 'Selecione uma viagem; a capacidade será validada ao salvar.'
        if self.instance.pk:
            self.initial.setdefault(
                'peso_t',
                Decimal(str(self.instance.peso)) / Decimal('1000'),
            )
            self.initial.setdefault('frete', self.instance.frete)
        else:
            self.fields['frete'].required = True

    def clean(self):
        cleaned = super().clean()
        viagem = cleaned.get('viagem')
        peso_t = cleaned.get('peso_t')
        capacidade_mudou = not self.instance.pk or bool({'viagem', 'peso_t'} & set(self.changed_data))
        if capacidade_mudou and viagem is not None and peso_t is not None:
            from .models import validar_peso_carga
            try:
                validar_peso_carga(
                    viagem,
                    peso_t * Decimal('1000'),
                    excluir_carga_id=self.instance.pk,
                )
            except ValidationError as error:
                self.add_error('peso_t', error)
        return cleaned

    def save(self, commit=True):
        carga = super().save(commit=False)
        carga.peso = float(self.cleaned_data['peso_t'] * Decimal('1000'))
        if commit:
            carga.save()
            self.save_m2m()
        return carga
