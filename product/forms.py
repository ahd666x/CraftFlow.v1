# forms.py
import json
from django import forms
from .models import Order, OrderItem, Color, ProductCategory, PaintingProcess, PaintingStage, PaintingMaterialRequirement, PaintingColorMaterialVariant, WorkerProfile, Customer
from .utils import get_color_code_choices
from django.contrib.auth.models import User

import ast

# forms.py (افزودن به انتهای فایل)

class OrderEditForm(forms.ModelForm):
    """فرم ویرایش سفارش برای ادمین/مدیران"""
    class Meta:
        model = Order
        fields = ['customer', 'number', 'due_date', 'priority', 'status']
        widgets = {
            'customer': forms.Select(attrs={'class': 'form-select'}),
            'number': forms.TextInput(attrs={'class': 'form-control'}),
            'due_date': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'YYYY-MM-DD'}),
            'priority': forms.Select(attrs={'class': 'form-select'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
        }
        labels = {
            'customer': 'مشتری',
            'number': 'شماره سفارش',
            'due_date': 'تاریخ تحویل',
            'priority': 'اولویت',
            'status': 'وضعیت',
        }


class ColorSelectionForm(forms.Form):
    PART_CHOICES = Color.PART_CHOICES

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        code_choices = get_color_code_choices()
        for part_value, part_label in self.PART_CHOICES:
            self.fields[f'color_{part_value}'] = forms.ChoiceField(
                choices=[('', '---------')] + list(code_choices),
                label=part_label,
                required=False,
                widget=forms.Select(attrs={'class': 'form-select'})
            )



from django import forms
from .models import OrderItem, Product, ProductCategory
from .utils import parse_size_string


class ProductDimensionsMixin:
    """Mixin for order-item forms that exposes length/width/height fields.

    Old items that only carry the legacy ``size`` string get their structured
    fields populated from that string on form init, so editing them works
    without losing data.
    """

    AXES = ('length', 'width', 'height')

    def _init_dimensions(self):
        inst = self.instance
        if inst and inst.pk:
            for axis in self.AXES:
                if not getattr(inst, axis):
                    legacy = parse_size_string(inst.size or '')
                    if legacy.get(axis):
                        self.initial[axis] = legacy[axis]

    def _apply_dimension_defaults(self, cleaned, product):
        """Fill empty dimension fields from the product default and enforce
        the ``*_editable`` flags. Returns the cleaned dict (mutated)."""
        if not product:
            return cleaned
        for axis in self.AXES:
            default = getattr(product, axis)
            value = cleaned.get(axis)
            if value in (None, ''):
                # Only fill from product default if product has a default set
                if default is not None:
                    cleaned[axis] = default
                # Otherwise keep user's input (or None if not provided)
            elif not getattr(product, f'{axis}_editable') and value != default:
                self.add_error(axis, 'این بعد برای این محصول قابل تغییر نیست.')
        # Keep the legacy `size` string in sync for templates / display.
        cleaned['size'] = 'x'.join(
            str(cleaned[a]) for a in self.AXES if cleaned.get(a)
        )
        return cleaned


class OrderItemForm(ProductDimensionsMixin, forms.ModelForm):

    category = forms.ModelChoiceField(
        queryset=ProductCategory.objects.filter(is_active=True),
        label="دسته بندی",
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_category'})
    )
    product = forms.ChoiceField(
        label="محصول",
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_product'})
    )

    class Meta:
        model = OrderItem
        fields = ['quantity', 'length', 'width', 'height', 'notes']
        widgets = {
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'length': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'width':  forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'height': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }
        labels = {
            'quantity': 'تعداد',
            'length': 'طول (cm)',
            'width': 'عرض (cm)',
            'height': 'ارتفاع (cm)',
            'notes': 'توضیحات',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._init_dimensions()
        # اگر نمونه موجود باشد
        if self.instance and self.instance.pk:
            current_category = self.instance.product.category
            qs = ProductCategory.objects.filter(is_active=True)
            if current_category and not current_category.is_active:
                qs = qs | ProductCategory.objects.filter(pk=current_category.pk)
            self.fields['category'].queryset = qs
            self.fields['category'].initial = current_category
            self.fields['product'].choices = [(self.instance.product.id, str(self.instance.product))]
        else:
            self.fields['product'].choices = [('', '---------')]

        # اگر داده‌های POST موجود باشد، choices محصول را بر اساس دسته انتخابی تنظیم کن
        if 'category' in self.data:
            try:
                category_id = int(self.data.get('category'))
                products = Product.objects.filter(category_id=category_id, is_active=True)
                if self.instance and self.instance.pk and not self.instance.product.is_active:
                    products = products | Product.objects.filter(pk=self.instance.product_id)
                self.fields['product'].choices = [(p.id, str(p)) for p in products.order_by('name')]
            except (ValueError, TypeError):
                pass

    def clean_product(self):
        product_id = self.cleaned_data.get('product')
        if not product_id:
            raise forms.ValidationError("لطفاً یک محصول انتخاب کنید.")
        try:
            product = Product.objects.get(pk=product_id)
        except Product.DoesNotExist:
            raise forms.ValidationError("محصول انتخاب‌شده معتبر نیست.")
        return product

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get('product')
        cleaned = self._apply_dimension_defaults(cleaned, product)
        return cleaned




class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ['name', 'phone', 'address']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'phone': forms.TextInput(attrs={'class': 'form-control'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }
        labels = {
            'name': 'نام مشتری',
            'phone': 'شماره تماس',
            'address': 'آدرس',
        }








from django import forms
from django.contrib.auth.models import User
from .models import Customer

class OrderCustomerForm(forms.Form):
    # فیلد نماینده (مخصوص ادمین)
    representative = forms.ModelChoiceField(
        queryset=User.objects.filter(is_active=True),
        label="نماینده",
        required=False,
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_representative'})
    )
    # فیلد مشتری
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.none(),
        label="مشتری",
        required=False,
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_customer'})
    )
    # فیلدهای مشتری جدید
    new_customer_name = forms.CharField(
        max_length=100,
        label="نام مشتری جدید",
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'})
    )
    new_customer_phone = forms.CharField(
        max_length=20,
        label="تلفن مشتری جدید",
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'})
    )
    new_customer_address = forms.CharField(
        label="آدرس مشتری جدید",
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2})
    )
    # فیلد شماره سفارش
    number = forms.CharField(
        max_length=10,
        required=False,
        label="شماره سفارش",
        widget=forms.TextInput(attrs={'class': 'form-control'})
    )

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        self.is_admin = (user.is_superuser or user.groups.filter(name='مدیران').exists()) if user else False
        if self.is_admin:
            self.fields['representative'].queryset = User.objects.filter(is_active=True)
        else:
            self.fields.pop('representative', None)
        # تنظیم queryset اولیه فیلد مشتری
        if user and not self.is_admin:
            self.fields['customer'].queryset = Customer.objects.filter(user=user)
        else:
            self.fields['customer'].queryset = Customer.objects.none()

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get('customer')
        new_name = cleaned.get('new_customer_name')
        if not customer and not new_name:
            raise forms.ValidationError("لطفاً یک مشتری انتخاب کنید یا نام مشتری جدید را وارد کنید.")
        return cleaned



