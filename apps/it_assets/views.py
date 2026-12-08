from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, ProtectedError, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from apps.core.mixins import PagePermissionMixin, PaginationMixin, SortableListMixin
from apps.core.utils import format_decimal
from apps.inventory.models import CostCenter, StockBalance
from apps.materials.models import Material

from .apps import IT_MATERIAL_PROFILE_CODE
from .forms import ItAssetUnitForm, ItAssetUnitReturnForm, ItItemTypeForm, ItMaterialProfileForm
from .models import ItAssetUnit, ItItemType, ItMaterialProfile
from .services import return_asset_unit_to_stock


# ==============================================================================
# Tipos de Item de T.I.
# ==============================================================================


class ItItemTypeListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_ti_tipos_page'
    model = ItItemType
    template_name = 'it_assets/type_list.html'
    context_object_name = 'item_types'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'items': 'items_count',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .annotate(items_count=Count('it_materials'))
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


class ItItemTypeCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_ti_tipos_page', 'it_assets.add_ititemtype')
    model = ItItemType
    form_class = ItItemTypeForm
    template_name = 'it_assets/type_form.html'
    success_url = reverse_lazy('it_assets:type_list')
    success_message = 'Tipo de item de T.I. "%(name)s" cadastrado com sucesso.'


class ItItemTypeUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_ti_tipos_page', 'it_assets.change_ititemtype')
    model = ItItemType
    form_class = ItItemTypeForm
    template_name = 'it_assets/type_form.html'
    success_url = reverse_lazy('it_assets:type_list')
    success_message = 'Tipo de item de T.I. "%(name)s" atualizado com sucesso.'


class ItItemTypeDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_ti_tipos_page', 'it_assets.delete_ititemtype')
    model = ItItemType
    template_name = 'it_assets/type_confirm_delete.html'
    context_object_name = 'item_type'
    success_url = reverse_lazy('it_assets:type_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Tipo de item de T.I. "{name}" excluído com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem materiais de T.I. vinculados a ele.',
            )
            return redirect('it_assets:type_list')


# ==============================================================================
# Materiais de T.I. (Perfil Complementar)
# ==============================================================================


class ItMaterialListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_ti_materiais_page'
    model = ItMaterialProfile
    template_name = 'it_assets/item_list.html'
    context_object_name = 'it_items'
    paginate_by = 15
    sort_fields = {
        'material': 'material__name',
        'type': 'item_type__name',
        'brand': 'brand',
        'units': 'units_count',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related('material', 'material__unit', 'item_type')
            .annotate(units_count=Count('asset_units'))
            .order_by('material__name')
        )
        query = self.request.GET.get('q', '').strip()
        type_id = self.request.GET.get('item_type', '').strip()
        if query:
            queryset = queryset.filter(
                Q(brand__icontains=query)
                | Q(model_name__icontains=query)
                | Q(part_number__icontains=query)
                | Q(material__name__icontains=query)
                | Q(material__sku__icontains=query)
            )
        if type_id.isdigit():
            queryset = queryset.filter(item_type_id=int(type_id))
        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['type_filter'] = self.request.GET.get('item_type', '').strip()
        context['item_types'] = ItItemType.objects.order_by('name')
        context['pending_materials'] = (
            Material.objects.filter(
                category__extra_profile=IT_MATERIAL_PROFILE_CODE,
                it_profile__isnull=True,
                is_active=True,
            )
            .select_related('category', 'unit')
            .order_by('name')[:10]
        )
        return context


class ItMaterialDetailView(PagePermissionMixin, DetailView):
    permission_required = 'core.access_ti_materiais_page'
    model = ItMaterialProfile
    template_name = 'it_assets/item_detail.html'
    context_object_name = 'it_item'

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related('material', 'material__category', 'material__unit', 'item_type', 'updated_by')
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        units = list(
            self.object.asset_units.select_related('warehouse', 'cost_center')
            .order_by('asset_tag', 'serial_number')
        )
        total_stock = (
            StockBalance.objects.filter(
                material=self.object.material,
                quantity__gt=Decimal('0'),
            ).aggregate(total=Sum('quantity'))['total']
            or Decimal('0')
        )
        context['asset_units'] = units
        context['total_stock_display'] = format_decimal(total_stock)
        context['in_stock_assets_count'] = sum(
            1 for u in units if u.status == ItAssetUnit.Status.IN_STOCK
        )
        context['in_use_assets_count'] = sum(
            1 for u in units if u.status == ItAssetUnit.Status.IN_USE
        )
        return context


