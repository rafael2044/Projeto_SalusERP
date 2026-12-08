from django.db import models


class Supplier(models.Model):
    name = models.CharField('Nome / Razão Social', max_length=200)
    document = models.CharField(
        'CNPJ / CPF',
        max_length=20,
        unique=True,
        blank=True,
        null=True,
    )
    email = models.EmailField('E-mail', blank=True)
    phone = models.CharField('Telefone', max_length=30, blank=True)
    contact_name = models.CharField('Pessoa de Contato', max_length=120, blank=True)
    notes = models.TextField('Observações', blank=True)
    is_active = models.BooleanField('Ativo', default=True)
    created_at = models.DateTimeField('Criado em', auto_now_add=True)
    updated_at = models.DateTimeField('Atualizado em', auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Fornecedor'
        verbose_name_plural = 'Fornecedores'

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.document == '':
            self.document = None
        super().save(*args, **kwargs)