from .models import Part













# class CustomerInfoForm(forms.ModelForm):
#     # فیلد اضافی برای شماره سفارش (در مدل Order است، نه Customer)
#     number = forms.CharField(
#         max_length=10,
#         required=False,
#         label="شماره سفارش",
#         widget=forms.TextInput(attrs={'class': 'form-control'})
#     )

#     class Meta:
#         model = Customer
#         fields = ['name']
#         widgets = {
#             'name': forms.TextInput(attrs={'class': 'form-control'}),
#         }
#         labels = {
#             'name': 'نام مشتری',
#         }

















class CustomerInfoForm(forms.Form):
    name = forms.CharField(max_length=100, label="نام مشتری", widget=forms.TextInput(attrs={'class': 'form-control'}))
    phone = forms.CharField(max_length=20, required=False, label="تلفن", widget=forms.TextInput(attrs={'class': 'form-control'}))
    address = forms.CharField(required=False, label="آدرس", widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}))
    number = forms.CharField(max_length=10, required=False, label="شماره سفارش", widget=forms.TextInput(attrs={'class': 'form-control'}))






























# class EditOrderItemForm(forms.ModelForm):
#     class Meta:
#         model = OrderItem
#         fields = ['quantity', 'size', 'notes']
#         widgets = {
#             'quantity': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
#             'size': forms.TextInput(attrs={'class': 'form-control'}),
#             'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
#         }
#         labels = {
#             'quantity': 'تعداد',
#             'size': 'اندازه',
#             'notes': 'توضیحات',
#         }

