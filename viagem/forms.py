from django import forms
from django.db.models import Q
from django.urls import reverse
from controle_frota.forms import BrazilianDecimalField, BrazilianFloatField, BrazilianNumberInput
from usuario.models import Usuario
from .models import Viagem
from .models import InvalidCitySelection, resolve_city_selection, sign_saved_city_selection


def _configure_city_autocomplete(form):
    suggestions_url = reverse('viagem_city_suggestions')
    for name in ('origem', 'destino'):
        form.fields[name].widget.attrs.update({
            'autocomplete': 'off',
            'data-city-suggestions-url': suggestions_url,
            'aria-autocomplete': 'list',
        })


def _resolve_form_cities(form):
    selections = {}
    for prefix in ('origem', 'destino'):
        label = form.cleaned_data.get(prefix)
        token = form.cleaned_data.get(f'{prefix}_localizacao')
        if not label:
            continue
        if token:
            try:
                selection = resolve_city_selection(token)
            except InvalidCitySelection as error:
                form.add_error(prefix, str(error))
                continue
            if ' '.join(label.split()).casefold() != ' '.join(selection['label'].split()).casefold():
                form.add_error(prefix, 'O texto precisa corresponder à cidade selecionada nas sugestões.')
                continue
        else:
            latitude = getattr(form.instance, f'{prefix}_latitude', None)
            longitude = getattr(form.instance, f'{prefix}_longitude', None)
            saved_label = getattr(form.instance, prefix, None)
            if (
                latitude is None or longitude is None
                or ' '.join(label.split()).casefold() != ' '.join((saved_label or '').split()).casefold()
            ):
                form.add_error(prefix, 'Selecione uma cidade brasileira na lista de sugestões.')
                continue
            selection = {
                'label': saved_label,
                'latitude': latitude,
                'longitude': longitude,
            }
        selections[prefix] = selection
    return selections


def _save_form_cities(viagem, selections):
    for prefix, selection in selections.items():
        setattr(viagem, prefix, selection['label'])
        setattr(viagem, f'{prefix}_latitude', selection['latitude'])
        setattr(viagem, f'{prefix}_longitude', selection['longitude'])


class ViagemIdaChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, viagem):
        nome = viagem.usuario.nome or viagem.usuario.username
        return f'Viagem #{viagem.pk:03d} – {nome}'


