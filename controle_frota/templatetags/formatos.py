from decimal import Decimal, InvalidOperation

from django import template


register = template.Library()


def _number(value, decimal_places=4, trim=True):
    if value is None or value == '':
        return ''
    try:
        number = Decimal(str(value))
        quantum = Decimal('1').scaleb(-decimal_places)
        rounded = number.quantize(quantum)
    except (InvalidOperation, ValueError, TypeError):
        return ''
    formatted = f'{rounded:,.{decimal_places}f}'
    if trim and '.' in formatted:
        formatted = formatted.rstrip('0').rstrip('.')
    return formatted.replace(',', '\0').replace('.', ',').replace('\0', '.')


@register.filter(name='br_number')
def br_number(value, decimal_places=None):
    if decimal_places is None:
        return _number(value, decimal_places=4, trim=True)
    try:
        places = min(max(int(decimal_places), 0), 8)
    except (TypeError, ValueError):
        places = 2
    return _number(value, decimal_places=places, trim=False)


@register.filter(name='br_currency')
def br_currency(value):
    formatted = _number(value, decimal_places=2, trim=False)
    return f'R$ {formatted}' if formatted else 'R$ 0,00'


@register.filter(name='kg_to_tons')
def kg_to_tons(value):
    try:
        tons = Decimal(str(value)) / Decimal('1000')
    except (InvalidOperation, ValueError, TypeError):
        return ''
    return _number(tons, decimal_places=4, trim=True)


@register.inclusion_tag('partials/status_badge.html')
def status_badge(value, kind='viagem', prefix=''):
    """Apresenta os valores existentes sem transformar textos desconhecidos em status."""
    text = str(value).strip() if value is not None else ''
    label = text or 'Não informado'
    tone = 'neutral'
    if kind == 'viagem':
        from viagem.models import Viagem

        label = dict(Viagem.STATUS_CHOICES).get(text, label)
        tone = {
            Viagem.PENDENTE: 'danger', Viagem.EM_ANDAMENTO: 'info',
            Viagem.CONCLUIDA: 'success', Viagem.CANCELADA: 'neutral',
        }.get(text, tone)
    elif kind == 'veiculo':
        label, tone = {
            'Parado': ('Disponível', 'success'),
            'Em viagem': ('Em viagem', 'info'),
            'Em manutenção': ('Em manutenção', 'warning'),
        }.get(text, (label, tone))
    elif kind == 'manutencao':
        from manutencao.models import Manutencao

        label = dict(Manutencao.STATUS_CHOICES).get(text, label)
        tone = {Manutencao.ATIVA: 'info', Manutencao.CONCLUIDA: 'success'}.get(text, tone)
    elif kind == 'tipo_manutencao':
        # O campo é texto livre: preserva tipos cadastrados além destes três.
        tone = {'preventiva': 'info', 'corretiva': 'danger', 'preditiva': 'yellow'}.get(text.casefold(), tone)
    return {'status_text': label, 'status_tone': tone, 'status_prefix': prefix}
