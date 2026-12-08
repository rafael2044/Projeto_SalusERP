from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, ProtectedError, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from apps.core.mixins import PagePermissionMixin, PaginationMixin, SortableListMixin
from apps.core.utils import format_decimal
from apps.materials.models import Category, Material, UnitOfMeasure
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse

from .forms import (
    CancelMovementForm,
    CostCenterForm,
    CostCenterRequestWindowFormSet,
    EntryItemFormSet,
    FulfillRequestHeaderForm,
    InventoryCountAddItemForm,
    InventoryCountStartForm,
    MaterialRequestHeaderForm,
    MovementItemFormSet,
    PurchaseOrderHeaderForm,
    PurchaseOrderItemFormSet,
    RequestItemFormSet,
    RequestReturnHeaderForm,
    StockEntryHeaderForm,
    StockExitHeaderForm,
    StockExitReturnHeaderForm,
    StockReturnHeaderForm,
    StockTransferHeaderForm,
)
from .models import (
    CostCenter,
    InventoryCount,
    InventoryCountItem,
    MaterialRequest,
    PurchaseOrder,
    PurchaseOrderItem,
    StockBalance,
    StockMovement,
    StockMovementItem,
)
from .services import (
    add_inventory_count_item,
    cancel_inventory_count,
    cancel_material_request,
    cancel_movement,
    cancel_purchase_order,
    create_material_request,
    create_purchase_order,
    finalize_inventory_count,
    fulfill_material_request,
    get_active_inventory_lock_summary,
    get_returned_quantities_for_exit,
    get_returned_quantities_for_request,
    register_entry,
    register_exit,
    register_exit_return,
    register_request_return,
    register_return,
    register_transfer,
    save_inventory_counts,
    start_inventory_count,
)


def _get_selected_materials_map(formset, warehouse_id=None):
    """
    Serializa apenas os materiais já selecionados no formset (usado para restaurar
    o estado do autocomplete caso o POST retorne erros de validação).
    """
    selected_ids = set()
    for form in formset:
        raw_val = form.data.get(form.add_prefix('material')) if form.is_bound else None
        if raw_val and str(raw_val).isdigit():
            selected_ids.add(int(raw_val))

    if not selected_ids:
        return {}

    materials = (
        Material.objects.filter(pk__in=selected_ids)
        .select_related('category', 'unit')
        .prefetch_related('unit_conversions__unit')
    )
    balances_by_material = {}
    if warehouse_id and str(warehouse_id).isdigit():
        balances = (
            StockBalance.objects.filter(
                warehouse_id=int(warehouse_id),
                material_id__in=selected_ids,
                quantity__gt=Decimal('0'),
            )
            .order_by('expiration_date', 'batch_number')
        )
        for bal in balances:
            balances_by_material.setdefault(bal.material_id, []).append(bal)

    from apps.it_assets.services import (
        get_available_assets_for_material,
        serialize_asset_unit,
    )

    result = {}
    for m in materials:
        mat_balances = balances_by_material.get(m.pk, [])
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
            for conv in m.unit_conversions.all()
            if conv.is_active
        ]
        available_assets = []
        if warehouse_id and str(warehouse_id).isdigit():
            available_assets = [
                serialize_asset_unit(u)
                for u in get_available_assets_for_material(m, int(warehouse_id))
            ]
        result[str(m.pk)] = {
            'id': m.pk,
            'name': m.name,
            'sku': m.sku or '',
            'label': str(m),
            'unit': m.unit.code,
            'unit_id': m.unit_id,
            'conversions': active_conversions,
            'available_assets': available_assets,
            'category': m.category.name,
            'track_batch': m.track_batch,
            'track_expiration': m.track_expiration,
            'average_cost': str(m.average_cost),
            'available_stock': format_decimal(total_available) if warehouse_id else None,
            'balances': [
                {
                    'batch_number': b.batch_number,
                    'expiration_date': b.expiration_date.isoformat() if b.expiration_date else '',
                    'expiration_display': b.expiration_date.strftime('%d/%m/%Y') if b.expiration_date else '',
                    'quantity': format_decimal(b.quantity),
                    'unit': m.unit.code,
                }
                for b in mat_balances
            ],
        }
    return result


def _extract_valid_items(formset):
    items = []
    for item_form in formset:
        data = item_form.cleaned_data
        if not data or data.get('DELETE') or not data.get('material'):
            continue
        item_dict = {
            'material': data['material'],
            'quantity': data['quantity'],
            'batch_number': data.get('batch_number', ''),
            'expiration_date': data.get('expiration_date'),
        }
        if 'unit_cost' in data:
            item_dict['unit_cost'] = data['unit_cost']
        if 'entry_unit' in data and data['entry_unit']:
            item_dict['entry_unit'] = data['entry_unit']
        if 'conversion_factor' in data and data['conversion_factor']:
            item_dict['conversion_factor'] = data['conversion_factor']
        if data.get('purchase_order_item'):
            item_dict['purchase_order_item'] = data['purchase_order_item']
        if data.get('asset_ids'):
            item_dict['asset_ids'] = data['asset_ids']
        items.append(item_dict)
    return items


def _attach_validation_errors(header_form, exc):
    if hasattr(exc, 'message_dict'):
        for field, errors in exc.message_dict.items():
            target = field if field in header_form.fields else None
            for error in errors:
                header_form.add_error(target, error)
    else:
        for error in exc.messages:
            header_form.add_error(None, error)


class CostCenterListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_setores_page'
    model = CostCenter
    template_name = 'inventory/costcenter_list.html'
    context_object_name = 'cost_centers'
    sort_fields = {
        'name': 'name',
        'code': ('code', True),
        'responsible': 'responsible',
        'exits': 'exits_count',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .annotate(
                exits_count=Count(
                    'movements',
                    filter=Q(
                        movements__movement_type=StockMovement.MovementType.EXIT,
                        movements__status=StockMovement.Status.CONFIRMED,
                    ),
                )
            )
            .prefetch_related('request_windows')
            .order_by('name')
        )
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query)
                | Q(code__icontains=query)
                | Q(responsible__icontains=query)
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


class _CostCenterWindowFormSetMixin:
    def get_window_formset(self):
        if self.request.method == 'POST':
            return CostCenterRequestWindowFormSet(
                self.request.POST, instance=self.object, prefix='windows'
            )
        return CostCenterRequestWindowFormSet(instance=self.object, prefix='windows')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['window_formset'] = kwargs.get('window_formset') or self.get_window_formset()
        return context

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save()
            window_formset = CostCenterRequestWindowFormSet(
                self.request.POST, instance=self.object, prefix='windows'
            )
            if not window_formset.is_valid():
                transaction.set_rollback(True)
                return self.render_to_response(
                    self.get_context_data(form=form, window_formset=window_formset)
                )
            window_formset.save()
        messages.success(self.request, self.success_message % {'name': self.object.name})
        return redirect(self.get_success_url())


class CostCenterCreateView(PagePermissionMixin, _CostCenterWindowFormSetMixin, CreateView):
    permission_required = ('core.access_setores_page', 'inventory.add_costcenter')
    model = CostCenter
    form_class = CostCenterForm
    template_name = 'inventory/costcenter_form.html'
    success_url = reverse_lazy('inventory:costcenter_list')
    success_message = 'Setor / Centro de Custo "%(name)s" cadastrado com sucesso.'


class CostCenterUpdateView(PagePermissionMixin, _CostCenterWindowFormSetMixin, UpdateView):
    permission_required = ('core.access_setores_page', 'inventory.change_costcenter')
    model = CostCenter
    form_class = CostCenterForm
    template_name = 'inventory/costcenter_form.html'
    success_url = reverse_lazy('inventory:costcenter_list')
    success_message = 'Setor / Centro de Custo "%(name)s" atualizado com sucesso.'


class CostCenterToggleRequestsView(PagePermissionMixin, View):
    """Bloqueia ou libera rapidamente a realização de pedidos para um Setor / Centro de Custo."""

    permission_required = ('core.access_setores_page', 'inventory.change_costcenter')

    def post(self, request, pk):
        cc = get_object_or_404(CostCenter, pk=pk)
        cc.allow_requests = not cc.allow_requests
        cc.save(update_fields=['allow_requests', 'updated_at'])
        if cc.allow_requests:
            messages.success(
                request,
                f'Pedidos liberados para o setor "{cc.name}" (conforme os horários configurados).',
            )
        else:
            messages.warning(
                request,
                f'Setor "{cc.name}" bloqueado para novos pedidos.',
            )
        return redirect('inventory:costcenter_list')


class CostCenterDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_setores_page', 'inventory.delete_costcenter')
    model = CostCenter
    template_name = 'inventory/costcenter_confirm_delete.html'
    context_object_name = 'cost_center'
    success_url = reverse_lazy('inventory:costcenter_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(
                request, f'Setor / Centro de Custo "{name}" excluído com sucesso.'
            )
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{name}" pois existem movimentações vinculadas. '
                'Considere desativá-lo na edição.',
            )
            return redirect('inventory:costcenter_list')


