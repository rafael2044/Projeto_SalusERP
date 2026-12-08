from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import ProtectedError, Q
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from apps.core.mixins import PagePermissionMixin, PaginationMixin, SortableListMixin

from .forms import WarehouseForm
from .models import Warehouse


class WarehouseListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_almoxarifados_page'
    model = Warehouse
    template_name = 'warehouses/warehouse_list.html'
    context_object_name = 'warehouses'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'code': ('code', True),
        'location': 'location',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query)
                | Q(code__icontains=query)
                | Q(location__icontains=query)
            )

        if status == 'active':
            queryset = queryset.filter(is_active=True)
        elif status == 'inactive':
            queryset = queryset.filter(is_active=False)

        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['status_filter'] = self.request.GET.get('status', '').strip()
        return context


class WarehouseCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_almoxarifados_page', 'warehouses.add_warehouse')
    model = Warehouse
    form_class = WarehouseForm
    template_name = 'warehouses/warehouse_form.html'
    success_url = reverse_lazy('warehouses:list')
    success_message = 'Almoxarifado "%(name)s" cadastrado com sucesso.'


class WarehouseUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_almoxarifados_page', 'warehouses.change_warehouse')
    model = Warehouse
    form_class = WarehouseForm
    template_name = 'warehouses/warehouse_form.html'
    success_url = reverse_lazy('warehouses:list')
    success_message = 'Almoxarifado "%(name)s" atualizado com sucesso.'


class WarehouseDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_almoxarifados_page', 'warehouses.delete_warehouse')
    model = Warehouse
    template_name = 'warehouses/warehouse_confirm_delete.html'
    context_object_name = 'warehouse'
    success_url = reverse_lazy('warehouses:list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Almoxarifado "{name}" excluído com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem saldos ou movimentações vinculados. '
                'Considere desativá-lo na edição.',
            )
            return redirect('warehouses:list')
