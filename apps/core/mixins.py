from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import F


class PagePermissionMixin(LoginRequiredMixin, PermissionRequiredMixin):
    """
    Exige autenticação e permissão:
    - Usuário anônimo -> redireciona para /login/?next=...
    - Usuário autenticado sem permissão -> retorna HTTP 403 (templates/403.html)
    """

    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            raise PermissionDenied(self.get_permission_denied_message())
        return super().handle_no_permission()


class PaginationMixin:
    """
    Mixin para paginação 100% server-side via Django Paginator (SQL LIMIT/OFFSET),
    com suporte opcional ao parâmetro ?per_page= validado em uma lista segura.
    """

    paginate_by = 15
    allowed_per_page = (10, 15, 25, 50)

    def get_paginate_by(self, queryset):
        per_page = self.request.GET.get('per_page', '').strip()
        if per_page.isdigit() and int(per_page) in self.allowed_per_page:
            return int(per_page)
        return self.paginate_by

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_per_page'] = self.get_paginate_by(self.get_queryset())
        context['allowed_per_page'] = self.allowed_per_page
        return context


class SortableListMixin:
    """
    Mixin reutilizável para ordenação server-side clicando nos cabeçalhos de tabela.

    Configure `sort_fields` na ListView como:
        sort_fields = {
            'name': 'name',
            'expiration': ('expiration_date', True),  # True => nulls_last=True
        }
    E termine `get_queryset()` com `return self.apply_sorting(queryset)`.
    """

    sort_fields = {}
    sort_tiebreaker = ('id',)

    def get_sort_params(self):
        sort_key = self.request.GET.get('sort', '').strip()
        sort_dir = self.request.GET.get('dir', 'asc').strip().lower()
        if sort_key not in self.sort_fields:
            sort_key = ''
        if sort_dir not in ('asc', 'desc'):
            sort_dir = 'asc'
        return sort_key, sort_dir

    def apply_sorting(self, queryset):
        sort_key, sort_dir = self.get_sort_params()
        if not sort_key:
            return queryset

        spec = self.sort_fields[sort_key]
        if isinstance(spec, tuple):
            field_name, nulls_last = spec
        else:
            field_name, nulls_last = spec, False

        if nulls_last:
            order_expr = (
                F(field_name).desc(nulls_last=True)
                if sort_dir == 'desc'
                else F(field_name).asc(nulls_last=True)
            )
            return queryset.order_by(order_expr, *self.sort_tiebreaker)

        prefix = '-' if sort_dir == 'desc' else ''
        return queryset.order_by(f'{prefix}{field_name}', *self.sort_tiebreaker)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        sort_key, sort_dir = self.get_sort_params()
        sort_urls = {}
        for col in self.sort_fields:
            params = self.request.GET.copy()
            params.pop('page', None)
            next_dir = 'desc' if (sort_key == col and sort_dir == 'asc') else 'asc'
            params['sort'] = col
            params['dir'] = next_dir
            sort_urls[col] = f'?{params.urlencode()}'

        context['current_sort'] = sort_key
        context['current_dir'] = sort_dir
        context['sort_urls'] = sort_urls
        return context
