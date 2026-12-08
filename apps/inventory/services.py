from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.utils import format_decimal
from apps.materials.models import Material

from .models import (
    InventoryCount,
    InventoryCountItem,
    Invoice,
    MaterialRequest,
    MaterialRequestItem,
    PurchaseOrder,
    PurchaseOrderItem,
    StockBalance,
    StockMovement,
    StockMovementItem,
)

COST_PRECISION = Decimal('0.0001')
MONEY_PRECISION = Decimal('0.01')


def _quantize_cost(value):
    return value.quantize(COST_PRECISION, rounding=ROUND_HALF_UP)


def _quantize_money(value):
    return value.quantize(MONEY_PRECISION, rounding=ROUND_HALF_UP)


def _get_global_stock(material):
    return (
        StockBalance.objects.filter(material=material).aggregate(total=Sum('quantity'))[
            'total'
        ]
        or Decimal('0')
    )


def _normalize_tracking(material, batch_number='', expiration_date=None):
    batch = (batch_number or '').strip().upper()

    if material.track_batch:
        if not batch:
            raise ValidationError(
                f'O material "{material.name}" exige a informação do lote.'
            )
    else:
        batch = ''

    if material.track_expiration:
        if not expiration_date:
            raise ValidationError(
                f'O material "{material.name}" exige a informação da data de validade.'
            )
    else:
        expiration_date = None

    return batch, expiration_date


def get_active_inventories():
    return list(
        InventoryCount.objects.filter(status=InventoryCount.Status.IN_PROGRESS)
        .select_related('warehouse', 'category', 'created_by')
        .order_by('started_at', 'id')
    )


def get_active_inventory_lock_summary():
    active = get_active_inventories()
    general = next((inv for inv in active if inv.scope == InventoryCount.Scope.GENERAL), None)
    locked_warehouse_ids = {
        inv.warehouse_id
        for inv in active
        if inv.scope == InventoryCount.Scope.WAREHOUSE and inv.warehouse_id
    }
    locked_category_ids = {
        inv.category_id
        for inv in active
        if inv.scope == InventoryCount.Scope.CATEGORY and inv.category_id
    }
    return {
        'has_active': bool(active),
        'has_general': general is not None,
        'general_inventory': general,
        'locked_warehouse_ids': locked_warehouse_ids,
        'locked_category_ids': locked_category_ids,
        'active_inventories': active,
    }


def assert_not_locked_for_inventory(
    *,
    warehouses=None,
    materials=None,
    action_label='esta operação',
):
    """
    Valida se há algum Inventário em andamento bloqueando os almoxarifados ou
    materiais envolvidos na operação. Levanta ValidationError com mensagem clara.
    """
    active = get_active_inventories()
    if not active:
        return

    warehouse_ids = {w.pk for w in (warehouses or []) if w is not None}
    material_list = [m for m in (materials or []) if m is not None]

    for inv in active:
        if inv.scope == InventoryCount.Scope.GENERAL:
            raise ValidationError(
                f'Não é possível realizar {action_label}: há um Inventário Geral (#{inv.pk}) '
                'em andamento. Todos os almoxarifados e materiais estão bloqueados até a finalização.'
            )
        if inv.scope == InventoryCount.Scope.WAREHOUSE and inv.warehouse_id in warehouse_ids:
            raise ValidationError(
                f'Não é possível realizar {action_label}: o almoxarifado "{inv.warehouse.name}" '
                f'está em processo de inventário (#{inv.pk}).'
            )
        if inv.scope == InventoryCount.Scope.CATEGORY and inv.category_id:
            for mat in material_list:
                if mat.category_id == inv.category_id:
                    raise ValidationError(
                        f'Não é possível realizar {action_label}: o material "{mat.name}" '
                        f'pertence à categoria "{inv.category.name}", que está em processo de '
                        f'inventário (#{inv.pk}) em todos os almoxarifados.'
                    )


