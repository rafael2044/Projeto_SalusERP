from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.db.models import Q

from apps.materials.models import Category, Material, UnitOfMeasure
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse


class CostCenter(models.Model):
    name = models.CharField('Nome do Setor / Centro de Custo', max_length=150, unique=True)
    code = models.CharField(
        'Código',
        max_length=30,
        unique=True,
        blank=True,
        null=True,
    )
    responsible = models.CharField('Responsável', max_length=120, blank=True)
    description = models.TextField('Descrição', blank=True)
    allow_requests = models.BooleanField(
        'Permitir Pedidos',
        default=True,
        help_text='Desmarque para bloquear/desabilitar novos pedidos deste setor mesmo dentro do horário.',
    )
    is_active = models.BooleanField('Ativo', default=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Setor / Centro de Custo'
        verbose_name_plural = 'Setores / Centros de Custo'

    def __str__(self):
        if self.code:
            return f'{self.code} - {self.name}'
        return self.name

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        if self.code is not None:
            self.code = self.code.strip().upper() or None
        super().save(*args, **kwargs)

    def get_request_schedule_summary(self):
        windows = list(self.request_windows.all())
        if not windows:
            return ''
        by_day = {}
        for w in windows:
            by_day.setdefault(w.weekday, []).append(
                f'{w.start_time:%H:%M} às {w.end_time:%H:%M}'
            )
        day_labels = dict(CostCenterRequestWindow.Weekday.choices)
        parts = []
        for day_num in sorted(by_day.keys()):
            slots = ', '.join(by_day[day_num])
            parts.append(f'{day_labels[day_num]} ({slots})')
        return '; '.join(parts)

    def check_request_allowed(self, now=None):
        """
        Retorna (allowed: bool, reason: str) verificando:
        1) Se o setor está ativo;
        2) Se o setor não está bloqueado para pedidos (`allow_requests`);
        3) Se possui janelas de dia/horário cadastradas (sem horários = bloqueado);
        4) Se o dia/horário local atual está dentro de alguma janela.
        """
        if not self.is_active:
            return False, f'O setor "{self.name}" está inativo e não pode realizar pedidos.'
        if not self.allow_requests:
            return False, f'O setor "{self.name}" está bloqueado para realizar pedidos no momento.'

        windows = list(self.request_windows.all())
        if not windows:
            return (
                False,
                f'O setor "{self.name}" não possui dias e horários cadastrados para realizar pedidos.',
            )

        local_now = timezone.localtime(now) if now is not None else timezone.localtime()
        current_weekday = local_now.weekday()
        current_time = local_now.time()

        for w in windows:
            if w.weekday == current_weekday and w.start_time <= current_time <= w.end_time:
                return True, ''

        schedule = self.get_request_schedule_summary()
        return (
            False,
            f'O setor "{self.name}" só pode realizar pedidos nos seguintes dias e horários: {schedule}.',
        )


class CostCenterRequestWindow(models.Model):
    """Janela de dia da semana e faixa de horário em que um Setor pode criar pedidos."""

    class Weekday(models.IntegerChoices):
        MONDAY = 0, 'Segunda-feira'
        TUESDAY = 1, 'Terça-feira'
        WEDNESDAY = 2, 'Quarta-feira'
        THURSDAY = 3, 'Quinta-feira'
        FRIDAY = 4, 'Sexta-feira'
        SATURDAY = 5, 'Sábado'
        SUNDAY = 6, 'Domingo'

    cost_center = models.ForeignKey(
        CostCenter,
        on_delete=models.CASCADE,
        related_name='request_windows',
        verbose_name='Setor / Centro de Custo',
    )
    weekday = models.PositiveSmallIntegerField(
        'Dia da Semana',
        choices=Weekday.choices,
    )
    start_time = models.TimeField('Horário Inicial')
    end_time = models.TimeField('Horário Final')

    class Meta:
        ordering = ['weekday', 'start_time', 'end_time']
        verbose_name = 'Horário Permitido para Pedido'
        verbose_name_plural = 'Horários Permitidos para Pedidos'

    def __str__(self):
        return f'{self.get_weekday_display()} ({self.start_time:%H:%M} - {self.end_time:%H:%M})'

    def clean(self):
        super().clean()
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError(
                {'end_time': 'O horário final deve ser posterior ao horário inicial.'}
            )


class StockBalance(models.Model):
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name='stock_balances',
        verbose_name='Material',
    )
    warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.PROTECT,
        related_name='stock_balances',
        verbose_name='Almoxarifado',
    )
    batch_number = models.CharField('Lote', max_length=80, blank=True, default='')
    expiration_date = models.DateField('Validade', blank=True, null=True)
    quantity = models.DecimalField(
        'Quantidade',
        max_digits=12,
        decimal_places=3,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['material__name', 'warehouse__name', 'expiration_date', 'batch_number']
        verbose_name = 'Saldo em Estoque'
        verbose_name_plural = 'Saldos em Estoque'
        constraints = [
            models.UniqueConstraint(
                fields=['material', 'warehouse', 'batch_number'],
                condition=Q(expiration_date__isnull=True),
                name='uniq_balance_without_expiration',
            ),
            models.UniqueConstraint(
                fields=['material', 'warehouse', 'batch_number', 'expiration_date'],
                condition=Q(expiration_date__isnull=False),
                name='uniq_balance_with_expiration',
            ),
        ]

    def __str__(self):
        parts = [
            f'{self.material.name} @ {self.warehouse.name}: {self.quantity} {self.material.unit}'
        ]
        if self.batch_number:
            parts.append(f'Lote {self.batch_number}')
        if self.expiration_date:
            parts.append(f'Val. {self.expiration_date:%d/%m/%Y}')
        return ' | '.join(parts)

    @property
    def estimated_value(self):
        return (self.quantity * self.material.average_cost).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP
        )


