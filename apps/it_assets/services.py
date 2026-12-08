from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from .models import ItAssetMovement, ItAssetUnit


def get_available_assets_for_material(material, warehouse_id=None):
    """
    Retorna os ItAssetUnit em estoque (IN_STOCK) disponíveis para seleção
    nas telas de Saída, Transferência e Atendimento de Pedido.
    """
    qs = ItAssetUnit.objects.filter(
        it_profile__material=material,
        status=ItAssetUnit.Status.IN_STOCK,
    ).select_related('warehouse')
    if warehouse_id:
        qs = qs.filter(Q(warehouse_id=warehouse_id) | Q(warehouse__isnull=True))
    return qs.order_by('asset_tag', 'serial_number')


def serialize_asset_unit(unit):
    parts = []
    if unit.asset_tag:
        parts.append(unit.asset_tag)
    if unit.serial_number:
        parts.append(f'SN: {unit.serial_number}')
    label = ' · '.join(parts) if parts else f'#{unit.pk}'
    return {
        'id': unit.pk,
        'asset_tag': unit.asset_tag or '',
        'serial_number': unit.serial_number or '',
        'label': label,
    }


def _parse_asset_ids(raw_ids):
    if not raw_ids:
        return []
    if isinstance(raw_ids, str):
        raw_ids = [part.strip() for part in raw_ids.split(',') if part.strip()]
    ids = []
    seen = set()
    for val in raw_ids:
        if str(val).isdigit():
            pk = int(val)
            if pk not in seen:
                seen.add(pk)
                ids.append(pk)
    return ids


def apply_asset_units_for_exit(
    *,
    movement,
    movement_item,
    asset_ids,
    source_warehouse,
    cost_center,
    assigned_to='',
    user=None,
):
    ids = _parse_asset_ids(asset_ids)
    if not ids:
        return

    if len(ids) > movement_item.quantity:
        raise ValidationError(
            f'Você selecionou {len(ids)} patrimônio(s) para "{movement_item.material.name}", '
            f'mas a quantidade da saída é {movement_item.quantity}.'
        )

    assets = list(
        ItAssetUnit.objects.select_for_update().filter(
            pk__in=ids,
            it_profile__material=movement_item.material,
        )
    )
    if len(assets) != len(ids):
        raise ValidationError(
            f'Um ou mais patrimônios selecionados não pertencem ao material "{movement_item.material.name}".'
        )

    for asset in assets:
        if asset.status != ItAssetUnit.Status.IN_STOCK:
            raise ValidationError(
                f'O patrimônio {asset} não está "Em estoque" (situação atual: {asset.get_status_display()}).'
            )
        if asset.warehouse_id and asset.warehouse_id != source_warehouse.pk:
            raise ValidationError(
                f'O patrimônio {asset} está vinculado ao almoxarifado "{asset.warehouse.name}", '
                f'diferente da origem "{source_warehouse.name}".'
            )

        ItAssetMovement.objects.create(
            asset=asset,
            movement=movement,
            movement_item=movement_item,
            previous_status=asset.status,
            new_status=ItAssetUnit.Status.IN_USE,
            previous_warehouse=asset.warehouse,
            new_warehouse=None,
            previous_cost_center=asset.cost_center,
            new_cost_center=cost_center,
            previous_assigned_to=asset.assigned_to,
            new_assigned_to=assigned_to or asset.assigned_to,
        )
        asset.status = ItAssetUnit.Status.IN_USE
        asset.warehouse = None
        asset.cost_center = cost_center
        if assigned_to:
            asset.assigned_to = assigned_to
        if user:
            asset.updated_by = user
        asset.save()