@transaction.atomic
def register_entry(
    *,
    destination_warehouse,
    items,
    user,
    supplier=None,
    entry_type=StockMovement.EntryType.PURCHASE,
    source_movement=None,
    purchase_order=None,
    invoice_data=None,
    document_number='',
    notes='',
):
    entry_type = entry_type or StockMovement.EntryType.PURCHASE
    if entry_type not in dict(StockMovement.EntryType.choices):
        raise ValidationError({'entry_type': 'Tipo de entrada inválido.'})

    if not items:
        raise ValidationError('Adicione pelo menos um material para registrar a entrada.')

    assert_not_locked_for_inventory(
        warehouses=[destination_warehouse] if destination_warehouse else [],
        materials=[item.get('material') for item in items if item.get('material')],
        action_label='a entrada de materiais',
    )

    locked_loan = None
    loan_items_by_key = {}
    loan_returned_map = {}

    locked_po = None
    po_items_by_id = {}
    po_remaining_by_id = {}

    if entry_type == StockMovement.EntryType.BY_ORDER:
        if purchase_order is None:
            raise ValidationError({'purchase_order': 'Selecione o pedido de compra.'})
        locked_po = (
            PurchaseOrder.objects.select_for_update()
            .select_related('supplier')
            .get(pk=purchase_order.pk)
        )
        if not locked_po.can_receive_entry:
            raise ValidationError(
                {'purchase_order': 'Apenas pedidos de compra pendentes ou parciais podem receber entrada.'}
            )
        supplier = locked_po.supplier
        for po_item in locked_po.items.select_for_update().select_related('material', 'material__unit'):
            po_items_by_id[po_item.pk] = po_item
            po_remaining_by_id[po_item.pk] = po_item.remaining_quantity
    elif purchase_order is not None:
        raise ValidationError(
            {'purchase_order': 'O vínculo com pedido de compra só é permitido em entradas "Por Pedido".'}
        )

    if source_movement is not None:
        if entry_type != StockMovement.EntryType.LOAN:
            raise ValidationError(
                {'source_movement': 'O vínculo com empréstimo de saída só é permitido em entradas por empréstimo.'}
            )
        locked_loan = (
            StockMovement.objects.select_for_update()
            .select_related('source_warehouse', 'supplier', 'collaborator')
            .get(pk=source_movement.pk)
        )
        if (
            locked_loan.movement_type != StockMovement.MovementType.EXIT
            or locked_loan.exit_type != StockMovement.ExitType.LOAN
            or locked_loan.is_cancelled
        ):
            raise ValidationError(
                {'source_movement': 'Selecione um empréstimo de saída confirmado válido.'}
            )
        if supplier is None:
            supplier = locked_loan.supplier
        for src_item in locked_loan.items.select_related('material', 'material__category', 'material__unit'):
            key = (src_item.material_id, src_item.batch_number, src_item.expiration_date)
            loan_items_by_key[key] = src_item
        loan_returned_map = get_returned_quantities_for_exit(locked_loan)

    if not supplier and not (locked_loan and locked_loan.collaborator_id):
        raise ValidationError({'supplier': 'Selecione o fornecedor / parceiro da entrada.'})

    invoice_data = invoice_data or {}
    discount = _quantize_money(Decimal(invoice_data.get('discount') or '0.00'))
    freight = _quantize_money(Decimal(invoice_data.get('freight') or '0.00'))

    if discount < Decimal('0'):
        raise ValidationError({'discount': 'O desconto não pode ser negativo.'})
    if freight < Decimal('0'):
        raise ValidationError({'freight': 'O frete não pode ser negativo.'})

    # Pré-validação dos itens e cálculo do valor total bruto dos produtos
    prepared_items = []
    products_total = Decimal('0.00')
    total_quantity = Decimal('0')

    for item in items:
        material_ref = item['material']
        entry_quantity = item['quantity']
        unit_cost = item.get('unit_cost')
        raw_factor = item.get('conversion_factor')
        conversion_factor = Decimal(raw_factor) if raw_factor is not None else Decimal('1')
        entry_unit = item.get('entry_unit') or material_ref.unit

        if entry_quantity is None or entry_quantity <= Decimal('0'):
            raise ValidationError(
                f'A quantidade do material "{material_ref.name}" deve ser maior que zero.'
            )
        if conversion_factor <= Decimal('0'):
            raise ValidationError(
                f'O fator de conversão do material "{material_ref.name}" deve ser maior que zero.'
            )

        base_quantity = (Decimal(entry_quantity) * conversion_factor).quantize(
            Decimal('0.001'), rounding=ROUND_HALF_UP
        )

        linked_po_item = None
        if locked_po is not None:
            po_item_ref = item.get('purchase_order_item')
            po_item_id = (
                po_item_ref.pk
                if isinstance(po_item_ref, PurchaseOrderItem)
                else (int(po_item_ref) if po_item_ref and str(po_item_ref).isdigit() else None)
            )
            if po_item_id is None or po_item_id not in po_items_by_id:
                raise ValidationError(
                    f'O item "{material_ref.name}" não está vinculado a um item válido do Pedido de Compra #{locked_po.pk}.'
                )
            linked_po_item = po_items_by_id[po_item_id]
            if linked_po_item.material_id is None:
                raise ValidationError(
                    f'O item "{linked_po_item.custom_description}" ainda não possui um material cadastrado vinculado.'
                )
            if linked_po_item.material_id != material_ref.pk:
                raise ValidationError(
                    f'O material informado não corresponde ao item do Pedido de Compra #{locked_po.pk}.'
                )
            rem = po_remaining_by_id[po_item_id]
            if base_quantity > rem:
                raise ValidationError(
                    f'A quantidade recebida de "{material_ref.name}" ({format_decimal(base_quantity)} '
                    f'{material_ref.unit}) ultrapassa o saldo pendente do Pedido de Compra #{locked_po.pk} '
                    f'({format_decimal(rem)} {material_ref.unit}).'
                )
            po_remaining_by_id[po_item_id] = rem - base_quantity

        if locked_loan is not None:
            norm_batch, norm_exp = _normalize_tracking(
                material_ref,
                item.get('batch_number', ''),
                item.get('expiration_date'),
            )
            key = (material_ref.pk, norm_batch, norm_exp)
            src_item = loan_items_by_key.get(key)
            if src_item is None:
                raise ValidationError(
                    f'O material "{material_ref.name}" (lote/validade informado) não faz parte do '
                    f'Empréstimo #{locked_loan.pk}.'
                )
            already_returned = loan_returned_map.get(key, Decimal('0'))
            remaining = src_item.quantity - already_returned
            if base_quantity > remaining:
                raise ValidationError(
                    f'A quantidade devolvida de "{material_ref.name}" ({format_decimal(base_quantity)} '
                    f'{material_ref.unit}) ultrapassa o saldo pendente do Empréstimo #{locked_loan.pk} '
                    f'({format_decimal(remaining)} {material_ref.unit}).'
                )
            loan_returned_map[key] = already_returned + base_quantity
            # Usa sempre o custo unitário da saída original para integridade do CMP
            gross_unit_cost = src_item.unit_cost
            gross_subtotal = _quantize_money(base_quantity * gross_unit_cost)
            entry_unit_cost_dec = _quantize_cost(gross_subtotal / Decimal(entry_quantity))
        else:
            if unit_cost is None:
                if entry_type in (
                    StockMovement.EntryType.PURCHASE,
                    StockMovement.EntryType.BY_ORDER,
                ):
                    raise ValidationError(
                        f'Informe um valor unitário válido para o material "{material_ref.name}".'
                    )
                unit_cost = Decimal('0.0000')
            if Decimal(unit_cost) < Decimal('0'):
                raise ValidationError(
                    f'Informe um valor unitário válido para o material "{material_ref.name}".'
                )
            entry_unit_cost_dec = _quantize_cost(Decimal(unit_cost))
            gross_subtotal = _quantize_money(Decimal(entry_quantity) * entry_unit_cost_dec)
            gross_unit_cost = (
                entry_unit_cost_dec
                if conversion_factor == Decimal('1')
                else _quantize_cost(gross_subtotal / base_quantity)
            )

        products_total += gross_subtotal
        total_quantity += base_quantity
        prepared_items.append(
            {
                'material_pk': material_ref.pk,
                'quantity': base_quantity,
                'entry_unit': entry_unit,
                'entry_quantity': Decimal(entry_quantity),
                'conversion_factor': conversion_factor,
                'entry_unit_cost': entry_unit_cost_dec,
                'gross_unit_cost': gross_unit_cost,
                'gross_subtotal': gross_subtotal,
                'batch_number': item.get('batch_number', ''),
                'expiration_date': item.get('expiration_date'),
                'purchase_order_item': linked_po_item,
            }
        )

    invoice_total = _quantize_money(products_total + freight - discount)
    if invoice_total < Decimal('0'):
        raise ValidationError(
            {
                'discount': (
                    'O desconto não pode ser maior que a soma do valor dos produtos e do frete.'
                )
            }
        )

    # Opção A (CPC 16): rateio proporcional de (Frete - Desconto) no custo efetivo dos itens
    net_adjustment = freight - discount
    allocated_so_far = Decimal('0.00')
    last_idx = len(prepared_items) - 1

    for idx, p_item in enumerate(prepared_items):
        if net_adjustment == Decimal('0.00'):
            effective_total = p_item['gross_subtotal']
            effective_unit_cost = p_item['gross_unit_cost']
        else:
            if idx == last_idx:
                share = net_adjustment - allocated_so_far
            elif products_total > Decimal('0'):
                share = _quantize_money(
                    net_adjustment * (p_item['gross_subtotal'] / products_total)
                )
                allocated_so_far += share
            else:
                share = _quantize_money(
                    net_adjustment * (p_item['quantity'] / total_quantity)
                )
                allocated_so_far += share

            effective_total = max(Decimal('0.00'), p_item['gross_subtotal'] + share)
            effective_unit_cost = _quantize_cost(effective_total / p_item['quantity'])

        p_item['effective_total'] = effective_total
        p_item['effective_unit_cost'] = effective_unit_cost

    inv_number = (invoice_data.get('number') or document_number or '').strip()
    inv_series = (invoice_data.get('series') or '').strip()
    inv_notes = (invoice_data.get('notes') if 'notes' in invoice_data else notes) or ''
    inv_notes = inv_notes.strip()
    display_doc = f'{inv_number}/{inv_series}' if (inv_number and inv_series) else inv_number

    movement = StockMovement.objects.create(
        movement_type=StockMovement.MovementType.ENTRY,
        entry_type=entry_type,
        status=StockMovement.Status.CONFIRMED,
        document_number=display_doc,
        supplier=supplier,
        collaborator=locked_loan.collaborator if locked_loan else None,
        source_movement=locked_loan,
        purchase_order=locked_po,
        destination_warehouse=destination_warehouse,
        notes=inv_notes,
        total_cost=invoice_total,
        created_by=user,
    )

    if invoice_data and inv_number:
        today = timezone.localdate()
        Invoice.objects.create(
            movement=movement,
            number=inv_number,
            series=inv_series,
            issue_date=invoice_data.get('issue_date') or today,
            due_date=invoice_data.get('due_date'),
            received_date=invoice_data.get('received_date') or today,
            products_total=products_total,
            discount=discount,
            freight=freight,
            total_amount=invoice_total,
            notes=inv_notes,
        )

    for p_item in prepared_items:
        material = (
            Material.objects.select_for_update()
            .select_related('category')
            .get(pk=p_item['material_pk'])
        )
        quantity = p_item['quantity']
        effective_unit_cost = p_item['effective_unit_cost']
        effective_total = p_item['effective_total']

        batch, expiration = _normalize_tracking(
            material,
            p_item['batch_number'],
            p_item['expiration_date'],
        )

        # Saldo global atual (todos os almoxarifados) ANTES de somar a nova entrada
        current_global_stock = _get_global_stock(material)
        if current_global_stock <= Decimal('0'):
            new_average_cost = effective_unit_cost
        else:
            total_current_value = current_global_stock * material.average_cost
            total_entry_value = quantity * effective_unit_cost
            new_average_cost = _quantize_cost(
                (total_current_value + total_entry_value) / (current_global_stock + quantity)
            )

        material.average_cost = new_average_cost
        material.save(update_fields=['average_cost', 'updated_at'])

        balance, _ = StockBalance.objects.select_for_update().get_or_create(
            material=material,
            warehouse=destination_warehouse,
            batch_number=batch,
            expiration_date=expiration,
            defaults={'quantity': Decimal('0')},
        )
        balance.quantity += quantity
        balance.save(update_fields=['quantity', 'updated_at'])

        StockMovementItem.objects.create(
            movement=movement,
            material=material,
            quantity=quantity,
            batch_number=batch,
            expiration_date=expiration,
            unit_cost=effective_unit_cost,
            total_cost=effective_total,
            entry_unit=p_item['entry_unit'],
            entry_quantity=p_item['entry_quantity'],
            conversion_factor=p_item['conversion_factor'],
            entry_unit_cost=p_item['entry_unit_cost'],
            purchase_order_item=p_item['purchase_order_item'],
        )

    if locked_po is not None:
        all_fulfilled = True
        for po_item in po_items_by_id.values():
            new_fulfilled = po_item.requested_quantity - po_remaining_by_id[po_item.pk]
            if new_fulfilled != po_item.fulfilled_quantity:
                po_item.fulfilled_quantity = new_fulfilled
                po_item.save(update_fields=['fulfilled_quantity'])
            if po_item.fulfilled_quantity < po_item.requested_quantity:
                all_fulfilled = False
        locked_po.status = (
            PurchaseOrder.Status.FULFILLED
            if all_fulfilled
            else PurchaseOrder.Status.PARTIALLY_FULFILLED
        )
        locked_po.save(update_fields=['status', 'updated_at'])

    return movement


