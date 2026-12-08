from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.materials.models import Material


class EpiType(models.Model):
    name = models.CharField('Tipo de EPI / Proteção', max_length=120, unique=True)
    description = models.TextField('Descrição', blank=True)
    is_active = models.BooleanField('Ativo', default=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Tipo de EPI'
        verbose_name_plural = 'Tipos de EPI'

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        super().save(*args, **kwargs)


class EpiProfile(models.Model):
    material = models.OneToOneField(
        Material,
        on_delete=models.PROTECT,
        related_name='epi_profile',
        verbose_name='Material',
    )
    ca_number = models.CharField('Número do CA', max_length=50)
    ca_expiration_date = models.DateField('Validade do CA', blank=True, null=True)
    epi_type = models.ForeignKey(
        EpiType,
        on_delete=models.PROTECT,
        related_name='epis',
        verbose_name='Tipo de EPI',
    )
    manufacturer = models.CharField('Fabricante / Marca', max_length=150, blank=True)
    size = models.CharField('Tamanho', max_length=40, blank=True)
    risk_type = models.CharField('Risco Protegido', max_length=150, blank=True)
    shelf_life_days = models.PositiveIntegerField(
        'Vida Útil Estimada (dias)',
        blank=True,
        null=True,
        help_text='Tempo estimado de uso após a entrega ao colaborador (em dias).',
    )
    is_reusable = models.BooleanField('Reutilizável', default=True)
    usage_instructions = models.TextField('Instruções de Uso e Higienização', blank=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_epis',
        verbose_name='Atualizado por',
    )

    class Meta:
        ordering = ['material__name']
        verbose_name = 'EPI'
        verbose_name_plural = 'EPIs'

    def __str__(self):
        return f'{self.material.name} (CA {self.ca_number})'

    @property
    def is_ca_expired(self):
        return bool(self.ca_expiration_date and self.ca_expiration_date < timezone.localdate())

    def save(self, *args, **kwargs):
        self.ca_number = self.ca_number.strip().upper()
        self.manufacturer = self.manufacturer.strip()
        self.size = self.size.strip()
        self.risk_type = self.risk_type.strip()
        super().save(*args, **kwargs)
