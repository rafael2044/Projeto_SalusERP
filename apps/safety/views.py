from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, ProtectedError, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from apps.core.mixins import PagePermissionMixin, PaginationMixin, SortableListMixin
from apps.materials.models import Material

from .apps import EPI_PROFILE_CODE
from .forms import EpiProfileForm, EpiTypeForm
from .models import EpiProfile, EpiType


class EpiTypeListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_tipos_epi_page'
    model = EpiType
    template_name = 'safety/epitype_list.html'
    context_object_name = 'epi_types'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'epis': 'epis_count',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .annotate(epis_count=Count('epis'))
            .order_by('name')
        )
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(description__icontains=query))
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


class EpiTypeCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_tipos_epi_page', 'safety.add_epitype')
    model = EpiType
    form_class = EpiTypeForm
    template_name = 'safety/epitype_form.html'
    success_url = reverse_lazy('safety:type_list')
    success_message = 'Tipo de EPI "%(name)s" cadastrado com sucesso.'


class EpiTypeUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_tipos_epi_page', 'safety.change_epitype')
    model = EpiType
    form_class = EpiTypeForm
    template_name = 'safety/epitype_form.html'
    success_url = reverse_lazy('safety:type_list')
    success_message = 'Tipo de EPI "%(name)s" atualizado com sucesso.'


class EpiTypeDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_tipos_epi_page', 'safety.delete_epitype')
    model = EpiType
    template_name = 'safety/epitype_confirm_delete.html'
    context_object_name = 'epi_type'
    success_url = reverse_lazy('safety:type_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Tipo de EPI "{name}" excluído com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem EPIs vinculados a ele. '
                'Considere desativá-lo na edição.',
            )
            return redirect('safety:type_list')


class EpiListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_epis_page'
    model = EpiProfile
    template_name = 'safety/epi_list.html'
    context_object_name = 'epis'
    paginate_by = 15
    sort_fields = {
        'material': 'material__name',
        'ca': ('ca_expiration_date', True),
        'type': 'epi_type__name',
        'manufacturer': 'manufacturer',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related('material', 'material__unit', 'epi_type')
            .order_by('material__name')
        )
        query = self.request.GET.get('q', '').strip()
        type_id = self.request.GET.get('epi_type', '').strip()
        ca_status = self.request.GET.get('ca_status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(ca_number__icontains=query)
                | Q(manufacturer__icontains=query)
                | Q(risk_type__icontains=query)
                | Q(material__name__icontains=query)
                | Q(material__sku__icontains=query)
            )
        if type_id.isdigit():
            queryset = queryset.filter(epi_type_id=int(type_id))
        if ca_status == 'expired':
            queryset = queryset.filter(ca_expiration_date__lt=timezone.localdate())
        elif ca_status == 'valid':
            queryset = queryset.filter(
                Q(ca_expiration_date__isnull=True) | Q(ca_expiration_date__gte=timezone.localdate())
            )
        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['type_filter'] = self.request.GET.get('epi_type', '').strip()
        context['ca_status_filter'] = self.request.GET.get('ca_status', '').strip()
        context['epi_types'] = EpiType.objects.order_by('name')
        context['pending_materials'] = (
            Material.objects.filter(
                category__extra_profile=EPI_PROFILE_CODE,
                epi_profile__isnull=True,
                is_active=True,
            )
            .select_related('category', 'unit')
            .order_by('name')[:10]
        )
        return context


class EpiDetailView(PagePermissionMixin, DetailView):
    permission_required = 'core.access_epis_page'
    model = EpiProfile
    template_name = 'safety/epi_detail.html'
    context_object_name = 'epi'

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related('material', 'material__category', 'material__unit', 'epi_type', 'updated_by')
        )


class EpiByMaterialView(PagePermissionMixin, View):
    permission_required = 'core.access_epis_page'
    template_name = 'safety/epi_form.html'

    def _get_material_and_instance(self, request, material_pk):
        material = get_object_or_404(Material.objects.select_related('category', 'unit'), pk=material_pk)
        instance = getattr(material, 'epi_profile', None)
        needed_perm = 'safety.change_epiprofile' if instance else 'safety.add_epiprofile'
        if not request.user.has_perm(needed_perm):
            raise PermissionDenied
        return material, instance

    def get(self, request, material_pk):
        material, instance = self._get_material_and_instance(request, material_pk)
        if material.category.extra_profile != EPI_PROFILE_CODE and instance is None:
            messages.error(request, f'A categoria "{material.category.name}" não está configurada como EPI.')
            return redirect('materials:detail', pk=material.pk)

        form = EpiProfileForm(instance=instance)
        return render(request, self.template_name, {'form': form, 'material': material, 'epi': instance})

    def post(self, request, material_pk):
        material, instance = self._get_material_and_instance(request, material_pk)
        if material.category.extra_profile != EPI_PROFILE_CODE and instance is None:
            messages.error(request, f'A categoria "{material.category.name}" não está configurada como EPI.')
            return redirect('materials:detail', pk=material.pk)

        form = EpiProfileForm(request.POST, instance=instance)
        if form.is_valid():
            epi = form.save(commit=False)
            epi.material = material
            epi.updated_by = request.user
            epi.save()
            action = 'atualizado' if instance else 'cadastrado'
            messages.success(request, f'Cadastro de EPI "{epi}" {action} com sucesso.')
            return redirect('safety:epi_detail', pk=epi.pk)

        return render(request, self.template_name, {'form': form, 'material': material, 'epi': instance})


class EpiDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_epis_page', 'safety.delete_epiprofile')
    model = EpiProfile
    template_name = 'safety/epi_confirm_delete.html'
    context_object_name = 'epi'
    success_url = reverse_lazy('safety:epi_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        label = str(self.object)
        response = super().post(request, *args, **kwargs)
        messages.success(request, f'Cadastro complementar do EPI "{label}" excluído. O material permanece no estoque.')
        return response


class EpiTypeQuickCreateAPIView(LoginRequiredMixin, View):
    """Cadastro rápido de Tipo de EPI via modal AJAX."""

    def post(self, request):
        if not request.user.has_perm('safety.add_epitype'):
            return JsonResponse(
                {'error': 'Você não tem permissão para cadastrar tipos de EPI.'}, status=403
            )

        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        if not name:
            return JsonResponse({'error': 'Informe o nome do tipo de EPI.'}, status=400)

        if EpiType.objects.filter(name__iexact=name).exists():
            return JsonResponse(
                {'error': f'Já existe um tipo de EPI chamado "{name}".'}, status=400
            )

        epi_type = EpiType.objects.create(name=name, description=description, is_active=True)
        return JsonResponse({'id': epi_type.pk, 'label': epi_type.name}, status=201)