class EditOrderItemForm(ProductDimensionsMixin, forms.ModelForm):
    category = forms.ModelChoiceField(
        queryset=ProductCategory.objects.all(),
        label="دسته بندی",
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_category'})
    )
    product = forms.ChoiceField(
        label="محصول",
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_product'})
    )

    class Meta:
        model = OrderItem
        fields = ['quantity', 'length', 'width', 'height', 'notes']
        widgets = {
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'length': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'width':  forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'height': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }
        labels = {
            'quantity': 'تعداد',
            'length': 'طول (cm)',
            'width': 'عرض (cm)',
            'height': 'ارتفاع (cm)',
            'notes': 'توضیحات',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._init_dimensions()
        if self.instance and self.instance.pk:
            # دسته و محصول فعلی
            current_category = self.instance.product.category
            current_product_id = self.instance.product.id

            # اگر دسته فعلی غیرعال است، در لیست انتخابی بگنجاند
            qs = ProductCategory.objects.filter(is_active=True)
            if current_category and not current_category.is_active:
                qs = qs | ProductCategory.objects.filter(pk=current_category.pk)
            self.fields['category'].queryset = qs
            self.fields['category'].initial = current_category
            # همهٔ محصولات این دسته را در لیست کشویی قرار بده
            products = Product.objects.filter(category=current_category, is_active=True)
            if not self.instance.product.is_active:
                products = products | Product.objects.filter(pk=current_product_id)
            self.fields['product'].choices = [(p.id, str(p)) for p in products.order_by('name')]
            self.fields['product'].initial = current_product_id   # ← این خط کلیدی است
        else:
            self.fields['product'].choices = [('', '---------')]

        # اگر داده‌های POST ارسال شده باشند، محصولات را بر اساس دستهٔ انتخابی به‌روز کن
        if 'category' in self.data:
            try:
                category_id = int(self.data.get('category'))
                products = Product.objects.filter(category_id=category_id, is_active=True)
                if self.instance and self.instance.pk and not self.instance.product.is_active:
                    products = products | Product.objects.filter(pk=self.instance.product_id)
                self.fields['product'].choices = [(p.id, str(p)) for p in products.order_by('name')]
            except (ValueError, TypeError):
                pass

    def clean_product(self):
        product_id = self.cleaned_data.get('product')
        if not product_id:
            raise forms.ValidationError("لطفاً یک محصول انتخاب کنید.")
        try:
            product = Product.objects.get(pk=product_id)
        except Product.DoesNotExist:
            raise forms.ValidationError("محصول انتخاب‌شده معتبر نیست.")
        return product

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get('product')
        cleaned = self._apply_dimension_defaults(cleaned, product)
        return cleaned


class AdminEditOrderItemForm(EditOrderItemForm):
    unit_price = forms.DecimalField(
        max_digits=12,
        decimal_places=0,
        required=False,
        label='قیمت واحد (ریال)',
        widget=forms.NumberInput(attrs={'class': 'form-control'}),
    )



























import ast
from django import forms
from .models import Product, Part, Color, ProductBOM


class ProductCreateForm(forms.ModelForm):
    # r44 — درصد اهرمی هر محور؛ اختیاری با پیش‌فرض صفر (الگوی quantity در
    # BOMRowForm): فرم‌های قدیمی که این فیلدها را نمی‌فرستند نباید بشکنند.
    length_price_percent = forms.DecimalField(
        required=False, initial=0, min_value=0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': 0}),
        label='درصد قیمت طول (هر سانتی‌متر)',
    )
    width_price_percent = forms.DecimalField(
        required=False, initial=0, min_value=0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': 0}),
        label='درصد قیمت عرض (هر سانتی‌متر)',
    )
    height_price_percent = forms.DecimalField(
        required=False, initial=0, min_value=0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': 0}),
        label='درصد قیمت ارتفاع (هر سانتی‌متر)',
    )

    def clean_length_price_percent(self):
        return self.cleaned_data.get('length_price_percent') or 0

    def clean_width_price_percent(self):
        return self.cleaned_data.get('width_price_percent') or 0

    def clean_height_price_percent(self):
        return self.cleaned_data.get('height_price_percent') or 0

    class Meta:
        model = Product
        fields = [
            'category', 'name', 'code', 'base_price',
            'length', 'width', 'height',
            'length_editable', 'width_editable', 'height_editable',
            'dimension_fee',
            'length_price_percent', 'width_price_percent', 'height_price_percent',
            'image',
        ]
        widgets = {
            'category': forms.Select(attrs={'class': 'form-select', 'id': 'id_category'}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'id': 'id_name'}),
            'code': forms.TextInput(attrs={'class': 'form-control', 'id': 'id_code'}),
            'base_price': forms.NumberInput(attrs={'class': 'form-control'}),
            'length': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'width': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'height': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'length_editable': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'width_editable': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'height_editable': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'dimension_fee': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': 0}),
            'image': forms.ClearableFileInput(attrs={'class': 'form-control'}),
        }
        labels = {
            'category': 'دسته‌بندی',
            'name': 'نام محصول',
            'code': 'کد محصول',
            'base_price': 'قیمت پایه (ریال)',
            'length': 'طول پیش‌فرض (cm)',
            'width': 'عرض پیش‌فرض (cm)',
            'height': 'ارتفاع پیش‌فرض (cm)',
            'length_editable': 'طول قابل تغییر',
            'width_editable': 'عرض قابل تغییر',
            'height_editable': 'ارتفاع قابل تغییر',
            'dimension_fee': 'مبلغ ثابت ابعاد بزرگ‌تر (ریال)',
            'image': 'عکس محصول',
        }
        # r38 — بدون help text طبق قاعدهٔ ثابت پروژه

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        raw_colors = self.instance.default_colors if self.instance and self.instance.pk else {}
        if isinstance(raw_colors, str):
            try:
                colors = ast.literal_eval(raw_colors)
                if not isinstance(colors, dict):
                    colors = {}
            except Exception:
                colors = {}
        elif isinstance(raw_colors, dict):
            colors = raw_colors
        else:
            colors = {}

        for part, label in Color.PART_CHOICES:
            field_name = f'color_{part}'
            initial = colors.get(part, '')
            self.fields[field_name] = forms.ChoiceField(
                label=label,
                required=False,
                choices=[('', '---------')] + get_color_code_choices(),
                initial=initial,
                widget=forms.Select(attrs={'class': 'form-select'})
            )