class StockMovement(models.Model):
    class MovementType(models.TextChoices):
        ENTRY = 'ENTRY', 'Entrada'
        EXIT = 'EXIT', 'Saída'
        RETURN = 'RETURN', 'Devolução'
        TRANSFER = 'TRANSFER', 'Transferência'
        ADJUSTMENT = 'ADJUSTMENT', 'Ajuste de Inventário'

    class Status(models.TextChoices):
        CONFIRMED = 'CONFIRMED', 'Confirmada'
        CANCELLED = 'CANCELLED', 'Cancelada'

    class EntryType(models.TextChoices):
        PURCHASE = 'PURCHASE', 'Sem Pedido'
        BY_ORDER = 'BY_ORDER', 'Por Pedido'
        DONATION = 'DONATION', 'Doação'
        LOAN = 'LOAN', 'Empréstimo'

    class ExitType(models.TextChoices):
        SECTOR = 'SECTOR', 'Setor / Centro de Custo'
        COLLABORATOR = 'COLLABORATOR', 'Colaborador'
        DONATION = 'DONATION', 'Doação'
        LOAN = 'LOAN', 'Empréstimo'

    movement_type = models.CharField(
        'Tipo de Movimentação',
        max_length=15,
        choices=MovementType.choices,
    )
    entry_type = models.CharField(
        'Tipo de Entrada',
        max_length=20,
        choices=EntryType.choices,
        blank=True,
        default='',
    )
    exit_type = models.CharField(
        'Tipo de Saída',
        max_length=20,
        choices=ExitType.choices,
        blank=True,
        default='',
    )
    status = models.CharField(
        'Status',
        max_length=15,
        choices=Status.choices,
        default=Status.CONFIRMED,
    )
    document_number = models.CharField(
        'Documento / Nota Fiscal',
        max_length=80,
        blank=True,
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='movements',
        verbose_name='Fornecedor / Empresa Parceira',
    )
    collaborator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='collaborator_movements',
        verbose_name='Colaborador',
    )
    expected_return_date = models.DateField(
        'Data Prevista de Devolução',
        null=True,
        blank=True,
    )
    source_warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='outgoing_movements',
        verbose_name='Almoxarifado de Origem',
    )
    destination_warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='incoming_movements',
        verbose_name='Almoxarifado de Destino',
    )
    cost_center = models.ForeignKey(
        CostCenter,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='movements',
        verbose_name='Setor / Centro de Custo',
    )
    recipient = models.CharField(
        'Solicitante / Retirado por',
        max_length=150,
        blank=True,
    )
    source_request = models.ForeignKey(
        'MaterialRequest',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='returns',
        verbose_name='Pedido de Origem (Devolução)',
    )
    source_movement = models.ForeignKey(
        'self',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='return_movements',
        verbose_name='Saída de Origem (Devolução)',
    )
    fulfillment_request = models.ForeignKey(
        'MaterialRequest',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='fulfillment_movements',
        verbose_name='Pedido Atendido',
    )
    purchase_order = models.ForeignKey(
        'PurchaseOrder',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='entry_movements',
        verbose_name='Pedido de Compra',
    )
    inventory_count = models.ForeignKey(
        'InventoryCount',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='adjustment_movements',
        verbose_name='Inventário de Origem',
    )
    total_cost = models.DecimalField(
        'Valor Total (R$)',
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    notes = models.TextField('Observações', blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='stock_movements',
        verbose_name='Registrado por',
    )
    created_at = models.DateTimeField('Data/Hora', auto_now_add=True)
    cancelled_at = models.DateTimeField('Cancelada em', null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='cancelled_stock_movements',
        verbose_name='Cancelada por',
    )
    cancellation_reason = models.CharField(
        'Motivo do Cancelamento',
        max_length=255,
        blank=True,
    )

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = 'Movimentação de Estoque'
        verbose_name_plural = 'Movimentações de Estoque'

    def __str__(self):
        return f'#{self.pk} · {self.get_movement_type_display()} ({self.get_status_display()})'

    @property
    def is_cancelled(self):
        return self.status == self.Status.CANCELLED

    @property
    def can_receive_return(self):
        return (
            self.movement_type == self.MovementType.EXIT
            and not self.is_cancelled
            and self.exit_type != self.ExitType.DONATION
        )

    @property
    def return_status(self):
        """
        Retorna 'NONE', 'PARTIAL' ou 'RETURNED' para movimentações de saída confirmadas.
        """
        if self.movement_type != self.MovementType.EXIT or self.is_cancelled:
            return 'NONE'
        total_out = sum((item.quantity for item in self.items.all()), Decimal('0'))
        if total_out <= Decimal('0'):
            return 'NONE'
        total_ret = Decimal('0')
        for ret_mov in self.return_movements.all():
            if ret_mov.status == self.Status.CONFIRMED:
                total_ret += sum((ri.quantity for ri in ret_mov.items.all()), Decimal('0'))
        if total_ret <= Decimal('0'):
            return 'PENDING' if self.exit_type == self.ExitType.LOAN else 'NONE'
        if total_ret >= total_out:
            return 'RETURNED'
        return 'PARTIAL'

    @property
    def is_loan_overdue(self):
        return (
            self.movement_type == self.MovementType.EXIT
            and not self.is_cancelled
            and self.exit_type == self.ExitType.LOAN
            and self.expected_return_date is not None
            and self.expected_return_date < timezone.localdate()
            and self.return_status != 'RETURNED'
        )

    def clean(self):
        super().clean()
        errors = {}

        if self.movement_type == self.MovementType.ENTRY:
            if not self.entry_type:
                errors['entry_type'] = 'Selecione o tipo de entrada.'
            elif self.entry_type in (self.EntryType.PURCHASE, self.EntryType.DONATION):
                if not self.supplier_id:
                    errors['supplier'] = 'Selecione o fornecedor / doador.'
                if self.source_movement_id:
                    errors['source_movement'] = (
                        'O vínculo com empréstimo de saída só é permitido em entradas por empréstimo.'
                    )
            elif self.entry_type == self.EntryType.BY_ORDER:
                if not self.purchase_order_id:
                    errors['purchase_order'] = 'Selecione o pedido de compra.'
                elif not self.purchase_order.can_receive_entry:
                    errors['purchase_order'] = (
                        'Selecione um pedido de compra pendente ou parcialmente atendido.'
                    )
            elif self.entry_type == self.EntryType.LOAN:
                if self.source_movement_id:
                    src = self.source_movement
                    if (
                        src.movement_type != self.MovementType.EXIT
                        or src.exit_type != self.ExitType.LOAN
                        or src.is_cancelled
                    ):
                        errors['source_movement'] = (
                            'Selecione um empréstimo de saída confirmado válido.'
                        )
                    if not self.supplier_id and not src.collaborator_id:
                        errors['supplier'] = 'Selecione o fornecedor / parceiro.'
                elif not self.supplier_id:
                    errors['supplier'] = 'Selecione o fornecedor / parceiro.'
            if errors:
                raise ValidationError(errors)
            return

        if self.movement_type != self.MovementType.EXIT:
            return

        errors = {}
        if not self.exit_type:
            errors['exit_type'] = 'Selecione o tipo de saída.'
        elif self.exit_type == self.ExitType.SECTOR:
            if not self.cost_center_id:
                errors['cost_center'] = 'Selecione o setor / centro de custo.'
        elif self.exit_type == self.ExitType.COLLABORATOR:
            if not self.collaborator_id:
                errors['collaborator'] = 'Selecione o colaborador.'
        elif self.exit_type == self.ExitType.DONATION:
            if not self.supplier_id:
                errors['supplier'] = 'Selecione a empresa beneficiada pela doação.'
        elif self.exit_type == self.ExitType.LOAN:
            if not self.collaborator_id and not self.supplier_id:
                msg = 'Informe um colaborador ou uma empresa/parceiro para o empréstimo.'
                errors['collaborator'] = msg
                errors['supplier'] = msg

        if errors:
            raise ValidationError(errors)


class Invoice(models.Model):
    movement = models.OneToOneField(
        StockMovement,
        on_delete=models.CASCADE,
        related_name='invoice',
        verbose_name='Movimentação',
    )
    number = models.CharField('Número Nota/Doc', max_length=80)
    series = models.CharField('Série', max_length=20, blank=True)
    issue_date = models.DateField('Data da Nota')
    due_date = models.DateField('Data de Vencimento', null=True, blank=True)
    entry_date = models.DateField('Data de Lançamento', auto_now_add=True)
    received_date = models.DateField('Data de Recebimento')
    products_total = models.DecimalField(
        'Valor Total dos Produtos (R$)',
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    discount = models.DecimalField(
        'Desconto (R$)',
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    freight = models.DecimalField(
        'Frete (R$)',
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    total_amount = models.DecimalField(
        'Valor Total da Nota (R$)',
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    notes = models.TextField('Observações', blank=True)

    class Meta:
        ordering = ['-entry_date', '-id']
        verbose_name = 'Nota Fiscal'
        verbose_name_plural = 'Notas Fiscais'

    def __str__(self):
        if self.series:
            return f'NF {self.number} (Série {self.series})'
        return f'NF {self.number}'

    @property
    def display_number(self):
        if self.series:
            return f'{self.number}/{self.series}'
        return self.number


class StockMovementItem(models.Model):
    movement = models.ForeignKey(
        StockMovement,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Movimentação',
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name='movement_items',
        verbose_name='Material',
    )
    quantity = models.DecimalField(
        'Quantidade',
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    batch_number = models.CharField('Lote', max_length=80, blank=True, default='')
    expiration_date = models.DateField('Validade', blank=True, null=True)
    unit_cost = models.DecimalField(
        'Custo Unitário (R$)',
        max_digits=14,
        decimal_places=4,
        default=Decimal('0.0000'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    total_cost = models.DecimalField(
        'Valor Total (R$)',
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    entry_unit = models.ForeignKey(
        UnitOfMeasure,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='+',
        verbose_name='Unidade na Entrada',
    )
    entry_quantity = models.DecimalField(
        'Quantidade na Embalagem',
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    conversion_factor = models.DecimalField(
        'Fator de Conversão',
        max_digits=12,
        decimal_places=3,
        default=Decimal('1'),
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    entry_unit_cost = models.DecimalField(
        'Custo Unit. na Embalagem (R$)',
        max_digits=14,
        decimal_places=4,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0'))],
    )
    purchase_order_item = models.ForeignKey(
        'PurchaseOrderItem',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='entry_items',
        verbose_name='Item do Pedido de Compra',
    )

    class Meta:
        ordering = ['id']
        verbose_name = 'Item da Movimentação'
        verbose_name_plural = 'Itens da Movimentação'

    def __str__(self):
        return f'{self.material.name} ({self.quantity} {self.material.unit})'

    @property
    def has_unit_conversion(self):
        return (
            self.entry_unit_id is not None
            and self.entry_quantity is not None
            and (
                self.conversion_factor != Decimal('1')
                or self.entry_unit_id != self.material.unit_id
            )
        )


class MaterialRequest(models.Model):
    class RequestType(models.TextChoices):
        SECTOR = 'SECTOR', 'Consumo (Setor)'
        TRANSFER = 'TRANSFER', 'Entre Almoxarifados'

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pendente'
        FULFILLED = 'FULFILLED', 'Atendido'
        PARTIALLY_FULFILLED = 'PARTIALLY_FULFILLED', 'Atendido Parcialmente'
        CANCELLED = 'CANCELLED', 'Cancelado'

    request_type = models.CharField(
        'Tipo de Pedido',
        max_length=15,
        choices=RequestType.choices,
        default=RequestType.SECTOR,
    )
    cost_center = models.ForeignKey(
        CostCenter,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='material_requests',
        verbose_name='Setor / Centro de Custo',
    )
    destination_warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='incoming_material_requests',
        verbose_name='Almoxarifado Solicitante (Destino)',
    )
    warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.PROTECT,
        related_name='material_requests',
        verbose_name='Almoxarifado de Origem',
    )
    status = models.CharField(
        'Status',
        max_length=25,
        choices=Status.choices,
        default=Status.PENDING,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='material_requests',
        verbose_name='Solicitado por',
    )
    notes = models.TextField('Observações do Pedido', blank=True)
    created_at = models.DateTimeField('Solicitado em', auto_now_add=True)
    fulfilled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='fulfilled_material_requests',
        verbose_name='Atendido por',
    )
    fulfilled_at = models.DateTimeField('Atendido em', null=True, blank=True)
    fulfillment_notes = models.TextField('Observações do Atendimento', blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = 'Pedido de Material'
        verbose_name_plural = 'Pedidos de Material'

    def __str__(self):
        return f'Pedido #{self.pk} · {self.requester_label} ({self.get_status_display()})'

    @property
    def is_transfer_request(self):
        return self.request_type == self.RequestType.TRANSFER

    @property
    def requester_label(self):
        if self.is_transfer_request and self.destination_warehouse:
            return self.destination_warehouse.name
        if self.cost_center:
            return self.cost_center.name
        return '—'

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING

    @property
    def is_partially_fulfilled(self):
        return self.status == self.Status.PARTIALLY_FULFILLED

    @property
    def can_be_fulfilled(self):
        return self.status in (self.Status.PENDING, self.Status.PARTIALLY_FULFILLED)

    @property
    def is_fulfilled(self):
        return self.status in (self.Status.FULFILLED, self.Status.PARTIALLY_FULFILLED)

    @property
    def movement(self):
        return (
            self.fulfillment_movements.filter(status=StockMovement.Status.CONFIRMED)
            .order_by('-created_at', '-id')
            .first()
        )


class MaterialRequestItem(models.Model):
    request = models.ForeignKey(
        MaterialRequest,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Pedido',
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name='request_items',
        verbose_name='Material',
    )
    requested_quantity = models.DecimalField(
        'Quantidade Solicitada',
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    fulfilled_quantity = models.DecimalField(
        'Quantidade Liberada',
        max_digits=12,
        decimal_places=3,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    batch_number = models.CharField('Lote', max_length=80, blank=True, default='')
    expiration_date = models.DateField('Validade', blank=True, null=True)

    class Meta:
        ordering = ['id']
        verbose_name = 'Item do Pedido'
        verbose_name_plural = 'Itens do Pedido'

    def __str__(self):
        return f'{self.material.name} (Solicitado: {self.requested_quantity} {self.material.unit})'

    @property
    def remaining_quantity(self):
        return max(Decimal('0'), self.requested_quantity - self.fulfilled_quantity)


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pendente'
        PARTIALLY_FULFILLED = 'PARTIALLY_FULFILLED', 'Parcialmente Atendido'
        FULFILLED = 'FULFILLED', 'Atendido'
        CANCELLED = 'CANCELLED', 'Cancelado'

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name='purchase_orders',
        verbose_name='Fornecedor',
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='purchase_orders',
        verbose_name='Solicitante',
    )
    issue_date = models.DateField('Data de Emissão', default=timezone.localdate)
    status = models.CharField(
        'Status',
        max_length=25,
        choices=Status.choices,
        default=Status.PENDING,
    )
    notes = models.TextField('Observações', blank=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['-issue_date', '-id']
        verbose_name = 'Pedido de Compra'
        verbose_name_plural = 'Pedidos de Compra'

    def __str__(self):
        return f'PC #{self.pk} · {self.supplier.name} ({self.get_status_display()})'

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING

    @property
    def can_receive_entry(self):
        return self.status in (self.Status.PENDING, self.Status.PARTIALLY_FULFILLED)


class PurchaseOrderItem(models.Model):
    order = models.ForeignKey(
        PurchaseOrder,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Pedido de Compra',
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='purchase_order_items',
        verbose_name='Material Cadastrado',
    )
    custom_description = models.CharField(
        'Descrição do Item (Não Cadastrado)',
        max_length=200,
        blank=True,
    )
    requested_quantity = models.DecimalField(
        'Quantidade Solicitada',
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    fulfilled_quantity = models.DecimalField(
        'Quantidade Atendida',
        max_digits=12,
        decimal_places=3,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    order_unit = models.ForeignKey(
        UnitOfMeasure,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='+',
        verbose_name='Unidade do Pedido',
    )
    order_quantity = models.DecimalField(
        'Quantidade na Embalagem',
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    conversion_factor = models.DecimalField(
        'Fator de Conversão',
        max_digits=12,
        decimal_places=3,
        default=Decimal('1'),
        validators=[MinValueValidator(Decimal('0.001'))],
    )

    class Meta:
        ordering = ['id']
        verbose_name = 'Item do Pedido de Compra'
        verbose_name_plural = 'Itens do Pedido de Compra'

    def __str__(self):
        return f'{self.display_name} ({self.requested_quantity})'

    def clean(self):
        super().clean()
        if not self.material_id and not (self.custom_description or '').strip():
            raise ValidationError(
                'Selecione um material cadastrado ou informe a descrição do item novo.'
            )

    def save(self, *args, **kwargs):
        self.custom_description = (self.custom_description or '').strip()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return str(self.material) if self.material_id else self.custom_description

    @property
    def is_unregistered(self):
        return self.material_id is None

    @property
    def remaining_quantity(self):
        return max(Decimal('0'), self.requested_quantity - self.fulfilled_quantity)

    @property
    def has_order_conversion(self):
        return (
            self.order_unit_id is not None
            and self.order_quantity is not None
            and (
                self.conversion_factor != Decimal('1')
                or (self.material_id and self.order_unit_id != self.material.unit_id)
            )
        )

    @property
    def display_order_unit(self):
        if self.order_unit_id:
            return self.order_unit.code
        if self.material_id:
            return self.material.unit.code
        return '—'

    @property
    def display_order_quantity(self):
        return self.order_quantity if self.order_quantity is not None else self.requested_quantity


class InventoryCount(models.Model):
    """
    Processo de inventário físico com congelamento (lock) de movimentações e pedidos
    conforme o escopo selecionado: Geral, Por Almoxarifado ou Por Categoria.
    """

    class Scope(models.TextChoices):
        GENERAL = 'GENERAL', 'Geral (Todos os Almoxarifados e Materiais)'
        WAREHOUSE = 'WAREHOUSE', 'Por Almoxarifado'
        CATEGORY = 'CATEGORY', 'Por Categoria de Material'

    class Status(models.TextChoices):
        IN_PROGRESS = 'IN_PROGRESS', 'Em Andamento'
        COMPLETED = 'COMPLETED', 'Finalizado'
        CANCELLED = 'CANCELLED', 'Cancelado'

    scope = models.CharField(
        'Escopo do Inventário',
        max_length=15,
        choices=Scope.choices,
    )
    warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='inventory_counts',
        verbose_name='Almoxarifado',
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='inventory_counts',
        verbose_name='Categoria',
    )
    status = models.CharField(
        'Status',
        max_length=15,
        choices=Status.choices,
        default=Status.IN_PROGRESS,
    )
    blind_count = models.BooleanField(
        'Contagem Cega',
        default=True,
        help_text='Quando marcado, oculta o saldo do sistema na tela de contagem e na folha impressa até a finalização.',
    )
    notes = models.TextField('Observações', blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='inventory_counts_created',
        verbose_name='Iniciado por',
    )
    started_at = models.DateTimeField('Iniciado em', auto_now_add=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='inventory_counts_completed',
        verbose_name='Finalizado por',
    )
    completed_at = models.DateTimeField('Finalizado em', null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='inventory_counts_cancelled',
        verbose_name='Cancelado por',
    )
    cancelled_at = models.DateTimeField('Cancelado em', null=True, blank=True)
    cancellation_reason = models.CharField('Motivo do Cancelamento', max_length=255, blank=True)

    class Meta:
        ordering = ['-started_at', '-id']
        verbose_name = 'Inventário'
        verbose_name_plural = 'Inventários'

    def __str__(self):
        return f'Inventário #{self.pk} ({self.scope_summary})'

    def clean(self):
        super().clean()
        if self.scope == self.Scope.WAREHOUSE:
            if not self.warehouse_id:
                raise ValidationError({'warehouse': 'Selecione o almoxarifado para o inventário.'})
            self.category = None
        elif self.scope == self.Scope.CATEGORY:
            if not self.category_id:
                raise ValidationError({'category': 'Selecione a categoria para o inventário.'})
            self.warehouse = None
        elif self.scope == self.Scope.GENERAL:
            self.warehouse = None
            self.category = None

    @property
    def is_in_progress(self):
        return self.status == self.Status.IN_PROGRESS

    @property
    def is_completed(self):
        return self.status == self.Status.COMPLETED

    @property
    def is_cancelled(self):
        return self.status == self.Status.CANCELLED

    @property
    def scope_summary(self):
        if self.scope == self.Scope.GENERAL:
            return 'Geral (Todos os almoxarifados e materiais)'
        if self.scope == self.Scope.WAREHOUSE and self.warehouse_id:
            return f'Almoxarifado: {self.warehouse.name}'
        if self.scope == self.Scope.CATEGORY and self.category_id:
            return f'Categoria: {self.category.name} (todos os almoxarifados)'
        return self.get_scope_display()

    @property
    def status_badge_class(self):
        return {
            self.Status.IN_PROGRESS: 'is-warning is-light',
            self.Status.COMPLETED: 'is-success is-light',
            self.Status.CANCELLED: 'is-danger is-light',
        }.get(self.status, 'is-light')


class InventoryCountItem(models.Model):
    """Item congelado no momento da abertura do inventário (ou incluído durante a contagem)."""

    inventory = models.ForeignKey(
        InventoryCount,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Inventário',
    )
    warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.PROTECT,
        related_name='inventory_count_items',
        verbose_name='Almoxarifado',
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name='inventory_count_items',
        verbose_name='Material',
    )
    batch_number = models.CharField('Lote', max_length=60, blank=True, default='')
    expiration_date = models.DateField('Validade', null=True, blank=True)
    system_quantity = models.DecimalField(
        'Saldo no Sistema',
        max_digits=12,
        decimal_places=3,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    counted_quantity = models.DecimalField(
        'Quantidade Contada',
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0'))],
    )
    unit_cost_snapshot = models.DecimalField(
        'Custo Médio na Abertura (R$)',
        max_digits=14,
        decimal_places=4,
        default=Decimal('0.0000'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    notes = models.CharField('Observação / Justificativa', max_length=255, blank=True)
    counted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='inventory_items_counted',
        verbose_name='Contado por',
    )
    counted_at = models.DateTimeField('Contado em', null=True, blank=True)

    class Meta:
        ordering = ['warehouse__name', 'material__name', 'expiration_date', 'batch_number', 'id']
        verbose_name = 'Item de Inventário'
        verbose_name_plural = 'Itens de Inventário'
        constraints = [
            models.UniqueConstraint(
                fields=['inventory', 'warehouse', 'material', 'batch_number'],
                condition=Q(expiration_date__isnull=True),
                name='uniq_inv_item_without_expiration',
            ),
            models.UniqueConstraint(
                fields=['inventory', 'warehouse', 'material', 'batch_number', 'expiration_date'],
                condition=Q(expiration_date__isnull=False),
                name='uniq_inv_item_with_expiration',
            ),
        ]

    def __str__(self):
        return f'Inv #{self.inventory_id} - {self.material.name} @ {self.warehouse.name}'

    @property
    def is_counted(self):
        return self.counted_quantity is not None

    @property
    def difference(self):
        if self.counted_quantity is None:
            return None
        return self.counted_quantity - self.system_quantity

    @property
    def difference_value(self):
        diff = self.difference
        if diff is None:
            return Decimal('0.00')
        return (diff * self.unit_cost_snapshot).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP
        )
