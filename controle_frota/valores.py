from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


CENTAVO = Decimal('0.01')


def decimal_de_valor(valor):
    return Decimal(str(valor)) if valor is not None else Decimal('0')


def arredondar_moeda(valor):
    return decimal_de_valor(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def somar_valores(valores):
    return sum((decimal_de_valor(valor) for valor in valores), Decimal('0'))


def valor_valido(valor, *, aceita_zero):
    try:
        numero = decimal_de_valor(valor)
    except InvalidOperation:
        return False
    return numero.is_finite() and (numero >= 0 if aceita_zero else numero > 0)