class ItMaterialByMaterialView(PagePermissionMixin, View):
    permission_required = 'core.access_ti_materiais_page'
    template_name = 'it_assets/item_form.html'

    def _get_material_and_instance(self, request, material_pk):
        material = get_object_or_404(Material.objects.select_related('category', 'unit'), pk=material_pk)
        instance = getattr(material, 'it_profile', None)
        needed_perm = 'it_assets.change_itmaterialprofile' if instance else 'it_assets.add_itmaterialprofile'
        if not request.user.has_perm(needed_perm):
            raise PermissionDenied
        return material, instance

    def get(self, request, material_pk):
        material, instance = self._get_material_and_instance(request, material_pk)
        if material.category.extra_profile != IT_MATERIAL_PROFILE_CODE and instance is None:
            messages.error(request, f'A categoria "{material.category.name}" não está configurada como Material de T.I.')
            return redirect('materials:detail', pk=material.pk)

        form = ItMaterialProfileForm(instance=instance)
        return render(request, self.template_name, {'form': form, 'material': material, 'it_item': instance})

    def post(self, request, material_pk):
        material, instance = self._get_material_and_instance(request, material_pk)
        if material.category.extra_profile != IT_MATERIAL_PROFILE_CODE and instance is None:
            messages.error(request, f'A categoria "{material.category.name}" não está configurada como Material de T.I.')
            return redirect('materials:detail', pk=material.pk)

        form = ItMaterialProfileForm(request.POST, instance=instance)
        if form.is_valid():
            item = form.save(commit=False)
            item.material = material
            item.updated_by = request.user
            item.save()
            action = 'atualizado' if instance else 'cadastrado'
            messages.success(request, f'Cadastro de T.I. "{item}" {action} com sucesso.')
            return redirect('it_assets:item_detail', pk=item.pk)

        return render(request, self.template_name, {'form': form, 'material': material, 'it_item': instance})


class ItMaterialDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_ti_materiais_page', 'it_assets.delete_itmaterialprofile')
    model = ItMaterialProfile
    template_name = 'it_assets/item_confirm_delete.html'
    context_object_name = 'it_item'
    success_url = reverse_lazy('it_assets:item_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        label = str(self.object)
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Cadastro complementar de T.I. "{label}" excluído. O material permanece no estoque.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{label}" pois existem patrimônios / números de série vinculados a ele.',
            )
            return redirect('it_assets:item_detail', pk=self.object.pk)


# ==============================================================================
# Patrimônio / Nº de Série (Unidades Individuais de T.I.)
# ==============================================================================


class ItAssetUnitListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_ti_patrimonio_page'
    model = ItAssetUnit
    template_name = 'it_assets/asset_list.html'
    context_object_name = 'assets'
    paginate_by = 15
    sort_fields = {
        'asset_tag': ('asset_tag', True),
        'material': 'it_profile__material__name',
        'status': 'status',
        'location': ('cost_center__name', True),
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related('it_profile', 'it_profile__material', 'warehouse', 'cost_center')
            .order_by('it_profile__material__name', 'asset_tag', 'serial_number')
        )
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()
        cost_center_id = self.request.GET.get('cost_center', '').strip()

        if query:
            queryset = queryset.filter(
                Q(asset_tag__icontains=query)
                | Q(serial_number__icontains=query)
                | Q(assigned_to__icontains=query)
                | Q(it_profile__material__name__icontains=query)
                | Q(it_profile__brand__icontains=query)
                | Q(it_profile__model_name__icontains=query)
            )
        if status in dict(ItAssetUnit.Status.choices):
            queryset = queryset.filter(status=status)
        if cost_center_id.isdigit():
            queryset = queryset.filter(cost_center_id=int(cost_center_id))
        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['status_filter'] = self.request.GET.get('status', '').strip()
        context['cost_center_filter'] = self.request.GET.get('cost_center', '').strip()
        context['status_choices'] = ItAssetUnit.Status.choices
        context['cost_centers'] = CostCenter.objects.order_by('name')
        return context


class ItAssetUnitCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_ti_patrimonio_page', 'it_assets.add_itassetunit')
    model = ItAssetUnit
    form_class = ItAssetUnitForm
    template_name = 'it_assets/asset_form.html'
    success_message = 'Patrimônio / unidade de T.I. cadastrado com sucesso.'

    def _get_fixed_profile(self):
        profile_id = self.request.GET.get('profile') or self.kwargs.get('profile_pk')
        if profile_id and str(profile_id).isdigit():
            return get_object_or_404(ItMaterialProfile.objects.select_related('material'), pk=int(profile_id))
        return None

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['fixed_profile'] = self._get_fixed_profile()
        return kwargs

    def form_valid(self, form):
        form.instance.updated_by = self.request.user
        return super().form_valid(form)

    def get_success_url(self):
        if self.request.GET.get('profile') or self.kwargs.get('profile_pk'):
            return reverse('it_assets:item_detail', args=[self.object.it_profile_id])
        return reverse('it_assets:asset_list')


class ItAssetUnitUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_ti_patrimonio_page', 'it_assets.change_itassetunit')
    model = ItAssetUnit
    form_class = ItAssetUnitForm
    template_name = 'it_assets/asset_form.html'
    success_url = reverse_lazy('it_assets:asset_list')
    success_message = 'Patrimônio / unidade de T.I. atualizado com sucesso.'

    def form_valid(self, form):
        form.instance.updated_by = self.request.user
        return super().form_valid(form)


class ItAssetUnitDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_ti_patrimonio_page', 'it_assets.delete_itassetunit')
    model = ItAssetUnit
    template_name = 'it_assets/asset_confirm_delete.html'
    context_object_name = 'asset'
    success_url = reverse_lazy('it_assets:asset_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        label = str(self.object)
        response = super().post(request, *args, **kwargs)
        messages.success(request, f'Patrimônio "{label}" excluído com sucesso.')
        return response


class ItAssetUnitReturnView(PagePermissionMixin, View):
    permission_required = (
        'core.access_ti_patrimonio_page',
        'it_assets.change_itassetunit',
        'inventory.add_stockmovement',
    )
    template_name = 'it_assets/asset_return_form.html'

    def _get_asset(self, pk):
        return get_object_or_404(
            ItAssetUnit.objects.select_related(
                'it_profile', 'it_profile__material', 'cost_center', 'warehouse'
            ),
            pk=pk,
        )

    def get(self, request, pk):
        asset = self._get_asset(pk)
        if asset.status == ItAssetUnit.Status.IN_STOCK:
            messages.info(request, f'O patrimônio "{asset}" já está em estoque.')
            return redirect('it_assets:item_detail', pk=asset.it_profile_id)
        form = ItAssetUnitReturnForm()
        return render(request, self.template_name, {'asset': asset, 'form': form})

    def post(self, request, pk):
        asset = self._get_asset(pk)
        form = ItAssetUnitReturnForm(request.POST)
        if form.is_valid():
            try:
                movement = return_asset_unit_to_stock(
                    asset=asset,
                    destination_warehouse=form.cleaned_data['destination_warehouse'],
                    user=request.user,
                    notes=form.cleaned_data.get('notes', ''),
                )
            except ValidationError as exc:
                for msg in exc.messages:
                    form.add_error(None, msg)
            else:
                messages.success(
                    request,
                    f'Patrimônio "{asset}" devolvido ao estoque com sucesso (Movimentação #{movement.pk}).',
                )
                return redirect('it_assets:item_detail', pk=asset.it_profile_id)
        return render(request, self.template_name, {'asset': asset, 'form': form})


class ItItemTypeQuickCreateAPIView(LoginRequiredMixin, View):
    """Cadastro rápido de Tipo de Item de T.I. via modal AJAX."""

    def post(self, request):
        if not request.user.has_perm('it_assets.add_ititemtype'):
            return JsonResponse(
                {'error': 'Você não tem permissão para cadastrar tipos de item de T.I.'},
                status=403,
            )

        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        if not name:
            return JsonResponse({'error': 'Informe o nome do tipo de item de T.I.'}, status=400)

        if ItItemType.objects.filter(name__iexact=name).exists():
            return JsonResponse(
                {'error': f'Já existe um tipo de item de T.I. chamado "{name}".'}, status=400
            )

        item_type = ItItemType.objects.create(name=name, description=description, is_active=True)
        return JsonResponse({'id': item_type.pk, 'label': item_type.name}, status=201)
