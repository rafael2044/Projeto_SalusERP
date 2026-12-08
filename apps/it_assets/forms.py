from decimal import Decimal

from django import forms
from django.db.models import Q, Sum

from apps.core.utils import format_decimal
from apps.inventory.models import CostCenter, StockBalance
from apps.warehouses.models import Warehouse

from .models import ItAssetUnit, ItItemType, ItMaterialProfile


class ItItemTypeForm(forms.ModelForm):
    class Meta:
        model = ItItemType
        fields = ['name', 'description', 'is_active']
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Notebook, Periférico, Rede, Hardware, Suprimento...'}
            ),
            'description': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 3, 'placeholder': 'Descrição opcional...'}
            ),
            'is_active': forms.CheckboxInput(),
        }

    def clean_name(self):
        return self.cleaned_data['name'].strip()


class ItMaterialProfileForm(forms.ModelForm):
    class Meta:
        model = ItMaterialProfile
        fields = [
            'item_type',
            'brand',
            'model_name',
            'part_number',
            'voltage',
            'warranty_months',
            'requires_serial',
            'technical_specs',
            'notes',
        ]
        widgets = {
            'item_type': forms.Select(),
            'brand': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: Dell, Lenovo, HP, Logitech, Cisco...'}),
            'model_name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: Latitude 5440, K120, TL-SG108...'}),
            'part_number': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Código do fabricante (opcional)'}),
            'voltage': forms.Select(),
            'warranty_months': forms.NumberInput(attrs={'class': 'input', 'min': '0', 'placeholder': 'Ex.: 12, 36'}),
            'requires_serial': forms.CheckboxInput(),
            'technical_specs': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 3, 'placeholder': 'Processador, memória, interface, impressoras compatíveis...'}
            ),
            'notes': forms.Textarea(
                attrs={'class': 'textarea', 'rows': 2, 'placeholder': 'Observações gerais...'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        type_qs = ItItemType.objects.filter(is_active=True)
        if self.instance.pk and self.instance.item_type_id:
            type_qs = ItItemType.objects.filter(Q(is_active=True) | Q(pk=self.instance.item_type_id))
        self.fields['item_type'].queryset = type_qs.order_by('name')
        self.fields['item_type'].empty_label = 'Selecione um tipo de item'


class ItAssetUnitForm(forms.ModelForm):
    class Meta:
        model = ItAssetUnit
        fields = [
            'it_profile',
            'asset_tag',
            'serial_number',
            'status',
            'warehouse',
            'cost_center',
            'assigned_to',
            'acquisition_date',
            'warranty_until',
            'notes',
        ]
        widgets = {
            'it_profile': forms.Select(),
            'asset_tag': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: PAT-00123'}),
            'serial_number': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: SN-9X8Y7Z6W'}),
            'status': forms.Select(),
            'warehouse': forms.Select(),
            'cost_center': forms.Select(),
            'assigned_to': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Nome do colaborador responsável'}),
            'acquisition_date': forms.DateInput(attrs={'class': 'input', 'type': 'date'}, format='%Y-%m-%d'),
            'warranty_until': forms.DateInput(attrs={'class': 'input', 'type': 'date'}, format='%Y-%m-%d'),
            'notes': forms.Textarea(attrs={'class': 'textarea', 'rows': 2, 'placeholder': 'Observações, histórico de manutenção...'}),
        }

    def __init__(self, *args, fixed_profile=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['it_profile'].queryset = (
            ItMaterialProfile.objects.select_related('material').order_by('material__name')
        )
        self.fields['it_profile'].empty_label = 'Selecione o material / modelo de T.I.'
        self.fields['warehouse'].queryset = Warehouse.objects.filter(is_active=True).order_by('name')
        self.fields['warehouse'].empty_label = 'Nenhum'
        self.fields['cost_center'].queryset = CostCenter.objects.filter(is_active=True).order_by('name')
        self.fields['cost_center'].empty_label = 'Nenhum'
        if fixed_profile is not None:
            self.fields['it_profile'].initial = fixed_profile
            self.fields['it_profile'].queryset = ItMaterialProfile.objects.filter(pk=fixed_profile.pk)

    def clean_asset_tag(self):
        return (self.cleaned_data.get('asset_tag') or '').strip().upper() or None

    def clean_serial_number(self):
        return (self.cleaned_data.get('serial_number') or '').strip().upper() or None

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get('status')
        warehouse = cleaned_data.get('warehouse')
        it_profile = cleaned_data.get('it_profile')

        if status == ItAssetUnit.Status.IN_STOCK and it_profile:
            if not warehouse:
                self.add_error(
                    'warehouse',
                    'Informe o almoxarifado onde este patrimônio está em estoque.',
                )
            else:
                stock_qty = (
                    StockBalance.objects.filter(
                        material=it_profile.material,
                        warehouse=warehouse,
                        quantity__gt=Decimal('0'),
                    ).aggregate(total=Sum('quantity'))['total']
                    or Decimal('0')
                )
                in_stock_qs = ItAssetUnit.objects.filter(
                    it_profile=it_profile,
                    status=ItAssetUnit.Status.IN_STOCK,
                    warehouse=warehouse,
                )
                if self.instance.pk:
                    in_stock_qs = in_stock_qs.exclude(pk=self.instance.pk)
                existing_in_stock = in_stock_qs.count()

                if Decimal(existing_in_stock + 1) > stock_qty:
                    self.add_error(
                        'status',
                        f'Saldo insuficiente em "{warehouse.name}" para cadastrar mais um patrimônio '
                        f'"Em estoque" (saldo atual: {format_decimal(stock_qty)} {it_profile.material.unit}, '
                        f'patrimônios já em estoque: {existing_in_stock}). '
                        'Registre uma entrada ou use "Devolver ao estoque" se o item estava em uso.',
                    )

        return cleaned_data


class ItAssetUnitReturnForm(forms.Form):
    destination_warehouse = forms.ModelChoiceField(
        label='Almoxarifado de Destino',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado',
    )
    notes = forms.CharField(
        label='Observações',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 3,
                'placeholder': 'Motivo da devolução, estado de conservação do equipamento...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['destination_warehouse'].queryset = Warehouse.objects.filter(
            is_active=True
        ).order_by('name')