class StockBalanceListView(PagePermissionMixin, PaginationMixin, ListView):
    permission_required = 'core.access_saldos_page'
    model = StockBalance
    template_name = 'inventory/balance_list.html'
    context_object_name = 'balances'
    paginate_by = 15

    SORT_FIELDS = {
        'material': 'material__name',
        'warehouse': 'warehouse__name',
        'batch': 'batch_number',
        'expiration': 'expiration_date',
        'quantity': 'quantity',
        'average_cost': 'material__average_cost',
        'total_value': 'computed_total_value',
    }

    EXPIRATION_CHOICES = [
        ('expired', 'Vencidos'),
        ('expiring_30', 'A vencer em até 30 dias'),
        ('expiring_60', 'A vencer em até 60 dias'),
        ('expiring_90', 'A vencer em até 90 dias'),
        ('valid', 'Dentro da validade'),
        ('no_expiration', 'Sem validade'),
    ]

    def _get_sort_params(self):
        sort_key = self.request.GET.get('sort', '').strip()
        sort_dir = self.request.GET.get('dir', 'asc').strip().lower()
        if sort_key not in self.SORT_FIELDS:
            sort_key = ''
        if sort_dir not in ('asc', 'desc'):
            sort_dir = 'asc'
        return sort_key, sort_dir

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related('material', 'material__category', 'material__unit', 'warehouse')
            .annotate(
                computed_total_value=ExpressionWrapper(
                    F('quantity') * F('material__average_cost'),
                    output_field=DecimalField(max_digits=18, decimal_places=4),
                )
            )
        )
        query = self.request.GET.get('q', '').strip()
        warehouse_id = self.request.GET.get('warehouse', '').strip()
        category_id = self.request.GET.get('category', '').strip()
        expiration = self.request.GET.get('expiration', '').strip()
        show_zero = self.request.GET.get('show_zero', '').strip()
        today = timezone.localdate()

        if show_zero != '1':
            queryset = queryset.filter(quantity__gt=Decimal('0'))

        if query:
            queryset = queryset.filter(
                Q(material__name__icontains=query)
                | Q(material__sku__icontains=query)
                | Q(batch_number__icontains=query)
                | Q(warehouse__name__icontains=query)
            )

        if warehouse_id.isdigit():
            queryset = queryset.filter(warehouse_id=int(warehouse_id))

        if category_id.isdigit():
            queryset = queryset.filter(material__category_id=int(category_id))

        if expiration == 'expired':
            queryset = queryset.filter(expiration_date__lt=today)
        elif expiration == 'expiring_30':
            queryset = queryset.filter(
                expiration_date__gte=today,
                expiration_date__lte=today + timedelta(days=30),
            )
        elif expiration == 'expiring_60':
            queryset = queryset.filter(
                expiration_date__gte=today,
                expiration_date__lte=today + timedelta(days=60),
            )
        elif expiration == 'expiring_90':
            queryset = queryset.filter(
                expiration_date__gte=today,
                expiration_date__lte=today + timedelta(days=90),
            )
        elif expiration == 'valid':
            queryset = queryset.filter(expiration_date__gte=today)
        elif expiration == 'no_expiration':
            queryset = queryset.filter(expiration_date__isnull=True)

        sort_key, sort_dir = self._get_sort_params()
        if sort_key:
            field_name = self.SORT_FIELDS[sort_key]
            if sort_key == 'expiration':
                order_expr = (
                    F('expiration_date').desc(nulls_last=True)
                    if sort_dir == 'desc'
                    else F('expiration_date').asc(nulls_last=True)
                )
                queryset = queryset.order_by(order_expr, 'material__name', 'warehouse__name', 'id')
            else:
                prefix = '-' if sort_dir == 'desc' else ''
                queryset = queryset.order_by(f'{prefix}{field_name}', 'material__name', 'id')

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        sort_key, sort_dir = self._get_sort_params()

        # Monta URLs de ordenação preservando filtros ativos e resetando a página
        sort_urls = {}
        for col in self.SORT_FIELDS:
            params = self.request.GET.copy()
            params.pop('page', None)
            next_dir = 'desc' if (sort_key == col and sort_dir == 'asc') else 'asc'
            params['sort'] = col
            params['dir'] = next_dir
            sort_urls[col] = f'?{params.urlencode()}'

        context['search_query'] = self.request.GET.get('q', '').strip()
        context['warehouse_filter'] = self.request.GET.get('warehouse', '').strip()
        context['category_filter'] = self.request.GET.get('category', '').strip()
        context['expiration_filter'] = self.request.GET.get('expiration', '').strip()
        context['expiration_choices'] = self.EXPIRATION_CHOICES
        context['show_zero'] = self.request.GET.get('show_zero', '').strip()
        context['current_sort'] = sort_key
        context['current_dir'] = sort_dir
        context['sort_urls'] = sort_urls
        context['today'] = timezone.localdate()
        context['warehouses'] = Warehouse.objects.order_by('name')
        context['categories'] = Category.objects.order_by('name')
        return context


class StockMovementListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_movimentacoes_page'
    model = StockMovement
    template_name = 'inventory/movement_list.html'
    context_object_name = 'movements'
    paginate_by = 15
    sort_fields = {
        'date': 'created_at',
        'type': 'movement_type',
        'origin': ('source_warehouse__name', True),
        'total_cost': 'total_cost',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related(
                'supplier',
                'collaborator',
                'source_warehouse',
                'destination_warehouse',
                'cost_center',
                'source_movement',
                'created_by',
                'cancelled_by',
                'invoice',
            )
            .prefetch_related('items__material__unit', 'return_movements__items')
        )
        query = self.request.GET.get('q', '').strip()
        movement_type = self.request.GET.get('type', '').strip()
        exit_type = self.request.GET.get('exit_type', '').strip()
        status = self.request.GET.get('status', '').strip()
        warehouse_id = self.request.GET.get('warehouse', '').strip()
        cost_center_id = self.request.GET.get('cost_center', '').strip()

        if query:
            queryset = queryset.filter(
                Q(document_number__icontains=query)
                | Q(invoice__number__icontains=query)
                | Q(invoice__series__icontains=query)
                | Q(supplier__name__icontains=query)
                | Q(collaborator__username__icontains=query)
                | Q(collaborator__first_name__icontains=query)
                | Q(collaborator__last_name__icontains=query)
                | Q(cost_center__name__icontains=query)
                | Q(cost_center__code__icontains=query)
                | Q(recipient__icontains=query)
                | Q(notes__icontains=query)
                | Q(items__material__name__icontains=query)
                | Q(items__material__sku__icontains=query)
                | Q(items__batch_number__icontains=query)
            ).distinct()

        if movement_type in dict(StockMovement.MovementType.choices):
            queryset = queryset.filter(movement_type=movement_type)

        if exit_type in dict(StockMovement.ExitType.choices):
            queryset = queryset.filter(
                movement_type=StockMovement.MovementType.EXIT,
                exit_type=exit_type,
            )

        if status in (
            StockMovement.Status.CONFIRMED,
            StockMovement.Status.CANCELLED,
        ):
            queryset = queryset.filter(status=status)

        if warehouse_id.isdigit():
            wid = int(warehouse_id)
            queryset = queryset.filter(
                Q(source_warehouse_id=wid) | Q(destination_warehouse_id=wid)
            )

        if cost_center_id.isdigit():
            queryset = queryset.filter(cost_center_id=int(cost_center_id))

        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['type_filter'] = self.request.GET.get('type', '').strip()
        context['exit_type_filter'] = self.request.GET.get('exit_type', '').strip()
        context['exit_type_choices'] = StockMovement.ExitType.choices
        context['status_filter'] = self.request.GET.get('status', '').strip()
        context['warehouse_filter'] = self.request.GET.get('warehouse', '').strip()
        context['cost_center_filter'] = self.request.GET.get('cost_center', '').strip()
        context['warehouses'] = Warehouse.objects.order_by('name')
        context['cost_centers'] = CostCenter.objects.order_by('name')
        return context


class StockMovementDetailView(PagePermissionMixin, DetailView):
    permission_required = 'core.access_movimentacoes_page'
    model = StockMovement
    template_name = 'inventory/movement_detail.html'
    context_object_name = 'movement'

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                'supplier',
                'collaborator',
                'source_warehouse',
                'destination_warehouse',
                'cost_center',
                'source_request',
                'source_movement',
                'fulfillment_request',
                'created_by',
                'cancelled_by',
                'invoice',
            )
            .prefetch_related(
                'items__material__unit',
                'items__entry_unit',
                'items__it_asset_logs__asset',
                'return_movements__items__material__unit',
            )
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['cancel_form'] = CancelMovementForm()
        context['invoice'] = getattr(self.object, 'invoice', None)
        context['material_request'] = (
            self.object.fulfillment_request or self.object.source_request
        )
        linked_returns = list(self.object.return_movements.order_by('-created_at', '-id'))
        context['linked_returns'] = linked_returns
        context['has_pending_return'] = (
            self.object.can_receive_return and self.object.return_status != 'RETURNED'
        )
        return context


class StockMovementCancelView(PagePermissionMixin, View):
    permission_required = ('core.access_movimentacoes_page', 'inventory.change_stockmovement')
    def post(self, request, pk):
        movement = get_object_or_404(StockMovement, pk=pk)
        form = CancelMovementForm(request.POST)
        reason = form.cleaned_data.get('cancellation_reason', '') if form.is_valid() else ''

        try:
            cancel_movement(movement=movement, user=request.user, reason=reason)
        except ValidationError as exc:
            for error in exc.messages:
                messages.error(request, error)
            return redirect('inventory:movement_detail', pk=movement.pk)

        messages.success(
            request,
            f'Movimentação #{movement.pk} cancelada e todos os saldos foram estornados com sucesso.',
        )
        return redirect('inventory:movement_detail', pk=movement.pk)


class StockEntryView(PagePermissionMixin, View):
    permission_required = ('core.access_entrada_materiais_page', 'inventory.add_stockmovement')
    template_name = 'inventory/entry_form.html'

    def _build_context(self, form, formset):
        return {
            'form': form,
            'formset': formset,
            'today': timezone.localdate(),
            'selected_materials_map': _get_selected_materials_map(formset),
            'quick_categories': Category.objects.filter(is_active=True).order_by('name'),
            'quick_units': UnitOfMeasure.objects.filter(is_active=True).order_by('name', 'code'),
        }

    def get(self, request):
        initial = {}
        raw_entry_type = request.GET.get('entry_type', '').strip()
        raw_po = request.GET.get('purchase_order', '').strip()
        if raw_entry_type in dict(StockMovement.EntryType.choices):
            initial['entry_type'] = raw_entry_type
        if raw_po.isdigit():
            initial['entry_type'] = StockMovement.EntryType.BY_ORDER
            initial['purchase_order'] = int(raw_po)
        form = StockEntryHeaderForm(initial=initial)
        formset = EntryItemFormSet(prefix='items')
        return render(request, self.template_name, self._build_context(form, formset))

    def post(self, request):
        form = StockEntryHeaderForm(request.POST)
        formset = EntryItemFormSet(request.POST, prefix='items')

        if form.is_valid() and formset.is_valid():
            items = _extract_valid_items(formset)
            invoice_data = {
                'number': form.cleaned_data['invoice_number'],
                'series': form.cleaned_data.get('invoice_series', ''),
                'issue_date': form.cleaned_data['issue_date'],
                'due_date': form.cleaned_data.get('due_date'),
                'received_date': form.cleaned_data['received_date'],
                'discount': form.cleaned_data['discount'],
                'freight': form.cleaned_data['freight'],
                'notes': form.cleaned_data.get('notes', ''),
            }
            try:
                movement = register_entry(
                    supplier=form.cleaned_data.get('supplier'),
                    destination_warehouse=form.cleaned_data['destination_warehouse'],
                    entry_type=form.cleaned_data['entry_type'],
                    source_movement=form.cleaned_data.get('source_movement'),
                    purchase_order=form.cleaned_data.get('purchase_order'),
                    items=items,
                    user=request.user,
                    invoice_data=invoice_data,
                )
            except ValidationError as exc:
                _attach_validation_errors(form, exc)
            else:
                doc_part = f' (Doc {movement.document_number})' if movement.document_number else ''
                messages.success(
                    request,
                    f'Entrada #{movement.pk}{doc_part} registrada com {len(items)} '
                    f'{"item" if len(items) == 1 else "itens"} em '
                    f'"{movement.destination_warehouse.name}".',
                )
                return redirect('inventory:movement_detail', pk=movement.pk)

        return render(request, self.template_name, self._build_context(form, formset))