class ViagemForm(forms.ModelForm):
    """Cadastro administrativo de uma viagem ainda pendente."""

    viagem_relacionada = ViagemIdaChoiceField(queryset=Viagem.objects.none(), required=False,
                                              label='Viagem de ida relacionada')
    valor_frete = BrazilianFloatField(
        label='Valor do frete (R$)',
        widget=BrazilianNumberInput(
            attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': '0,00'},
            decimal_places=2,
        ),
    )
    origem_localizacao = forms.CharField(required=False, widget=forms.HiddenInput())
    destino_localizacao = forms.CharField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = Viagem
        fields = ['usuario', 'origem', 'destino', 'valor_frete', 'tipo', 'viagem_relacionada']
        labels = {'usuario': 'Funcionário responsável', 'origem': 'Origem', 'destino': 'Destino', 'valor_frete': 'Valor do frete (R$)'}
        widgets = {
            'usuario': forms.Select(attrs={'class': 'form-control'}),
            'origem': forms.TextInput(attrs={'class': 'form-control'}),
            'destino': forms.TextInput(attrs={'class': 'form-control'}),
            'valor_frete': forms.NumberInput(attrs={'class': 'form-control'}),
            'tipo': forms.Select(attrs={'class': 'form-control'}),
            'viagem_relacionada': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk or not self.instance.frete_legado:
            self.fields.pop('valor_frete')
        _configure_city_autocomplete(self)
        if self.instance.pk and not self.is_bound:
            for prefix in ('origem', 'destino'):
                latitude = getattr(self.instance, f'{prefix}_latitude', None)
                longitude = getattr(self.instance, f'{prefix}_longitude', None)
                if latitude is not None and longitude is not None:
                    self.initial.setdefault(
                        f'{prefix}_localizacao',
                        sign_saved_city_selection(getattr(self.instance, prefix), latitude, longitude),
                    )
        self.fields['usuario'].queryset = Usuario.objects.filter(tipo='FUNCIONARIO').select_related('veiculo')
        funcionario_id = self.data.get('usuario') if self.is_bound else self.initial.get('usuario')
        if not funcionario_id and self.instance.pk:
            funcionario_id = self.instance.usuario_id
        veiculo_id = Usuario.objects.filter(pk=funcionario_id).values_list('veiculo_id', flat=True).first() if funcionario_id else None
        idas_disponiveis = Viagem.objects.filter(
            tipo=Viagem.IDA, veiculo_id=veiculo_id, viagem_de_volta__isnull=True,
        ) if veiculo_id else Viagem.objects.none()
        if self.instance.pk and self.instance.viagem_relacionada_id:
            idas_disponiveis = Viagem.objects.filter(
                Q(pk__in=idas_disponiveis.values('pk')) | Q(pk=self.instance.viagem_relacionada_id)
            )
        self.fields['viagem_relacionada'].queryset = idas_disponiveis.select_related('usuario')
        self.fields['tipo'].initial = Viagem.IDA

    def clean_usuario(self):
        funcionario = self.cleaned_data['usuario']
        if not funcionario.veiculo_id:
            raise forms.ValidationError('Associe um veículo ao funcionário antes de cadastrar a viagem.')
        return funcionario

    def clean(self):
        cleaned = super().clean()
        self.city_selections = _resolve_form_cities(self)
        if cleaned.get('tipo') == Viagem.VOLTA and not cleaned.get('viagem_relacionada'):
            raise forms.ValidationError('Selecione a viagem de ida relacionada.')
        ida = cleaned.get('viagem_relacionada')
        funcionario = cleaned.get('usuario')
        if (
            self.instance.pk and funcionario and funcionario.veiculo_id
            and funcionario.veiculo_id != self.instance.veiculo_id
        ):
            from django.core.exceptions import ValidationError
            from carga.models import validar_capacidade_viagem
            from veiculo.models import Veiculo
            try:
                validar_capacidade_viagem(
                    self.instance,
                    Veiculo.objects.get(pk=funcionario.veiculo_id),
                )
            except ValidationError as error:
                self.add_error('usuario', error)
        if ida and funcionario and ida.veiculo_id != funcionario.veiculo_id:
            self.add_error('viagem_relacionada', 'A viagem de ida precisa utilizar o veículo do funcionário selecionado.')
        if ida and Viagem.objects.filter(viagem_relacionada=ida).exclude(pk=self.instance.pk).exists():
            self.add_error('viagem_relacionada', 'Esta viagem de ida já possui uma viagem de volta.')
        if cleaned.get('tipo') == Viagem.IDA:
            cleaned['viagem_relacionada'] = None
        return cleaned

    def save(self, commit=True):
        viagem = super().save(commit=False)
        _save_form_cities(viagem, getattr(self, 'city_selections', {}))
        viagem.veiculo = viagem.usuario.veiculo
        viagem.status = Viagem.PENDENTE
        viagem.viagem_relacionada = self.cleaned_data.get('viagem_relacionada')
        if commit:
            viagem.save()
        return viagem


class RecalcularRotaForm(forms.Form):
    origem = forms.CharField(label='Origem', max_length=100, widget=forms.TextInput(attrs={'class': 'form-control'}))
    origem_localizacao = forms.CharField(required=False, widget=forms.HiddenInput())
    destino = forms.CharField(label='Destino', max_length=100, widget=forms.TextInput(attrs={'class': 'form-control'}))
    destino_localizacao = forms.CharField(required=False, widget=forms.HiddenInput())

    def __init__(self, *args, viagem=None, **kwargs):
        self.instance = viagem
        super().__init__(*args, **kwargs)
        _configure_city_autocomplete(self)
        if viagem is not None and not self.is_bound:
            self.initial.setdefault('origem', viagem.origem)
            self.initial.setdefault('destino', viagem.destino)
            for prefix in ('origem', 'destino'):
                latitude = getattr(viagem, f'{prefix}_latitude', None)
                longitude = getattr(viagem, f'{prefix}_longitude', None)
                if latitude is not None and longitude is not None:
                    self.initial.setdefault(
                        f'{prefix}_localizacao',
                        sign_saved_city_selection(getattr(viagem, prefix), latitude, longitude),
                    )

    def clean(self):
        cleaned = super().clean()
        self.city_selections = _resolve_form_cities(self)
        return cleaned

    def save_locations(self):
        _save_form_cities(self.instance, getattr(self, 'city_selections', {}))
        self.instance.save(update_fields=[
            'origem', 'origem_latitude', 'origem_longitude',
            'destino', 'destino_latitude', 'destino_longitude',
        ])


class IniciarViagemForm(forms.Form):
    data_saida = forms.DateField(
        label='Data de saída',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )


class ConcluirViagemForm(forms.Form):
    data_retorno = forms.DateField(
        label='Data de chegada',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )
    def __init__(self, *args, viagem=None, **kwargs):
        self.viagem = viagem
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        if self.viagem:
            data_chegada = cleaned.get('data_retorno')
            if data_chegada and self.viagem.data_saida and data_chegada < self.viagem.data_saida:
                self.add_error(
                    'data_retorno',
                    'A data de chegada deve ser igual ou posterior à saída.',
                )
        return cleaned


class AjustarDistanciaViagemForm(forms.Form):
    distancia_km = BrazilianDecimalField(
        label='Distância estimada da rota (km)',
        min_value=0.01,
        max_digits=12,
        decimal_places=2,
        widget=BrazilianNumberInput(
            attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'},
            decimal_places=2,
        ),
    )
    motivo = forms.CharField(
        label='Motivo do ajuste',
        min_length=5,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )
