"""Cart and checkout rules. The views call these, so the rules live in one place."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, F, When

from .models import Cart, Order, OrderItem, Product, ShopSettings
from .payments import TRANSFER_METHODS

# Customers can order as many as they like. This number only keeps the database safe.
MAX_ITEM_QUANTITY = 9999


def get_cart(user):
    cart, _ = Cart.objects.get_or_create(user=user)
    return cart


def add_to_cart(cart, product, quantity=1):
    """Put a product in the cart. The stock on hand does not limit how many."""
    item, created = cart.items.get_or_create(product=product, defaults={"quantity": min(quantity, MAX_ITEM_QUANTITY)})
    if not created:
        # Let the database add to the number it already holds, in one statement. Reading the
        # number first and writing back the sum loses an add that arrives in between (two
        # tabs, or a double click), and the cart then shows fewer than were added.
        cart.items.filter(pk=item.pk).update(
            quantity=Case(
                When(quantity__gte=MAX_ITEM_QUANTITY - quantity, then=MAX_ITEM_QUANTITY),
                default=F("quantity") + quantity,
            )
        )
        item.refresh_from_db(fields=["quantity"])
    return item


def set_quantity(cart, product, quantity):
    """Change how many of a product are in the cart. Zero removes it."""
    item = cart.items.filter(product=product).first()
    if item is None:
        return
    if quantity < 1:
        item.delete()
        return
    item.quantity = min(quantity, MAX_ITEM_QUANTITY)
    item.save(update_fields=["quantity"])


def merge_items(cart, items):
    """Add a visitor's saved bag to their account cart after they sign in.

    Unknown products and odd quantities are skipped.
    """
    if not isinstance(items, list):
        return
    entries = [entry for entry in items[:50] if isinstance(entry, dict)]
    slugs = [entry.get("slug") for entry in entries if isinstance(entry.get("slug"), str)]
    products = {product.slug: product for product in Product.objects.filter(is_active=True, slug__in=slugs)}

    for entry in entries:
        slug = entry.get("slug")
        if not isinstance(slug, str):
            continue  # only text can be looked up
        product = products.get(slug)
        if product is None:
            continue
        try:
            quantity = int(entry.get("quantity", 1))
        except (TypeError, ValueError, OverflowError):
            continue  # OverflowError: a number too large to be a float, such as 1e999
        if quantity >= 1:
            add_to_cart(cart, product, quantity)


def delivery_fee(zone, subtotal):
    """Free over the shop's threshold; otherwise the zone fee (None means quoted)."""
    shop = ShopSettings.load()
    if shop.free_delivery_threshold and subtotal >= shop.free_delivery_threshold:
        return 0
    return zone.fee


@transaction.atomic
def create_order(user, cart, *, name, phone, address, note, zone, payment_method,
                 sender_bank="", sender_name="", sender_account="", transfer_reference=""):
    """Turn the cart into an order, reduce stock and empty the cart.

    Everything happens in one transaction: either the whole order is saved or
    nothing is, so stock and orders can never disagree.
    """
    cart_items = list(cart.items.select_related("product"))
    if not cart_items:
        raise ValidationError("Your cart is empty.")

    lines = []
    subtotal = 0
    needs_restock = False
    for item in cart_items:
        product = Product.objects.get(pk=item.product_id)  # a fresh copy inside the transaction
        if not product.is_active:
            raise ValidationError(f"{product.name} is no longer available.")
        # A customer may order more than is on the shelf. The order goes through and the
        # shop is told to get more before delivering.
        if product.stock < item.quantity:
            needs_restock = True
        subtotal += product.price * item.quantity
        lines.append((product, item.quantity))

    # Bank details are only kept for a transfer, never for pay on delivery.
    if payment_method not in TRANSFER_METHODS:
        sender_bank = ""
        sender_name = ""
        sender_account = ""
        transfer_reference = ""

    fee = delivery_fee(zone, subtotal)
    order = Order.objects.create(
        user=user,
        payment_method=payment_method,
        sender_bank=sender_bank,
        sender_name=sender_name,
        sender_account=sender_account,
        transfer_reference=transfer_reference,
        customer_name=name,
        phone=phone,
        address=address,
        note=note,
        delivery_zone=zone.label,
        delivery_eta=zone.eta,
        delivery_fee=fee,
        subtotal=subtotal,
        total=subtotal + (fee or 0),
        needs_restock=needs_restock,
    )
    for product, quantity in lines:
        OrderItem.objects.create(
            order=order,
            product=product,
            product_name=product.name,
            brand=product.brand,
            size=product.size,
            unit_price=product.price,
            quantity=quantity,
        )
        product.stock = max(0, product.stock - quantity)  # never below zero
        product.save(update_fields=["stock"])

    cart.items.all().delete()
    return order
