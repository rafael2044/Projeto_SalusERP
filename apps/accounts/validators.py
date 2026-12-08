from django.core.exceptions import ValidationError


class SpecialCharacterPasswordValidator:
    """
    Exige pelo menos um caractere especial (símbolo/pontuação) junto com
    letras e/ou números (permite somente letras + especial ou somente números + especial).
    """

    def validate(self, password, user=None):
        has_special = any(not ch.isalnum() and not ch.isspace() for ch in password)
        if not has_special:
            raise ValidationError(
                'A senha deve conter pelo menos 1 caractere especial (ex.: !, @, #, $, %, &).',
                code='password_no_special',
            )
        has_alnum = any(ch.isalnum() for ch in password)
        if not has_alnum:
            raise ValidationError(
                'A senha deve conter letras ou números além do caractere especial.',
                code='password_no_alnum',
            )

    def get_help_text(self):
        return (
            'Sua senha deve conter pelo menos 1 caractere especial '
            '(ex.: !, @, #, $, %) junto com letras e/ou números.'
        )