@transaction.atomic
def register_exit(
    *,
    source_warehouse,
    items,
    user,
    exit_type=StockMovement.ExitType.SECTOR,
    cost_center=None,
    collaborator=None,
    supplier=None,
    expected_return_date=None,
    recipient='',
    document_number='',
    notes='',
):
    if not source_warehouse:
        raise ValidationError({'source_warehouse': 'Selecione o almoxarifado de origem.'})

    if not items:
        raise ValidationError('Adicione pelo menos um material para registrar a saída.')

    assert_not_locked_for_inventory(
        warehouses=[source_warehouse],
        materials=[item.get('material') for item in items if item.get('material')],
        action_label='a saída de materiais',
    )

    exit_type = exit_type or StockMovement.ExitType.SECTOR
    if exit_type == StockMovement.ExitType.SECTOR:
        if not cost_center:
            raise ValidationError({'cost_center': 'Selecione o setor / centro de custo.'})
        collaborator = None
        supplier = None
        expected_return_date = None
    elif exit_type == StockMovement.ExitType.COLLABORATOR:
        if not collaborator:
            raise ValidationError({'collaborator': 'Selecione o colaborador.'})
        supplier = None
        expected_return_date = None
    elif exit_type == StockMovement.ExitType.DONATION:
        if not supplier:
            raise ValidationError({'supplier': 'Selecione a empresa beneficiada pela doação.'})
        cost_center = None
        collaborator = None
        expected_return_date = None
    elif exit_type == StockMovement.ExitType.LOAN:
        if not collaborator and not supplier:
            raise ValidationError(
                {
                    'collaborator': 'Informe um colaborador ou uma empresa/parceiro para o empréstimo.',
                    'supplier': 'Informe um colaborador ou uma empresa/parceiro para o empréstimo.',
                }
            )
        cost_center = None
    else:
        raise ValidationError({'exit_type': 'Tipo de saída inválido.'})

    resolved_recipient = (recipient or '').strip()
    if not resolved_recipient:
        if collaborator:
            resolved_recipient = collaborator.get_full_name() or collaborator.username
        elif supplier:
            resolved_recipient = supplier.name

    movement = StockMovement.objects.create(
        movement_type=StockMovement.MovementType.EXIT,
        exit_type=exit_type,
        status=StockMovement.Status.CONFIRMED,
        document_number=(document_number or '').strip(),
        source_warehouse=source_warehouse,
        cost_center=cost_center,
        collaborator=collaborator,
        supplier=supplier,
        expected_return_date=expected_return_date,
        recipient=resolved_recipient,
        notes=(notes or '').strip(),
        created_by=user,
    )

    movement_total_cost = Decimal('0.00')

    for item in items:
        material = (
            Material.objects.select_for_update()
            .select_related('category')
            .get(pk=item['material'].pk)
        )
        quantity = item['quantity']
        if quantity is None or quantity <= Decimal('0'):
            raise ValidationError(
                f'A quantidade do material "{material.name}" deve ser maior que zero.'
            )

        batch, expiration = _normalize_tracking(
            material,
            item.get('batch_number', ''),
            item.get('expiration_date'),
        )

        source_balance = (
            StockBalance.objects.select_for_update()
            .filter(
                material=material,
                warehouse=source_warehouse,
                batch_number=batch,
                expiration_date=expiration,
            )
            .first()
        )
        available = source_balance.quantity if source_balance else Decimal('0')
        if available < quantity:
            extra = []
            if batch:
                extra.append(f'lote {batch}')
            if expiration:
                extra.append(f'validade {expiration:%d/%m/%Y}')
            suffix = f' ({", ".join(extra)})' if extra else ''
            raise ValidationError(
                f'Saldo insuficiente para "{material.name}"{suffix} em "{source_warehouse.name}". '
                f'Disponível: {format_decimal(available)} {material.unit}.'
            )

        source_balance.quantity -= quantity
        source_balance.save(update_fields=['quantity', 'updated_at'])

        # Snapshot imutável do custo médio vigente no momento da saída
        snapshot_cost = material.average_cost
        item_total_cost = _quantize_money(quantity * snapshot_cost)
        movement_total_cost += item_total_cost

        mov_item = StockMovementItem.objects.create(
            movement=movement,
            material=material,
            quantity=quantity,
            batch_number=batch,
            expiration_date=expiration,
            unit_cost=snapshot_cost,
            total_cost=item_total_cost,
        )
        if item.get('asset_ids'):
            from apps.it_assets.services import apply_asset_units_for_exit

            apply_asset_units_for_exit(
                movement=movement,
                movement_item=mov_item,
                asset_ids=item['asset_ids'],
                source_warehouse=source_warehouse,
                cost_center=cost_center,
                assigned_to=resolved_recipient,
                user=user,
            )

    movement.total_cost = _quantize_money(movement_total_cost)
    movement.save(update_fields=['total_cost'])
    return movement


@transaction.atomic
def register_return(
    *,
    destination_warehouse,
    cost_center,
    items,
    user,
    source_request=None,
    recipient='',
    document_number='',
    notes='',
):
    if not destination_warehouse:
        raise ValidationError(
            {'destination_warehouse': 'Selecione o almoxarifado de destino da devolução.'}
        )

    if not cost_center:
        raise ValidationError(
            {'cost_center': 'Selecione o setor / centro de custo que está devolvendo.'}
        )

    if not items:
        raise ValidationError('Adicione pelo menos um material para registrar a devolução.')

    assert_not_locked_for_inventory(
        warehouses=[destination_warehouse],
        materials=[item.get('material') for item in items if item.get('material')],
        action_label='a devolução de materiais',
    )

    movement = StockMovement.objects.create(
        movement_type=StockMovement.MovementType.RETURN,
        status=StockMovement.Status.CONFIRMED,
        document_number=(document_number or '').strip(),
        destination_warehouse=destination_warehouse,
        cost_center=cost_center,
        source_request=source_request,
        recipient=(recipient or '').strip(),
        notes=(notes or '').strip(),
        created_by=user,
    )

    movement_total_cost = Decimal('0.00')

    for item in items:
        material = (
            Material.objects.select_for_update()
            .select_related('category')
            .get(pk=item['material'].pk)
        )
        quantity = item['quantity']
        if quantity is None or quantity <= Decimal('0'):
            raise ValidationError(
                f'A quantidade do material "{material.name}" deve ser maior que zero.'
            )

        batch, expiration = _normalize_tracking(
            material,
            item.get('batch_number', ''),
            item.get('expiration_date'),
        )

        dest_balance, _ = StockBalance.objects.select_for_update().get_or_create(
            material=material,
            warehouse=destination_warehouse,
            batch_number=batch,
            expiration_date=expiration,
            defaults={'quantity': Decimal('0')},
        )
        dest_balance.quantity += quantity
        dest_balance.save(update_fields=['quantity', 'updated_at'])

        # Devolução interna usa o CMP vigente como snapshot sem distorcer o custo médio
        snapshot_cost = material.average_cost
        item_total_cost = _quantize_money(quantity * snapshot_cost)
        movement_total_cost += item_total_cost

        StockMovementItem.objects.create(
            movement=movement,
            material=material,
            quantity=quantity,
            batch_number=batch,
            expiration_date=expiration,
            unit_cost=snapshot_cost,
            total_cost=item_total_cost,
        )

    movement.total_cost = _quantize_money(movement_total_cost)
    movement.save(update_fields=['total_cost'])
    return movement


def get_returned_quantities_for_exit(source_movement):
    """
    Retorna um mapa {(material_id, batch_number, expiration_date): Decimal}
    com as quantidades já devolvidas em movimentações RETURN ou ENTRY (Empréstimo)
    confirmadas vinculadas diretamente a `source_movement`.
    """
    returned = {}
    return_items = (
        StockMovementItem.objects.filter(
            movement__source_movement=source_movement,
            movement__status=StockMovement.Status.CONFIRMED,
        )
        .filter(
            Q(movement__movement_type=StockMovement.MovementType.RETURN)
            | Q(
                movement__movement_type=StockMovement.MovementType.ENTRY,
                movement__entry_type=StockMovement.EntryType.LOAN,
            )
        )
    )
    for item in return_items:
        key = (item.material_id, item.batch_number, item.expiration_date)
        returned[key] = returned.get(key, Decimal('0')) + item.quantity
    return returned


