from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, ProtectedError, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from apps.core.mixins import PagePermissionMixin, PaginationMixin, SortableListMixin
from apps.materials.models import Material

from .apps import PHARMACOLOGICAL_PROFILE_CODE
from .forms import MedicationForm, PharmaceuticalFormForm, PharmacologicalGroupForm
from .models import Medication, PharmaceuticalForm, PharmacologicalGroup


# ==============================================================================
# Grupos Farmacológicos
# ==============================================================================


class PharmacologicalGroupListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_grupos_farmacologicos_page'
    model = PharmacologicalGroup
    template_name = 'pharmacy/group_list.html'
    context_object_name = 'groups'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'medications': 'medications_count',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .annotate(medications_count=Count('medications'))
            .order_by('name')
        )
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query) | Q(description__icontains=query)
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


class PharmacologicalGroupCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = (
        'core.access_grupos_farmacologicos_page',
        'pharmacy.add_pharmacologicalgroup',
    )
    model = PharmacologicalGroup
    form_class = PharmacologicalGroupForm
    template_name = 'pharmacy/group_form.html'
    success_url = reverse_lazy('pharmacy:group_list')
    success_message = 'Grupo farmacológico "%(name)s" cadastrado com sucesso.'


class PharmacologicalGroupUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = (
        'core.access_grupos_farmacologicos_page',
        'pharmacy.change_pharmacologicalgroup',
    )
    model = PharmacologicalGroup
    form_class = PharmacologicalGroupForm
    template_name = 'pharmacy/group_form.html'
    success_url = reverse_lazy('pharmacy:group_list')
    success_message = 'Grupo farmacológico "%(name)s" atualizado com sucesso.'


class PharmacologicalGroupDeleteView(PagePermissionMixin, DeleteView):
    permission_required = (
        'core.access_grupos_farmacologicos_page',
        'pharmacy.delete_pharmacologicalgroup',
    )
    model = PharmacologicalGroup
    template_name = 'pharmacy/group_confirm_delete.html'
    context_object_name = 'group'
    success_url = reverse_lazy('pharmacy:group_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Grupo farmacológico "{name}" excluído com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem medicamentos vinculados a ele. '
                'Considere desativá-lo na edição.',
            )
            return redirect('pharmacy:group_list')


# ==============================================================================
# Formas Farmacêuticas
# ==============================================================================


class PharmaceuticalFormListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_formas_farmaceuticas_page'
    model = PharmaceuticalForm
    template_name = 'pharmacy/form_list.html'
    context_object_name = 'forms_list'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'medications': 'medications_count',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .annotate(medications_count=Count('medications'))
            .order_by('name')
        )
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query) | Q(description__icontains=query)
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


class PharmaceuticalFormCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = (
        'core.access_formas_farmaceuticas_page',
        'pharmacy.add_pharmaceuticalform',
    )
    model = PharmaceuticalForm
    form_class = PharmaceuticalFormForm
    template_name = 'pharmacy/form_form.html'
    success_url = reverse_lazy('pharmacy:form_list')
    success_message = 'Forma farmacêutica "%(name)s" cadastrada com sucesso.'


class PharmaceuticalFormUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = (
        'core.access_formas_farmaceuticas_page',
        'pharmacy.change_pharmaceuticalform',
    )
    model = PharmaceuticalForm
    form_class = PharmaceuticalFormForm
    template_name = 'pharmacy/form_form.html'
    success_url = reverse_lazy('pharmacy:form_list')
    success_message = 'Forma farmacêutica "%(name)s" atualizada com sucesso.'


class PharmaceuticalFormDeleteView(PagePermissionMixin, DeleteView):
    permission_required = (
        'core.access_formas_farmaceuticas_page',
        'pharmacy.delete_pharmaceuticalform',
    )
    model = PharmaceuticalForm
    template_name = 'pharmacy/form_confirm_delete.html'
    context_object_name = 'pharmaceutical_form'
    success_url = reverse_lazy('pharmacy:form_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Forma farmacêutica "{name}" excluída com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem medicamentos vinculados a ela. '
                'Considere desativá-la na edição.',
            )
            return redirect('pharmacy:form_list')


# ==============================================================================
# Medicamentos (Perfil Complementar de Material)
# ==============================================================================


class MedicationListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_medicamentos_page'
    model = Medication
    template_name = 'pharmacy/medication_list.html'
    context_object_name = 'medications'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'material': 'material__name',
        'group': 'pharmacological_group__name',
        'form': 'pharmaceutical_form__name',
        'manufacturer': 'manufacturer',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related('material', 'material__unit', 'pharmacological_group', 'pharmaceutical_form')
            .order_by('name')
        )
        query = self.request.GET.get('q', '').strip()
        group_id = self.request.GET.get('group', '').strip()
        form_id = self.request.GET.get('form', '').strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query)
                | Q(manufacturer__icontains=query)
                | Q(composition__icontains=query)
                | Q(concentration__icontains=query)
                | Q(material__name__icontains=query)
                | Q(material__sku__icontains=query)
            )
        if group_id.isdigit():
            queryset = queryset.filter(pharmacological_group_id=int(group_id))
        if form_id.isdigit():
            queryset = queryset.filter(pharmaceutical_form_id=int(form_id))

        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['group_filter'] = self.request.GET.get('group', '').strip()
        context['form_filter'] = self.request.GET.get('form', '').strip()
        context['pharmacological_groups'] = PharmacologicalGroup.objects.order_by('name')
        context['pharmaceutical_forms'] = PharmaceuticalForm.objects.order_by('name')
        context['pending_materials'] = (
            Material.objects.filter(
                category__extra_profile=PHARMACOLOGICAL_PROFILE_CODE,
                medication_profile__isnull=True,
                is_active=True,
            )
            .select_related('category', 'unit')
            .order_by('name')[:10]
        )
        return context


