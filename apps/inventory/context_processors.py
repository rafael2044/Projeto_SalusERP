from .services import get_active_inventory_lock_summary


def inventory_lock_status(request):
    """Expõe o resumo de inventários em andamento (bloqueios ativos) para os templates."""
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return {}
    return {'inventory_lock': get_active_inventory_lock_summary()}
