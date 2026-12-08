from django import forms
from django.db.models import Q

from .models import Medication, PharmaceuticalForm, PharmacologicalGroup


class PharmacologicalGroupForm(forms.ModelForm):
    class Meta:
        model = PharmacologicalGroup
        fields = ['name', 'description', 'is_active']
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Analgésicos, Antibióticos, Anti-inflamatórios...'}
            ),
            'description': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 3, 'placeholder': 'Descrição opcional do grupo farmacológico...'}
            ),
            'is_active': forms.CheckboxInput(),
        }

    def clean_name(self):
        return self.cleaned_data['name'].strip()


class PharmaceuticalFormForm(forms.ModelForm):
    class Meta:
        model = PharmaceuticalForm
        fields = ['name', 'description', 'is_active']
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Comprimido, Cápsula, Solução Oral, Injetável...'}
            ),
            'description': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 3, 'placeholder': 'Descrição opcional da forma farmacêutica...'}
            ),
            'is_active': forms.CheckboxInput(),
        }

    def clean_name(self):
        return self.cleaned_data['name'].strip()


class MedicationForm(forms.ModelForm):
    class Meta:
        model = Medication
        fields = [
            'name',
            'manufacturer',
            'pharmacological_group',
            'pharmaceutical_form',
            'presentation',
            'concentration',
            'presentation_type',
            'potency',
            'composition',
            'description',
            'storage_conditions',
        ]
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Dipirona Sódica 500mg'}
            ),
            'manufacturer': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Medley, EMS, Eurofarma...'}
            ),
            'pharmacological_group': forms.Select(),
            'pharmaceutical_form': forms.Select(),
            'presentation': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Caixa com 20 comprimidos, Frasco 100mL...'}
            ),
            'concentration': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: 500mg, 20mg/mL...'}
            ),
            'presentation_type': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Blíster, Frasco-ampola, Bisnaga...'}
            ),
            'potency': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: 500mg/comprimido, 1000 UI...'}
            ),
            'composition': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Dipirona monoidratada 500mg, excipientes q.s.p.'}
            ),
            'description': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 3, 'placeholder': 'Indicações, observações farmacológicas ou informações complementares...'}
            ),
            'storage_conditions': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 3, 'placeholder': 'Ex.: Conservar em temperatura ambiente (15°C a 30°C), protegido da luz e umidade.'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        group_qs = PharmacologicalGroup.objects.filter(is_active=True)
        if self.instance.pk and self.instance.pharmacological_group_id:
            group_qs = PharmacologicalGroup.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.pharmacological_group_id)
            )
        self.fields['pharmacological_group'].queryset = group_qs.order_by('name')
        self.fields['pharmacological_group'].empty_label = 'Selecione um grupo farmacológico'

        form_qs = PharmaceuticalForm.objects.filter(is_active=True)
        if self.instance.pk and self.instance.pharmaceutical_form_id:
            form_qs = PharmaceuticalForm.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.pharmaceutical_form_id)
            )
        self.fields['pharmaceutical_form'].queryset = form_qs.order_by('name')
        self.fields['pharmaceutical_form'].empty_label = 'Selecione uma forma farmacêutica'