@transaction.atomic
def register_exit_return(
    *,
    source_movement,
    items_data,
    user,
    destination_warehouse=None,
    document_number='',
    notes='',
):
    """
    Registra devolução total ou parcial vinculada diretamente a uma movimentação de saída.
    Usa o `unit_cost` registrado na saída original para manter a consistência do CMP.
    """
    locked_exit = (
        StockMovement.objects.select_for_update()
        .select_related('source_warehouse', 'cost_center', 'collaborator', 'supplier')
        .get(pk=source_movement.pk)
    )
    if locked_exit.movement_type != StockMovement.MovementType.EXIT:
        raise ValidationError('Apenas movimentações de saída podem receber devolução.')
    if locked_exit.is_cancelled:
        raise ValidationError('Não é possível registrar devolução de uma saída cancelada.')
    if locked_exit.exit_type == StockMovement.ExitType.DONATION:
        raise ValidationError('Saídas por doação não aceitam registro de devolução.')

    target_warehouse = destination_warehouse or locked_exit.source_warehouse
    if not target_warehouse:
        raise ValidationError({'destination_warehouse': 'Selecione o almoxarifado de destino.'})

    returned_map = get_returned_quantities_for_exit(locked_exit)
    exit_items = list(
        locked_exit.items.select_related('material', 'material__category', 'material__unit').order_by('id')
    )
    assert_not_locked_for_inventory(
        warehouses=[target_warehouse],
        materials=[ei.material for ei in exit_items],
        action_label='a devolução desta saída',
    )

    to_return = []
    for src_item in exit_items:
        qty = items_data.get(src_item.pk, Decimal('0'))
        if qty is None:
            qty = Decimal('0')
        if qty < Decimal('0'):
            raise ValidationError(
                f'A quantidade devolvida de "{src_item.material.name}" não pode ser negativa.'
            )
        if qty == Decimal('0'):
            continue

        key = (src_item.material_id, src_item.batch_number, src_item.expiration_date)
        already_returned = returned_map.get(key, Decimal('0'))
        remaining = src_item.quantity - already_returned
        if qty > remaining:
            raise ValidationError(
                f'A quantidade devolvida de "{src_item.material.name}" ({format_decimal(qty)} '
                f'{src_item.material.unit}) ultrapassa o saldo pendente da saída '
                f'({format_decimal(remaining)} {src_item.material.unit}).'
            )

        to_return.append((src_item, qty))
        returned_map[key] = already_returned + qty

    if not to_return:
        raise ValidationError(
            'Informe quantidade devolvida maior que zero para pelo menos um item.'
        )

    movement = StockMovement.objects.create(
        movement_type=StockMovement.MovementType.RETURN,
        status=StockMovement.Status.CONFIRMED,
        document_number=(document_number or f'DEV-SAI-{locked_exit.pk}').strip(),
        destination_warehouse=target_warehouse,
        cost_center=locked_exit.cost_center,
        collaborator=locked_exit.collaborator,
        supplier=locked_exit.supplier,
        recipient=locked_exit.recipient,
        source_movement=locked_exit,
        notes=(notes or f'Devolução referente à Saída #{locked_exit.pk}').strip(),
        created_by=user,
    )

    movement_total_cost = Decimal('0.00')

    for src_item, qty in to_return:
        material = (
            Material.objects.select_for_update()
            .select_related('category')
            .get(pk=src_item.material_id)
        )
        original_unit_cost = src_item.unit_cost
        item_total_cost = _quantize_money(qty * original_unit_cost)
        movement_total_cost += item_total_cost

        # Recalcula CMP ponderando o saldo global atual + devolução ao custo original da saída
        current_global_stock = _get_global_stock(material)
        if current_global_stock <= Decimal('0'):
            new_average_cost = original_unit_cost
        else:
            total_current_value = current_global_stock * material.average_cost
            total_return_value = qty * original_unit_cost
            new_average_cost = _quantize_cost(
                (total_current_value + total_return_value) / (current_global_stock + qty)
            )
        material.average_cost = new_average_cost
        material.save(update_fields=['average_cost', 'updated_at'])

        dest_balance, _ = StockBalance.objects.select_for_update().get_or_create(
            material=material,
            warehouse=target_warehouse,
            batch_number=src_item.batch_number,
            expiration_date=src_item.expiration_date,
            defaults={'quantity': Decimal('0')},
        )
        dest_balance.quantity += qty
        dest_balance.save(update_fields=['quantity', 'updated_at'])

        StockMovementItem.objects.create(
            movement=movement,
            material=material,
            quantity=qty,
            batch_number=src_item.batch_number,
            expiration_date=src_item.expiration_date,
            unit_cost=original_unit_cost,
            total_cost=item_total_cost,
        )

    movement.total_cost = _quantize_money(movement_total_cost)
    movement.save(update_fields=['total_cost'])
    return movement


def get_returned_quantities_for_request(material_request):
    """
    Retorna um mapa {(material_id, batch_number, expiration_date): Decimal}
    com as quantidades já devolvidas em devoluções confirmadas deste pedido.
    """
    returned = {}
    items = StockMovementItem.objects.filter(
        movement__source_request=material_request,
        movement__movement_type=StockMovement.MovementType.RETURN,
        movement__status=StockMovement.Status.CONFIRMED,
    )
    for item in items:
        key = (item.material_id, item.batch_number, item.expiration_date)
        returned[key] = returned.get(key, Decimal('0')) + item.quantity
    return returned


@transaction.atomic
def register_request_return(
    *,
    material_request,
    items_data,
    user,
    recipient='',
    notes='',
):
    locked_req = (
        MaterialRequest.objects.select_for_update()
        .select_related('cost_center', 'warehouse', 'requested_by')
        .get(pk=material_request.pk)
    )

    confirmed_movements = list(
        locked_req.fulfillment_movements.filter(status=StockMovement.Status.CONFIRMED)
    )
    if not locked_req.is_fulfilled or not confirmed_movements:
        raise ValidationError('Apenas pedidos atendidos podem receber devolução de materiais.')

    already_returned_map = get_returned_quantities_for_request(locked_req)
    mov_items = list(
        StockMovementItem.objects.filter(movement__in=confirmed_movements)
        .select_related('material', 'material__category')
        .order_by('id')
    )

    # Mapa auxiliar por req_item.pk para retrocompatibilidade quando houver 1 lote por material
    req_items_by_mat = {}
    for ri in locked_req.items.filter(fulfilled_quantity__gt=Decimal('0')):
        req_items_by_mat[ri.material_id] = ri.pk

    return_items = []
    for mov_item in mov_items:
        qty = items_data.get(mov_item.pk)
        if qty is None and mov_item.material_id in req_items_by_mat:
            qty = items_data.get(req_items_by_mat[mov_item.material_id], Decimal('0'))
        if qty is None:
            qty = Decimal('0')

        if qty < Decimal('0'):
            raise ValidationError(
                f'A quantidade a devolver de "{mov_item.material.name}" não pode ser negativa.'
            )

        key = (mov_item.material_id, mov_item.batch_number, mov_item.expiration_date)
        already_returned = already_returned_map.get(key, Decimal('0'))
        max_returnable = max(Decimal('0'), mov_item.quantity - already_returned)

        if qty > max_returnable:
            raise ValidationError(
                f'A quantidade a devolver de "{mov_item.material.name}" '
                f'({format_decimal(qty)} {mov_item.material.unit}) excede o saldo '
                f'devolvível do pedido ({format_decimal(max_returnable)} {mov_item.material.unit}).'
            )

        if qty > Decimal('0'):
            return_items.append(
                {
                    'material': mov_item.material,
                    'quantity': qty,
                    'batch_number': mov_item.batch_number,
                    'expiration_date': mov_item.expiration_date,
                }
            )

    if not return_items:
        raise ValidationError(
            'Informe quantidade maior que zero para pelo menos um material a devolver.'
        )

    return register_return(
        destination_warehouse=locked_req.warehouse,
        cost_center=locked_req.cost_center,
        items=return_items,
        user=user,
        source_request=locked_req,
        recipient=(recipient or '').strip(),
        document_number=f'DEV-PED-{locked_req.pk}',
        notes=(notes or f'Devolução referente ao Pedido #{locked_req.pk}').strip(),
    )


@transaction.atomic
def create_material_request(
    *,
    warehouse,
    items,
    user,
    request_type=MaterialRequest.RequestType.SECTOR,
    cost_center=None,
    destination_warehouse=None,
    notes='',
):
    if not warehouse:
        raise ValidationError({'warehouse': 'Selecione o almoxarifado de origem.'})

    if request_type == MaterialRequest.RequestType.TRANSFER:
        if not destination_warehouse:
            raise ValidationError(
                {'destination_warehouse': 'Selecione o almoxarifado solicitante (destino).'}
            )
        if destination_warehouse == warehouse:
            raise ValidationError(
                {
                    'destination_warehouse': (
                        'O almoxarifado solicitante (destino) deve ser diferente do almoxarifado de origem.'
                    )
                }
            )
        cost_center = None
    else:
        request_type = MaterialRequest.RequestType.SECTOR
        if not cost_center:
            raise ValidationError({'cost_center': 'Selecione o setor / centro de custo.'})
        allowed, reason = cost_center.check_request_allowed()
        if not allowed:
            raise ValidationError({'cost_center': reason})
        destination_warehouse = None

    if not items:
        raise ValidationError('Adicione pelo menos um material ao pedido.')

    assert_not_locked_for_inventory(
        warehouses=[w for w in (warehouse, destination_warehouse) if w is not None],
        materials=[item.get('material') for item in items if item.get('material')],
        action_label='o pedido de materiais',
    )

    material_request = MaterialRequest.objects.create(
        request_type=request_type,
        cost_center=cost_center,
        destination_warehouse=destination_warehouse,
        warehouse=warehouse,
        status=MaterialRequest.Status.PENDING,
        requested_by=user,
        notes=(notes or '').strip(),
    )

    for item in items:
        material = item['material']
        qty = item['requested_quantity']
        if qty is None or qty <= Decimal('0'):
            raise ValidationError(
                f'A quantidade solicitada de "{material.name}" deve ser maior que zero.'
            )
        MaterialRequestItem.objects.create(
            request=material_request,
            material=material,
            requested_quantity=qty,
        )

    return material_request


