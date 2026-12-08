from django import forms
from django.db.models import Q

from .models import EpiProfile, EpiType


class EpiTypeForm(forms.ModelForm):
    class Meta:
        model = EpiType
        fields = ['name', 'description', 'is_active']
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Proteção Auditiva, Respiratória, Ocular, Calçados...'}
            ),
            'description': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 3, 'placeholder': 'Descrição opcional do tipo de EPI...'}
            ),
            'is_active': forms.CheckboxInput(),
        }

    def clean_name(self):
        return self.cleaned_data['name'].strip()


class EpiProfileForm(forms.ModelForm):
    class Meta:
        model = EpiProfile
        fields = [
            'ca_number',
            'ca_expiration_date',
            'epi_type',
            'manufacturer',
            'size',
            'risk_type',
            'shelf_life_days',
            'is_reusable',
            'usage_instructions',
        ]
        widgets = {
            'ca_number': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: 12345'}),
            'ca_expiration_date': forms.DateInput(attrs={'class': 'input', 'type': 'date'}, format='%Y-%m-%d'),
            'epi_type': forms.Select(),
            'manufacturer': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: 3M, Danny, Marluvas...'}),
            'size': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: P, M, G, GG, 40, Único...'}),
            'risk_type': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: Mecânico, Químico, Ruído, Queda...'}),
            'shelf_life_days': forms.NumberInput(attrs={'class': 'input', 'min': '1', 'placeholder': 'Ex.: 180'}),
            'is_reusable': forms.CheckboxInput(),
            'usage_instructions': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 3, 'placeholder': 'Orientações de uso, higienização e descarte...'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        type_qs = EpiType.objects.filter(is_active=True)
        if self.instance.pk and self.instance.epi_type_id:
            type_qs = EpiType.objects.filter(Q(is_active=True) | Q(pk=self.instance.epi_type_id))
        self.fields['epi_type'].queryset = type_qs.order_by('name')
        self.fields['epi_type'].empty_label = 'Selecione um tipo de EPI'
