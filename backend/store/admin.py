"""The shop owner's control panel at /admin/."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from .models import DeliveryZone, Order, OrderItem, Product, ShopSettings, User


class AdminUserCreationForm(UserCreationForm):
    """Ask for an email address, not a username, when adding a user here."""

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("email",)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = UserChangeForm
    add_form = AdminUserCreationForm
    ordering = ["email"]
    list_display = ["email", "first_name", "last_name", "is_staff", "date_joined"]
    list_filter = ["is_staff", "is_superuser", "is_active"]
    search_fields = ["email", "first_name", "last_name"]
    readonly_fields = ["last_login", "date_joined"]
    filter_horizontal = ["groups", "user_permissions"]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("Personal info", {"fields": ["first_name", "last_name", "phone"]}),
        ("Permissions", {"fields": ["is_active", "is_staff", "is_superuser", "groups", "user_permissions"]}),
        ("Important dates", {"fields": ["last_login", "date_joined"]}),
    ]
    add_fieldsets = [
        (None, {"classes": ["wide"], "fields": ["email", "password1", "password2"]}),
    ]


@admin.register(ShopSettings)
class ShopSettingsAdmin(admin.ModelAdmin):
    fieldsets = [
        ("Shop", {"fields": ["name", "tagline", "city", "announcement"]}),
        ("Contact", {"fields": ["whatsapp", "email"]}),
        ("Delivery", {"fields": ["free_delivery_threshold", "same_day_cutoff"]}),
    ]

    def has_add_permission(self, request):
        # Only one row can exist.
        return not ShopSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DeliveryZone)
class DeliveryZoneAdmin(admin.ModelAdmin):
    list_display = ["label", "fee", "eta", "sort_order"]
    list_editable = ["fee", "eta", "sort_order"]
    search_fields = ["label"]


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ["name", "brand", "type", "price", "stock", "is_active"]
    list_display_links = ["name"]
    list_editable = ["price", "stock", "is_active"]
    list_filter = ["type", "is_active", "alcohol"]
    search_fields = ["name", "brand", "slug"]
    prepopulated_fields = {"slug": ("name",)}
    ordering = ["featured", "name"]
    fieldsets = [
        (None, {"fields": ["name", "brand", "slug", "type", "type_label", "size", "price", "stock", "featured", "is_active"]}),
        ("Photo and description", {"fields": ["image", "alt", "summary"]}),
        ("Scent notes", {"fields": ["notes_top", "notes_heart", "notes_base"]}),
        ("Sourcing", {"fields": ["label", "supplier", "nafdac", "alcohol"]}),
    ]


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    fields = ["product_name", "brand", "size", "unit_price", "quantity"]
    readonly_fields = fields


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["order_number", "customer_name", "phone", "status", "payment_method", "total", "needs_restock", "created_at"]
    list_editable = ["status"]
    list_filter = ["status", "payment_method", "created_at"]
    search_fields = ["order_number", "customer_name", "phone", "user__email", "sender_name", "sender_account"]
    date_hierarchy = "created_at"
    readonly_fields = ["order_number", "user", "subtotal", "total", "created_at", "updated_at"]
    inlines = [OrderItemInline]
    fieldsets = [
        (None, {"fields": ["order_number", "status", "payment_method", "needs_restock", "user", "created_at", "updated_at"]}),
        ("Delivery details", {"fields": ["customer_name", "phone", "address", "note", "delivery_zone", "delivery_eta", "delivery_fee"]}),
        ("Transfer details", {
            "fields": ["sender_bank", "sender_name", "sender_account", "transfer_reference"],
            "description": "The account the customer says they paid from. Empty for pay on delivery.",
        }),
        ("Totals", {"fields": ["subtotal", "total"]}),
    ]

    def save_model(self, request, obj, form, change):
        # The total cannot be typed here, so keep it right when the delivery fee is set or changed.
        obj.total = obj.subtotal + (obj.delivery_fee or 0)
        super().save_model(request, obj, form, change)
