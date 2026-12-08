import csv
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.core.paginator import Paginator
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from apps.core.mixins import PagePermissionMixin
from apps.core.utils import format_decimal
from apps.materials.models import Category
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse

from .models import CostCenter, Invoice, StockBalance, StockMovement, StockMovementItem

MONEY_PRECISION = Decimal('0.01')


def _parse_date(raw):
    raw = (raw or '').strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _fmt_money(value):
    val = (value or Decimal('0.00')).quantize(MONEY_PRECISION, rounding=ROUND_HALF_UP)
    return f'{val:.2f}'.replace('.', ',')


def _csv_response(filename, headers, rows):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    # BOM UTF-8 para abrir corretamente com acentos no Excel/LibreOffice
    response.write('\ufeff')
    writer = csv.writer(response, delimiter=';')
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return response


class ReportsView(PagePermissionMixin, View):
    permission_required = 'core.access_relatorios_page'
    template_name = 'inventory/reports.html'
    VALID_TABS = ('stock', 'movements', 'cost_centers', 'invoices')
    PER_PAGE = 25

    def get(self, request):
        tab = request.GET.get('report', 'stock').strip()
        if tab not in self.VALID_TABS:
            tab = 'stock'

        context = {
            'active_tab': tab,
            'today': timezone.localdate(),
            'warehouses': Warehouse.objects.order_by('name'),
            'categories': Category.objects.order_by('name'),
            'suppliers': Supplier.objects.order_by('name'),
            'cost_centers': CostCenter.objects.order_by('name'),
            'filters': {
                'q': request.GET.get('q', '').strip(),
                'warehouse': request.GET.get('warehouse', '').strip(),
                'category': request.GET.get('category', '').strip(),
                'supplier': request.GET.get('supplier', '').strip(),
                'cost_center': request.GET.get('cost_center', '').strip(),
                'type': request.GET.get('type', '').strip(),
                'status': request.GET.get('status', 'CONFIRMED').strip(),
                'situation': request.GET.get('situation', '').strip(),
                'show_zero': request.GET.get('show_zero', '').strip(),
                'date_from': request.GET.get('date_from', '').strip(),
                'date_to': request.GET.get('date_to', '').strip(),
            },
        }

        export_format = request.GET.get('export', '').strip().lower()

        if tab == 'stock':
            return self._handle_stock(request, context, export_format)
        if tab == 'movements':
            return self._handle_movements(request, context, export_format)
        if tab == 'cost_centers':
            return self._handle_cost_centers(request, context, export_format)
        return self._handle_invoices(request, context, export_format)

    # ------------------------------------------------------------------
    # 1. Posição de Estoque
    # ------------------------------------------------------------------
    def _handle_stock(self, request, context, export_format):
        f = context['filters']
        today = context['today']
        soon_limit = today + timedelta(days=30)

        qs = StockBalance.objects.select_related(
            'material', 'material__category', 'warehouse'
        ).order_by('material__name', 'warehouse__name', 'expiration_date', 'batch_number')

        if f['show_zero'] != '1':
            qs = qs.filter(quantity__gt=Decimal('0'))

        if f['q']:
            qs = qs.filter(
                Q(material__name__icontains=f['q'])
                | Q(material__sku__icontains=f['q'])
                | Q(batch_number__icontains=f['q'])
                | Q(warehouse__name__icontains=f['q'])
            )

        if f['warehouse'].isdigit():
            qs = qs.filter(warehouse_id=int(f['warehouse']))

        if f['category'].isdigit():
            qs = qs.filter(material__category_id=int(f['category']))

        if f['situation'] == 'low_stock':
            qs = qs.filter(quantity__lt=F('material__minimum_stock'))
        elif f['situation'] == 'expired':
            qs = qs.filter(expiration_date__isnull=False, expiration_date__lt=today)
        elif f['situation'] == 'expiring_30':
            qs = qs.filter(
                expiration_date__isnull=False,
                expiration_date__gte=today,
                expiration_date__lte=soon_limit,
            )

        if export_format == 'csv':
            headers = [
                'Material',
                'SKU',
                'Categoria',
                'Almoxarifado',
                'Lote',
                'Validade',
                'Saldo',
                'Unidade',
                'Estoque Mínimo',
                'CMP (R$)',
                'Valor Total (R$)',
            ]
            rows = [
                [
                    b.material.name,
                    b.material.sku or '',
                    b.material.category.name,
                    b.warehouse.name,
                    b.batch_number,
                    b.expiration_date.strftime('%d/%m/%Y') if b.expiration_date else '',
                    format_decimal(b.quantity),
                    b.material.unit,
                    format_decimal(b.material.minimum_stock),
                    _fmt_money(b.material.average_cost),
                    _fmt_money(b.estimated_value),
                ]
                for b in qs
            ]
            return _csv_response(f'relatorio_estoque_{today.isoformat()}.csv', headers, rows)

        total_value = (
            qs.aggregate(
                total=Sum(
                    ExpressionWrapper(
                        F('quantity') * F('material__average_cost'),
                        output_field=DecimalField(max_digits=18, decimal_places=4),
                    )
                )
            )['total']
            or Decimal('0.00')
        ).quantize(MONEY_PRECISION, rounding=ROUND_HALF_UP)

        low_stock_count = qs.filter(quantity__lt=F('material__minimum_stock')).count()
        expiring_count = qs.filter(
            expiration_date__isnull=False, expiration_date__lte=soon_limit
        ).count()

        paginator = Paginator(qs, self.PER_PAGE)
        page_obj = paginator.get_page(request.GET.get('page'))

        context.update(
            {
                'page_obj': page_obj,
                'soon_limit': soon_limit,
                'kpis': {
                    'records_count': paginator.count,
                    'total_value': total_value,
                    'low_stock_count': low_stock_count,
                    'expiring_count': expiring_count,
                },
            }
        )
        return render(request, self.template_name, context)

    # ------------------------------------------------------------------
    # 2. Movimentações (Entradas, Saídas, Devoluções, Transferências)
    # ------------------------------------------------------------------
    def _handle_movements(self, request, context, export_format):
        f = context['filters']
        today = context['today']
        date_from = _parse_date(f['date_from'])
        date_to = _parse_date(f['date_to'])

        qs = StockMovementItem.objects.select_related(
            'material',
            'material__category',
            'movement',
            'movement__supplier',
            'movement__source_warehouse',
            'movement__destination_warehouse',
            'movement__cost_center',
            'movement__created_by',
        ).order_by('-movement__created_at', '-id')

        if f['status'] in (
            StockMovement.Status.CONFIRMED,
            StockMovement.Status.CANCELLED,
        ):
            qs = qs.filter(movement__status=f['status'])

        if f['type'] in dict(StockMovement.MovementType.choices):
            qs = qs.filter(movement__movement_type=f['type'])

        if date_from:
            qs = qs.filter(movement__created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(movement__created_at__date__lte=date_to)

        if f['warehouse'].isdigit():
            wid = int(f['warehouse'])
            qs = qs.filter(
                Q(movement__source_warehouse_id=wid)
                | Q(movement__destination_warehouse_id=wid)
            )

        if f['supplier'].isdigit():
            qs = qs.filter(movement__supplier_id=int(f['supplier']))

        if f['cost_center'].isdigit():
            qs = qs.filter(movement__cost_center_id=int(f['cost_center']))

        if f['category'].isdigit():
            qs = qs.filter(material__category_id=int(f['category']))

        if f['q']:
            qs = qs.filter(
                Q(material__name__icontains=f['q'])
                | Q(material__sku__icontains=f['q'])
                | Q(batch_number__icontains=f['q'])
                | Q(movement__document_number__icontains=f['q'])
                | Q(movement__notes__icontains=f['q'])
            )

        if export_format == 'csv':
            headers = [
                'Data/Hora',
                'Movimentação',
                'Documento/NF',
                'Tipo',
                'Status',
                'Material',
                'Lote',
                'Validade',
                'Origem / Fornecedor',
                'Destino / Setor',
                'Quantidade',
                'Unidade',
                'Custo Unit. (R$)',
                'Valor Total (R$)',
                'Usuário',
            ]
            rows = []
            for item in qs:
                m = item.movement
                if m.movement_type == StockMovement.MovementType.ENTRY:
                    origin = m.supplier.name if m.supplier else ''
                    dest = m.destination_warehouse.name if m.destination_warehouse else ''
                elif m.movement_type == StockMovement.MovementType.EXIT:
                    origin = m.source_warehouse.name if m.source_warehouse else ''
                    dest = m.cost_center.name if m.cost_center else m.recipient
                elif m.movement_type == StockMovement.MovementType.RETURN:
                    origin = m.cost_center.name if m.cost_center else m.recipient
                    dest = m.destination_warehouse.name if m.destination_warehouse else ''
                else:
                    origin = m.source_warehouse.name if m.source_warehouse else ''
                    dest = m.destination_warehouse.name if m.destination_warehouse else ''

                rows.append(
                    [
                        timezone.localtime(m.created_at).strftime('%d/%m/%Y %H:%M'),
                        f'#{m.pk}',
                        m.document_number,
                        m.get_movement_type_display(),
                        m.get_status_display(),
                        item.material.name,
                        item.batch_number,
                        item.expiration_date.strftime('%d/%m/%Y') if item.expiration_date else '',
                        origin,
                        dest,
                        format_decimal(item.quantity),
                        item.material.unit,
                        _fmt_money(item.unit_cost),
                        _fmt_money(item.total_cost),
                        m.created_by.username,
                    ]
                )
            return _csv_response(f'relatorio_movimentacoes_{today.isoformat()}.csv', headers, rows)

        entry_total = (
            qs.filter(movement__movement_type=StockMovement.MovementType.ENTRY).aggregate(
                total=Sum('total_cost')
            )['total']
            or Decimal('0.00')
        )
        exit_total = (
            qs.filter(movement__movement_type=StockMovement.MovementType.EXIT).aggregate(
                total=Sum('total_cost')
            )['total']
            or Decimal('0.00')
        )
        return_total = (
            qs.filter(movement__movement_type=StockMovement.MovementType.RETURN).aggregate(
                total=Sum('total_cost')
            )['total']
            or Decimal('0.00')
        )

        paginator = Paginator(qs, self.PER_PAGE)
        page_obj = paginator.get_page(request.GET.get('page'))

        context.update(
            {
                'page_obj': page_obj,
                'movement_types': StockMovement.MovementType.choices,
                'kpis': {
                    'records_count': paginator.count,
                    'entry_total': entry_total,
                    'exit_total': exit_total,
                    'return_total': return_total,
                },
            }
        )
        return render(request, self.template_name, context)

    # ------------------------------------------------------------------
    # 3. Consumo por Setor / Centro de Custo
    # ------------------------------------------------------------------
    def _handle_cost_centers(self, request, context, export_format):
        f = context['filters']
        today = context['today']
        date_from = _parse_date(f['date_from'])
        date_to = _parse_date(f['date_to'])

        base_items = StockMovementItem.objects.filter(
            movement__status=StockMovement.Status.CONFIRMED,
            movement__cost_center__isnull=False,
            movement__movement_type__in=(
                StockMovement.MovementType.EXIT,
                StockMovement.MovementType.RETURN,
            ),
        ).select_related('movement__cost_center')

        if date_from:
            base_items = base_items.filter(movement__created_at__date__gte=date_from)
        if date_to:
            base_items = base_items.filter(movement__created_at__date__lte=date_to)
        if f['warehouse'].isdigit():
            wid = int(f['warehouse'])
            base_items = base_items.filter(
                Q(movement__source_warehouse_id=wid)
                | Q(movement__destination_warehouse_id=wid)
            )
        if f['cost_center'].isdigit():
            base_items = base_items.filter(movement__cost_center_id=int(f['cost_center']))
        if f['category'].isdigit():
            base_items = base_items.filter(material__category_id=int(f['category']))

        aggregated = {}
        for item in base_items:
            cc = item.movement.cost_center
            entry = aggregated.setdefault(
                cc.pk,
                {
                    'cost_center': cc,
                    'exit_movements': set(),
                    'exits_value': Decimal('0.00'),
                    'returns_value': Decimal('0.00'),
                },
            )
            if item.movement.movement_type == StockMovement.MovementType.EXIT:
                entry['exit_movements'].add(item.movement_id)
                entry['exits_value'] += item.total_cost
            else:
                entry['returns_value'] += item.total_cost

        summary_rows = []
        grand_exits = Decimal('0.00')
        grand_returns = Decimal('0.00')

        for data in aggregated.values():
            net_value = data['exits_value'] - data['returns_value']
            grand_exits += data['exits_value']
            grand_returns += data['returns_value']
            summary_rows.append(
                {
                    'cost_center': data['cost_center'],
                    'exits_count': len(data['exit_movements']),
                    'exits_value': data['exits_value'],
                    'returns_value': data['returns_value'],
                    'net_value': net_value,
                }
            )

        summary_rows.sort(key=lambda r: r['net_value'], reverse=True)
        grand_net = grand_exits - grand_returns

        for row in summary_rows:
            if grand_net > Decimal('0'):
                pct = (row['net_value'] / grand_net) * Decimal('100')
                row['share_pct'] = pct.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
            else:
                row['share_pct'] = Decimal('0.0')

        if export_format == 'csv':
            headers = [
                'Código',
                'Setor / Centro de Custo',
                'Qtd. Saídas',
                'Saídas (R$)',
                'Devoluções (R$)',
                'Consumo Líquido (R$)',
                'Participação (%)',
            ]
            rows = [
                [
                    r['cost_center'].code or '',
                    r['cost_center'].name,
                    r['exits_count'],
                    _fmt_money(r['exits_value']),
                    _fmt_money(r['returns_value']),
                    _fmt_money(r['net_value']),
                    f"{r['share_pct']:.1f}%".replace('.', ','),
                ]
                for r in summary_rows
            ]
            return _csv_response(f'relatorio_consumo_setores_{today.isoformat()}.csv', headers, rows)

        context.update(
            {
                'summary_rows': summary_rows,
                'kpis': {
                    'sectors_count': len(summary_rows),
                    'grand_exits': grand_exits,
                    'grand_returns': grand_returns,
                    'grand_net': grand_net,
                },
            }
        )
        return render(request, self.template_name, context)

    # ------------------------------------------------------------------
    # 4. Notas Fiscais de Entrada
    # ------------------------------------------------------------------
    def _handle_invoices(self, request, context, export_format):
        f = context['filters']
        today = context['today']
        date_from = _parse_date(f['date_from'])
        date_to = _parse_date(f['date_to'])

        qs = Invoice.objects.select_related(
            'movement',
            'movement__supplier',
            'movement__destination_warehouse',
            'movement__created_by',
        ).order_by('-issue_date', '-id')

        if f['status'] in (
            StockMovement.Status.CONFIRMED,
            StockMovement.Status.CANCELLED,
        ):
            qs = qs.filter(movement__status=f['status'])

        if date_from:
            qs = qs.filter(issue_date__gte=date_from)
        if date_to:
            qs = qs.filter(issue_date__lte=date_to)

        if f['supplier'].isdigit():
            qs = qs.filter(movement__supplier_id=int(f['supplier']))
        if f['warehouse'].isdigit():
            qs = qs.filter(movement__destination_warehouse_id=int(f['warehouse']))
        if f['q']:
            qs = qs.filter(
                Q(number__icontains=f['q'])
                | Q(series__icontains=f['q'])
                | Q(movement__supplier__name__icontains=f['q'])
                | Q(notes__icontains=f['q'])
            )

        if export_format == 'csv':
            headers = [
                'Número NF',
                'Série',
                'Emissão',
                'Recebimento',
                'Vencimento',
                'Lançamento',
                'Status',
                'Fornecedor',
                'Almoxarifado',
                'Produtos (R$)',
                'Frete (R$)',
                'Desconto (R$)',
                'Total NF (R$)',
            ]
            rows = [
                [
                    inv.number,
                    inv.series,
                    inv.issue_date.strftime('%d/%m/%Y'),
                    inv.received_date.strftime('%d/%m/%Y'),
                    inv.due_date.strftime('%d/%m/%Y') if inv.due_date else '',
                    inv.entry_date.strftime('%d/%m/%Y'),
                    inv.movement.get_status_display(),
                    inv.movement.supplier.name if inv.movement.supplier else '',
                    inv.movement.destination_warehouse.name if inv.movement.destination_warehouse else '',
                    _fmt_money(inv.products_total),
                    _fmt_money(inv.freight),
                    _fmt_money(inv.discount),
                    _fmt_money(inv.total_amount),
                ]
                for inv in qs
            ]
            return _csv_response(f'relatorio_notas_fiscais_{today.isoformat()}.csv', headers, rows)

        totals = qs.aggregate(
            products_sum=Sum('products_total'),
            freight_sum=Sum('freight'),
            discount_sum=Sum('discount'),
            total_sum=Sum('total_amount'),
        )

        paginator = Paginator(qs, self.PER_PAGE)
        page_obj = paginator.get_page(request.GET.get('page'))

        context.update(
            {
                'page_obj': page_obj,
                'kpis': {
                    'records_count': paginator.count,
                    'products_sum': totals['products_sum'] or Decimal('0.00'),
                    'freight_sum': totals['freight_sum'] or Decimal('0.00'),
                    'discount_sum': totals['discount_sum'] or Decimal('0.00'),
                    'total_sum': totals['total_sum'] or Decimal('0.00'),
                },
            }
        )
        return render(request, self.template_name, context)