@transaction.atomic
def fulfill_material_request(
    *,
    material_request,
    items_data,
    user,
    notes='',
    asset_selections=None,
):
    locked_req = (
        MaterialRequest.objects.select_for_update()
        .select_related('cost_center', 'destination_warehouse', 'warehouse', 'requested_by')
        .get(pk=material_request.pk)
    )

    if not locked_req.can_be_fulfilled:
        raise ValidationError(
            'Apenas pedidos pendentes ou atendidos parcialmente podem ser atendidos.'
        )

    req_items = list(locked_req.items.select_related('material', 'material__category'))
    assert_not_locked_for_inventory(
        warehouses=[
            w for w in (locked_req.warehouse, locked_req.destination_warehouse) if w is not None
        ],
        materials=[ri.material for ri in req_items],
        action_label='o atendimento deste pedido',
    )
    movement_items = []
    all_fully_fulfilled = True

    for req_item in req_items:
        remaining = req_item.remaining_quantity
        payload = items_data.get(req_item.pk, {})

        if 'allocations' in payload:
            raw_allocs = payload['allocations']
        else:
            qty_single = payload.get('fulfilled_quantity', Decimal('0'))
            if qty_single is None:
                qty_single = Decimal('0')
            raw_allocs = [
                {
                    'quantity': qty_single,
                    'batch_number': payload.get('batch_number', ''),
                    'expiration_date': payload.get('expiration_date'),
                }
            ]

        total_now = Decimal('0')
        positive_allocs = []

        for alloc in raw_allocs:
            qty = alloc.get('quantity', Decimal('0'))
            if qty is None:
                qty = Decimal('0')
            if qty < Decimal('0'):
                raise ValidationError(
                    f'A quantidade liberada de "{req_item.material.name}" não pode ser negativa.'
                )
            total_now += qty
            if qty > Decimal('0'):
                batch, expiration = _normalize_tracking(
                    req_item.material,
                    alloc.get('batch_number', ''),
                    alloc.get('expiration_date'),
                )
                positive_allocs.append(
                    {
                        'material': req_item.material,
                        'quantity': qty,
                        'batch_number': batch,
                        'expiration_date': expiration,
                    }
                )

        if total_now > remaining:
            raise ValidationError(
                f'A quantidade liberada agora para "{req_item.material.name}" '
                f'({format_decimal(total_now)} {req_item.material.unit}) '
                f'não pode ser maior que a quantidade restante do pedido '
                f'({format_decimal(remaining)} {req_item.material.unit}).'
            )

        new_fulfilled_total = req_item.fulfilled_quantity + total_now
        if new_fulfilled_total < req_item.requested_quantity:
            all_fully_fulfilled = False

        if positive_allocs and asset_selections and asset_selections.get(req_item.pk):
            positive_allocs[0]['asset_ids'] = asset_selections[req_item.pk]

        movement_items.extend(positive_allocs)
        req_item.fulfilled_quantity = new_fulfilled_total
        if len(positive_allocs) == 1 and remaining == req_item.requested_quantity:
            req_item.batch_number = positive_allocs[0]['batch_number']
            req_item.expiration_date = positive_allocs[0]['expiration_date']
        elif total_now > Decimal('0'):
            req_item.batch_number = ''
            req_item.expiration_date = None

    if not movement_items:
        raise ValidationError(
            'Informe quantidade liberada maior que zero para pelo menos um material.'
        )

    if locked_req.is_transfer_request:
        movement = register_transfer(
            source_warehouse=locked_req.warehouse,
            destination_warehouse=locked_req.destination_warehouse,
            items=movement_items,
            user=user,
            document_number=f'PED-TRF-{locked_req.pk}',
            notes=(notes or f'Atendimento do Pedido entre Almoxarifados #{locked_req.pk}').strip(),
        )
    else:
        requester_name = (
            locked_req.requested_by.get_full_name() or locked_req.requested_by.username
        )
        movement = register_exit(
            source_warehouse=locked_req.warehouse,
            cost_center=locked_req.cost_center,
            items=movement_items,
            user=user,
            recipient=requester_name,
            document_number=f'PED-{locked_req.pk}',
            notes=(notes or f'Atendimento do Pedido #{locked_req.pk}').strip(),
        )

    movement.fulfillment_request = locked_req
    movement.save(update_fields=['fulfillment_request'])

    for req_item in req_items:
        req_item.save(update_fields=['fulfilled_quantity', 'batch_number', 'expiration_date'])

    locked_req.fulfilled_by = user
    locked_req.fulfilled_at = timezone.now()
    if notes:
        locked_req.fulfillment_notes = (
            f'{locked_req.fulfillment_notes}\n{notes.strip()}'.strip()
            if locked_req.fulfillment_notes
            else notes.strip()
        )
    locked_req.status = (
        MaterialRequest.Status.FULFILLED
        if all_fully_fulfilled
        else MaterialRequest.Status.PARTIALLY_FULFILLED
    )
    locked_req.save(
        update_fields=['fulfilled_by', 'fulfilled_at', 'fulfillment_notes', 'status']
    )
    return locked_req


@transaction.atomic
def cancel_material_request(*, material_request, user):
    locked_req = MaterialRequest.objects.select_for_update().get(pk=material_request.pk)
    if locked_req.status != MaterialRequest.Status.PENDING:
        raise ValidationError('Apenas pedidos pendentes podem ser cancelados diretamente.')
    locked_req.status = MaterialRequest.Status.CANCELLED
    locked_req.save(update_fields=['status'])
    return locked_req


@transaction.atomic
def register_transfer(
    *,
    source_warehouse,
    destination_warehouse,
    items,
    user,
    document_number='',
    notes='',
):
    if source_warehouse == destination_warehouse:
        raise ValidationError(
            {
                'destination_warehouse': 'O almoxarifado de destino deve ser diferente do almoxarifado de origem.'
            }
        )

    if not items:
        raise ValidationError(
            'Adicione pelo menos um material para registrar a transferência.'
        )

    assert_not_locked_for_inventory(
        warehouses=[source_warehouse, destination_warehouse],
        materials=[item.get('material') for item in items if item.get('material')],
        action_label='a transferência de materiais',
    )

    movement = StockMovement.objects.create(
        movement_type=StockMovement.MovementType.TRANSFER,
        status=StockMovement.Status.CONFIRMED,
        document_number=(document_number or '').strip(),
        source_warehouse=source_warehouse,
        destination_warehouse=destination_warehouse,
        notes=(notes or '').strip(),
        created_by=user,
    )

    movement_total_cost = Decimal('0.00')

    for item in items:
        material = (
            Material.objects.select_for_update()
            .select_related('category')
            .get(pk=item['material'].pk)
        )
        quantity = item['quantity']
        if quantity is None or quantity <= Decimal('0'):
            raise ValidationError(
                f'A quantidade do material "{material.name}" deve ser maior que zero.'
            )

        batch, expiration = _normalize_tracking(
            material,
            item.get('batch_number', ''),
            item.get('expiration_date'),
        )

        source_balance = (
            StockBalance.objects.select_for_update()
            .filter(
                material=material,
                warehouse=source_warehouse,
                batch_number=batch,
                expiration_date=expiration,
            )
            .first()
        )
        available = source_balance.quantity if source_balance else Decimal('0')
        if available < quantity:
            extra = []
            if batch:
                extra.append(f'lote {batch}')
            if expiration:
                extra.append(f'validade {expiration:%d/%m/%Y}')
            suffix = f' ({", ".join(extra)})' if extra else ''
            raise ValidationError(
                f'Saldo insuficiente para "{material.name}"{suffix} em "{source_warehouse.name}". '
                f'Disponível: {format_decimal(available)} {material.unit}.'
            )

        source_balance.quantity -= quantity
        source_balance.save(update_fields=['quantity', 'updated_at'])

        dest_balance, _ = StockBalance.objects.select_for_update().get_or_create(
            material=material,
            warehouse=destination_warehouse,
            batch_number=batch,
            expiration_date=expiration,
            defaults={'quantity': Decimal('0')},
        )
        dest_balance.quantity += quantity
        dest_balance.save(update_fields=['quantity', 'updated_at'])

        # Registra custo médio vigente apenas para auditoria (não altera o CMP)
        snapshot_cost = material.average_cost
        item_total_cost = _quantize_money(quantity * snapshot_cost)
        movement_total_cost += item_total_cost

        mov_item = StockMovementItem.objects.create(
            movement=movement,
            material=material,
            quantity=quantity,
            batch_number=batch,
            expiration_date=expiration,
            unit_cost=snapshot_cost,
            total_cost=item_total_cost,
        )
        if item.get('asset_ids'):
            from apps.it_assets.services import apply_asset_units_for_transfer

            apply_asset_units_for_transfer(
                movement=movement,
                movement_item=mov_item,
                asset_ids=item['asset_ids'],
                source_warehouse=source_warehouse,
                destination_warehouse=destination_warehouse,
                user=user,
            )

    movement.total_cost = _quantize_money(movement_total_cost)
    movement.save(update_fields=['total_cost'])
    return movement


def _sync_request_after_movement_cancel(cancelled_movement):
    if not cancelled_movement.fulfillment_request_id:
        return
    linked_request = MaterialRequest.objects.select_for_update().get(
        pk=cancelled_movement.fulfillment_request_id
    )
    confirmed_movs = list(
        linked_request.fulfillment_movements.filter(
            status=StockMovement.Status.CONFIRMED
        ).exclude(pk=cancelled_movement.pk)
    )
    confirmed_totals = {}
    if confirmed_movs:
        for row in (
            StockMovementItem.objects.filter(movement__in=confirmed_movs)
            .values('material_id')
            .annotate(total=Sum('quantity'))
        ):
            confirmed_totals[row['material_id']] = row['total'] or Decimal('0')

    all_full = True
    any_fulfilled = False
    for req_item in linked_request.items.all():
        new_qty = confirmed_totals.get(req_item.material_id, Decimal('0'))
        req_item.fulfilled_quantity = new_qty
        if new_qty == Decimal('0'):
            req_item.batch_number = ''
            req_item.expiration_date = None
        req_item.save(update_fields=['fulfilled_quantity', 'batch_number', 'expiration_date'])
        if new_qty > Decimal('0'):
            any_fulfilled = True
        if new_qty < req_item.requested_quantity:
            all_full = False

    if not any_fulfilled:
        linked_request.status = MaterialRequest.Status.PENDING
        linked_request.fulfilled_by = None
        linked_request.fulfilled_at = None
        linked_request.fulfillment_notes = ''
    elif all_full:
        linked_request.status = MaterialRequest.Status.FULFILLED
    else:
        linked_request.status = MaterialRequest.Status.PARTIALLY_FULFILLED

    linked_request.save(
        update_fields=['status', 'fulfilled_by', 'fulfilled_at', 'fulfillment_notes']
    )


