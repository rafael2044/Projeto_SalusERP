from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.paginator import Paginator
from django.db.models import Count, ProtectedError, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from apps.core.mixins import PagePermissionMixin, PaginationMixin, SortableListMixin
from apps.core.utils import format_decimal

from .forms import CategoryForm, MaterialForm, MaterialUnitConversionForm, UnitOfMeasureForm
from .models import Category, Material, MaterialUnitConversion, UnitOfMeasure
from .profiles import (
    EXTRA_PROFILE_NONE,
    get_extra_profile_choices,
    get_material_extra_profile_context,
)


class CategoryTrackingContextMixin:
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        categories = self.get_form().fields['category'].queryset
        context['category_tracking_map'] = {
            str(cat.pk): {
                'track_batch': cat.track_batch,
                'track_expiration': cat.track_expiration,
            }
            for cat in categories
        }
        context['extra_profile_choices'] = get_extra_profile_choices()
        return context


class CategoryListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_categorias_page'
    model = Category
    template_name = 'materials/category_list.html'
    context_object_name = 'categories'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'tracking': 'track_batch',
        'materials': 'materials_count',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .annotate(materials_count=Count('materials'))
            .order_by('name')
        )
        query = self.request.GET.get('q', '').strip()
        tracking = self.request.GET.get('tracking', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query) | Q(description__icontains=query)
            )

        if tracking == 'batch':
            queryset = queryset.filter(track_batch=True)
        elif tracking == 'expiration':
            queryset = queryset.filter(track_expiration=True)
        elif tracking == 'any':
            queryset = queryset.filter(Q(track_batch=True) | Q(track_expiration=True))

        if status == 'active':
            queryset = queryset.filter(is_active=True)
        elif status == 'inactive':
            queryset = queryset.filter(is_active=False)

        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['tracking_filter'] = self.request.GET.get('tracking', '').strip()
        context['status_filter'] = self.request.GET.get('status', '').strip()
        return context


class CategoryCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_categorias_page', 'materials.add_category')
    model = Category
    form_class = CategoryForm
    template_name = 'materials/category_form.html'
    success_url = reverse_lazy('materials:category_list')
    success_message = 'Categoria "%(name)s" cadastrada com sucesso.'


class CategoryUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_categorias_page', 'materials.change_category')
    model = Category
    form_class = CategoryForm
    template_name = 'materials/category_form.html'
    success_url = reverse_lazy('materials:category_list')
    success_message = 'Categoria "%(name)s" atualizada com sucesso.'


class CategoryDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_categorias_page', 'materials.delete_category')
    model = Category
    template_name = 'materials/category_confirm_delete.html'
    context_object_name = 'category'
    success_url = reverse_lazy('materials:category_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Categoria "{name}" excluída com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem materiais vinculados a ela. '
                'Considere desativá-la na edição.',
            )
            return redirect('materials:category_list')


class UnitOfMeasureListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_unidades_page'
    model = UnitOfMeasure
    template_name = 'materials/unit_list.html'
    context_object_name = 'units'
    paginate_by = 15
    sort_fields = {
        'code': 'code',
        'name': 'name',
        'materials': 'materials_count',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .annotate(materials_count=Count('materials'))
            .order_by('name', 'code')
        )
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(code__icontains=query) | Q(name__icontains=query)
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


class UnitOfMeasureCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_unidades_page', 'materials.add_unitofmeasure')
    model = UnitOfMeasure
    form_class = UnitOfMeasureForm
    template_name = 'materials/unit_form.html'
    success_url = reverse_lazy('materials:unit_list')
    success_message = 'Unidade "%(name)s (%(code)s)" cadastrada com sucesso.'


class UnitOfMeasureUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_unidades_page', 'materials.change_unitofmeasure')
    model = UnitOfMeasure
    form_class = UnitOfMeasureForm
    template_name = 'materials/unit_form.html'
    success_url = reverse_lazy('materials:unit_list')
    success_message = 'Unidade "%(name)s (%(code)s)" atualizada com sucesso.'


class UnitOfMeasureDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_unidades_page', 'materials.delete_unitofmeasure')
    model = UnitOfMeasure
    template_name = 'materials/unit_confirm_delete.html'
    context_object_name = 'unit'
    success_url = reverse_lazy('materials:unit_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        label = self.object.full_label
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Unidade "{label}" excluída com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{label}" pois existem materiais vinculados a ela. '
                'Considere desativá-la na edição.',
            )
            return redirect('materials:unit_list')


class MaterialListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_materiais_page'
    model = Material
    template_name = 'materials/material_list.html'
    context_object_name = 'materials'
    paginate_by = 15
    sort_fields = {
        'name': 'name',
        'category': 'category__name',
        'unit': 'unit__code',
        'average_cost': 'average_cost',
        'tracking': 'category__track_batch',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = super().get_queryset().select_related('category', 'unit')
        query = self.request.GET.get('q', '').strip()
        category_id = self.request.GET.get('category', '').strip()
        tracking = self.request.GET.get('tracking', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query)
                | Q(sku__icontains=query)
                | Q(barcode__icontains=query)
                | Q(category__name__icontains=query)
            )

        if category_id.isdigit():
            queryset = queryset.filter(category_id=int(category_id))

        if tracking == 'batch':
            queryset = queryset.filter(category__track_batch=True)
        elif tracking == 'expiration':
            queryset = queryset.filter(category__track_expiration=True)
        elif tracking == 'any':
            queryset = queryset.filter(
                Q(category__track_batch=True) | Q(category__track_expiration=True)
            )

        if status == 'active':
            queryset = queryset.filter(is_active=True)
        elif status == 'inactive':
            queryset = queryset.filter(is_active=False)

        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['category_filter'] = self.request.GET.get('category', '').strip()
        context['tracking_filter'] = self.request.GET.get('tracking', '').strip()
        context['status_filter'] = self.request.GET.get('status', '').strip()
        context['categories'] = Category.objects.order_by('name')
        return context


class MaterialDetailView(PagePermissionMixin, DetailView):
    permission_required = 'core.access_materiais_page'
    model = Material
    template_name = 'materials/material_detail.html'
    context_object_name = 'material'

    def get_queryset(self):
        return super().get_queryset().select_related('category', 'unit')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        balances = (
            self.object.stock_balances.filter(quantity__gt=0)
            .select_related('warehouse')
            .order_by('warehouse__name', 'expiration_date', 'batch_number')
        )
        total_stock = balances.aggregate(total=Sum('quantity'))['total'] or Decimal('0')
        paginator = Paginator(balances, 10)
        page_obj = paginator.get_page(self.request.GET.get('page'))
        context['stock_balances'] = page_obj
        context['page_obj'] = page_obj
        context['total_stock'] = total_stock
        context['total_stock_value'] = (total_stock * self.object.average_cost).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP
        )
        context['extra_profile'] = get_material_extra_profile_context(
            self.object, self.request.user
        )
        context['unit_conversions'] = (
            self.object.unit_conversions.select_related('unit')
            .order_by('-is_default', 'unit__code', 'conversion_factor')
        )
        return context


class MaterialCreateView(
    PagePermissionMixin, CategoryTrackingContextMixin, SuccessMessageMixin, CreateView
):
    permission_required = ('core.access_materiais_page', 'materials.add_material')
    model = Material
    form_class = MaterialForm
    template_name = 'materials/material_form.html'
    success_url = reverse_lazy('materials:list')
    success_message = 'Material "%(name)s" cadastrado com sucesso.'

    def get_success_url(self):
        extra = get_material_extra_profile_context(self.object, self.request.user)
        if extra is not None:
            if extra['can_edit']:
                messages.info(
                    self.request,
                    f'Complete agora o cadastro complementar ({extra["label"]}) para "{self.object.name}".',
                )
                return extra['form_url']
            messages.warning(
                self.request,
                f'Material cadastrado. O cadastro complementar ({extra["label"]}) está pendente de preenchimento.',
            )
            return reverse('materials:detail', args=[self.object.pk])
        return super().get_success_url()


class MaterialUpdateView(
    PagePermissionMixin, CategoryTrackingContextMixin, SuccessMessageMixin, UpdateView
):
    permission_required = ('core.access_materiais_page', 'materials.change_material')
    model = Material
    form_class = MaterialForm
    template_name = 'materials/material_form.html'
    success_url = reverse_lazy('materials:list')
    success_message = 'Material "%(name)s" atualizado com sucesso.'


class MaterialDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_materiais_page', 'materials.delete_material')
    model = Material
    template_name = 'materials/material_confirm_delete.html'
    context_object_name = 'material'
    success_url = reverse_lazy('materials:list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Material "{name}" excluído com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem movimentações ou saldos vinculados. '
                'Considere desativá-lo na edição.',
            )
            return redirect('materials:list')


class MaterialUnitConversionCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_materiais_page', 'materials.change_material')
    model = MaterialUnitConversion
    form_class = MaterialUnitConversionForm
    template_name = 'materials/conversion_form.html'
    success_message = 'Embalagem / conversão cadastrada com sucesso.'

    def dispatch(self, request, *args, **kwargs):
        self.material = get_object_or_404(
            Material.objects.select_related('unit'), pk=kwargs['material_pk']
        )
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['material'] = self.material
        return kwargs

    def form_valid(self, form):
        form.instance.material = self.material
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['material'] = self.material
        return context

    def get_success_url(self):
        return reverse('materials:detail', args=[self.material.pk])


class MaterialUnitConversionUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_materiais_page', 'materials.change_material')
    model = MaterialUnitConversion
    form_class = MaterialUnitConversionForm
    template_name = 'materials/conversion_form.html'
    success_message = 'Embalagem / conversão atualizada com sucesso.'

    def dispatch(self, request, *args, **kwargs):
        self.material = get_object_or_404(
            Material.objects.select_related('unit'), pk=kwargs['material_pk']
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return MaterialUnitConversion.objects.filter(material=self.material)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['material'] = self.material
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['material'] = self.material
        return context

    def get_success_url(self):
        return reverse('materials:detail', args=[self.material.pk])


class MaterialUnitConversionDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_materiais_page', 'materials.change_material')
    model = MaterialUnitConversion
    template_name = 'materials/conversion_confirm_delete.html'
    context_object_name = 'conversion'

    def dispatch(self, request, *args, **kwargs):
        self.material = get_object_or_404(
            Material.objects.select_related('unit'), pk=kwargs['material_pk']
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return MaterialUnitConversion.objects.filter(material=self.material).select_related('unit')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['material'] = self.material
        return context

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, 'Embalagem / conversão excluída com sucesso.')
        return response

    def get_success_url(self):
        return reverse('materials:detail', args=[self.material.pk])


class MaterialSearchAPIView(LoginRequiredMixin, View):
    """
    Endpoint JSON server-side para autocomplete de materiais em entradas, saídas e transferências.
    Suporta busca por nome/SKU/EAN/categoria (?q=), filtro por almoxarifado com saldo (?warehouse=)
    e consulta pontual por ID (?id=).
    """

    MAX_RESULTS = 15
    ALLOWED_PERMS = (
        'core.access_materiais_page',
        'core.access_entrada_materiais_page',
        'core.access_saida_materiais_page',
        'core.access_transferencia_materiais_page',
        'core.access_pedidos_page',
        'core.access_pedidos_compra_page',
        'core.access_atendimento_pedidos_page',
        'core.access_inventario_page',
    )

    def get(self, request):
        if not any(request.user.has_perm(p) for p in self.ALLOWED_PERMS):
            return JsonResponse(
                {'error': 'Você não tem permissão para consultar materiais.'}, status=403
            )

        from apps.inventory.models import StockBalance
        from apps.it_assets.services import (
            get_available_assets_for_material,
            serialize_asset_unit,
        )

        query = request.GET.get('q', '').strip()
        warehouse_id = request.GET.get('warehouse', '').strip()
        material_id = request.GET.get('id', '').strip()

        queryset = (
            Material.objects.filter(is_active=True)
            .select_related('category', 'unit')
            .prefetch_related('unit_conversions__unit')
        )

        if material_id.isdigit():
            queryset = queryset.filter(pk=int(material_id))
        else:
            if query:
                queryset = queryset.filter(
                    Q(name__icontains=query)
                    | Q(sku__icontains=query)
                    | Q(barcode__icontains=query)
                    | Q(category__name__icontains=query)
                )
            if warehouse_id.isdigit():
                queryset = queryset.filter(
                    stock_balances__warehouse_id=int(warehouse_id),
                    stock_balances__quantity__gt=Decimal('0'),
                ).distinct()

        materials = list(queryset.order_by('name')[: self.MAX_RESULTS])

        balances_by_material = {}
        if warehouse_id.isdigit() and materials:
            material_ids = [m.pk for m in materials]
            balances = (
                StockBalance.objects.filter(
                    warehouse_id=int(warehouse_id),
                    material_id__in=material_ids,
                    quantity__gt=Decimal('0'),
                )
                .order_by('expiration_date', 'batch_number')
            )
            for bal in balances:
                balances_by_material.setdefault(bal.material_id, []).append(bal)

        results = []
        for mat in materials:
            mat_balances = balances_by_material.get(mat.pk, [])
            total_available = sum((b.quantity for b in mat_balances), Decimal('0'))
            active_conversions = [
                {
                    'id': conv.pk,
                    'unit_id': conv.unit_id,
                    'unit_code': conv.unit.code,
                    'factor': format_decimal(conv.conversion_factor),
                    'description': conv.description,
                    'label': str(conv),
                    'is_default': conv.is_default,
                }
                for conv in mat.unit_conversions.all()
                if conv.is_active
            ]
            available_assets = []
            if warehouse_id.isdigit():
                available_assets = [
                    serialize_asset_unit(u)
                    for u in get_available_assets_for_material(mat, int(warehouse_id))
                ]
            results.append(
                {
                    'id': mat.pk,
                    'name': mat.name,
                    'sku': mat.sku or '',
                    'label': str(mat),
                    'unit': mat.unit.code,
                    'unit_id': mat.unit_id,
                    'conversions': active_conversions,
                    'available_assets': available_assets,
                    'category': mat.category.name,
                    'track_batch': mat.track_batch,
                    'track_expiration': mat.track_expiration,
                    'average_cost': str(mat.average_cost),
                    'available_stock': format_decimal(total_available) if warehouse_id.isdigit() else None,
                    'balances': [
                        {
                            'batch_number': b.batch_number,
                            'expiration_date': b.expiration_date.isoformat() if b.expiration_date else '',
                            'expiration_display': b.expiration_date.strftime('%d/%m/%Y') if b.expiration_date else '',
                            'quantity': format_decimal(b.quantity),
                            'unit': mat.unit.code,
                        }
                        for b in mat_balances
                    ],
                }
            )

        return JsonResponse({'results': results})


class CategoryQuickCreateAPIView(LoginRequiredMixin, View):
    """Cadastro rápido de Categoria via modal AJAX."""

    def post(self, request):
        if not request.user.has_perm('materials.add_category'):
            return JsonResponse(
                {'error': 'Você não tem permissão para cadastrar categorias.'}, status=403
            )

        name = request.POST.get('name', '').strip()
        if not name:
            return JsonResponse({'error': 'Informe o nome da categoria.'}, status=400)

        if Category.objects.filter(name__iexact=name).exists():
            return JsonResponse({'error': f'Já existe uma categoria chamada "{name}".'}, status=400)

        extra_profile = request.POST.get('extra_profile', '').strip() or EXTRA_PROFILE_NONE
        valid_profiles = {code for code, _ in get_extra_profile_choices()}
        if extra_profile not in valid_profiles:
            extra_profile = EXTRA_PROFILE_NONE

        category = Category.objects.create(
            name=name,
            track_batch=request.POST.get('track_batch') in ('1', 'true', 'on'),
            track_expiration=request.POST.get('track_expiration') in ('1', 'true', 'on'),
            extra_profile=extra_profile,
            is_active=True,
        )
        return JsonResponse(
            {
                'id': category.pk,
                'label': category.name,
                'track_batch': category.track_batch,
                'track_expiration': category.track_expiration,
            },
            status=201,
        )


class UnitQuickCreateAPIView(LoginRequiredMixin, View):
    """Cadastro rápido de Unidade de Medida via modal AJAX."""

    def post(self, request):
        if not request.user.has_perm('materials.add_unitofmeasure'):
            return JsonResponse(
                {'error': 'Você não tem permissão para cadastrar unidades de medida.'}, status=403
            )

        code = request.POST.get('code', '').strip().upper()
        name = request.POST.get('name', '').strip()
        if not code or not name:
            return JsonResponse(
                {'error': 'Informe a sigla e a descrição da unidade de medida.'}, status=400
            )
        if len(code) > 10:
            return JsonResponse({'error': 'A sigla deve ter no máximo 10 caracteres.'}, status=400)

        if UnitOfMeasure.objects.filter(code__iexact=code).exists():
            return JsonResponse(
                {'error': f'Já existe uma unidade de medida com a sigla "{code}".'}, status=400
            )

        unit = UnitOfMeasure.objects.create(code=code, name=name, is_active=True)
        return JsonResponse(
            {'id': unit.pk, 'label': unit.full_label, 'code': unit.code},
            status=201,
        )