def apply_asset_units_for_transfer(
    *,
    movement,
    movement_item,
    asset_ids,
    source_warehouse,
    destination_warehouse,
    user=None,
):
    ids = _parse_asset_ids(asset_ids)
    if not ids:
        return

    if len(ids) > movement_item.quantity:
        raise ValidationError(
            f'Você selecionou {len(ids)} patrimônio(s) para "{movement_item.material.name}", '
            f'mas a quantidade da transferência é {movement_item.quantity}.'
        )

    assets = list(
        ItAssetUnit.objects.select_for_update().filter(
            pk__in=ids,
            it_profile__material=movement_item.material,
        )
    )
    if len(assets) != len(ids):
        raise ValidationError(
            f'Um ou mais patrimônios selecionados não pertencem ao material "{movement_item.material.name}".'
        )

    for asset in assets:
        if asset.status != ItAssetUnit.Status.IN_STOCK:
            raise ValidationError(
                f'O patrimônio {asset} não está "Em estoque" para transferência.'
            )
        if asset.warehouse_id and asset.warehouse_id != source_warehouse.pk:
            raise ValidationError(
                f'O patrimônio {asset} pertence ao almoxarifado "{asset.warehouse.name}", '
                f'diferente da origem "{source_warehouse.name}".'
            )

        ItAssetMovement.objects.create(
            asset=asset,
            movement=movement,
            movement_item=movement_item,
            previous_status=asset.status,
            new_status=ItAssetUnit.Status.IN_STOCK,
            previous_warehouse=asset.warehouse,
            new_warehouse=destination_warehouse,
            previous_cost_center=asset.cost_center,
            new_cost_center=None,
            previous_assigned_to=asset.assigned_to,
            new_assigned_to=asset.assigned_to,
        )
        asset.status = ItAssetUnit.Status.IN_STOCK
        asset.warehouse = destination_warehouse
        asset.cost_center = None
        if user:
            asset.updated_by = user
        asset.save()


def revert_asset_units_on_cancel(movement, user=None):
    logs = list(
        ItAssetMovement.objects.select_related('asset')
        .filter(movement=movement)
        .order_by('-id')
    )
    for log in logs:
        asset = ItAssetUnit.objects.select_for_update().get(pk=log.asset_id)
        asset.status = log.previous_status
        asset.warehouse_id = log.previous_warehouse_id
        asset.cost_center_id = log.previous_cost_center_id
        asset.assigned_to = log.previous_assigned_to
        if user:
            asset.updated_by = user
        asset.save()


@transaction.atomic
def return_asset_unit_to_stock(*, asset, destination_warehouse, user, notes=''):
    """
    Devolve um patrimônio (Em uso ou Em manutenção) ao estoque:
    1. Registra uma movimentação de Devolução (+1 UN) no almoxarifado de destino.
    2. Atualiza o patrimônio para IN_STOCK naquele almoxarifado e grava ItAssetMovement
       (permitindo reversão automática caso a movimentação seja cancelada).
    """
    from apps.inventory.services import register_return

    locked_asset = (
        ItAssetUnit.objects.select_for_update()
        .select_related('it_profile', 'it_profile__material', 'cost_center', 'warehouse')
        .get(pk=asset.pk)
    )
    if locked_asset.status == ItAssetUnit.Status.IN_STOCK:
        raise ValidationError('Este patrimônio já está com a situação "Em estoque".')
    if not destination_warehouse:
        raise ValidationError({'destination_warehouse': 'Selecione o almoxarifado de destino.'})

    ident = locked_asset.asset_tag or locked_asset.serial_number or f'#{locked_asset.pk}'
    default_notes = f'Devolução do patrimônio {ident} ao estoque.'
    if locked_asset.assigned_to:
        default_notes += f' Responsável anterior: {locked_asset.assigned_to}.'
    final_notes = notes.strip() if notes and notes.strip() else default_notes

    movement = register_return(
        destination_warehouse=destination_warehouse,
        items=[
            {
                'material': locked_asset.it_profile.material,
                'quantity': Decimal('1'),
                'batch_number': '',
                'expiration_date': None,
            }
        ],
        user=user,
        cost_center=locked_asset.cost_center,
        document_number=f'DEV-PAT-{ident}'[:80],
        notes=final_notes,
    )
    mov_item = movement.items.first()

    ItAssetMovement.objects.create(
        asset=locked_asset,
        movement=movement,
        movement_item=mov_item,
        previous_status=locked_asset.status,
        new_status=ItAssetUnit.Status.IN_STOCK,
        previous_warehouse=locked_asset.warehouse,
        new_warehouse=destination_warehouse,
        previous_cost_center=locked_asset.cost_center,
        new_cost_center=None,
        previous_assigned_to=locked_asset.assigned_to,
        new_assigned_to='',
    )

    locked_asset.status = ItAssetUnit.Status.IN_STOCK
    locked_asset.warehouse = destination_warehouse
    locked_asset.cost_center = None
    locked_asset.assigned_to = ''
    locked_asset.updated_by = user
    locked_asset.save()
    return movement