class MedicationDetailView(PagePermissionMixin, DetailView):
    permission_required = 'core.access_medicamentos_page'
    model = Medication
    template_name = 'pharmacy/medication_detail.html'
    context_object_name = 'medication'

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                'material',
                'material__category',
                'material__unit',
                'pharmacological_group',
                'pharmaceutical_form',
                'updated_by',
            )
        )


class MedicationByMaterialView(PagePermissionMixin, View):
    """
    Cria ou edita o cadastro complementar de Medicamento vinculado a um Material
    cuja categoria possui extra_profile='PHARMACOLOGICAL'.
    """

    permission_required = 'core.access_medicamentos_page'
    template_name = 'pharmacy/medication_form.html'

    def _get_material_and_instance(self, request, material_pk):
        material = get_object_or_404(
            Material.objects.select_related('category', 'unit'),
            pk=material_pk,
        )
        instance = getattr(material, 'medication_profile', None)

        needed_perm = 'pharmacy.change_medication' if instance else 'pharmacy.add_medication'
        if not request.user.has_perm(needed_perm):
            raise PermissionDenied

        return material, instance

    def get(self, request, material_pk):
        material, instance = self._get_material_and_instance(request, material_pk)
        if material.category.extra_profile != PHARMACOLOGICAL_PROFILE_CODE and instance is None:
            messages.error(
                request,
                f'A categoria "{material.category.name}" não está configurada como Produto Farmacológico.',
            )
            return redirect('materials:detail', pk=material.pk)

        initial = {} if instance else {'name': material.name}
        form = MedicationForm(instance=instance, initial=initial)
        return render(
            request,
            self.template_name,
            {
                'form': form,
                'material': material,
                'medication': instance,
            },
        )

    def post(self, request, material_pk):
        material, instance = self._get_material_and_instance(request, material_pk)
        if material.category.extra_profile != PHARMACOLOGICAL_PROFILE_CODE and instance is None:
            messages.error(
                request,
                f'A categoria "{material.category.name}" não está configurada como Produto Farmacológico.',
            )
            return redirect('materials:detail', pk=material.pk)

        form = MedicationForm(request.POST, instance=instance)
        if form.is_valid():
            medication = form.save(commit=False)
            medication.material = material
            medication.updated_by = request.user
            medication.save()
            action = 'atualizado' if instance else 'cadastrado'
            messages.success(
                request,
                f'Cadastro de medicamento "{medication.name}" {action} com sucesso.',
            )
            return redirect('pharmacy:medication_detail', pk=medication.pk)

        return render(
            request,
            self.template_name,
            {
                'form': form,
                'material': material,
                'medication': instance,
            },
        )


class MedicationDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_medicamentos_page', 'pharmacy.delete_medication')
    model = Medication
    template_name = 'pharmacy/medication_confirm_delete.html'
    context_object_name = 'medication'
    success_url = reverse_lazy('pharmacy:medication_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        response = super().post(request, *args, **kwargs)
        messages.success(
            request,
            f'Cadastro complementar do medicamento "{name}" excluído. O material permanece no estoque.',
        )
        return response


class PharmacologicalGroupQuickCreateAPIView(LoginRequiredMixin, View):
    """Cadastro rápido de Grupo Farmacológico via modal AJAX."""

    def post(self, request):
        if not request.user.has_perm('pharmacy.add_pharmacologicalgroup'):
            return JsonResponse(
                {'error': 'Você não tem permissão para cadastrar grupos farmacológicos.'},
                status=403,
            )

        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        if not name:
            return JsonResponse({'error': 'Informe o nome do grupo farmacológico.'}, status=400)

        if PharmacologicalGroup.objects.filter(name__iexact=name).exists():
            return JsonResponse(
                {'error': f'Já existe um grupo farmacológico chamado "{name}".'}, status=400
            )

        group = PharmacologicalGroup.objects.create(
            name=name, description=description, is_active=True
        )
        return JsonResponse({'id': group.pk, 'label': group.name}, status=201)


class PharmaceuticalFormQuickCreateAPIView(LoginRequiredMixin, View):
    """Cadastro rápido de Forma Farmacêutica via modal AJAX."""

    def post(self, request):
        if not request.user.has_perm('pharmacy.add_pharmaceuticalform'):
            return JsonResponse(
                {'error': 'Você não tem permissão para cadastrar formas farmacêuticas.'},
                status=403,
            )

        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        if not name:
            return JsonResponse({'error': 'Informe o nome da forma farmacêutica.'}, status=400)

        if PharmaceuticalForm.objects.filter(name__iexact=name).exists():
            return JsonResponse(
                {'error': f'Já existe uma forma farmacêutica chamada "{name}".'}, status=400
            )

        form_obj = PharmaceuticalForm.objects.create(
            name=name, description=description, is_active=True
        )
        return JsonResponse({'id': form_obj.pk, 'label': form_obj.name}, status=201)
