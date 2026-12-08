from django import forms

from .models import Supplier


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = [
            'name',
            'document',
            'email',
            'phone',
            'contact_name',
            'notes',
            'is_active',
        ]
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Distribuidora Central Ltda'}
            ),
            'document': forms.TextInput(
                attrs={'class': 'input', 'placeholder': '00.000.000/0000-00 (opcional)'}
            ),
            'email': forms.EmailInput(
                attrs={'class': 'input', 'placeholder': 'contato@fornecedor.com.br'}
            ),
            'phone': forms.TextInput(
                attrs={'class': 'input', 'placeholder': '(11) 99999-9999'}
            ),
            'contact_name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Nome do representante'}
            ),
            'notes': forms.Textarea(
                attrs={
                    'class': 'textarea',
                    'rows': 3,
                    'placeholder': 'Condições de entrega, observações comerciais...',
                }
            ),
            'is_active': forms.CheckboxInput(),
        }

    def clean_document(self):
        document = self.cleaned_data.get('document')
        if document is not None:
            document = document.strip()
        return document or None