class PartForm(forms.ModelForm):
    """فرم ایجاد / ویرایش قطعه (مودال)"""
    # این فیلدها در مدل اجباری‌اند اما در مودال اختیاری هستند؛
    # خالی بودن «مسیر تولید» قطعه را فقط به ایستگاه برش می‌فرستد.
    routing_code = forms.CharField(required=False, widget=forms.TextInput(attrs={'class': 'form-control'}))
    pname = forms.CharField(required=False, widget=forms.HiddenInput())
    grain = forms.CharField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = Part
        fields = [
            'name', 'material', 'length', 'width', 'grain', 'pname', 'turn',
            'f26', 'f18', 'f4', 'f5', 'f3', 'routing_code', 'base_part',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'material': forms.Select(attrs={'class': 'form-select'}),
            'length': forms.NumberInput(attrs={'class': 'form-control'}),
            'width': forms.NumberInput(attrs={'class': 'form-control'}),
            'grain': forms.HiddenInput(),
            'pname': forms.HiddenInput(),
            'turn': forms.CheckboxInput(attrs={'class': 'form-check-input'}),

            'f26': forms.TextInput(attrs={'class': 'form-control'}),
            'f18': forms.TextInput(attrs={'class': 'form-control'}),
            'f4': forms.TextInput(attrs={'class': 'form-control'}),
            'f5': forms.TextInput(attrs={'class': 'form-control'}),
            'f3': forms.TextInput(attrs={'class': 'form-control'}),
            'routing_code': forms.TextInput(attrs={'class': 'form-control'}),
            'base_part': forms.Select(attrs={'class': 'form-select'}),
        }
        labels = {
            'name': 'نام قطعه',
            'material': 'متریال',
            'length': 'طول (X)',
            'width': 'عرض (Y)',
            'f26': 'F26',
            'f18': 'F18',
            'f4': 'F4',
            'f5': 'F5',
            'f3': 'F3 (بارکد)',
            'routing_code': 'مسیر تولید',
            'base_part': 'قطعه پایه',
        }


class BOMRowForm(forms.ModelForm):
    """ردیف BOM: تعداد خالی = ۱"""
    quantity = forms.IntegerField(
        min_value=1, required=False, initial=1,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
    )

    def clean_quantity(self):
        return self.cleaned_data.get('quantity') or 1

    class Meta:
        model = ProductBOM
        fields = ['part', 'quantity', 'color_part', 'color_material_map', 'size_adjustment_rule']


# ===================== فرم‌های مدیریت نقاشی =====================

