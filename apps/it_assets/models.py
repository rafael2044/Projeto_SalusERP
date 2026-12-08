from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.inventory.models import CostCenter, StockMovement, StockMovementItem
from apps.materials.models import Material
from apps.warehouses.models import Warehouse


class ItItemType(models.Model):
    name = models.CharField('Tipo de Item de T.I.', max_length=120, unique=True)
    description = models.TextField('Descrição', blank=True)
    is_active = models.BooleanField('Ativo', default=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Tipo de Item de T.I.'
        verbose_name_plural = 'Tipos de Item de T.I.'

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        super().save(*args, **kwargs)


class ItMaterialProfile(models.Model):
    class Voltage(models.TextChoices):
        NA = 'NA', 'Não se aplica'
        V110 = '110V', '110V / 127V'
        V220 = '220V', '220V'
        BIVOLT = 'BIVOLT', 'Bivolt (110V/220V)'
        USB = 'USB', 'USB / 5V'

    material = models.OneToOneField(
        Material,
        on_delete=models.PROTECT,
        related_name='it_profile',
        verbose_name='Material',
    )
    item_type = models.ForeignKey(
        ItItemType,
        on_delete=models.PROTECT,
        related_name='it_materials',
        verbose_name='Tipo de Item de T.I.',
    )
    brand = models.CharField('Marca / Fabricante', max_length=120, blank=True)
    model_name = models.CharField('Modelo', max_length=150, blank=True)
    part_number = models.CharField('Part Number', max_length=100, blank=True)
    voltage = models.CharField(
        'Voltagem',
        max_length=10,
        choices=Voltage.choices,
        default=Voltage.NA,
    )
    warranty_months = models.PositiveIntegerField('Garantia Padrão (meses)', blank=True, null=True)
    requires_serial = models.BooleanField(
        'Controlar por Nº de Série / Patrimônio',
        default=False,
        help_text='Ative para equipamentos individuais como notebooks, desktops, monitores ou switches.',
    )
    technical_specs = models.TextField('Especificações Técnicas / Compatibilidade', blank=True)
    notes = models.TextField('Observações', blank=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_it_profiles',
        verbose_name='Atualizado por',
    )

    class Meta:
        ordering = ['material__name']
        verbose_name = 'Material de T.I.'
        verbose_name_plural = 'Materiais de T.I.'

    def __str__(self):
        parts = [self.material.name]
        if self.brand:
            parts.append(self.brand)
        if self.model_name:
            parts.append(self.model_name)
        return ' · '.join(parts)

    def save(self, *args, **kwargs):
        self.brand = self.brand.strip()
        self.model_name = self.model_name.strip()
        self.part_number = self.part_number.strip().upper()
        super().save(*args, **kwargs)


class ItAssetUnit(models.Model):
    """
    Representa uma unidade física individual de um Material de T.I.
    (ex.: notebooks idênticos, cada um com seu próprio Patrimônio e Nº de Série).
    """

    class Status(models.TextChoices):
        IN_STOCK = 'IN_STOCK', 'Em estoque'
        IN_USE = 'IN_USE', 'Em uso'
        MAINTENANCE = 'MAINTENANCE', 'Em manutenção'
        RETIRED = 'RETIRED', 'Baixado / Inativo'

    it_profile = models.ForeignKey(
        ItMaterialProfile,
        on_delete=models.PROTECT,
        related_name='asset_units',
        verbose_name='Equipamento / Material de T.I.',
    )
    asset_tag = models.CharField(
        'Nº de Patrimônio',
        max_length=60,
        unique=True,
        blank=True,
        null=True,
    )
    serial_number = models.CharField(
        'Nº de Série',
        max_length=100,
        unique=True,
        blank=True,
        null=True,
    )
    status = models.CharField(
        'Situação',
        max_length=15,
        choices=Status.choices,
        default=Status.IN_STOCK,
    )
    warehouse = models.ForeignKey(
        Warehouse,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='it_asset_units',
        verbose_name='Almoxarifado (se em estoque)',
    )
    cost_center = models.ForeignKey(
        CostCenter,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='it_asset_units',
        verbose_name='Setor / Centro de Custo',
    )
    assigned_to = models.CharField('Responsável / Usuário', max_length=150, blank=True)
    acquisition_date = models.DateField('Data de Aquisição', blank=True, null=True)
    warranty_until = models.DateField('Garantia até', blank=True, null=True)
    notes = models.TextField('Observações', blank=True)
    created_at = models.DateTimeField('Cadastrado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_it_assets',
        verbose_name='Atualizado por',
    )

    class Meta:
        ordering = ['it_profile__material__name', 'asset_tag', 'serial_number']
        verbose_name = 'Patrimônio / Unidade de T.I.'
        verbose_name_plural = 'Patrimônios / Unidades de T.I.'

    def __str__(self):
        ident = self.asset_tag or self.serial_number or f'#{self.pk}'
        return f'{self.it_profile.material.name} [{ident}]'

    def clean(self):
        super().clean()
        tag = (self.asset_tag or '').strip()
        serial = (self.serial_number or '').strip()
        if not tag and not serial:
            raise ValidationError(
                'Informe pelo menos o Número de Patrimônio ou o Número de Série.'
            )

    def save(self, *args, **kwargs):
        self.asset_tag = (self.asset_tag or '').strip().upper() or None
        self.serial_number = (self.serial_number or '').strip().upper() or None
        self.assigned_to = self.assigned_to.strip()
        super().save(*args, **kwargs)


class ItAssetMovement(models.Model):
    """
    Registro de vínculo e auditoria entre uma movimentação de estoque e as
    unidades individuais de patrimônio (ItAssetUnit), permitindo estorno automático.
    """

    asset = models.ForeignKey(
        ItAssetUnit,
        on_delete=models.CASCADE,
        related_name='movement_logs',
        verbose_name='Patrimônio / Unidade',
    )
    movement = models.ForeignKey(
        StockMovement,
        on_delete=models.CASCADE,
        related_name='it_asset_logs',
        verbose_name='Movimentação',
    )
    movement_item = models.ForeignKey(
        StockMovementItem,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='it_asset_logs',
        verbose_name='Item da Movimentação',
    )
    previous_status = models.CharField(max_length=15, choices=ItAssetUnit.Status.choices)
    new_status = models.CharField(max_length=15, choices=ItAssetUnit.Status.choices)
    previous_warehouse = models.ForeignKey(
        Warehouse, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    new_warehouse = models.ForeignKey(
        Warehouse, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    previous_cost_center = models.ForeignKey(
        CostCenter, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    new_cost_center = models.ForeignKey(
        CostCenter, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    previous_assigned_to = models.CharField(max_length=150, blank=True)
    new_assigned_to = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        verbose_name = 'Histórico de Patrimônio em Movimentação'
        verbose_name_plural = 'Históricos de Patrimônio em Movimentações'

    def __str__(self):
        return f'{self.asset} · Mov #{self.movement_id}'
