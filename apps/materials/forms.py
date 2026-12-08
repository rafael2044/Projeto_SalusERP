from django import forms
from django.db.models import Q

from .models import Category, Material, MaterialUnitConversion, UnitOfMeasure
from .profiles import EXTRA_PROFILE_NONE, get_extra_profile_choices


class UnitOfMeasureForm(forms.ModelForm):
    class Meta:
        model = UnitOfMeasure
        fields = ['code', 'name', 'is_active']
        widgets = {
            'code': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: UN, CX, KG, GL...', 'maxlength': '10'}
            ),
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Unidade, Caixa, Quilograma, Galão...'}
            ),
            'is_active': forms.CheckboxInput(),
        }

    def clean_code(self):
        code = self.cleaned_data['code'].strip().upper()
        qs = UnitOfMeasure.objects.filter(code__iexact=code)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('Já existe uma unidade de medida com esta sigla.')
        return code

    def clean_name(self):
        return self.cleaned_data['name'].strip()


class CategoryForm(forms.ModelForm):
    extra_profile = forms.ChoiceField(
        label='Cadastro Complementar',
        required=False,
        choices=[],
        widget=forms.Select(),
        help_text='Ao vincular um material a esta categoria, o sistema encaminhará para o cadastro complementar selecionado.',
    )

    class Meta:
        model = Category
        fields = [
            'name',
            'description',
            'track_batch',
            'track_expiration',
            'extra_profile',
            'is_active',
        ]
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Alimentício, Medicamentos, Material de Escritório...'}
            ),
            'description': forms.Textarea(
                attrs={
                    'class': 'textarea',
                    'rows': 3,
                    'placeholder': 'Descreva quais tipos de itens pertencem a esta categoria...',
                }
            ),
            'track_batch': forms.CheckboxInput(),
            'track_expiration': forms.CheckboxInput(),
            'is_active': forms.CheckboxInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['extra_profile'].choices = get_extra_profile_choices()
        if not self.instance.pk and not self.is_bound:
            self.initial['extra_profile'] = EXTRA_PROFILE_NONE

    def clean_extra_profile(self):
        return self.cleaned_data.get('extra_profile') or EXTRA_PROFILE_NONE

    def clean_name(self):
        return self.cleaned_data['name'].strip()


class MaterialForm(forms.ModelForm):
    class Meta:
        model = Material
        fields = [
            'name',
            'sku',
            'barcode',
            'category',
            'unit',
            'minimum_stock',
            'description',
            'image',
            'is_active',
        ]
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Papel A4 75g, Dipirona 500mg, Café em grãos...'}
            ),
            'sku': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: MAT-001 (opcional)'}
            ),
            'barcode': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Código de barras / EAN (opcional)'}
            ),
            'category': forms.Select(),
            'unit': forms.Select(),
            'minimum_stock': forms.NumberInput(
                attrs={'class': 'input', 'step': 'any', 'min': '0'}
            ),
            'description': forms.Textarea(
                attrs={
                    'class': 'textarea',
                    'rows': 3,
                    'placeholder': 'Especificações técnicas, marca, cor, embalagem ou observações gerais...',
                }
            ),
            'image': forms.ClearableFileInput(
                attrs={'class': 'file-input', 'accept': 'image/*'}
            ),
            'is_active': forms.CheckboxInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        category_qs = Category.objects.filter(is_active=True)
        if self.instance.pk and self.instance.category_id:
            category_qs = Category.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.category_id)
            )
        self.fields['category'].queryset = category_qs.order_by('name')
        self.fields['category'].empty_label = 'Selecione uma categoria'

        unit_qs = UnitOfMeasure.objects.filter(is_active=True)
        if self.instance.pk and self.instance.unit_id:
            unit_qs = UnitOfMeasure.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.unit_id)
            )
        self.fields['unit'].queryset = unit_qs.order_by('name', 'code')
        self.fields['unit'].empty_label = 'Selecione uma unidade'
        self.fields['unit'].label_from_instance = lambda obj: obj.full_label

    def clean_sku(self):
        sku = self.cleaned_data.get('sku')
        if sku is not None:
            sku = sku.strip().upper()
        return sku or None


class MaterialUnitConversionForm(forms.ModelForm):
    class Meta:
        model = MaterialUnitConversion
        fields = ['unit', 'conversion_factor', 'description', 'is_default', 'is_active']
        widgets = {
            'unit': forms.Select(),
            'conversion_factor': forms.NumberInput(
                attrs={'class': 'input', 'step': 'any', 'min': '0.001', 'placeholder': 'Ex.: 20'}
            ),
            'description': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Caixa c/ 20 comprimidos, Fardo c/ 12...'}
            ),
            'is_default': forms.CheckboxInput(),
            'is_active': forms.CheckboxInput(),
        }

    def __init__(self, *args, material=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.material = material or getattr(self.instance, 'material', None)
        unit_qs = UnitOfMeasure.objects.filter(is_active=True)
        if self.instance.pk and self.instance.unit_id:
            unit_qs = UnitOfMeasure.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.unit_id)
            )
        self.fields['unit'].queryset = unit_qs.order_by('name', 'code')
        self.fields['unit'].empty_label = 'Selecione a unidade de compra'
        self.fields['unit'].label_from_instance = lambda obj: obj.full_label