class StockExitView(PagePermissionMixin, View):
    permission_required = ('core.access_saida_materiais_page', 'inventory.add_stockmovement')
    template_name = 'inventory/exit_form.html'

    def _build_context(self, form, formset):
        source_id = form.data.get('source_warehouse') if form.is_bound else None
        return {
            'form': form,
            'formset': formset,
            'selected_materials_map': _get_selected_materials_map(formset, source_id),
        }

    def get(self, request):
        initial = {}
        raw_exit_type = request.GET.get('exit_type', '').strip()
        if raw_exit_type in dict(StockMovement.ExitType.choices):
            initial['exit_type'] = raw_exit_type
        form = StockExitHeaderForm(initial=initial)
        formset = MovementItemFormSet(prefix='items')
        return render(request, self.template_name, self._build_context(form, formset))

    def post(self, request):
        form = StockExitHeaderForm(request.POST)
        formset = MovementItemFormSet(request.POST, prefix='items')

        if form.is_valid() and formset.is_valid():
            items = _extract_valid_items(formset)
            try:
                movement = register_exit(
                    source_warehouse=form.cleaned_data['source_warehouse'],
                    exit_type=form.cleaned_data['exit_type'],
                    cost_center=form.cleaned_data.get('cost_center'),
                    collaborator=form.cleaned_data.get('collaborator'),
                    supplier=form.cleaned_data.get('supplier'),
                    expected_return_date=form.cleaned_data.get('expected_return_date'),
                    items=items,
                    user=request.user,
                    recipient=form.cleaned_data.get('recipient', ''),
                    document_number=form.cleaned_data.get('document_number', ''),
                    notes=form.cleaned_data.get('notes', ''),
                )
            except ValidationError as exc:
                _attach_validation_errors(form, exc)
            else:
                messages.success(
                    request,
                    f'Saída #{movement.pk} registrada com {len(items)} '
                    f'{"item" if len(items) == 1 else "itens"} de '
                    f'"{movement.source_warehouse.name}".',
                )
                return redirect('inventory:movement_detail', pk=movement.pk)

        return render(request, self.template_name, self._build_context(form, formset))


class StockExitReturnView(PagePermissionMixin, View):
    permission_required = 'inventory.add_stockmovement'
    template_name = 'inventory/exit_return_form.html'

    def has_permission(self):
        user = self.request.user
        if not user.has_perm('inventory.add_stockmovement'):
            return False
        return (
            user.has_perm('core.access_movimentacoes_page')
            or user.has_perm('core.access_emprestimos_page')
        )

    def _get_exit_movement(self, pk):
        return get_object_or_404(
            StockMovement.objects.select_related(
                'source_warehouse', 'cost_center', 'collaborator', 'supplier'
            ).prefetch_related('items__material__unit'),
            pk=pk,
        )

    def _build_rows(self, source_movement, post_data=None):
        returned_map = get_returned_quantities_for_exit(source_movement)
        rows = []
        for item in source_movement.items.all():
            key = (item.material_id, item.batch_number, item.expiration_date)
            already = returned_map.get(key, Decimal('0'))
            remaining = max(Decimal('0'), item.quantity - already)
            if post_data is not None:
                qty_val = post_data.get(f'return_{item.pk}', '0')
            else:
                qty_val = format_decimal(remaining)
            rows.append(
                {
                    'item': item,
                    'already_returned': already,
                    'already_returned_display': format_decimal(already),
                    'remaining': remaining,
                    'remaining_display': format_decimal(remaining),
                    'qty_val': qty_val,
                }
            )
        return rows

    def get(self, request, pk):
        source_movement = self._get_exit_movement(pk)
        if not source_movement.can_receive_return:
            messages.error(request, 'Esta movimentação não permite registro de devolução.')
            return redirect('inventory:movement_detail', pk=source_movement.pk)

        form = StockExitReturnHeaderForm(
            initial={'destination_warehouse': source_movement.source_warehouse_id}
        )
        rows = self._build_rows(source_movement)
        return render(
            request,
            self.template_name,
            {'source_movement': source_movement, 'form': form, 'rows': rows},
        )

    def post(self, request, pk):
        source_movement = self._get_exit_movement(pk)
        if not source_movement.can_receive_return:
            messages.error(request, 'Esta movimentação não permite registro de devolução.')
            return redirect('inventory:movement_detail', pk=source_movement.pk)

        form = StockExitReturnHeaderForm(request.POST)
        rows = self._build_rows(source_movement, post_data=request.POST)
        items_data = {}
        parse_errors = []

        for row in rows:
            item = row['item']
            if row['remaining'] <= Decimal('0'):
                continue
            raw_qty = (request.POST.get(f'return_{item.pk}') or '0').strip().replace(',', '.')
            try:
                qty = Decimal(raw_qty)
            except InvalidOperation:
                parse_errors.append(
                    f'Quantidade devolvida inválida para "{item.material.name}".'
                )
                continue
            items_data[item.pk] = qty

        if parse_errors:
            for err in parse_errors:
                form.add_error(None, err)
        elif form.is_valid():
            try:
                movement = register_exit_return(
                    source_movement=source_movement,
                    items_data=items_data,
                    user=request.user,
                    destination_warehouse=form.cleaned_data['destination_warehouse'],
                    document_number=form.cleaned_data.get('document_number', ''),
                    notes=form.cleaned_data.get('notes', ''),
                )
            except ValidationError as exc:
                _attach_validation_errors(form, exc)
            else:
                messages.success(
                    request,
                    f'Devolução #{movement.pk} registrada com sucesso para a Saída #{source_movement.pk}.',
                )
                return redirect('inventory:movement_detail', pk=source_movement.pk)

        return render(
            request,
            self.template_name,
            {'source_movement': source_movement, 'form': form, 'rows': rows},
        )


class LoanListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_emprestimos_page'
    model = StockMovement
    template_name = 'inventory/loan_list.html'
    context_object_name = 'loans'
    paginate_by = 15
    sort_fields = {
        'date': 'created_at',
        'destination': 'destination',
        'expected_return': 'expected_return_date',
        'status': 'return_status',
    }

    def _base_loans_qs(self):
        return (
            StockMovement.objects.filter(
                movement_type=StockMovement.MovementType.EXIT,
                exit_type=StockMovement.ExitType.LOAN,
                status=StockMovement.Status.CONFIRMED,
            )
            .select_related('source_warehouse', 'collaborator', 'supplier', 'created_by')
            .prefetch_related('items__material__unit', 'return_movements__items')
        )

    def _filter_by_loan_status(self, loans_list, status_filter):
        if status_filter == 'OPEN':
            return [m for m in loans_list if m.return_status in ('PENDING', 'PARTIAL')]
        if status_filter == 'OVERDUE':
            return [m for m in loans_list if m.is_loan_overdue]
        if status_filter == 'PARTIAL':
            return [m for m in loans_list if m.return_status == 'PARTIAL']
        if status_filter == 'RETURNED':
            return [m for m in loans_list if m.return_status == 'RETURNED']
        return loans_list

    def get_queryset(self):
        queryset = self._base_loans_qs()
        query = self.request.GET.get('q', '').strip()
        warehouse_id = self.request.GET.get('warehouse', '').strip()
        status_filter = self.request.GET.get('loan_status', 'OPEN').strip()

        if query:
            queryset = queryset.filter(
                Q(document_number__icontains=query)
                | Q(collaborator__username__icontains=query)
                | Q(collaborator__first_name__icontains=query)
                | Q(collaborator__last_name__icontains=query)
                | Q(supplier__name__icontains=query)
                | Q(recipient__icontains=query)
                | Q(items__material__name__icontains=query)
                | Q(items__material__sku__icontains=query)
            ).distinct()

        if warehouse_id.isdigit():
            queryset = queryset.filter(source_warehouse_id=int(warehouse_id))

        # Ordena por urgência padrão ou pela coluna clicada pelo usuário
        loans = list(queryset)
        sort_key, sort_dir = self.get_sort_params()
        reverse_flag = sort_dir == 'desc'
        if sort_key == 'date':
            loans.sort(key=lambda m: (m.created_at, m.pk), reverse=reverse_flag)
        elif sort_key == 'destination':
            loans.sort(
                key=lambda m: (
                    (
                        (m.collaborator.get_full_name() or m.collaborator.username)
                        if m.collaborator_id
                        else (m.supplier.name if m.supplier_id else m.recipient or '')
                    ).lower(),
                    m.pk,
                ),
                reverse=reverse_flag,
            )
        elif sort_key == 'expected_return':
            with_date = [m for m in loans if m.expected_return_date is not None]
            without_date = [m for m in loans if m.expected_return_date is None]
            with_date.sort(key=lambda m: (m.expected_return_date, m.pk), reverse=reverse_flag)
            loans = with_date + without_date
        elif sort_key == 'status':
            order_map = {'PENDING': 0, 'PARTIAL': 1, 'RETURNED': 2}
            loans.sort(
                key=lambda m: (order_map.get(m.return_status, 9), m.pk),
                reverse=reverse_flag,
            )
        else:
            loans.sort(
                key=lambda m: (
                    m.return_status == 'RETURNED',
                    m.expected_return_date is None,
                    m.expected_return_date or date.max,
                    -m.pk,
                )
            )
        return self._filter_by_loan_status(loans, status_filter)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        all_loans = list(self._base_loans_qs())
        context['open_count'] = sum(
            1 for m in all_loans if m.return_status in ('PENDING', 'PARTIAL')
        )
        context['overdue_count'] = sum(1 for m in all_loans if m.is_loan_overdue)
        context['returned_count'] = sum(1 for m in all_loans if m.return_status == 'RETURNED')
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['warehouse_filter'] = self.request.GET.get('warehouse', '').strip()
        context['loan_status_filter'] = self.request.GET.get('loan_status', 'OPEN').strip()
        context['warehouses'] = Warehouse.objects.order_by('name')
        return context


