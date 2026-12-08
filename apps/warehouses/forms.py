from django import forms

from .models import Warehouse


class WarehouseForm(forms.ModelForm):
    class Meta:
        model = Warehouse
        fields = [
            'name',
            'code',
            'location',
            'description',
            'is_active',
        ]
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Almoxarifado Central'}
            ),
            'code': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: ALM-01 (opcional)'}
            ),
            'location': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Bloco B - Térreo ou endereço completo'}
            ),
            'description': forms.Textarea(
                attrs={
                    'class': 'textarea',
                    'rows': 3,
                    'placeholder': 'Detalhes sobre capacidade, climatização ou tipo de material armazenado...',
                }
            ),
            'is_active': forms.CheckboxInput(),
        }

    def clean_code(self):
        code = self.cleaned_data.get('code')
        if code is not None:
            code = code.strip().upper()
        return code or None
