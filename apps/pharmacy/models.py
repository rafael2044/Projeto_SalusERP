from django.conf import settings
from django.db import models

from apps.materials.models import Material


class PharmacologicalGroup(models.Model):
    name = models.CharField('Nome do Grupo Farmacológico', max_length=120, unique=True)
    description = models.TextField('Descrição', blank=True)
    is_active = models.BooleanField('Ativo', default=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Grupo Farmacológico'
        verbose_name_plural = 'Grupos Farmacológicos'

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        super().save(*args, **kwargs)


class PharmaceuticalForm(models.Model):
    name = models.CharField('Nome da Forma Farmacêutica', max_length=120, unique=True)
    description = models.TextField('Descrição', blank=True)
    is_active = models.BooleanField('Ativa', default=True)
    created_at = models.DateTimeField('Criada em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizada em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Forma Farmacêutica'
        verbose_name_plural = 'Formas Farmacêuticas'

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        super().save(*args, **kwargs)


class Medication(models.Model):
    material = models.OneToOneField(
        Material,
        on_delete=models.PROTECT,
        related_name='medication_profile',
        verbose_name='Material',
    )
    name = models.CharField('Nome do Medicamento', max_length=200)
    manufacturer = models.CharField('Fabricante', max_length=150, blank=True)
    pharmacological_group = models.ForeignKey(
        PharmacologicalGroup,
        on_delete=models.PROTECT,
        related_name='medications',
        verbose_name='Grupo Farmacológico',
    )
    presentation = models.CharField('Apresentação', max_length=150, blank=True)
    concentration = models.CharField('Concentração', max_length=100, blank=True)
    presentation_type = models.CharField('Tipo de Apresentação', max_length=100, blank=True)
    pharmaceutical_form = models.ForeignKey(
        PharmaceuticalForm,
        on_delete=models.PROTECT,
        related_name='medications',
        verbose_name='Forma Farmacêutica',
    )
    potency = models.CharField('Potência', max_length=100, blank=True)
    composition = models.CharField('Composição', max_length=255, blank=True)
    description = models.TextField('Descrição', blank=True)
    storage_conditions = models.TextField('Condições de Armazenamento', blank=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_medications',
        verbose_name='Atualizado por',
    )

    class Meta:
        ordering = ['name']
        verbose_name = 'Medicamento'
        verbose_name_plural = 'Medicamentos'

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.manufacturer = self.manufacturer.strip()
        self.presentation = self.presentation.strip()
        self.concentration = self.concentration.strip()
        self.presentation_type = self.presentation_type.strip()
        self.potency = self.potency.strip()
        self.composition = self.composition.strip()
        super().save(*args, **kwargs)