class PendingLoanDetailAPIView(LoginRequiredMixin, View):
    """
    Endpoint JSON leve que retorna os detalhes e os itens com saldo pendente
    de um Empréstimo de Saída, usado para preenchimento automático na tela de Entrada.
    """

    def get(self, request, pk):
        if not (
            request.user.has_perm('core.access_entrada_materiais_page')
            or request.user.has_perm('core.access_emprestimos_page')
        ):
            return JsonResponse(
                {'error': 'Você não tem permissão para consultar empréstimos.'}, status=403
            )

        loan = get_object_or_404(
            StockMovement.objects.select_related(
                'source_warehouse', 'supplier', 'collaborator'
            ).prefetch_related('items__material__category', 'items__material__unit'),
            pk=pk,
            movement_type=StockMovement.MovementType.EXIT,
            exit_type=StockMovement.ExitType.LOAN,
            status=StockMovement.Status.CONFIRMED,
        )
        returned_map = get_returned_quantities_for_exit(loan)
        pending_items = []
        for item in loan.items.all():
            key = (item.material_id, item.batch_number, item.expiration_date)
            already = returned_map.get(key, Decimal('0'))
            remaining = item.quantity - already
            if remaining <= Decimal('0'):
                continue
            mat = item.material
            pending_items.append(
                {
                    'material': {
                        'id': mat.pk,
                        'name': mat.name,
                        'sku': mat.sku or '',
                        'label': str(mat),
                        'unit': mat.unit.code,
                        'unit_id': mat.unit_id,
                        'category': mat.category.name,
                        'track_batch': mat.track_batch,
                        'track_expiration': mat.track_expiration,
                        'average_cost': str(mat.average_cost),
                        'conversions': [],
                    },
                    'batch_number': item.batch_number,
                    'expiration_date': (
                        item.expiration_date.isoformat() if item.expiration_date else ''
                    ),
                    'remaining': format_decimal(remaining),
                    'original_unit_cost': str(item.unit_cost),
                }
            )

        return JsonResponse(
            {
                'id': loan.pk,
                'document_number': loan.document_number,
                'source_warehouse_id': loan.source_warehouse_id,
                'supplier_id': loan.supplier_id,
                'supplier_name': loan.supplier.name if loan.supplier else '',
                'collaborator_name': (
                    (loan.collaborator.get_full_name() or loan.collaborator.username)
                    if loan.collaborator
                    else ''
                ),
                'expected_return_date': (
                    loan.expected_return_date.isoformat() if loan.expected_return_date else ''
                ),
                'items': pending_items,
            }
        )


class StockTransferView(PagePermissionMixin, View):
    permission_required = ('core.access_transferencia_materiais_page', 'inventory.add_stockmovement')
    template_name = 'inventory/transfer_form.html'

    def _build_context(self, form, formset):
        source_id = form.data.get('source_warehouse') if form.is_bound else None
        return {
            'form': form,
            'formset': formset,
            'selected_materials_map': _get_selected_materials_map(formset, source_id),
        }

    def get(self, request):
        form = StockTransferHeaderForm()
        formset = MovementItemFormSet(prefix='items')
        return render(request, self.template_name, self._build_context(form, formset))

    def post(self, request):
        form = StockTransferHeaderForm(request.POST)
        formset = MovementItemFormSet(request.POST, prefix='items')

        if form.is_valid() and formset.is_valid():
            items = _extract_valid_items(formset)
            try:
                movement = register_transfer(
                    source_warehouse=form.cleaned_data['source_warehouse'],
                    destination_warehouse=form.cleaned_data['destination_warehouse'],
                    items=items,
                    user=request.user,
                    document_number=form.cleaned_data.get('document_number', ''),
                    notes=form.cleaned_data.get('notes', ''),
                )
            except ValidationError as exc:
                _attach_validation_errors(form, exc)
            else:
                messages.success(
                    request,
                    f'Transferência #{movement.pk} registrada com {len(items)} '
                    f'{"item" if len(items) == 1 else "itens"} de '
                    f'"{movement.source_warehouse.name}" para '
                    f'"{movement.destination_warehouse.name}".',
                )
                return redirect('inventory:movement_detail', pk=movement.pk)

        return render(request, self.template_name, self._build_context(form, formset))


class StockReturnView(PagePermissionMixin, View):
    permission_required = 'inventory.add_stockmovement'
    template_name = 'inventory/return_form.html'
    request_return_template_name = 'inventory/return_request_form.html'

    def has_permission(self):
        user = self.request.user
        if not user.has_perm('inventory.add_stockmovement'):
            return False
        return (
            user.has_perm('core.access_pedidos_page')
            or user.has_perm('core.access_atendimento_pedidos_page')
        )

    def _build_context(self, form, formset):
        cost_centers = (
            CostCenter.objects.filter(is_active=True)
            .prefetch_related('request_windows')
            .order_by('name')
        )
        cc_status_map = {}
        for cc in cost_centers:
            allowed, reason = cc.check_request_allowed()
            cc_status_map[str(cc.pk)] = {
                'allowed': allowed,
                'reason': reason,
                'schedule': cc.get_request_schedule_summary(),
                'allow_requests': cc.allow_requests,
            }
        return {
            'form': form,
            'formset': formset,
            'selected_materials_map': _get_selected_materials_map(formset),
            'cost_center_status_map': cc_status_map,
        }

    def _get_source_request(self, request):
        req_id = (request.POST.get('source_request_id') or request.GET.get('request') or '').strip()
        if not req_id.isdigit():
            return None
        return get_object_or_404(
            MaterialRequest.objects.select_related('cost_center', 'warehouse', 'requested_by')
            .prefetch_related('items__material__category'),
            pk=int(req_id),
        )

    def _build_request_return_rows(self, mat_req, post_data=None):
        returned_map = get_returned_quantities_for_request(mat_req)
        rows = []
        mov_items = (
            StockMovementItem.objects.filter(
                movement__fulfillment_request=mat_req,
                movement__status=StockMovement.Status.CONFIRMED,
            )
            .select_related('material', 'movement')
            .order_by('id')
        )
        for mov_item in mov_items:
            key = (mov_item.material_id, mov_item.batch_number, mov_item.expiration_date)
            already_returned = returned_map.get(key, Decimal('0'))
            remaining = max(Decimal('0'), mov_item.quantity - already_returned)
            if post_data is not None:
                qty_val = post_data.get(f'return_{mov_item.pk}', '0')
            else:
                qty_val = '0'
            rows.append(
                {
                    'item': mov_item,
                    'fulfilled_display': format_decimal(mov_item.quantity),
                    'already_returned_display': format_decimal(already_returned),
                    'remaining': remaining,
                    'remaining_display': format_decimal(remaining),
                    'qty_val': qty_val,
                }
            )
        return rows

    def get(self, request):
        mat_req = self._get_source_request(request)
        if mat_req:
            if not mat_req.is_fulfilled:
                messages.error(request, 'Apenas pedidos atendidos podem receber devolução.')
                return redirect('inventory:request_detail', pk=mat_req.pk)

            form = RequestReturnHeaderForm(
                initial={'recipient': mat_req.requested_by.get_full_name() or mat_req.requested_by.username}
            )
            rows = self._build_request_return_rows(mat_req)
            return render(
                request,
                self.request_return_template_name,
                {'material_request': mat_req, 'form': form, 'rows': rows},
            )

        form = StockReturnHeaderForm()
        formset = MovementItemFormSet(prefix='items')
        return render(request, self.template_name, self._build_context(form, formset))

    def post(self, request):
        mat_req = self._get_source_request(request)
        if mat_req:
            form = RequestReturnHeaderForm(request.POST)
            rows = self._build_request_return_rows(mat_req, post_data=request.POST)
            items_data = {}
            parse_errors = []

            for row in rows:
                item = row['item']
                raw_qty = (request.POST.get(f'return_{item.pk}') or '0').strip().replace(',', '.')
                try:
                    qty = Decimal(raw_qty)
                except InvalidOperation:
                    parse_errors.append(f'Quantidade inválida para "{item.material.name}".')
                    continue
                items_data[item.pk] = qty

            if parse_errors:
                for err in parse_errors:
                    form.add_error(None, err)
            elif form.is_valid():
                try:
                    movement = register_request_return(
                        material_request=mat_req,
                        items_data=items_data,
                        user=request.user,
                        recipient=form.cleaned_data.get('recipient', ''),
                        notes=form.cleaned_data.get('notes', ''),
                    )
                except ValidationError as exc:
                    _attach_validation_errors(form, exc)
                else:
                    messages.success(
                        request,
                        f'Devolução #{movement.pk} referente ao Pedido #{mat_req.pk} registrada com sucesso.',
                    )
                    return redirect('inventory:request_detail', pk=mat_req.pk)

            return render(
                request,
                self.request_return_template_name,
                {'material_request': mat_req, 'form': form, 'rows': rows},
            )

        form = StockReturnHeaderForm(request.POST)
        formset = MovementItemFormSet(request.POST, prefix='items')

        if form.is_valid() and formset.is_valid():
            items = _extract_valid_items(formset)
            try:
                movement = register_return(
                    destination_warehouse=form.cleaned_data['destination_warehouse'],
                    cost_center=form.cleaned_data['cost_center'],
                    items=items,
                    user=request.user,
                    recipient=form.cleaned_data.get('recipient', ''),
                    document_number=form.cleaned_data.get('document_number', ''),
                    notes=form.cleaned_data.get('notes', ''),
                )
            except ValidationError as exc:
                _attach_validation_errors(form, exc)
            else:
                messages.success(
                    request,
                    f'Devolução #{movement.pk} registrada com {len(items)} '
                    f'{"item" if len(items) == 1 else "itens"} em '
                    f'"{movement.destination_warehouse.name}".',
                )
                return redirect('inventory:movement_detail', pk=movement.pk)

        return render(request, self.template_name, self._build_context(form, formset))


class MaterialRequestListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_pedidos_page'
    model = MaterialRequest
    template_name = 'inventory/request_list.html'
    context_object_name = 'material_requests'
    sort_fields = {
        'date': 'created_at',
        'warehouse': 'warehouse__name',
        'status': 'status',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related(
                'cost_center',
                'destination_warehouse',
                'warehouse',
                'requested_by',
                'fulfilled_by',
            )
            .prefetch_related('items__material')
        )
        query = self.request.GET.get('q', '').strip()
        request_type = self.request.GET.get('request_type', '').strip()
        status = self.request.GET.get('status', '').strip()
        warehouse_id = self.request.GET.get('warehouse', '').strip()
        cost_center_id = self.request.GET.get('cost_center', '').strip()

        if query:
            queryset = queryset.filter(
                Q(notes__icontains=query)
                | Q(cost_center__name__icontains=query)
                | Q(destination_warehouse__name__icontains=query)
                | Q(warehouse__name__icontains=query)
                | Q(items__material__name__icontains=query)
            ).distinct()

        if request_type in dict(MaterialRequest.RequestType.choices):
            queryset = queryset.filter(request_type=request_type)

        if status in dict(MaterialRequest.Status.choices):
            queryset = queryset.filter(status=status)

        if warehouse_id.isdigit():
            wid = int(warehouse_id)
            queryset = queryset.filter(
                Q(warehouse_id=wid) | Q(destination_warehouse_id=wid)
            )

        if cost_center_id.isdigit():
            queryset = queryset.filter(cost_center_id=int(cost_center_id))

        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['request_type_filter'] = self.request.GET.get('request_type', '').strip()
        context['status_filter'] = self.request.GET.get('status', '').strip()
        context['warehouse_filter'] = self.request.GET.get('warehouse', '').strip()
        context['cost_center_filter'] = self.request.GET.get('cost_center', '').strip()
        context['warehouses'] = Warehouse.objects.order_by('name')
        context['cost_centers'] = CostCenter.objects.order_by('name')
        context['status_choices'] = MaterialRequest.Status.choices
        context['type_choices'] = MaterialRequest.RequestType.choices
        return context