class PaintingProcessForm(forms.ModelForm):
    class Meta:
        model = PaintingProcess
        fields = ['name', 'code', 'color_codes', 'is_active', 'description']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'code': forms.TextInput(attrs={'class': 'form-control'}),
            'color_codes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': '["8","9","10","11"]'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }
        help_texts = {
            'color_codes': 'لیست کدهای رنگی را به فرمت JSON وارد کنید. مثال: ["8","9","10","11"]',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['color_codes'].required = False
        self.fields['description'].required = False

    def clean_color_codes(self):
        value = self.cleaned_data.get('color_codes')
        if not value:
            return []
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                raise forms.ValidationError('فرمت JSON نامعتبر است. مثال: ["8","9"]')
        if not isinstance(value, list):
            value = [value]
        return [str(c).strip() for c in value if str(c).strip()]

    def clean(self):
        cleaned = super().clean()
        is_active = cleaned.get('is_active', True)
        codes = cleaned.get('color_codes') or []
        if is_active and codes:
            others = PaintingProcess.objects.filter(is_active=True)
            if self.instance and self.instance.pk:
                others = others.exclude(pk=self.instance.pk)
            for other in others:
                other_codes = set(str(c) for c in (other.color_codes or []))
                overlap = other_codes.intersection(str(c) for c in codes)
                if overlap:
                    self.add_error(
                        'color_codes',
                        f'کد(های) رنگی {", ".join(overlap)} در روند فعال دیگری ("{other.name}") قبلاً استفاده شده‌اند.'
                    )
        return cleaned


class PaintingStageForm(forms.ModelForm):
    class Meta:
        model = PaintingStage
        fields = ['process', 'order', 'name', 'duration_minutes', 'drying_time_minutes', 'required_skill']
        widgets = {
            'process': forms.Select(attrs={'class': 'form-select'}),
            'order': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'duration_minutes': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'drying_time_minutes': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
            'required_skill': forms.Select(attrs={'class': 'form-select'}),
        }


class PaintingMaterialRequirementForm(forms.ModelForm):
    class Meta:
        model = PaintingMaterialRequirement
        fields = ['process', 'product', 'color_part', 'raw_material', 'consumption_per_unit']
        widgets = {
            'process': forms.Select(attrs={'class': 'form-select'}),
            'raw_material': forms.Select(attrs={'class': 'form-select select2-raw-material'}),
            'product': forms.Select(attrs={'class': 'form-select'}),
            'color_part': forms.Select(attrs={'class': 'form-select'}),
            'consumption_per_unit': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.001'}),
        }
        labels = {
            'process': 'روند نقاشی',
            'product': 'محصول',
            'color_part': 'بخش رنگی',
            'raw_material': 'ماده اولیه',
            'consumption_per_unit': 'مقدار مصرف',
        }


class PaintingColorMaterialVariantForm(forms.ModelForm):
    class Meta:
        model = PaintingColorMaterialVariant
        fields = ['process_material', 'color_code', 'raw_material']
        widgets = {
            'process_material': forms.Select(attrs={'class': 'form-select'}),
            'color_code': forms.Select(attrs={'class': 'form-select'}),
            'raw_material': forms.Select(attrs={'class': 'form-select select2-raw-material'}),
        }
        labels = {
            'process_material': 'اسلات ماده کاتالوگ روند',
            'color_code': 'کد رنگ سفارش',
            'raw_material': 'ماده اولیه واقعی',
        }


class WorkerProfileForm(forms.ModelForm):
    class Meta:
        model = WorkerProfile
        fields = ['user', 'stage', 'skills', 'skill_priority', 'is_available', 'excluded_products']
        widgets = {
            'user': forms.Select(attrs={'class': 'form-select'}),
            'stage': forms.Select(attrs={'class': 'form-select'}),
            'skills': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': '["painter","sealer"]'}),
            'skill_priority': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': '{"painter":3, "sealer":4}'}),
            'is_available': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'excluded_products': forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['skills'].required = False
        self.fields['skill_priority'].required = False

    def clean_skills(self):
        value = self.cleaned_data.get('skills')
        if not value:
            return []
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                raise forms.ValidationError('فرمت JSON نامعتبر است. مثال: ["painter","sealer"]')
        if not isinstance(value, list):
            value = [value]
        return [str(s).strip() for s in value if str(s).strip()]

    def clean_skill_priority(self):
        value = self.cleaned_data.get('skill_priority')
        if not value:
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                raise forms.ValidationError('فرمت JSON نامعتبر است. مثال: {"painter":3}')
        if not isinstance(value, dict):
            return {}
        return value


















