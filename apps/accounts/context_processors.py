from .models import get_current_schedule_remaining_seconds


def session_countdown(request):
    """
    Expõe o tempo restante (em segundos) até a expiração da sessão ou fim do turno
    atual na escala do colaborador (o que ocorrer primeiro).
    """
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return {}

    session_secs = max(0, int(request.session.get_expiry_age()))
    schedule_secs = get_current_schedule_remaining_seconds(user)

    if schedule_secs is not None and schedule_secs < session_secs:
        return {
            'session_expiry_seconds': schedule_secs,
            'session_expiry_label': 'Turno encerra em',
        }

    return {
        'session_expiry_seconds': session_secs,
        'session_expiry_label': 'Sessão expira em',
    }