class MaterialRequestCreateView(PagePermissionMixin, View):
    permission_required = 'core.access_pedidos_page'
    template_name = 'inventory/request_form.html'

    def _build_context(self, form, formset):
        cost_centers = (
            CostCenter.objects.filter(is_active=True)
            .prefetch_related('request_windows')
            .order_by('name')
        )
        cc_status_map = {}
        for cc in cost_centers:
            allowed, reason = cc.check_request_allowed()
            cc_status_map[str(cc.pk)] = {
                'allowed': allowed,
                'reason': reason,
                'schedule': cc.get_request_schedule_summary(),
                'allow_requests': cc.allow_requests,
            }
        return {
            'form': form,
            'formset': formset,
            'selected_materials_map': _get_selected_materials_map(formset),
            'cost_center_status_map': cc_status_map,
        }

    def get(self, request):
        form = MaterialRequestHeaderForm()
        formset = RequestItemFormSet(prefix='items')
        return render(request, self.template_name, self._build_context(form, formset))

    def post(self, request):
        form = MaterialRequestHeaderForm(request.POST)
        formset = RequestItemFormSet(request.POST, prefix='items')

        if form.is_valid() and formset.is_valid():
            items = []
            for item_form in formset:
                data = item_form.cleaned_data
                if not data or data.get('DELETE') or not data.get('material'):
                    continue
                items.append(
                    {
                        'material': data['material'],
                        'requested_quantity': data['requested_quantity'],
                    }
                )
            try:
                mat_req = create_material_request(
                    request_type=form.cleaned_data['request_type'],
                    cost_center=form.cleaned_data.get('cost_center'),
                    destination_warehouse=form.cleaned_data.get('destination_warehouse'),
                    warehouse=form.cleaned_data['warehouse'],
                    items=items,
                    user=request.user,
                    notes=form.cleaned_data.get('notes', ''),
                )
            except ValidationError as exc:
                _attach_validation_errors(form, exc)
            else:
                messages.success(
                    request,
                    f'Pedido #{mat_req.pk} registrado com {len(items)} '
                    f'{"item" if len(items) == 1 else "itens"}.',
                )
                return redirect('inventory:request_detail', pk=mat_req.pk)

        return render(request, self.template_name, self._build_context(form, formset))


class MaterialRequestDetailView(LoginRequiredMixin, DetailView):
    model = MaterialRequest
    template_name = 'inventory/request_detail.html'
    context_object_name = 'material_request'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not (
            request.user.has_perm('core.access_pedidos_page')
            or request.user.has_perm('core.access_atendimento_pedidos_page')
        ):
            raise PermissionDenied()
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                'cost_center',
                'destination_warehouse',
                'warehouse',
                'requested_by',
                'fulfilled_by',
            )
            .prefetch_related('items__material')
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        mat_req = self.object
        returned_map = get_returned_quantities_for_request(mat_req) if mat_req.is_fulfilled else {}

        fulfillment_movements = list(
            mat_req.fulfillment_movements.filter(status=StockMovement.Status.CONFIRMED)
            .select_related('created_by')
            .prefetch_related('items__material')
            .order_by('created_at', 'id')
        )

        mov_items_by_mat = {}
        for mov in fulfillment_movements:
            for mi in mov.items.all():
                mov_items_by_mat.setdefault(mi.material_id, []).append(mi)

        item_rows = []
        has_returnable = False
        for item in mat_req.items.all():
            allocs = mov_items_by_mat.get(item.material_id, [])
            returned_qty = Decimal('0')
            seen_keys = set()
            if allocs:
                for mi in allocs:
                    key = (mi.material_id, mi.batch_number, mi.expiration_date)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        returned_qty += returned_map.get(key, Decimal('0'))
            else:
                key = (item.material_id, item.batch_number, item.expiration_date)
                returned_qty = returned_map.get(key, Decimal('0'))

            remaining = max(Decimal('0'), item.fulfilled_quantity - returned_qty)
            if remaining > Decimal('0'):
                has_returnable = True
            item_rows.append(
                {
                    'item': item,
                    'allocations': allocs,
                    'returned_qty': returned_qty,
                }
            )
        context['item_rows'] = item_rows
        context['fulfillment_movements'] = fulfillment_movements
        context['has_returnable_items'] = has_returnable
        context['request_returns'] = (
            mat_req.returns.select_related('created_by')
            .prefetch_related('items__material')
            .order_by('-created_at')
        )
        return context


class MaterialRequestCancelView(LoginRequiredMixin, View):
    def post(self, request, pk):
        if not (
            request.user.has_perm('core.access_pedidos_page')
            or request.user.has_perm('core.access_atendimento_pedidos_page')
        ):
            raise PermissionDenied()

        mat_req = get_object_or_404(MaterialRequest, pk=pk)
        try:
            cancel_material_request(material_request=mat_req, user=request.user)
        except ValidationError as exc:
            for error in exc.messages:
                messages.error(request, error)
        else:
            messages.success(request, f'Pedido #{mat_req.pk} cancelado com sucesso.')
        return redirect('inventory:request_detail', pk=mat_req.pk)


class FulfillmentQueueView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_atendimento_pedidos_page'
    model = MaterialRequest
    template_name = 'inventory/fulfillment_list.html'
    context_object_name = 'material_requests'
    sort_fields = {
        'date': 'created_at',
        'warehouse': 'warehouse__name',
        'status': 'status',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related(
                'cost_center',
                'destination_warehouse',
                'warehouse',
                'requested_by',
                'fulfilled_by',
            )
            .prefetch_related('items__material')
        )
        request_type = self.request.GET.get('request_type', '').strip()
        status = self.request.GET.get('status', 'OPEN').strip()
        warehouse_id = self.request.GET.get('warehouse', '').strip()
        cost_center_id = self.request.GET.get('cost_center', '').strip()

        if request_type in dict(MaterialRequest.RequestType.choices):
            queryset = queryset.filter(request_type=request_type)

        if status == 'OPEN':
            queryset = queryset.filter(
                status__in=(
                    MaterialRequest.Status.PENDING,
                    MaterialRequest.Status.PARTIALLY_FULFILLED,
                )
            )
        elif status != 'ALL' and status in dict(MaterialRequest.Status.choices):
            queryset = queryset.filter(status=status)

        if warehouse_id.isdigit():
            wid = int(warehouse_id)
            queryset = queryset.filter(
                Q(warehouse_id=wid) | Q(destination_warehouse_id=wid)
            )

        if cost_center_id.isdigit():
            queryset = queryset.filter(cost_center_id=int(cost_center_id))

        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['request_type_filter'] = self.request.GET.get('request_type', '').strip()
        context['status_filter'] = self.request.GET.get('status', 'OPEN').strip()
        context['warehouse_filter'] = self.request.GET.get('warehouse', '').strip()
        context['cost_center_filter'] = self.request.GET.get('cost_center', '').strip()
        context['warehouses'] = Warehouse.objects.order_by('name')
        context['cost_centers'] = CostCenter.objects.order_by('name')
        context['status_choices'] = MaterialRequest.Status.choices
        context['type_choices'] = MaterialRequest.RequestType.choices
        return context


