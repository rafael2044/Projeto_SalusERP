from decimal import Decimal


def format_decimal(value):
    """
    Formata um Decimal removendo zeros decimais à direita sem nunca usar
    notação científica (evita '1E+1' retornado por Decimal('10.000').normalize()).
    """
    if value is None:
        return '0'
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    text = f'{dec:f}'
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return text or '0'