@transaction.atomic
def cancel_movement(*, movement, user, reason=''):
    locked_movement = (
        StockMovement.objects.select_for_update()
        .select_related('source_warehouse', 'destination_warehouse')
        .get(pk=movement.pk)
    )

    if locked_movement.status == StockMovement.Status.CANCELLED:
        raise ValidationError('Esta movimentação já foi cancelada.')

    if locked_movement.movement_type == StockMovement.MovementType.ADJUSTMENT:
        raise ValidationError(
            'Movimentações de ajuste de inventário não podem ser canceladas diretamente.'
        )

    items = list(locked_movement.items.select_related('material'))
    assert_not_locked_for_inventory(
        warehouses=[
            w
            for w in (locked_movement.source_warehouse, locked_movement.destination_warehouse)
            if w is not None
        ],
        materials=[item.material for item in items],
        action_label='o cancelamento desta movimentação',
    )

    if locked_movement.movement_type == StockMovement.MovementType.ENTRY:
        for item in items:
            material = Material.objects.select_for_update().get(pk=item.material_id)
            dest_balance = (
                StockBalance.objects.select_for_update()
                .filter(
                    material=material,
                    warehouse=locked_movement.destination_warehouse,
                    batch_number=item.batch_number,
                    expiration_date=item.expiration_date,
                )
                .first()
            )
            available = dest_balance.quantity if dest_balance else Decimal('0')
            if available < item.quantity:
                raise ValidationError(
                    f'Não é possível cancelar: o saldo atual de "{material.name}" em '
                    f'"{locked_movement.destination_warehouse.name}" ({format_decimal(available)} '
                    f'{material.unit}) é menor que a quantidade a estornar '
                    f'({format_decimal(item.quantity)} {material.unit}).'
                )

            current_global_stock = _get_global_stock(material)
            remaining_global_stock = current_global_stock - item.quantity

            if remaining_global_stock <= Decimal('0'):
                recalculated_avg = Decimal('0.0000')
            else:
                remaining_value = (
                    (current_global_stock * material.average_cost)
                    - (item.quantity * item.unit_cost)
                )
                recalculated_avg = _quantize_cost(
                    max(Decimal('0.0000'), remaining_value / remaining_global_stock)
                )

            dest_balance.quantity -= item.quantity
            dest_balance.save(update_fields=['quantity', 'updated_at'])

            material.average_cost = recalculated_avg
            material.save(update_fields=['average_cost', 'updated_at'])

        if locked_movement.purchase_order_id:
            _sync_purchase_order_after_entry_cancel(locked_movement)

    elif locked_movement.movement_type == StockMovement.MovementType.EXIT:
        for item in items:
            source_balance, _ = StockBalance.objects.select_for_update().get_or_create(
                material=item.material,
                warehouse=locked_movement.source_warehouse,
                batch_number=item.batch_number,
                expiration_date=item.expiration_date,
                defaults={'quantity': Decimal('0')},
            )
            source_balance.quantity += item.quantity
            source_balance.save(update_fields=['quantity', 'updated_at'])

        # Se esta saída estava vinculada a um pedido, recalcula o status do pedido
        _sync_request_after_movement_cancel(locked_movement)

    elif locked_movement.movement_type == StockMovement.MovementType.RETURN:
        for item in items:
            dest_balance = (
                StockBalance.objects.select_for_update()
                .filter(
                    material=item.material,
                    warehouse=locked_movement.destination_warehouse,
                    batch_number=item.batch_number,
                    expiration_date=item.expiration_date,
                )
                .first()
            )
            available = dest_balance.quantity if dest_balance else Decimal('0')
            if available < item.quantity:
                raise ValidationError(
                    f'Não é possível cancelar a devolução: o saldo atual de "{item.material.name}" em '
                    f'"{locked_movement.destination_warehouse.name}" ({format_decimal(available)} '
                    f'{item.material.unit}) é menor que a quantidade a estornar '
                    f'({format_decimal(item.quantity)} {item.material.unit}).'
                )
            dest_balance.quantity -= item.quantity
            dest_balance.save(update_fields=['quantity', 'updated_at'])

    elif locked_movement.movement_type == StockMovement.MovementType.TRANSFER:
        for item in items:
            dest_balance = (
                StockBalance.objects.select_for_update()
                .filter(
                    material=item.material,
                    warehouse=locked_movement.destination_warehouse,
                    batch_number=item.batch_number,
                    expiration_date=item.expiration_date,
                )
                .first()
            )
            available = dest_balance.quantity if dest_balance else Decimal('0')
            if available < item.quantity:
                raise ValidationError(
                    f'Não é possível cancelar: o saldo atual de "{item.material.name}" em '
                    f'"{locked_movement.destination_warehouse.name}" ({format_decimal(available)} '
                    f'{item.material.unit}) é menor que a quantidade a estornar '
                    f'({format_decimal(item.quantity)} {item.material.unit}).'
                )

            dest_balance.quantity -= item.quantity
            dest_balance.save(update_fields=['quantity', 'updated_at'])

            source_balance, _ = StockBalance.objects.select_for_update().get_or_create(
                material=item.material,
                warehouse=locked_movement.source_warehouse,
                batch_number=item.batch_number,
                expiration_date=item.expiration_date,
                defaults={'quantity': Decimal('0')},
            )
            source_balance.quantity += item.quantity
            source_balance.save(update_fields=['quantity', 'updated_at'])

        # Se esta transferência estava vinculada a um pedido entre almoxarifados, recalcula o status do pedido
        _sync_request_after_movement_cancel(locked_movement)

    from apps.it_assets.services import revert_asset_units_on_cancel

    revert_asset_units_on_cancel(locked_movement, user=user)

    locked_movement.status = StockMovement.Status.CANCELLED
    locked_movement.cancelled_at = timezone.now()
    locked_movement.cancelled_by = user
    locked_movement.cancellation_reason = (reason or '').strip()
    locked_movement.save(
        update_fields=['status', 'cancelled_at', 'cancelled_by', 'cancellation_reason']
    )
    return locked_movement


def _sync_purchase_order_after_entry_cancel(cancelled_entry):
    linked_po = PurchaseOrder.objects.select_for_update().get(
        pk=cancelled_entry.purchase_order_id
    )
    confirmed_items = StockMovementItem.objects.filter(
        movement__purchase_order=linked_po,
        movement__status=StockMovement.Status.CONFIRMED,
    ).exclude(movement_id=cancelled_entry.pk)

    received_by_po_item = {}
    for mi in confirmed_items:
        if mi.purchase_order_item_id:
            received_by_po_item[mi.purchase_order_item_id] = (
                received_by_po_item.get(mi.purchase_order_item_id, Decimal('0')) + mi.quantity
            )

    po_items = list(linked_po.items.select_for_update())
    any_received = False
    all_full = True
    for po_item in po_items:
        new_qty = min(
            po_item.requested_quantity,
            received_by_po_item.get(po_item.pk, Decimal('0')),
        )
        po_item.fulfilled_quantity = new_qty
        po_item.save(update_fields=['fulfilled_quantity'])
        if new_qty > Decimal('0'):
            any_received = True
        if new_qty < po_item.requested_quantity:
            all_full = False

    if not any_received:
        linked_po.status = PurchaseOrder.Status.PENDING
    elif all_full:
        linked_po.status = PurchaseOrder.Status.FULFILLED
    else:
        linked_po.status = PurchaseOrder.Status.PARTIALLY_FULFILLED
    linked_po.save(update_fields=['status', 'updated_at'])


@transaction.atomic
def create_purchase_order(*, supplier, items, user, issue_date=None, notes=''):
    if not supplier:
        raise ValidationError({'supplier': 'Selecione o fornecedor do pedido de compra.'})
    if not items:
        raise ValidationError('Adicione pelo menos um item ao pedido de compra.')

    assert_not_locked_for_inventory(
        warehouses=[],
        materials=[item.get('material') for item in items if item.get('material')],
        action_label='o pedido de compra',
    )

    order = PurchaseOrder.objects.create(
        supplier=supplier,
        requested_by=user,
        issue_date=issue_date or timezone.localdate(),
        status=PurchaseOrder.Status.PENDING,
        notes=(notes or '').strip(),
    )

    for item in items:
        material = item.get('material')
        custom_desc = (item.get('custom_description') or '').strip()
        raw_qty = item.get('requested_quantity')
        raw_factor = item.get('conversion_factor')
        factor = Decimal(raw_factor) if raw_factor is not None else Decimal('1')
        order_unit = item.get('order_unit')

        if not material and not custom_desc:
            raise ValidationError(
                'Cada item deve informar um material cadastrado ou uma descrição avulsa.'
            )
        if raw_qty is None or Decimal(raw_qty) <= Decimal('0'):
            raise ValidationError('A quantidade solicitada de cada item deve ser maior que zero.')
        if factor <= Decimal('0'):
            raise ValidationError('O fator de conversão deve ser maior que zero.')

        if material:
            base_qty = (Decimal(raw_qty) * factor).quantize(
                Decimal('0.001'), rounding=ROUND_HALF_UP
            )
            resolved_unit = order_unit or material.unit
            resolved_order_qty = Decimal(raw_qty)
        else:
            base_qty = Decimal(raw_qty)
            factor = Decimal('1')
            resolved_unit = None
            resolved_order_qty = None

        PurchaseOrderItem.objects.create(
            order=order,
            material=material,
            custom_description='' if material else custom_desc,
            requested_quantity=base_qty,
            order_unit=resolved_unit,
            order_quantity=resolved_order_qty,
            conversion_factor=factor,
        )
    return order