class FulfillMaterialRequestView(PagePermissionMixin, View):
    permission_required = 'core.access_atendimento_pedidos_page'
    template_name = 'inventory/fulfillment_form.html'

    def _get_request_obj(self, pk):
        return get_object_or_404(
            MaterialRequest.objects.select_related(
                'cost_center', 'destination_warehouse', 'warehouse', 'requested_by'
            ).prefetch_related('items__material__category'),
            pk=pk,
        )

    def _build_rows(self, mat_req, post_data=None):
        material_ids = [item.material_id for item in mat_req.items.all()]
        balances = (
            StockBalance.objects.filter(
                warehouse=mat_req.warehouse,
                material_id__in=material_ids,
                quantity__gt=Decimal('0'),
            )
            .order_by('expiration_date', 'batch_number')
        )
        balances_by_mat = {}
        for bal in balances:
            balances_by_mat.setdefault(bal.material_id, []).append(bal)

        rows = []
        for item in mat_req.items.all():
            remaining = item.remaining_quantity
            mat_balances = balances_by_mat.get(item.material_id, [])
            total_avail = sum((b.quantity for b in mat_balances), Decimal('0'))
            default_qty = min(remaining, total_avail)

            # Para itens com controle de lote/validade, sugere alocação FEFO limitada ao RESTANTE
            remaining_to_allocate = remaining
            balance_rows = []
            for b in mat_balances:
                if post_data is not None:
                    alloc_val = post_data.get(f'alloc_{item.pk}_{b.pk}', '0')
                else:
                    suggested = min(remaining_to_allocate, b.quantity)
                    remaining_to_allocate -= suggested
                    alloc_val = format_decimal(suggested)
                balance_rows.append(
                    {
                        'id': b.pk,
                        'batch_number': b.batch_number,
                        'expiration_date': b.expiration_date.isoformat() if b.expiration_date else '',
                        'expiration_display': b.expiration_date.strftime('%d/%m/%Y') if b.expiration_date else '',
                        'quantity': b.quantity,
                        'quantity_display': format_decimal(b.quantity),
                        'alloc_val': alloc_val,
                    }
                )

            if post_data is not None:
                qty_val = post_data.get(f'fulfilled_{item.pk}', '0')
                selected_asset_ids = set(post_data.getlist(f'assets_{item.pk}'))
            else:
                qty_val = format_decimal(default_qty)
                selected_asset_ids = set()

            from apps.it_assets.services import (
                get_available_assets_for_material,
                serialize_asset_unit,
            )

            available_assets = [
                serialize_asset_unit(u)
                for u in get_available_assets_for_material(item.material, mat_req.warehouse_id)
            ]

            rows.append(
                {
                    'item': item,
                    'remaining': remaining,
                    'remaining_display': format_decimal(remaining),
                    'already_fulfilled_display': format_decimal(item.fulfilled_quantity),
                    'is_fully_fulfilled': remaining <= Decimal('0'),
                    'available_total': format_decimal(total_avail),
                    'balances': balance_rows,
                    'qty_val': qty_val,
                    'available_assets': available_assets,
                    'selected_asset_ids': selected_asset_ids,
                }
            )
        return rows

    def get(self, request, pk):
        mat_req = self._get_request_obj(pk)
        if not mat_req.can_be_fulfilled:
            messages.info(request, f'O Pedido #{mat_req.pk} já foi concluído ou cancelado.')
            return redirect('inventory:request_detail', pk=mat_req.pk)

        form = FulfillRequestHeaderForm()
        rows = self._build_rows(mat_req)
        return render(
            request,
            self.template_name,
            {'material_request': mat_req, 'form': form, 'rows': rows},
        )

    def post(self, request, pk):
        mat_req = self._get_request_obj(pk)
        if not mat_req.can_be_fulfilled:
            messages.info(request, f'O Pedido #{mat_req.pk} já foi concluído ou cancelado.')
            return redirect('inventory:request_detail', pk=mat_req.pk)

        form = FulfillRequestHeaderForm(request.POST)
        rows = self._build_rows(mat_req, post_data=request.POST)
        items_data = {}
        parse_errors = []

        for row in rows:
            item = row['item']
            if item.material.requires_tracking and row['balances']:
                # Modo multi-lote (FEFO): lê alloc_<item.pk>_<bal.pk> se presente
                has_alloc_fields = any(
                    f'alloc_{item.pk}_{b["id"]}' in request.POST for b in row['balances']
                )
                if has_alloc_fields:
                    allocations = []
                    for b in row['balances']:
                        raw_qty = (
                            request.POST.get(f'alloc_{item.pk}_{b["id"]}') or '0'
                        ).strip().replace(',', '.')
                        try:
                            qty = Decimal(raw_qty)
                        except InvalidOperation:
                            parse_errors.append(
                                f'Quantidade liberada inválida para "{item.material.name}" '
                                f'(lote {b["batch_number"] or "—"}).'
                            )
                            continue
                        exp_date = (
                            date.fromisoformat(b['expiration_date'])
                            if b['expiration_date']
                            else None
                        )
                        allocations.append(
                            {
                                'quantity': qty,
                                'batch_number': b['batch_number'],
                                'expiration_date': exp_date,
                            }
                        )
                    items_data[item.pk] = {'allocations': allocations}
                    continue

            raw_qty = (request.POST.get(f'fulfilled_{item.pk}') or '0').strip().replace(',', '.')
            try:
                qty = Decimal(raw_qty)
            except InvalidOperation:
                parse_errors.append(
                    f'Quantidade liberada inválida para "{item.material.name}".'
                )
                continue

            raw_exp = (request.POST.get(f'expiration_{item.pk}') or '').strip()
            exp_date = None
            if raw_exp:
                try:
                    exp_date = date.fromisoformat(raw_exp)
                except ValueError:
                    parse_errors.append(
                        f'Data de validade inválida para "{item.material.name}".'
                    )
                    continue

            items_data[item.pk] = {
                'fulfilled_quantity': qty,
                'batch_number': (request.POST.get(f'batch_{item.pk}') or '').strip(),
                'expiration_date': exp_date,
            }

        if parse_errors:
            for err in parse_errors:
                form.add_error(None, err)
        elif form.is_valid():
            asset_selections = {
                row['item'].pk: request.POST.getlist(f'assets_{row["item"].pk}')
                for row in rows
                if request.POST.getlist(f'assets_{row["item"].pk}')
            }
            try:
                fulfilled_req = fulfill_material_request(
                    material_request=mat_req,
                    items_data=items_data,
                    user=request.user,
                    notes=form.cleaned_data.get('fulfillment_notes', ''),
                    asset_selections=asset_selections,
                )
            except ValidationError as exc:
                _attach_validation_errors(form, exc)
            else:
                mov_label = (
                    'Transferência'
                    if fulfilled_req.is_transfer_request
                    else 'Saída'
                )
                latest_mov = fulfilled_req.movement
                messages.success(
                    request,
                    f'Pedido #{fulfilled_req.pk} atendido ({fulfilled_req.get_status_display()})! '
                    f'{mov_label} #{latest_mov.pk if latest_mov else ""} gerada automaticamente.',
                )
                return redirect('inventory:request_detail', pk=fulfilled_req.pk)

        return render(
            request,
            self.template_name,
            {'material_request': mat_req, 'form': form, 'rows': rows},
        )


# ==============================================================================
# Pedidos de Compra para Fornecedores
# ==============================================================================


class PurchaseOrderListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_pedidos_compra_page'
    model = PurchaseOrder
    template_name = 'inventory/purchase_order_list.html'
    context_object_name = 'orders'
    paginate_by = 15
    sort_fields = {
        'issue_date': 'issue_date',
        'supplier': 'supplier__name',
        'status': 'status',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related('supplier', 'requested_by')
            .prefetch_related('items__material__unit')
            .order_by('-issue_date', '-id')
        )
        query = self.request.GET.get('q', '').strip()
        status = self.request.GET.get('status', '').strip()
        supplier_id = self.request.GET.get('supplier', '').strip()

        if query:
            queryset = queryset.filter(
                Q(supplier__name__icontains=query)
                | Q(notes__icontains=query)
                | Q(items__material__name__icontains=query)
                | Q(items__material__sku__icontains=query)
                | Q(items__custom_description__icontains=query)
            ).distinct()
            if query.isdigit():
                queryset = queryset | PurchaseOrder.objects.filter(pk=int(query))

        if status == 'OPEN':
            queryset = queryset.filter(
                status__in=[
                    PurchaseOrder.Status.PENDING,
                    PurchaseOrder.Status.PARTIALLY_FULFILLED,
                ]
            )
        elif status in dict(PurchaseOrder.Status.choices):
            queryset = queryset.filter(status=status)

        if supplier_id.isdigit():
            queryset = queryset.filter(supplier_id=int(supplier_id))

        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['status_filter'] = self.request.GET.get('status', '').strip()
        context['supplier_filter'] = self.request.GET.get('supplier', '').strip()
        context['suppliers'] = Supplier.objects.order_by('name')
        return context


class PurchaseOrderCreateView(PagePermissionMixin, View):
    permission_required = ('core.access_pedidos_compra_page', 'inventory.add_purchaseorder')
    template_name = 'inventory/purchase_order_form.html'

    def _build_context(self, form, formset):
        cost_centers = (
            CostCenter.objects.filter(is_active=True)
            .prefetch_related('request_windows')
            .order_by('name')
        )
        cc_status_map = {}
        for cc in cost_centers:
            allowed, reason = cc.check_request_allowed()
            cc_status_map[str(cc.pk)] = {
                'allowed': allowed,
                'reason': reason,
                'schedule': cc.get_request_schedule_summary(),
                'allow_requests': cc.allow_requests,
            }
        return {
            'form': form,
            'formset': formset,
            'selected_materials_map': _get_selected_materials_map(formset),
            'cost_center_status_map': cc_status_map,
        }

    def get(self, request):
        form = PurchaseOrderHeaderForm()
        formset = PurchaseOrderItemFormSet(prefix='items')
        return render(request, self.template_name, self._build_context(form, formset))

    def post(self, request):
        form = PurchaseOrderHeaderForm(request.POST)
        formset = PurchaseOrderItemFormSet(request.POST, prefix='items')

        if form.is_valid() and formset.is_valid():
            items = []
            for item_form in formset:
                data = item_form.cleaned_data
                if not data or data.get('DELETE'):
                    continue
                if not data.get('material') and not data.get('custom_description'):
                    continue
                items.append(
                    {
                        'material': data.get('material'),
                        'custom_description': data.get('custom_description', ''),
                        'requested_quantity': data['requested_quantity'],
                        'order_unit': data.get('order_unit'),
                        'conversion_factor': data.get('conversion_factor') or Decimal('1'),
                    }
                )
            try:
                order = create_purchase_order(
                    supplier=form.cleaned_data['supplier'],
                    items=items,
                    user=request.user,
                    issue_date=form.cleaned_data['issue_date'],
                    notes=form.cleaned_data.get('notes', ''),
                )
            except ValidationError as exc:
                _attach_validation_errors(form, exc)
            else:
                messages.success(request, f'Pedido de Compra #{order.pk} criado com sucesso.')
                return redirect('inventory:purchase_order_detail', pk=order.pk)

        return render(request, self.template_name, self._build_context(form, formset))


class PurchaseOrderDetailView(PagePermissionMixin, DetailView):
    permission_required = 'core.access_pedidos_compra_page'
    model = PurchaseOrder
    template_name = 'inventory/purchase_order_detail.html'
    context_object_name = 'order'

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related('supplier', 'requested_by')
            .prefetch_related(
                'items__material__unit',
                'entry_movements__destination_warehouse',
            )
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['entry_movements'] = self.object.entry_movements.order_by('-created_at', '-id')
        return context


class PurchaseOrderPrintView(PagePermissionMixin, DetailView):
    permission_required = 'core.access_pedidos_compra_page'
    model = PurchaseOrder
    template_name = 'inventory/purchase_order_print.html'
    context_object_name = 'order'

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related('supplier', 'requested_by')
            .prefetch_related('items__material__unit')
        )


class PurchaseOrderCancelView(PagePermissionMixin, View):
    permission_required = ('core.access_pedidos_compra_page', 'inventory.change_purchaseorder')

    def post(self, request, pk):
        order = get_object_or_404(PurchaseOrder, pk=pk)
        try:
            cancel_purchase_order(purchase_order=order, user=request.user)
        except ValidationError as exc:
            for msg in exc.messages:
                messages.error(request, msg)
        else:
            messages.success(request, f'Pedido de Compra #{order.pk} cancelado com sucesso.')
        return redirect('inventory:purchase_order_detail', pk=order.pk)


