from decimal import Decimal, InvalidOperation

from django import forms

from catalog.models import ALLOWED_TAX_RATES, Customer, Product

INPUT_CLASS = "input input-bordered w-full bg-white focus:input-primary"
SELECT_CLASS = "select select-bordered w-full bg-white focus:select-primary"
TEXTAREA_CLASS = "textarea textarea-bordered w-full bg-white focus:textarea-primary"
CHECKBOX_CLASS = "toggle toggle-primary"


class CustomerForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("phone", "address"):
            if name in self.fields:  # Admin chỉ xem loại các trường khỏi biểu mẫu.
                self.fields[name].required = True

    class Meta:
        model = Customer
        fields = [
            "code",
            "name",
            "tax_code",
            "phone",
            "email",
            "address",
            "is_active",
        ]
        widgets = {
            "code": forms.TextInput(
                attrs={"class": INPUT_CLASS, "placeholder": "VD: KH-0007"}
            ),
            "name": forms.TextInput(
                attrs={
                    "class": INPUT_CLASS,
                    "placeholder": "VD: Công ty TNHH Thương mại ABC",
                }
            ),
            "tax_code": forms.TextInput(
                attrs={"class": INPUT_CLASS, "placeholder": "VD: 0314567891"}
            ),
            "phone": forms.TextInput(
                attrs={"class": INPUT_CLASS, "placeholder": "VD: 028 3821 4567"}
            ),
            "email": forms.EmailInput(
                attrs={"class": INPUT_CLASS, "placeholder": "VD: ketoan@congty.vn"}
            ),
            "address": forms.Textarea(
                attrs={
                    "class": TEXTAREA_CLASS,
                    "rows": 3,
                    "placeholder": "Nhập địa chỉ của khách hàng...",
                }
            ),
            "is_active": forms.CheckboxInput(attrs={"class": CHECKBOX_CLASS}),
        }

    def clean_code(self) -> str:
        code = (self.cleaned_data.get("code") or "").strip().upper()
        if not code:
            raise forms.ValidationError("Vui lòng nhập mã khách hàng.")
        qs = Customer.objects.filter(code__iexact=code)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(f"Mã khách hàng '{code}' đã tồn tại trong hệ thống.")
        return code

    def clean_name(self) -> str:
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise forms.ValidationError("Vui lòng nhập tên khách hàng / công ty.")
        return name

    def clean_tax_code(self) -> str:
        return (self.cleaned_data.get("tax_code") or "").strip()


class WholeDongInput(forms.DecimalField):
    def to_python(self, value):
        if value not in self.empty_values:
            text = str(value)
            if not (text.isascii() and text.isdecimal() and len(text) <= 18):
                raise forms.ValidationError("Đơn giá phải gồm từ 1 đến 18 chữ số, không dùng dấu hoặc số mũ.")
        return super().to_python(value)


class ProductForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "default_discount_percent" in self.fields:
            self.fields["default_discount_percent"].required = False

    class Meta:
        model = Product
        field_classes = {"unit_price": WholeDongInput}
        fields = [
            "sku",
            "name",
            "unit",
            "unit_price",
            "default_discount_percent",
            "default_tax_rate",
            "description",
            "is_active",
        ]
        widgets = {
            "sku": forms.TextInput(
                attrs={"class": INPUT_CLASS, "placeholder": "VD: SP-013"}
            ),
            "name": forms.TextInput(
                attrs={
                    "class": INPUT_CLASS,
                    "placeholder": "VD: Gói Dịch vụ Triển khai Phần mềm",
                }
            ),
            "unit": forms.TextInput(
                attrs={"class": INPUT_CLASS, "placeholder": "VD: Gói, Cái, Tháng, Giờ"}
            ),
            "unit_price": forms.TextInput(
                attrs={
                    "class": INPUT_CLASS,
                    "inputmode": "numeric",
                    "pattern": "[0-9]{1,18}",
                    "placeholder": "VD: 1500000",
                }
            ),
            "default_discount_percent": forms.NumberInput(
                attrs={
                    "class": INPUT_CLASS,
                    "min": "0",
                    "max": "100",
                    "step": "0.01",
                    "inputmode": "decimal",
                    "placeholder": "VD: 5.04",
                }
            ),
            "default_tax_rate": forms.Select(attrs={"class": SELECT_CLASS}),
            "description": forms.Textarea(
                attrs={
                    "class": TEXTAREA_CLASS,
                    "rows": 3,
                    "placeholder": "Mô tả quy cách, bảo hành hoặc phạm vi dịch vụ...",
                }
            ),
            "is_active": forms.CheckboxInput(attrs={"class": CHECKBOX_CLASS}),
        }

    def clean_sku(self) -> str:
        sku = (self.cleaned_data.get("sku") or "").strip().upper()
        if not sku:
            raise forms.ValidationError("Vui lòng nhập mã SKU.")
        qs = Product.objects.filter(sku__iexact=sku)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(f"Mã SKU '{sku}' đã tồn tại trong hệ thống.")
        return sku

    def clean_name(self) -> str:
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise forms.ValidationError("Vui lòng nhập tên sản phẩm / dịch vụ.")
        return name

    def clean_unit(self) -> str:
        unit = (self.cleaned_data.get("unit") or "").strip()
        if not unit:
            raise forms.ValidationError("Vui lòng nhập đơn vị tính.")
        return unit

    def clean_unit_price(self) -> Decimal:
        price = self.cleaned_data.get("unit_price")
        if price is None:
            raise forms.ValidationError("Vui lòng nhập đơn giá niêm yết.")
        if price < Decimal("0"):
            raise forms.ValidationError("Đơn giá niêm yết không được nhỏ hơn 0 VNĐ.")
        return price

    def clean_default_tax_rate(self) -> Decimal:
        rate = self.cleaned_data.get("default_tax_rate")
        if rate not in ALLOWED_TAX_RATES:
            raise forms.ValidationError("Thuế suất GTGT chỉ chấp nhận 0%, 5%, 8% hoặc 10%.")
        return rate

    def clean_default_discount_percent(self) -> Decimal:
        value = self.cleaned_data.get("default_discount_percent")
        if value is None:
            return Decimal("0.00")
        if not value.is_finite() or value < Decimal("0") or value > Decimal("100"):
            raise forms.ValidationError("Chiết khấu mặc định phải nằm trong khoảng 0% đến 100%.")
        try:
            if value != value.quantize(Decimal("0.01")):
                raise forms.ValidationError("Chiết khấu mặc định tối đa 2 chữ số thập phân.")
        except InvalidOperation as exc:
            raise forms.ValidationError("Chiết khấu mặc định không hợp lệ.") from exc
        return value.quantize(Decimal("0.01"))