@transaction.atomic
def cancel_purchase_order(*, purchase_order, user):
    locked_po = PurchaseOrder.objects.select_for_update().get(pk=purchase_order.pk)
    if locked_po.status != PurchaseOrder.Status.PENDING:
        raise ValidationError(
            'Apenas pedidos de compra pendentes (sem recebimentos) podem ser cancelados.'
        )
    locked_po.status = PurchaseOrder.Status.CANCELLED
    locked_po.save(update_fields=['status', 'updated_at'])
    return locked_po


# ==============================================================================
# Inventário Físico (Contagem, Bloqueio e Ajuste de Estoque)
# ==============================================================================


@transaction.atomic
def start_inventory_count(
    *,
    scope,
    user,
    warehouse=None,
    category=None,
    blind_count=True,
    notes='',
):
    """
    Inicia um processo de inventário, validando conflitos com inventários já em andamento
    e gerando o retrato (snapshot) dos saldos atuais conforme o escopo escolhido.
    """
    if scope not in dict(InventoryCount.Scope.choices):
        raise ValidationError({'scope': 'Escopo de inventário inválido.'})

    if scope == InventoryCount.Scope.WAREHOUSE:
        if not warehouse:
            raise ValidationError({'warehouse': 'Selecione o almoxarifado para o inventário.'})
        category = None
    elif scope == InventoryCount.Scope.CATEGORY:
        if not category:
            raise ValidationError({'category': 'Selecione a categoria para o inventário.'})
        warehouse = None
    else:
        warehouse = None
        category = None

    active_inventories = list(
        InventoryCount.objects.select_for_update()
        .filter(status=InventoryCount.Status.IN_PROGRESS)
        .select_related('warehouse', 'category')
    )
    for inv in active_inventories:
        if inv.scope == InventoryCount.Scope.GENERAL:
            raise ValidationError(
                f'Já existe um Inventário Geral (#{inv.pk}) em andamento. '
                'Finalize ou cancele-o antes de abrir um novo.'
            )
        if scope == InventoryCount.Scope.GENERAL:
            raise ValidationError(
                f'Não é possível iniciar um Inventário Geral enquanto o Inventário #{inv.pk} '
                f'({inv.scope_summary}) estiver em andamento.'
            )
        if (
            scope == InventoryCount.Scope.WAREHOUSE
            and inv.scope == InventoryCount.Scope.WAREHOUSE
            and inv.warehouse_id == warehouse.pk
        ):
            raise ValidationError(
                f'O almoxarifado "{warehouse.name}" já está em processo de inventário (#{inv.pk}).'
            )
        if (
            scope == InventoryCount.Scope.CATEGORY
            and inv.scope == InventoryCount.Scope.CATEGORY
            and inv.category_id == category.pk
        ):
            raise ValidationError(
                f'A categoria "{category.name}" já está em processo de inventário (#{inv.pk}).'
            )
        if (
            scope == InventoryCount.Scope.WAREHOUSE
            and inv.scope == InventoryCount.Scope.CATEGORY
        ) or (
            scope == InventoryCount.Scope.CATEGORY
            and inv.scope == InventoryCount.Scope.WAREHOUSE
        ):
            raise ValidationError(
                f'Conflito de escopo com o Inventário #{inv.pk} ({inv.scope_summary}): '
                'inventários por categoria bloqueiam todos os almoxarifados e não podem ocorrer '
                'simultaneamente com um inventário por almoxarifado.'
            )

    inventory = InventoryCount.objects.create(
        scope=scope,
        warehouse=warehouse,
        category=category,
        status=InventoryCount.Status.IN_PROGRESS,
        blind_count=bool(blind_count),
        notes=(notes or '').strip(),
        created_by=user,
    )

    balances_qs = (
        StockBalance.objects.filter(
            quantity__gt=Decimal('0'),
            warehouse__is_active=True,
            material__is_active=True,
        )
        .select_related('warehouse', 'material', 'material__category', 'material__unit')
        .order_by('warehouse__name', 'material__name', 'expiration_date', 'batch_number')
    )
    if scope == InventoryCount.Scope.WAREHOUSE:
        balances_qs = balances_qs.filter(warehouse=warehouse)
    elif scope == InventoryCount.Scope.CATEGORY:
        balances_qs = balances_qs.filter(material__category=category)

    snapshot_items = [
        InventoryCountItem(
            inventory=inventory,
            warehouse=bal.warehouse,
            material=bal.material,
            batch_number=bal.batch_number,
            expiration_date=bal.expiration_date,
            system_quantity=bal.quantity,
            unit_cost_snapshot=bal.material.average_cost,
        )
        for bal in balances_qs
    ]
    if snapshot_items:
        InventoryCountItem.objects.bulk_create(snapshot_items)

    return inventory


@transaction.atomic
def save_inventory_counts(*, inventory, counts_data, user):
    """
    Salva quantidades contadas (total ou parcialmente) para itens de um inventário em andamento.
    `counts_data`: dict {item_id: {'counted_quantity': Decimal | None, 'notes': str}}
    """
    locked_inv = InventoryCount.objects.select_for_update().get(pk=inventory.pk)
    if not locked_inv.is_in_progress:
        raise ValidationError('Apenas inventários em andamento podem ter contagens alteradas.')

    now = timezone.now()
    items = list(locked_inv.items.select_for_update())
    updated_count = 0

    for item in items:
        if item.pk not in counts_data:
            continue
        payload = counts_data[item.pk]
        qty = payload.get('counted_quantity')
        notes = (payload.get('notes') or '').strip()[:255]

        if qty is not None and qty < Decimal('0'):
            raise ValidationError(
                f'A quantidade contada de "{item.material.name}" não pode ser negativa.'
            )

        changed = (item.counted_quantity != qty) or (item.notes != notes)
        if changed:
            item.counted_quantity = qty
            item.notes = notes
            if qty is not None:
                item.counted_by = user
                item.counted_at = now
            else:
                item.counted_by = None
                item.counted_at = None
            item.save(update_fields=['counted_quantity', 'notes', 'counted_by', 'counted_at'])
            updated_count += 1

    return updated_count


@transaction.atomic
def add_inventory_count_item(
    *,
    inventory,
    warehouse,
    material,
    counted_quantity,
    user,
    batch_number='',
    expiration_date=None,
    notes='',
):
    """
    Permite registrar durante o inventário um material/lote encontrado fisicamente
    que não constava no retrato inicial (saldo zero no sistema).
    """
    locked_inv = InventoryCount.objects.select_for_update().get(pk=inventory.pk)
    if not locked_inv.is_in_progress:
        raise ValidationError('Apenas inventários em andamento aceitam inclusão de itens.')

    if locked_inv.scope == InventoryCount.Scope.WAREHOUSE and warehouse.pk != locked_inv.warehouse_id:
        raise ValidationError(
            f'Este inventário pertence ao almoxarifado "{locked_inv.warehouse.name}".'
        )
    if locked_inv.scope == InventoryCount.Scope.CATEGORY and material.category_id != locked_inv.category_id:
        raise ValidationError(
            f'O material "{material.name}" não pertence à categoria "{locked_inv.category.name}".'
        )
    if counted_quantity is None or counted_quantity < Decimal('0'):
        raise ValidationError('Informe uma quantidade contada válida (maior ou igual a zero).')

    batch, exp_date = _normalize_tracking(material, batch_number, expiration_date)

    existing = (
        InventoryCountItem.objects.select_for_update()
        .filter(
            inventory=locked_inv,
            warehouse=warehouse,
            material=material,
            batch_number=batch,
            expiration_date=exp_date,
        )
        .first()
    )
    now = timezone.now()
    if existing:
        existing.counted_quantity = counted_quantity
        if notes:
            existing.notes = notes.strip()[:255]
        existing.counted_by = user
        existing.counted_at = now
        existing.save(update_fields=['counted_quantity', 'notes', 'counted_by', 'counted_at'])
        return existing

    current_balance = (
        StockBalance.objects.filter(
            warehouse=warehouse,
            material=material,
            batch_number=batch,
            expiration_date=exp_date,
        ).first()
    )
    sys_qty = current_balance.quantity if current_balance else Decimal('0')

    return InventoryCountItem.objects.create(
        inventory=locked_inv,
        warehouse=warehouse,
        material=material,
        batch_number=batch,
        expiration_date=exp_date,
        system_quantity=sys_qty,
        counted_quantity=counted_quantity,
        unit_cost_snapshot=material.average_cost,
        notes=(notes or '').strip()[:255],
        counted_by=user,
        counted_at=now,
    )