class PendingPurchaseOrderDetailAPIView(LoginRequiredMixin, View):
    """
    Retorna JSON leve com fornecedor e itens com saldo restante > 0 de um Pedido de Compra
    (usado pela tela de Entrada Por Pedido).
    """

    def get(self, request, pk):
        if not (
            request.user.has_perm('core.access_entrada_materiais_page')
            or request.user.has_perm('core.access_pedidos_compra_page')
        ):
            return JsonResponse(
                {'error': 'Você não tem permissão para consultar pedidos de compra.'}, status=403
            )

        order = get_object_or_404(
            PurchaseOrder.objects.select_related('supplier').prefetch_related(
                'items__material__category',
                'items__material__unit',
                'items__material__unit_conversions__unit',
                'items__order_unit',
            ),
            pk=pk,
        )
        if not order.can_receive_entry:
            return JsonResponse(
                {'error': 'Este pedido de compra não está pendente ou parcialmente atendido.'},
                status=400,
            )

        items_payload = []
        for po_item in order.items.all():
            rem = po_item.remaining_quantity
            if rem <= Decimal('0'):
                continue
            mat_data = None
            if po_item.material_id:
                mat = po_item.material
                active_convs = [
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
                mat_data = {
                    'id': mat.pk,
                    'name': mat.name,
                    'sku': mat.sku or '',
                    'label': str(mat),
                    'unit': mat.unit.code,
                    'unit_id': mat.unit_id,
                    'category': mat.category.name,
                    'track_batch': mat.track_batch,
                    'track_expiration': mat.track_expiration,
                    'average_cost': str(mat.average_cost),
                    'conversions': active_convs,
                }
            # Calcula a unidade e quantidade sugeridas para a Entrada sem divergência:
            # 1) Se o pedido foi feito em embalagem (fator != 1) e o restante é múltiplo exato -> usa a embalagem do pedido
            # 2) Caso contrário, usa a unidade base (fator 1) com o restante exato em unidade base
            suggested_unit_id = po_item.material.unit_id if po_item.material_id else None
            suggested_unit_code = po_item.material.unit.code if po_item.material_id else ''
            suggested_factor = Decimal('1')
            suggested_qty = rem

            if (
                po_item.material_id
                and po_item.order_unit_id
                and po_item.conversion_factor > Decimal('0')
                and po_item.conversion_factor != Decimal('1')
            ):
                if rem % po_item.conversion_factor == Decimal('0'):
                    suggested_unit_id = po_item.order_unit_id
                    suggested_unit_code = po_item.order_unit.code
                    suggested_factor = po_item.conversion_factor
                    suggested_qty = (rem / po_item.conversion_factor).quantize(
                        Decimal('0.001')
                    )

            items_payload.append(
                {
                    'po_item_id': po_item.pk,
                    'is_unregistered': po_item.is_unregistered,
                    'custom_description': po_item.custom_description,
                    'display_name': po_item.display_name,
                    'requested_quantity': format_decimal(po_item.requested_quantity),
                    'fulfilled_quantity': format_decimal(po_item.fulfilled_quantity),
                    'remaining_quantity': format_decimal(rem),
                    'suggested_unit_id': suggested_unit_id,
                    'suggested_unit_code': suggested_unit_code,
                    'suggested_factor': format_decimal(suggested_factor),
                    'suggested_quantity': format_decimal(suggested_qty),
                    'material': mat_data,
                }
            )

        return JsonResponse(
            {
                'id': order.pk,
                'supplier_id': order.supplier_id,
                'supplier_name': order.supplier.name,
                'issue_date': order.issue_date.isoformat(),
                'status': order.get_status_display(),
                'items': items_payload,
            }
        )


class PurchaseOrderItemLinkMaterialAPIView(LoginRequiredMixin, View):
    """
    Permite cadastrar rapidamente um novo Material (ou vincular a um existente)
    a partir de um item não cadastrado de Pedido de Compra diretamente na tela de Entrada.
    """

    def post(self, request, pk):
        po_item = get_object_or_404(
            PurchaseOrderItem.objects.select_related('order'),
            pk=pk,
        )
        mode = (request.POST.get('mode') or 'create').strip()

        if mode == 'link':
            if not (
                request.user.has_perm('inventory.change_purchaseorder')
                or request.user.has_perm('inventory.add_stockmovement')
            ):
                return JsonResponse({'error': 'Sem permissão para vincular material.'}, status=403)
            mat_id = (request.POST.get('material_id') or '').strip()
            if not mat_id.isdigit():
                return JsonResponse({'error': 'Selecione um material válido.'}, status=400)
            material = get_object_or_404(
                Material.objects.select_related('category', 'unit').prefetch_related(
                    'unit_conversions__unit'
                ),
                pk=int(mat_id),
                is_active=True,
            )
        else:
            if not request.user.has_perm('materials.add_material'):
                return JsonResponse(
                    {'error': 'Você não tem permissão para cadastrar novos materiais.'},
                    status=403,
                )
            name = (request.POST.get('name') or '').strip()
            cat_id = (request.POST.get('category_id') or '').strip()
            unit_id = (request.POST.get('unit_id') or '').strip()
            sku = (request.POST.get('sku') or '').strip().upper() or None
            raw_min_stock = (request.POST.get('minimum_stock') or '0').strip().replace(',', '.')

            if not name:
                return JsonResponse({'error': 'Informe o nome do material.'}, status=400)
            if not cat_id.isdigit():
                return JsonResponse({'error': 'Selecione a categoria do material.'}, status=400)
            if not unit_id.isdigit():
                return JsonResponse({'error': 'Selecione a unidade de medida.'}, status=400)
            try:
                min_stock = Decimal(raw_min_stock or '0')
                if min_stock < Decimal('0'):
                    raise InvalidOperation
            except InvalidOperation:
                return JsonResponse({'error': 'Estoque mínimo inválido.'}, status=400)

            if sku and Material.objects.filter(sku=sku).exists():
                return JsonResponse({'error': f'Já existe um material com o SKU "{sku}".'}, status=400)

            category = get_object_or_404(Category, pk=int(cat_id), is_active=True)
            unit = get_object_or_404(UnitOfMeasure, pk=int(unit_id), is_active=True)
            material = Material.objects.create(
                name=name,
                sku=sku,
                category=category,
                unit=unit,
                minimum_stock=min_stock,
                is_active=True,
            )

        po_item.material = material
        po_item.save(update_fields=['material'])

        return JsonResponse(
            {
                'po_item_id': po_item.pk,
                'material': {
                    'id': material.pk,
                    'name': material.name,
                    'sku': material.sku or '',
                    'label': str(material),
                    'unit': material.unit.code,
                    'unit_id': material.unit_id,
                    'category': material.category.name,
                    'track_batch': material.track_batch,
                    'track_expiration': material.track_expiration,
                    'average_cost': str(material.average_cost),
                    'conversions': [],
                },
            }
        )


class CostCenterQuickCreateAPIView(LoginRequiredMixin, View):
    """Cadastro rápido de Setor / Centro de Custo via modal AJAX."""

    def post(self, request):
        if not request.user.has_perm('inventory.add_costcenter'):
            return JsonResponse(
                {'error': 'Você não tem permissão para cadastrar setores / centros de custo.'},
                status=403,
            )

        name = request.POST.get('name', '').strip()
        code = request.POST.get('code', '').strip().upper() or None
        responsible = request.POST.get('responsible', '').strip()

        if not name:
            return JsonResponse({'error': 'Informe o nome do setor / centro de custo.'}, status=400)

        if CostCenter.objects.filter(name__iexact=name).exists():
            return JsonResponse(
                {'error': f'Já existe um setor / centro de custo chamado "{name}".'}, status=400
            )
        if code and CostCenter.objects.filter(code__iexact=code).exists():
            return JsonResponse(
                {'error': f'Já existe um setor / centro de custo com o código "{code}".'},
                status=400,
            )

        cc = CostCenter.objects.create(
            name=name,
            code=code,
            responsible=responsible,
            is_active=True,
        )
        return JsonResponse({'id': cc.pk, 'label': str(cc)}, status=201)


# ==============================================================================
# Inventário Físico (Listagem, Abertura, Contagem, Finalização e Impressão)
# ==============================================================================


class InventoryCountListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_inventario_page'
    model = InventoryCount
    template_name = 'inventory/inventory_list.html'
    context_object_name = 'inventories'
    paginate_by = 15
    sort_fields = {
        'id': 'id',
        'scope': 'scope',
        'blind': 'blind_count',
        'progress': 'counted_items',
        'status': 'status',
        'started_at': 'started_at',
        'created_by': 'created_by__username',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related('warehouse', 'category', 'created_by', 'completed_by')
            .annotate(
                total_items=Count('items'),
                counted_items=Count('items', filter=Q(items__counted_quantity__isnull=False)),
            )
            .order_by('-started_at', '-id')
        )
        status = self.request.GET.get('status', '').strip()
        scope = self.request.GET.get('scope', '').strip()
        if status in dict(InventoryCount.Status.choices):
            queryset = queryset.filter(status=status)
        if scope in dict(InventoryCount.Scope.choices):
            queryset = queryset.filter(scope=scope)
        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['status_filter'] = self.request.GET.get('status', '').strip()
        context['scope_filter'] = self.request.GET.get('scope', '').strip()
        context['status_choices'] = InventoryCount.Status.choices
        context['scope_choices'] = InventoryCount.Scope.choices
        context['inventory_lock'] = get_active_inventory_lock_summary()
        return context


class InventoryCountCreateView(PagePermissionMixin, View):
    permission_required = ('core.access_inventario_page', 'inventory.add_inventorycount')
    template_name = 'inventory/inventory_form.html'

    def get(self, request):
        form = InventoryCountStartForm()
        return render(
            request,
            self.template_name,
            {
                'form': form,
                'inventory_lock': get_active_inventory_lock_summary(),
            },
        )

    def post(self, request):
        form = InventoryCountStartForm(request.POST)
        if form.is_valid():
            try:
                inventory = start_inventory_count(
                    scope=form.cleaned_data['scope'],
                    warehouse=form.cleaned_data.get('warehouse'),
                    category=form.cleaned_data.get('category'),
                    blind_count=form.cleaned_data.get('blind_count', True),
                    notes=form.cleaned_data.get('notes', ''),
                    user=request.user,
                )
            except ValidationError as exc:
                if hasattr(exc, 'message_dict'):
                    for field, errs in exc.message_dict.items():
                        for msg in errs:
                            form.add_error(field if field in form.fields else None, msg)
                else:
                    for msg in exc.messages:
                        form.add_error(None, msg)
            else:
                messages.success(
                    request,
                    f'Inventário #{inventory.pk} ({inventory.scope_summary}) iniciado! '
                    'Os itens abrangidos estão bloqueados para movimentações e pedidos até a finalização.',
                )
                return redirect('inventory:inventory_detail', pk=inventory.pk)

        return render(
            request,
            self.template_name,
            {
                'form': form,
                'inventory_lock': get_active_inventory_lock_summary(),
            },
        )


class InventoryCountDetailView(PagePermissionMixin, View):
    permission_required = 'core.access_inventario_page'
    template_name = 'inventory/inventory_detail.html'

    def _get_inventory(self, pk):
        return get_object_or_404(
            InventoryCount.objects.select_related(
                'warehouse', 'category', 'created_by', 'completed_by', 'cancelled_by'
            ),
            pk=pk,
        )

    def get(self, request, pk):
        inventory = self._get_inventory(pk)
        all_items = list(
            inventory.items.select_related(
                'warehouse', 'material', 'material__category', 'material__unit', 'counted_by'
            ).order_by('warehouse__name', 'material__name', 'expiration_date', 'batch_number', 'id')
        )

        # Estatísticas globais do inventário
        total_items = len(all_items)
        counted_items = sum(1 for it in all_items if it.is_counted)
        pending_items = total_items - counted_items
        surplus_items = sum(1 for it in all_items if it.difference is not None and it.difference > 0)
        shortage_items = sum(1 for it in all_items if it.difference is not None and it.difference < 0)
        divergent_items = surplus_items + shortage_items
        net_value_impact = sum((it.difference_value for it in all_items), Decimal('0.00'))

        # Filtros da tela
        query = request.GET.get('q', '').strip().lower()
        wh_filter = request.GET.get('warehouse', '').strip()
        item_filter = request.GET.get('filter', '').strip()

        filtered_items = all_items
        if query:
            filtered_items = [
                it
                for it in filtered_items
                if query in it.material.name.lower()
                or query in (it.material.sku or '').lower()
                or query in (it.batch_number or '').lower()
            ]
        if wh_filter.isdigit():
            wh_id = int(wh_filter)
            filtered_items = [it for it in filtered_items if it.warehouse_id == wh_id]
        if item_filter == 'pending':
            filtered_items = [it for it in filtered_items if not it.is_counted]
        elif item_filter == 'counted':
            filtered_items = [it for it in filtered_items if it.is_counted]
        elif item_filter == 'divergent' and (not inventory.blind_count or not inventory.is_in_progress):
            filtered_items = [
                it for it in filtered_items if it.difference is not None and it.difference != 0
            ]

        warehouses_in_inv = sorted(
            {it.warehouse for it in all_items}, key=lambda w: w.name
        )
        show_system_qty = (not inventory.blind_count) or (not inventory.is_in_progress)
        progress_pct = int((counted_items / total_items) * 100) if total_items else 100

        adjustment_movements = list(
            inventory.adjustment_movements.select_related(
                'source_warehouse', 'destination_warehouse', 'created_by'
            ).order_by('id')
        )

        add_item_form = (
            InventoryCountAddItemForm(inventory=inventory) if inventory.is_in_progress else None
        )

        return render(
            request,
            self.template_name,
            {
                'inventory': inventory,
                'items': filtered_items,
                'total_items': total_items,
                'counted_items': counted_items,
                'pending_items': pending_items,
                'surplus_items': surplus_items,
                'shortage_items': shortage_items,
                'divergent_items': divergent_items,
                'net_value_impact': net_value_impact,
                'progress_pct': progress_pct,
                'show_system_qty': show_system_qty,
                'warehouses_in_inv': warehouses_in_inv,
                'search_query': request.GET.get('q', '').strip(),
                'warehouse_filter': wh_filter,
                'item_filter': item_filter,
                'adjustment_movements': adjustment_movements,
                'add_item_form': add_item_form,
            },
        )

    def post(self, request, pk):
        if not request.user.has_perm('inventory.change_inventorycount'):
            raise PermissionDenied
        inventory = self._get_inventory(pk)
        if not inventory.is_in_progress:
            messages.warning(request, 'Este inventário não está mais em andamento.')
            return redirect('inventory:inventory_detail', pk=inventory.pk)

        counts_data = {}
        parse_errors = []
        for key, raw_val in request.POST.items():
            if not key.startswith('counted_'):
                continue
            item_id_str = key[len('counted_'):]
            if not item_id_str.isdigit():
                continue
            item_id = int(item_id_str)
            val_str = raw_val.strip().replace(',', '.')
            notes_val = request.POST.get(f'notes_{item_id}', '').strip()
            if val_str == '':
                qty = None
            else:
                try:
                    qty = Decimal(val_str)
                except InvalidOperation:
                    parse_errors.append(f'Quantidade inválida informada ("{raw_val}").')
                    continue
            counts_data[item_id] = {'counted_quantity': qty, 'notes': notes_val}

        if parse_errors:
            for err in parse_errors:
                messages.error(request, err)
            return redirect('inventory:inventory_detail', pk=inventory.pk)

        try:
            updated = save_inventory_counts(
                inventory=inventory, counts_data=counts_data, user=request.user
            )
        except ValidationError as exc:
            for msg in exc.messages:
                messages.error(request, msg)
        else:
            if updated:
                messages.success(
                    request,
                    f'Contagem salva com sucesso ({updated} item(ns) atualizado(s)).',
                )
            else:
                messages.info(request, 'Nenhuma alteração de contagem foi detectada.')

        return redirect('inventory:inventory_detail', pk=inventory.pk)


class InventoryCountAddItemView(PagePermissionMixin, View):
    permission_required = ('core.access_inventario_page', 'inventory.change_inventorycount')

    def post(self, request, pk):
        inventory = get_object_or_404(InventoryCount, pk=pk)
        form = InventoryCountAddItemForm(request.POST, inventory=inventory)
        if form.is_valid():
            try:
                item = add_inventory_count_item(
                    inventory=inventory,
                    warehouse=form.cleaned_data['warehouse'],
                    material=form.cleaned_data['material'],
                    counted_quantity=form.cleaned_data['counted_quantity'],
                    batch_number=form.cleaned_data.get('batch_number', ''),
                    expiration_date=form.cleaned_data.get('expiration_date'),
                    notes=form.cleaned_data.get('notes', ''),
                    user=request.user,
                )
            except ValidationError as exc:
                for msg in exc.messages:
                    messages.error(request, msg)
            else:
                messages.success(
                    request,
                    f'Item "{item.material.name}" ({item.warehouse.name}) registrado no inventário.',
                )
        else:
            for field_errors in form.errors.values():
                for err in field_errors:
                    messages.error(request, err)
        return redirect('inventory:inventory_detail', pk=inventory.pk)


class InventoryCountFinalizeView(PagePermissionMixin, View):
    permission_required = ('core.access_inventario_page', 'inventory.change_inventorycount')

    def post(self, request, pk):
        inventory = get_object_or_404(InventoryCount, pk=pk)
        zero_uncounted = request.POST.get('zero_uncounted') in ('1', 'true', 'on')
        try:
            _, movements = finalize_inventory_count(
                inventory=inventory,
                user=request.user,
                zero_uncounted=zero_uncounted,
            )
        except ValidationError as exc:
            for msg in exc.messages:
                messages.error(request, msg)
        else:
            if movements:
                messages.success(
                    request,
                    f'Inventário #{inventory.pk} finalizado! '
                    f'{len(movements)} movimentação(ões) de ajuste de estoque gerada(s) e bloqueios liberados.',
                )
            else:
                messages.success(
                    request,
                    f'Inventário #{inventory.pk} finalizado sem divergências! Bloqueios liberados.',
                )
        return redirect('inventory:inventory_detail', pk=inventory.pk)


class InventoryCountCancelView(PagePermissionMixin, View):
    permission_required = ('core.access_inventario_page', 'inventory.change_inventorycount')

    def post(self, request, pk):
        inventory = get_object_or_404(InventoryCount, pk=pk)
        was_completed = inventory.is_completed
        reason = request.POST.get('reason', '').strip()
        try:
            _, reverted_count = cancel_inventory_count(
                inventory=inventory, user=request.user, reason=reason
            )
        except ValidationError as exc:
            for msg in exc.messages:
                messages.error(request, msg)
        else:
            if was_completed:
                messages.warning(
                    request,
                    f'Inventário #{inventory.pk} revertido e cancelado! '
                    f'{reverted_count} movimentação(ões) de ajuste estornada(s) e saldos restaurados.',
                )
            else:
                messages.warning(
                    request,
                    f'Inventário #{inventory.pk} cancelado. Nenhum saldo foi alterado e os bloqueios foram liberados.',
                )
        return redirect('inventory:inventory_detail', pk=inventory.pk)


class InventoryCountPrintView(PagePermissionMixin, DetailView):
    permission_required = 'core.access_inventario_page'
    model = InventoryCount
    template_name = 'inventory/inventory_print.html'
    context_object_name = 'inventory'

    def get_queryset(self):
        return super().get_queryset().select_related(
            'warehouse', 'category', 'created_by', 'completed_by'
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['items'] = list(
            self.object.items.select_related(
                'warehouse', 'material', 'material__category', 'material__unit'
            ).order_by('warehouse__name', 'material__name', 'expiration_date', 'batch_number', 'id')
        )
        context['show_system_qty'] = (not self.object.blind_count) or (
            not self.object.is_in_progress
        )
        return context


class MaterialRequestPrintView(LoginRequiredMixin, DetailView):
    """Folha de Solicitação de Pedido Interno otimizada para impressão (@media print)."""

    model = MaterialRequest
    template_name = 'inventory/request_print.html'
    context_object_name = 'material_request'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not (
            request.user.has_perm('core.access_pedidos_page')
            or request.user.has_perm('core.access_atendimento_pedidos_page')
        ):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                'cost_center',
                'destination_warehouse',
                'warehouse',
                'requested_by',
                'fulfilled_by',
            )
            .prefetch_related('items__material__unit')
        )


