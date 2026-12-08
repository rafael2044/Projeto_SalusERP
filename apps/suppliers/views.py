from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import ProtectedError, Q
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from apps.core.mixins import PagePermissionMixin, PaginationMixin, SortableListMixin

from .forms import SupplierForm
from .models import Supplier


class SupplierListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_fornecedores_page'
    model = Supplier
    template_name = 'suppliers/supplier_list.html'
    context_object_name = 'suppliers'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'document': ('document', True),
        'contact': 'email',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query)
                | Q(document__icontains=query)
                | Q(email__icontains=query)
                | Q(contact_name__icontains=query)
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


class SupplierCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_fornecedores_page', 'suppliers.add_supplier')
    model = Supplier
    form_class = SupplierForm
    template_name = 'suppliers/supplier_form.html'
    success_url = reverse_lazy('suppliers:list')
    success_message = 'Fornecedor "%(name)s" cadastrado com sucesso.'


class SupplierUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_fornecedores_page', 'suppliers.change_supplier')
    model = Supplier
    form_class = SupplierForm
    template_name = 'suppliers/supplier_form.html'
    success_url = reverse_lazy('suppliers:list')
    success_message = 'Fornecedor "%(name)s" atualizado com sucesso.'


class SupplierDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_fornecedores_page', 'suppliers.delete_supplier')
    model = Supplier
    template_name = 'suppliers/supplier_confirm_delete.html'
    context_object_name = 'supplier'
    success_url = reverse_lazy('suppliers:list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Fornecedor "{name}" excluído com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem movimentações vinculadas. '
                'Considere desativá-lo na edição.',
            )
            return redirect('suppliers:list')


class SupplierQuickCreateAPIView(LoginRequiredMixin, View):
    """Cadastro rápido de Fornecedor / Empresa Parceira via modal AJAX."""

    def post(self, request):
        if not request.user.has_perm('suppliers.add_supplier'):
            return JsonResponse(
                {'error': 'Você não tem permissão para cadastrar fornecedores/parceiros.'},
                status=403,
            )

        name = request.POST.get('name', '').strip()
        document = request.POST.get('document', '').strip() or None
        phone = request.POST.get('phone', '').strip()
        email = request.POST.get('email', '').strip()

        if not name:
            return JsonResponse({'error': 'Informe o nome do fornecedor / parceiro.'}, status=400)

        if document and Supplier.objects.filter(document__iexact=document).exists():
            return JsonResponse(
                {'error': f'Já existe um fornecedor cadastrado com o documento "{document}".'},
                status=400,
            )

        supplier = Supplier.objects.create(
            name=name,
            document=document,
            phone=phone,
            email=email,
            is_active=True,
        )
        return JsonResponse({'id': supplier.pk, 'label': str(supplier)}, status=201)
