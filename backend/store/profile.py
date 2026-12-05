"""The customer's profile: their name, saved addresses and password.

Each function below answers one address under /api/profile/. They are written in plain
Python: read the form, check it, save it, answer with JSON.
"""
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .models import Address, DeliveryZone
from .serializers import address_payload, user_payload
from .views import api_login_required, json_error, read_json, text, whole_number

MAX_ADDRESSES = 10


# --- Small helpers ------------------------------------------------------------

def address_list(user):
    """The customer's saved addresses, the default one first."""
    return [address_payload(address) for address in user.addresses.all()]


def read_address_form(data):
    """Read the address form. Returns the values and the mistakes found in them."""
    values = {
        "label": text(data, "label", 30),
        "recipient_name": text(data, "recipient_name", 150),
        "phone": text(data, "phone", 30),
        "street": text(data, "street", 250),
        "zone_id": whole_number(data.get("zone_id"), 0),
        "note": text(data, "note", 250),
        "is_default": data.get("is_default") is True,
    }
    errors = {}
    if values["label"] not in ("Home", "Office", "Other"):
        errors["label"] = ["Choose Home, Office or Other."]
    if not values["recipient_name"]:
        errors["recipient_name"] = ["Enter the name of the person who will receive the order."]
    if not values["phone"]:
        errors["phone"] = ["Enter a phone number."]
    if not values["street"]:
        errors["street"] = ["Enter the street address."]
    if not DeliveryZone.objects.filter(pk=values["zone_id"]).exists():
        errors["zone_id"] = ["Choose a delivery zone."]
    return values, errors


# --- The profile page ----------------------------------------------------------

@api_login_required
@require_GET
def profile_detail(request):
    """Everything the profile page shows."""
    return JsonResponse(
        {
            "user": user_payload(request.user),
            "addresses": address_list(request.user),
        }
    )


@api_login_required
@require_http_methods(["PATCH", "POST"])
def profile_update(request):
    """Change the name on the account."""
    data = read_json(request)
    if data is None:
        return json_error("Send the form as JSON.")

    name = text(data, "name", 150)
    if not name:
        return json_error("Please fix the errors below.", 400, {"name": ["Please enter your name."]})

    first_name, _, last_name = name.partition(" ")
    request.user.first_name = first_name
    request.user.last_name = last_name
    request.user.save(update_fields=["first_name", "last_name"])
    return JsonResponse({"user": user_payload(request.user)})


@api_login_required
@require_POST
def password_change(request):
    """Change the password. The customer must type the password they use now."""
    data = read_json(request)
    if data is None:
        return json_error("Send the form as JSON.")

    current = data.get("current_password", "")
    new = data.get("new_password", "")
    confirm = data.get("confirm_password", "")
    if not isinstance(current, str) or not isinstance(new, str) or not isinstance(confirm, str):
        return json_error("Send the passwords as text.")

    if not request.user.check_password(current):
        return json_error(
            "Your current password is not correct.",
            400,
            {"current_password": ["Your current password is not correct."]},
        )
    if new != confirm:
        return json_error(
            "The two new passwords do not match.",
            400,
            {"confirm_password": ["The two new passwords do not match."]},
        )
    try:
        validate_password(new, request.user)
    except ValidationError as exc:
        return json_error("Please fix the errors below.", 400, {"new_password": exc.messages})

    request.user.set_password(new)
    request.user.save()
    update_session_auth_hash(request, request.user)  # keeps the customer signed in
    return JsonResponse({"ok": True})


# --- Saved addresses -----------------------------------------------------------

@api_login_required
@require_POST
def address_add(request):
    """Save a new delivery address."""
    data = read_json(request)
    if data is None:
        return json_error("Send the form as JSON.")
    values, errors = read_address_form(data)
    if errors:
        return json_error("Please fix the errors below.", 400, errors)
    with transaction.atomic():
        # Serialize address changes for this customer so concurrent requests cannot exceed
        # the limit or leave more than one address marked as the default.
        request.user.__class__.objects.select_for_update().get(pk=request.user.pk)
        if request.user.addresses.count() >= MAX_ADDRESSES:
            return json_error(f"You can save up to {MAX_ADDRESSES} addresses. Delete one first.")

        # The first address a customer saves is the one used at checkout.
        if not request.user.addresses.exists():
            values["is_default"] = True
        if values["is_default"]:
            request.user.addresses.update(is_default=False)

        Address.objects.create(
            user=request.user,
            label=values["label"],
            recipient_name=values["recipient_name"],
            phone=values["phone"],
            street=values["street"],
            zone=DeliveryZone.objects.get(pk=values["zone_id"]),
            note=values["note"],
            is_default=values["is_default"],
        )
    return JsonResponse({"addresses": address_list(request.user)}, status=201)


@api_login_required
@require_http_methods(["PATCH", "POST"])
def address_edit(request, address_id):
    """Change a saved address."""
    address = request.user.addresses.filter(pk=address_id).first()
    if address is None:
        return json_error("Address not found.", 404)
    data = read_json(request)
    if data is None:
        return json_error("Send the form as JSON.")
    values, errors = read_address_form(data)
    if errors:
        return json_error("Please fix the errors below.", 400, errors)

    address.label = values["label"]
    address.recipient_name = values["recipient_name"]
    address.phone = values["phone"]
    address.street = values["street"]
    address.zone = DeliveryZone.objects.get(pk=values["zone_id"])
    address.note = values["note"]
    address.save()
    return JsonResponse({"addresses": address_list(request.user)})


@api_login_required
@require_POST
def address_default(request, address_id):
    """Make this the address used at checkout."""
    with transaction.atomic():
        request.user.__class__.objects.select_for_update().get(pk=request.user.pk)
        address = request.user.addresses.filter(pk=address_id).first()
        if address is None:
            return json_error("Address not found.", 404)
        request.user.addresses.update(is_default=False)
        address.is_default = True
        address.save(update_fields=["is_default"])
    return JsonResponse({"addresses": address_list(request.user)})


@api_login_required
@require_http_methods(["DELETE"])
def address_delete(request, address_id):
    """Delete a saved address."""
    with transaction.atomic():
        request.user.__class__.objects.select_for_update().get(pk=request.user.pk)
        address = request.user.addresses.filter(pk=address_id).first()
        if address is None:
            return json_error("Address not found.", 404)
        was_default = address.is_default
        address.delete()
        if was_default:
            request.user.addresses.update(is_default=False)
            newest = request.user.addresses.first()  # the list is ordered newest first
            if newest is not None:
                newest.is_default = True
                newest.save(update_fields=["is_default"])
    return JsonResponse({"addresses": address_list(request.user)})
