from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from .profiles import (
    EXTRA_PROFILE_NONE,
    get_extra_profile,
    get_extra_profile_label,
)


class Category(models.Model):
    name = models.CharField('Nome da Categoria', max_length=120, unique=True)
    description = models.TextField('Descrição', blank=True)
    track_batch = models.BooleanField(
        'Controlar Lote',
        default=False,
        help_text='Materiais desta categoria exigirão identificação de lote nas entradas.',
    )
    track_expiration = models.BooleanField(
        'Controlar Validade',
        default=False,
        help_text='Materiais desta categoria exigirão data de validade nas entradas.',
    )
    extra_profile = models.CharField(
        'Cadastro Complementar',
        max_length=40,
        default=EXTRA_PROFILE_NONE,
        blank=True,
        help_text='Define se materiais desta categoria exigem um cadastro complementar específico (ex.: Produto Farmacológico).',
    )
    is_active = models.BooleanField('Ativa', default=True)
    created_at = models.DateTimeField('Criada em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizada em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Categoria'
        verbose_name_plural = 'Categorias'

    def __str__(self):
        return self.name

    @property
    def requires_tracking(self):
        return self.track_batch or self.track_expiration

    @property
    def has_extra_profile(self):
        return get_extra_profile(self.extra_profile) is not None

    @property
    def extra_profile_label(self):
        return get_extra_profile_label(self.extra_profile)

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        if not self.extra_profile:
            self.extra_profile = EXTRA_PROFILE_NONE
        super().save(*args, **kwargs)


class UnitOfMeasure(models.Model):
    code = models.CharField(
        'Sigla',
        max_length=10,
        unique=True,
        help_text='Sigla curta exibida nas telas e relatórios (ex.: UN, CX, KG, GL).',
    )
    name = models.CharField(
        'Descrição',
        max_length=80,
        help_text='Nome completo da unidade de medida (ex.: Unidade, Caixa, Galão).',
    )
    is_active = models.BooleanField('Ativa', default=True)
    created_at = models.DateTimeField('Criada em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizada em', auto_now=True)

    class Meta:
        ordering = ['name', 'code']
        verbose_name = 'Unidade de Medida'
        verbose_name_plural = 'Unidades de Medida'

    def __str__(self):
        return self.code

    @property
    def full_label(self):
        return f'{self.name} ({self.code})'

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        super().save(*args, **kwargs)


def get_default_unit():
    unit, _ = UnitOfMeasure.objects.get_or_create(
        code='UN',
        defaults={'name': 'Unidade'},
    )
    return unit.pk


class Material(models.Model):
    name = models.CharField('Nome do Material', max_length=200)
    sku = models.CharField(
        'Código / SKU',
        max_length=50,
        unique=True,
        blank=True,
        null=True,
    )
    barcode = models.CharField('Código de Barras / EAN', max_length=64, blank=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='materials',
        verbose_name='Categoria',
    )
    unit = models.ForeignKey(
        UnitOfMeasure,
        on_delete=models.PROTECT,
        related_name='materials',
        verbose_name='Unidade de Medida',
        default=get_default_unit,
    )
    description = models.TextField('Descrição / Especificações', blank=True)
    image = models.ImageField(
        'Imagem',
        upload_to='materials/%Y/%m/',
        blank=True,
        null=True,
    )
    minimum_stock = models.DecimalField(
        'Estoque Mínimo',
        max_digits=12,
        decimal_places=3,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
        help_text='Quantidade mínima desejada para alertas futuros de reposição.',
    )
    average_cost = models.DecimalField(
        'Custo Médio Ponderado (R$)',
        max_digits=14,
        decimal_places=4,
        default=Decimal('0.0000'),
        validators=[MinValueValidator(Decimal('0'))],
        help_text='Calculado automaticamente a cada entrada de estoque.',
    )
    is_active = models.BooleanField('Ativo', default=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Material'
        verbose_name_plural = 'Materiais'

    def __str__(self):
        if self.sku:
            return f'{self.sku} - {self.name}'
        return self.name

    def get_unit_display(self):
        return self.unit.full_label

    @property
    def track_batch(self):
        return self.category.track_batch

    @property
    def track_expiration(self):
        return self.category.track_expiration

    @property
    def requires_tracking(self):
        return self.category.requires_tracking

    def save(self, *args, **kwargs):
        if self.sku is not None:
            self.sku = self.sku.strip().upper() or None
        super().save(*args, **kwargs)


class MaterialUnitConversion(models.Model):
    """
    Embalagens / unidades de compra alternativas de um Material, convertidas
    automaticamente para a unidade base (Material.unit) nas entradas de estoque.
    Ex.: 1 CX = 20 UN, 1 FD = 100 UN.
    """

    material = models.ForeignKey(
        Material,
        on_delete=models.CASCADE,
        related_name='unit_conversions',
        verbose_name='Material',
    )
    unit = models.ForeignKey(
        UnitOfMeasure,
        on_delete=models.PROTECT,
        related_name='material_conversions',
        verbose_name='Unidade de Compra / Embalagem',
    )
    conversion_factor = models.DecimalField(
        'Fator de Conversão',
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal('0.001'))],
        help_text='Quantidade na unidade base contida em 1 unidade desta embalagem (ex.: 20 se 1 CX = 20 UN).',
    )
    description = models.CharField(
        'Descrição da Embalagem',
        max_length=100,
        blank=True,
        help_text='Opcional. Ex.: Caixa c/ 20 comprimidos, Fardo c/ 12 pacotes.',
    )
    is_default = models.BooleanField(
        'Padrão na entrada',
        default=False,
        help_text='Pré-seleciona esta embalagem automaticamente ao dar entrada neste material.',
    )
    is_active = models.BooleanField('Ativa', default=True)
    created_at = models.DateTimeField('Criada em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizada em', auto_now=True)

    class Meta:
        ordering = ['-is_default', 'unit__code', 'conversion_factor']
        verbose_name = 'Conversão de Unidade'
        verbose_name_plural = 'Conversões de Unidade'

    def __str__(self):
        from apps.core.utils import format_decimal

        base = f'1 {self.unit.code} = {format_decimal(self.conversion_factor)} {self.material.unit.code}'
        if self.description:
            return f'{self.description} ({base})'
        return base

    @property
    def factor_display(self):
        from apps.core.utils import format_decimal

        return format_decimal(self.conversion_factor)

    def save(self, *args, **kwargs):
        self.description = self.description.strip()
        super().save(*args, **kwargs)
        if self.is_default:
            MaterialUnitConversion.objects.filter(
                material=self.material,
                is_default=True,
            ).exclude(pk=self.pk).update(is_default=False)