@transaction.atomic
def finalize_inventory_count(*, inventory, user, zero_uncounted=False):
    """
    Finaliza o inventário, aplicando os ajustes de sobra e falta nos saldos (`StockBalance`)
    e gerando movimentações auditáveis do tipo `ADJUSTMENT` vinculadas ao inventário.
    """
    locked_inv = (
        InventoryCount.objects.select_for_update()
        .select_related('warehouse', 'category')
        .get(pk=inventory.pk)
    )
    if not locked_inv.is_in_progress:
        raise ValidationError('Apenas inventários em andamento podem ser finalizados.')

    items = list(
        locked_inv.items.select_for_update()
        .select_related('warehouse', 'material', 'material__unit')
        .order_by('warehouse_id', 'id')
    )

    uncounted = [it for it in items if it.counted_quantity is None]
    if uncounted:
        if not zero_uncounted:
            raise ValidationError(
                f'Ainda existem {len(uncounted)} item(ns) sem contagem informada. '
                'Preencha todas as contagens ou marque a opção para assumir zero nos itens não contados.'
            )
        now = timezone.now()
        for it in uncounted:
            it.counted_quantity = Decimal('0')
            it.counted_by = user
            it.counted_at = now
            it.save(update_fields=['counted_quantity', 'counted_by', 'counted_at'])

    # Agrupa divergências por (warehouse_id, direção) para gerar movimentações limpas de ajuste
    surplus_by_wh = {}
    shortage_by_wh = {}
    for it in items:
        diff = it.counted_quantity - it.system_quantity
        if diff > Decimal('0'):
            surplus_by_wh.setdefault(it.warehouse, []).append((it, diff))
        elif diff < Decimal('0'):
            shortage_by_wh.setdefault(it.warehouse, []).append((it, abs(diff)))

    created_movements = []

    # Sobras (entrada de ajuste)
    for wh, pairs in surplus_by_wh.items():
        mov = StockMovement.objects.create(
            movement_type=StockMovement.MovementType.ADJUSTMENT,
            status=StockMovement.Status.CONFIRMED,
            document_number=f'INV-{locked_inv.pk}',
            destination_warehouse=wh,
            inventory_count=locked_inv,
            notes=f'Ajuste de sobra referente ao Inventário #{locked_inv.pk} ({locked_inv.scope_summary}).',
            created_by=user,
        )
        total_cost = Decimal('0.00')
        for it, diff_qty in pairs:
            mat = Material.objects.select_for_update().get(pk=it.material_id)
            balance, _ = StockBalance.objects.select_for_update().get_or_create(
                material=mat,
                warehouse=wh,
                batch_number=it.batch_number,
                expiration_date=it.expiration_date,
                defaults={'quantity': Decimal('0')},
            )
            balance.quantity = balance.quantity + diff_qty
            balance.save(update_fields=['quantity', 'updated_at'])

            unit_cost = _quantize_cost(mat.average_cost)
            line_total = _quantize_money(diff_qty * unit_cost)
            total_cost += line_total

            StockMovementItem.objects.create(
                movement=mov,
                material=mat,
                quantity=diff_qty,
                unit_cost=unit_cost,
                total_cost=line_total,
                batch_number=it.batch_number,
                expiration_date=it.expiration_date,
            )
        mov.total_cost = _quantize_money(total_cost)
        mov.save(update_fields=['total_cost'])
        created_movements.append(mov)

    # Faltas (saída de ajuste)
    for wh, pairs in shortage_by_wh.items():
        mov = StockMovement.objects.create(
            movement_type=StockMovement.MovementType.ADJUSTMENT,
            status=StockMovement.Status.CONFIRMED,
            document_number=f'INV-{locked_inv.pk}',
            source_warehouse=wh,
            inventory_count=locked_inv,
            notes=f'Ajuste de falta referente ao Inventário #{locked_inv.pk} ({locked_inv.scope_summary}).',
            created_by=user,
        )
        total_cost = Decimal('0.00')
        for it, diff_qty in pairs:
            mat = Material.objects.select_for_update().get(pk=it.material_id)
            balance = (
                StockBalance.objects.select_for_update()
                .filter(
                    material=mat,
                    warehouse=wh,
                    batch_number=it.batch_number,
                    expiration_date=it.expiration_date,
                )
                .first()
            )
            if not balance or balance.quantity < diff_qty:
                raise ValidationError(
                    f'Saldo inconsistente para aplicar ajuste de falta de "{mat.name}" em "{wh.name}".'
                )
            balance.quantity = balance.quantity - diff_qty
            balance.save(update_fields=['quantity', 'updated_at'])

            unit_cost = _quantize_cost(mat.average_cost)
            line_total = _quantize_money(diff_qty * unit_cost)
            total_cost += line_total

            StockMovementItem.objects.create(
                movement=mov,
                material=mat,
                quantity=diff_qty,
                unit_cost=unit_cost,
                total_cost=line_total,
                batch_number=it.batch_number,
                expiration_date=it.expiration_date,
            )
        mov.total_cost = _quantize_money(total_cost)
        mov.save(update_fields=['total_cost'])
        created_movements.append(mov)

    locked_inv.status = InventoryCount.Status.COMPLETED
    locked_inv.completed_by = user
    locked_inv.completed_at = timezone.now()
    locked_inv.save(update_fields=['status', 'completed_by', 'completed_at'])

    return locked_inv, created_movements


@transaction.atomic
def cancel_inventory_count(*, inventory, user, reason=''):
    """
    Cancela um inventário:
    - Se estiver EM ANDAMENTO: apenas cancela e libera os bloqueios sem alterar saldos.
    - Se estiver FINALIZADO: estorna todas as movimentações de ajuste (sobras e faltas)
      geradas por ele, restaurando os saldos em estoque dentro de transaction.atomic().
    """
    locked_inv = (
        InventoryCount.objects.select_for_update()
        .select_related('warehouse', 'category')
        .get(pk=inventory.pk)
    )
    if locked_inv.is_cancelled:
        raise ValidationError('Este inventário já está cancelado.')

    clean_reason = (reason or '').strip()[:255]
    now = timezone.now()
    reverted_movements = 0

    if locked_inv.is_completed:
        adj_movements = list(
            locked_inv.adjustment_movements.select_for_update()
            .filter(status=StockMovement.Status.CONFIRMED)
            .select_related('source_warehouse', 'destination_warehouse')
            .order_by('id')
        )

        # Valida se nenhum outro inventário ativo está bloqueando os itens/almoxarifados
        affected_warehouses = []
        affected_materials = []
        mov_items_map = {}
        for mov in adj_movements:
            if mov.source_warehouse:
                affected_warehouses.append(mov.source_warehouse)
            if mov.destination_warehouse:
                affected_warehouses.append(mov.destination_warehouse)
            m_items = list(mov.items.select_related('material', 'material__unit'))
            mov_items_map[mov.pk] = m_items
            affected_materials.extend(it.material for it in m_items)

        if adj_movements:
            assert_not_locked_for_inventory(
                warehouses=affected_warehouses,
                materials=affected_materials,
                action_label=f'a reversão do Inventário #{locked_inv.pk}',
            )

        for mov in adj_movements:
            m_items = mov_items_map[mov.pk]
            if mov.destination_warehouse_id:
                # Era ajuste de SOBRA (somou saldo) -> reverter subtraindo
                for item in m_items:
                    mat = Material.objects.select_for_update().get(pk=item.material_id)
                    bal = (
                        StockBalance.objects.select_for_update()
                        .filter(
                            material=mat,
                            warehouse=mov.destination_warehouse,
                            batch_number=item.batch_number,
                            expiration_date=item.expiration_date,
                        )
                        .first()
                    )
                    available = bal.quantity if bal else Decimal('0')
                    if available < item.quantity:
                        raise ValidationError(
                            f'Não é possível reverter o Inventário #{locked_inv.pk}: o saldo atual de '
                            f'"{mat.name}" em "{mov.destination_warehouse.name}" '
                            f'({format_decimal(available)} {mat.unit.code}) é menor que a sobra '
                            f'lançada ({format_decimal(item.quantity)} {mat.unit.code}). '
                            'Parte deste estoque já foi movimentada após a finalização.'
                        )
                    bal.quantity = bal.quantity - item.quantity
                    bal.save(update_fields=['quantity', 'updated_at'])
            elif mov.source_warehouse_id:
                # Era ajuste de FALTA (subtraiu saldo) -> reverter somando de volta
                for item in m_items:
                    mat = Material.objects.select_for_update().get(pk=item.material_id)
                    bal, _ = StockBalance.objects.select_for_update().get_or_create(
                        material=mat,
                        warehouse=mov.source_warehouse,
                        batch_number=item.batch_number,
                        expiration_date=item.expiration_date,
                        defaults={'quantity': Decimal('0')},
                    )
                    bal.quantity = bal.quantity + item.quantity
                    bal.save(update_fields=['quantity', 'updated_at'])

            mov.status = StockMovement.Status.CANCELLED
            mov.cancelled_by = user
            mov.cancelled_at = now
            mov.cancellation_reason = (
                f'Estorno do Inventário #{locked_inv.pk}'
                + (f': {clean_reason}' if clean_reason else '')
            )[:255]
            mov.save(
                update_fields=['status', 'cancelled_by', 'cancelled_at', 'cancellation_reason']
            )
            reverted_movements += 1

    locked_inv.status = InventoryCount.Status.CANCELLED
    locked_inv.cancelled_by = user
    locked_inv.cancelled_at = now
    locked_inv.cancellation_reason = clean_reason
    locked_inv.save(
        update_fields=['status', 'cancelled_by', 'cancelled_at', 'cancellation_reason']
    )
    return locked_inv, reverted_movements