class StockMovementPrintView(LoginRequiredMixin, DetailView):
    """
    Comprovante de Movimentação (Entrada, Saída, Transferência, Devolução ou Ajuste)
    otimizado para impressão (@media print).
    """

    model = StockMovement
    template_name = 'inventory/movement_print.html'
    context_object_name = 'movement'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        allowed_perms = (
            'core.access_movimentacoes_page',
            'core.access_entrada_materiais_page',
            'core.access_saida_materiais_page',
            'core.access_transferencia_materiais_page',
            'core.access_emprestimos_page',
            'core.access_inventario_page',
        )
        if not any(request.user.has_perm(p) for p in allowed_perms):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                'supplier',
                'collaborator',
                'source_warehouse',
                'destination_warehouse',
                'cost_center',
                'source_movement',
                'source_request',
                'fulfillment_request',
                'purchase_order',
                'inventory_count',
                'created_by',
                'cancelled_by',
                'invoice',
            )
            .prefetch_related('items__material__unit', 'items__entry_unit')
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        items = list(self.object.items.all())
        context['items'] = items
        context['has_any_conversion'] = any(it.has_unit_conversion for it in items)
        context['asset_movements'] = list(
            self.object.it_asset_logs.select_related('asset__it_profile__material').order_by('id')
        )
        return context
