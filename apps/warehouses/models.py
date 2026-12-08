from django.db import models


class Warehouse(models.Model):
    name = models.CharField('Nome', max_length=150, unique=True)
    code = models.CharField(
        'Código',
        max_length=30,
        unique=True,
        blank=True,
        null=True,
    )
    location = models.CharField('Localização / Endereço', max_length=200, blank=True)
    description = models.TextField('Descrição', blank=True)
    is_active = models.BooleanField('Ativo', default=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Almoxarifado'
        verbose_name_plural = 'Almoxarifados'

    def __str__(self):
        if self.code:
            return f'{self.code} - {self.name}'
        return self.name

    def save(self, *args, **kwargs):
        if self.code is not None:
            self.code = self.code.strip().upper() or None
        super().save(*args, **kwargs)
