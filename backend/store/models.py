"""Database tables for the shop."""
import secrets

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone

from . import payments


class UserManager(BaseUserManager):
    """Creates users who sign in with their email address."""

    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if not extra_fields.get("is_staff") or not extra_fields.get("is_superuser"):
            raise ValueError("A superuser must have is_staff=True and is_superuser=True.")
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """A customer. The email address is the login name."""

    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ["email"]

    def __str__(self):
        return self.get_full_name() or self.email

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def get_short_name(self):
        return self.first_name or self.email


class ShopSettings(models.Model):
    """One row with the shop's details. Edit it in the admin, not in code."""

    name = models.CharField(max_length=80, default="Zhaevora")
    tagline = models.CharField(max_length=160, default="Perfume, sourced properly.")
    city = models.CharField(max_length=60, default="Lagos")
    whatsapp = models.CharField(
        max_length=30,
        blank=True,
        help_text="Country code first, digits only, no plus sign. Example: 2348012345678. Leave empty to hide the WhatsApp link.",
    )
    email = models.EmailField(blank=True, help_text="Leave empty to hide the email link.")
    announcement = models.CharField(max_length=200, default="Same-day delivery in selected zones")
    free_delivery_threshold = models.PositiveIntegerField(
        default=50000, help_text="Naira. Orders of this amount or more get free delivery. Use 0 to turn it off."
    )
    same_day_cutoff = models.CharField(max_length=5, default="12:00", help_text="Orders confirmed before this time can go out the same day.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Shop settings"
        verbose_name_plural = "Shop settings"

    def save(self, *args, **kwargs):
        self.pk = 1  # there is only ever one row
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        shop, _ = cls.objects.get_or_create(pk=1)
        return shop

    def __str__(self):
        return "Shop settings"


class DeliveryZone(models.Model):
    """Where the shop delivers and what the rider costs."""

    label = models.CharField(max_length=120)
    fee = models.PositiveIntegerField(
        null=True, blank=True, help_text="Naira. Leave empty when you quote the price yourself."
    )
    eta = models.CharField(max_length=80, blank=True, help_text="Example: Same day")
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.label


class Product(models.Model):
    TYPE_CHOICES = [
        ("edp", "Eau de parfum"),
        ("edt", "Eau de toilette"),
        ("oil", "Oils and attars"),
        ("set", "Sample sets"),
        ("gift", "Gift sets"),
    ]

    slug = models.SlugField(max_length=80, unique=True, help_text="Short name used in the address, for example salt-neroli.")
    brand = models.CharField(max_length=100)
    name = models.CharField(max_length=150)
    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    type_label = models.CharField(max_length=50, help_text="What the customer sees, for example Eau de parfum.")
    size = models.CharField(max_length=40, help_text="Example: 50 ml")
    price = models.PositiveIntegerField(help_text="Naira, whole numbers.")
    image = models.ImageField(upload_to="products/", blank=True)
    alt = models.CharField(max_length=250, help_text="A short description of the photo, for people using screen readers.")
    notes_top = models.CharField(max_length=150)
    notes_heart = models.CharField(max_length=150)
    notes_base = models.CharField(max_length=150)
    summary = models.TextField()
    alcohol = models.BooleanField(default=True, help_text="Alcohol-based perfume needs a road rider in Lagos.")
    label = models.CharField(max_length=80, default="In stock: ships from us")
    supplier = models.CharField(max_length=250, help_text="A short plain statement of who you bought it from.")
    nafdac = models.CharField(max_length=100, blank=True, help_text="NAFDAC registration number. Fill this in before you sell the product.")
    stock = models.PositiveIntegerField(default=0, help_text="How many you have. It goes down when an order is placed.")
    featured = models.PositiveSmallIntegerField(default=99, help_text="Order in the shop: 1 shows first.")
    is_active = models.BooleanField(default=True, help_text="Untick to hide the product without deleting it.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["featured", "name"]

    @property
    def in_stock(self):
        return self.stock > 0

    def __str__(self):
        return f"{self.brand}: {self.name}"


class Cart(models.Model):
    """The bag saved to a customer's account."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cart")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Cart of {self.user}"


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.PositiveSmallIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["cart", "product"], name="one_row_per_product_in_a_cart"),
        ]

    @property
    def line_total(self):
        return self.product.price * self.quantity

    def __str__(self):
        return f"{self.quantity} x {self.product.name}"


def new_order_number():
    """A short, readable number such as SF-20261203-AB12."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0, O, 1 or I, so it is easy to read aloud
    prefix = getattr(settings, "ORDER_NUMBER_PREFIX", "SF")
    stamp = timezone.localdate().strftime("%Y%m%d")
    while True:
        suffix = "".join(secrets.choice(alphabet) for _ in range(4))
        candidate = f"{prefix}-{stamp}-{suffix}"
        if not Order.objects.filter(order_number=candidate).exists():
            return candidate


class Order(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("shipped", "Shipped"),
        ("delivered", "Delivered"),
        ("cancelled", "Cancelled"),
    ]
    # The ways a customer can pay are listed in payments.py.
    PAYMENT_CHOICES = payments.PAYMENT_CHOICES

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders")
    order_number = models.CharField(max_length=24, unique=True, editable=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    payment_method = models.CharField(max_length=30, choices=payments.PAYMENT_CHOICES, default="pay_on_delivery")

    # For bank transfer and OPay: the account the customer says they paid from.
    # Empty for pay on delivery.
    sender_bank = models.CharField(max_length=100, blank=True)
    sender_name = models.CharField(max_length=150, blank=True)
    sender_account = models.CharField(max_length=30, blank=True)
    transfer_reference = models.CharField(max_length=100, blank=True)

    # Delivery details, kept as the customer typed them.
    customer_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30)
    address = models.CharField(max_length=250)
    note = models.CharField(max_length=250, blank=True)
    delivery_zone = models.CharField(max_length=120)
    delivery_eta = models.CharField(max_length=80, blank=True)
    delivery_fee = models.PositiveIntegerField(null=True, blank=True, help_text="Empty means the price is quoted later.")

    # True when the order asks for more than was in stock. The shop must get more first.
    needs_restock = models.BooleanField(default=False)

    # Totals are copied here so a later price change never alters a past order.
    subtotal = models.PositiveIntegerField()
    total = models.PositiveIntegerField(help_text="Subtotal plus delivery fee.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.order_number:
            self.order_number = new_order_number()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.order_number


class OrderItem(models.Model):
    """One product in an order, with its name and price copied at the time of sale."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True)
    product_name = models.CharField(max_length=150)
    brand = models.CharField(max_length=100)
    size = models.CharField(max_length=40)
    unit_price = models.PositiveIntegerField()
    quantity = models.PositiveSmallIntegerField()

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.quantity} x {self.product_name}"


class Address(models.Model):
    """A delivery address a customer has saved to their account."""

    LABEL_CHOICES = [
        ("Home", "Home"),
        ("Office", "Office"),
        ("Other", "Other"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="addresses")
    label = models.CharField(max_length=30, choices=LABEL_CHOICES, default="Home")
    recipient_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30)
    street = models.CharField(max_length=250)
    zone = models.ForeignKey(DeliveryZone, on_delete=models.SET_NULL, null=True, blank=True)
    note = models.CharField(max_length=250, blank=True)
    is_default = models.BooleanField(default=False, help_text="The address used at checkout unless the customer picks another.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_default", "-created_at", "-id"]

    def __str__(self):
        return f"{self.label}: {self.street}"
