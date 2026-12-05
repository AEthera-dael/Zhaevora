"""Turn database rows into the JSON the page reads."""
from django.templatetags.static import static

from .models import DeliveryZone, ShopSettings
from .payments import payment_payload, transfer_details


def product_payload(product):
    return {
        "slug": product.slug,
        "brand": product.brand,
        "name": product.name,
        "type": product.type,
        "type_label": product.type_label,
        "size": product.size,
        "price": product.price,
        "image_url": product.image.url if product.image else static("assets/placeholder.jpg"),
        "alt": product.alt,
        "notes": {"top": product.notes_top, "heart": product.notes_heart, "base": product.notes_base},
        "summary": product.summary,
        "alcohol": product.alcohol,
        "label": product.label,
        "supplier": product.supplier,
        "nafdac": product.nafdac,
        "in_stock": product.in_stock,
        "stock": product.stock,
    }


def user_payload(user):
    return {
        "name": user.get_full_name() or user.email.split("@")[0],
        "email": user.email,
        "phone": user.phone,
    }


def cart_payload(cart):
    items = []
    subtotal = 0
    count = 0
    for item in cart.items.select_related("product"):
        product = item.product
        line_total = product.price * item.quantity
        subtotal += line_total
        count += item.quantity
        items.append(
            {
                "slug": product.slug,
                "name": product.name,
                "brand": product.brand,
                "size": product.size,
                "price": product.price,
                "image_url": product.image.url if product.image else static("assets/placeholder.jpg"),
                "quantity": item.quantity,
                "line_total": line_total,
                "in_stock": product.in_stock,
            }
        )
    return {"items": items, "count": count, "subtotal": subtotal}


def order_payload(order):
    return {
        "order_number": order.order_number,
        "status": order.status,
        "status_label": order.get_status_display(),
        "payment_method": order.payment_method,
        "payment_method_label": order.get_payment_method_display(),
        "payment": {
            # The account the customer says they paid from (empty for pay on delivery).
            "sender": {
                "bank": order.sender_bank,
                "name": order.sender_name,
                "account": order.sender_account,
                "reference": order.transfer_reference,
            },
            # The account to pay, and the steps. None for pay on delivery.
            "transfer": transfer_details(order.payment_method),
        },
        "created_at": order.created_at.isoformat(),
        "customer": {
            "name": order.customer_name,
            "phone": order.phone,
            "address": order.address,
            "note": order.note,
        },
        "delivery": {
            "zone": order.delivery_zone,
            "eta": order.delivery_eta,
            "fee": order.delivery_fee,
        },
        "subtotal": order.subtotal,
        "total": order.total,
        "needs_restock": order.needs_restock,
        "items": [
            {
                "name": item.product_name,
                "brand": item.brand,
                "size": item.size,
                "unit_price": item.unit_price,
                "quantity": item.quantity,
                "line_total": item.line_total,
            }
            for item in order.items.all()
        ],
    }


def address_payload(address):
    return {
        "id": address.id,
        "label": address.label,
        "recipient_name": address.recipient_name,
        "phone": address.phone,
        "street": address.street,
        "zone_id": address.zone_id,
        "zone": address.zone.label if address.zone else "",
        "note": address.note,
        "is_default": address.is_default,
    }


def config_payload():
    shop = ShopSettings.load()
    return {
        "name": shop.name,
        "tagline": shop.tagline,
        "city": shop.city,
        "whatsapp": shop.whatsapp,
        "email": shop.email,
        "announcement": shop.announcement,
        "free_delivery_threshold": shop.free_delivery_threshold,
        "same_day_cutoff": shop.same_day_cutoff,
        "payments": payment_payload(),
        "zones": [
            {"id": zone.id, "label": zone.label, "fee": zone.fee, "eta": zone.eta}
            for zone in DeliveryZone.objects.all()
        ],
    }
