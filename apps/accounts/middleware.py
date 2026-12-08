from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect

from .models import check_user_access_allowed


class UserAccessScheduleMiddleware:
    """
    Verifica a cada requisição se o usuário autenticado ainda está dentro da sua
    janela de dias/horários permitidos. Caso contrário, encerra a sessão com aviso.
    """

    EXEMPT_PREFIXES = ('/login/', '/logout/', '/static/', '/media/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if (
            user is not None
            and user.is_authenticated
            and not any(request.path.startswith(p) for p in self.EXEMPT_PREFIXES)
        ):
            allowed, reason = check_user_access_allowed(user)
            if not allowed:
                logout(request)
                messages.error(request, reason)
                return redirect(settings.LOGIN_URL)
        return self.get_response(request)
