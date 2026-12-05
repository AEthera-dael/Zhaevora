"""The JSON API, and the page that loads the shop."""
import json
from functools import wraps

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import render
from django.views.csrf import csrf_failure as default_csrf_failure
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .assets import asset_urls, serve_asset
from .models import DeliveryZone, Order, Product, User
from .payments import check_sender_details
from .serializers import cart_payload, config_payload, order_payload, product_payload, user_payload
from .services import add_to_cart, create_order, get_cart, merge_items, set_quantity


# --- Small helpers ------------------------------------------------------------

def json_error(message, status=400, errors=None):
    payload = {"error": message}
    if errors:
        payload["errors"] = errors
    return JsonResponse(payload, status=status)


def read_json(request):
    """Return the request body as a dictionary, or None if it is not a JSON object."""
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode("utf-8"))
        # Text that cannot be stored or sent back, such as a lone surrogate written "\ud800",
        # would fail later with a 500. Refuse the whole body here instead.
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except (ValueError, UnicodeDecodeError, UnicodeEncodeError, RecursionError):
        # RecursionError: a body nested thousands of levels deep.
        return None
    return data if isinstance(data, dict) else None


def text(data, key, max_length=250):
    """Read a text field: trimmed, and cut to the length the database accepts."""
    value = data.get(key, "")
    if not isinstance(value, str):
        return ""
    return value.strip()[:max_length]


def whole_number(value, default=0):
    if isinstance(value, bool):
        return default
    if isinstance(value, float) and not value.is_integer():
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: a number too large to be a float, such as 1e999, arrives as infinity.
        return default


def api_login_required(view):
    """Send a 401 in JSON when a visitor is not signed in."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return json_error("Please sign in to continue.", 401)
        return view(request, *args, **kwargs)

    return wrapper


def active_product(slug):
    return Product.objects.filter(is_active=True, slug=slug).first()


# --- The page -----------------------------------------------------------------

@require_GET
@ensure_csrf_cookie
def index(request):
    """Serve the landing page. The cookie set here lets the page send secure forms."""
    return render(request, "index.html", {"asset_urls": asset_urls()})


@require_GET
@ensure_csrf_cookie
def shop(request):
    """Serve the shop page, where customers browse the range and add to their cart."""
    return render(request, "shop.html", {"asset_urls": asset_urls()})


@require_GET
def config_view(request):
    """Shop name, contact details, delivery zones and fees."""
    return JsonResponse(config_payload())


# --- Products -----------------------------------------------------------------

@require_GET
def product_list(request):
    """The range, with optional filters.

    ?type=oil  &q=oud  &brand=Kola+Grove&brand=Eko+Noir  &min_price=10000&max_price=30000
    &in_stock=1  &sort=featured|price_asc|price_desc|name  &limit=24&offset=0

    The reply holds the products asked for and "total", the number that match the filters.
    """
    products = Product.objects.filter(is_active=True)

    category = request.GET.get("type", "all")
    if category in dict(Product.TYPE_CHOICES):
        products = products.filter(type=category)

    brands = []
    for value in request.GET.getlist("brand"):
        brands.extend(part.strip() for part in value.split(",") if part.strip())
    if brands:
        products = products.filter(brand__in=brands)

    query = request.GET.get("q", "").strip()
    if query:
        products = products.filter(
            Q(name__icontains=query)
            | Q(brand__icontains=query)
            | Q(summary__icontains=query)
            | Q(notes_top__icontains=query)
            | Q(notes_heart__icontains=query)
            | Q(notes_base__icontains=query)
        )

    min_price = whole_number(request.GET.get("min_price"), 0)
    if min_price > 0:
        products = products.filter(price__gte=min_price)
    max_price = whole_number(request.GET.get("max_price"), 0)
    if max_price > 0:
        products = products.filter(price__lte=max_price)

    if request.GET.get("in_stock") in ("1", "true", "yes"):
        products = products.filter(stock__gt=0)

    sort = request.GET.get("sort", "featured")
    if sort == "price_asc":
        products = products.order_by("price", "name")
    elif sort == "price_desc":
        products = products.order_by("-price", "name")
    elif sort == "name":
        products = products.order_by("name")
    else:
        products = products.order_by("featured", "name")

    total = products.count()
    offset = max(whole_number(request.GET.get("offset"), 0), 0)
    limit = whole_number(request.GET.get("limit"), 0)
    if 0 < limit <= 200:
        products = products[offset:offset + limit]
    elif offset:
        products = products[offset:]

    return JsonResponse({
        "products": [product_payload(product) for product in products],
        "total": total,
    })


@require_GET
def brand_list(request):
    """The whole range in brief: how many products there are, and how many each brand and type has."""
    active = Product.objects.filter(is_active=True)
    brands = active.values("brand").annotate(count=Count("id")).order_by("brand")
    counts = {row["type"]: row["count"] for row in active.values("type").annotate(count=Count("id"))}
    return JsonResponse({
        "total": active.count(),
        "brands": [{"name": row["brand"], "count": row["count"]} for row in brands],
        "types": [{"code": code, "label": label, "count": counts.get(code, 0)} for code, label in Product.TYPE_CHOICES],
    })


@require_GET
def product_detail(request, slug):
    product = active_product(slug)
    if product is None:
        return json_error("That product is not available.", 404)
    return JsonResponse({"product": product_payload(product)})


# --- Accounts -----------------------------------------------------------------

@require_POST
def register(request):
    """Create an account, sign the customer in and bring over their saved bag."""
    data = read_json(request)
    if data is None:
        return json_error("Send the form as JSON.")

    name = text(data, "name", 150)
    email = text(data, "email", 254).lower()
    phone = text(data, "phone", 30)
    password = data.get("password", "")
    first_name, _, last_name = name.partition(" ")
    errors = {}

    if not name:
        errors["name"] = ["Please enter your name."]
    try:
        validate_email(email)
    except ValidationError:
        errors["email"] = ["Enter a valid email address."]
    if "email" not in errors and User.objects.filter(email=email).exists():
        errors["email"] = ["An account with this email already exists. Try signing in."]
    if not isinstance(password, str) or not password:
        errors["password"] = ["Choose a password."]
    else:
        try:
            validate_password(password, User(email=email, first_name=first_name, last_name=last_name))
        except ValidationError as exc:
            errors["password"] = exc.messages
    if errors:
        return json_error("Please fix the errors below.", 400, errors)

    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                phone=phone,
            )
    except IntegrityError:  # two people chose the same email at the same moment
        return json_error("Please fix the errors below.", 400, {"email": ["An account with this email already exists."]})

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    cart = get_cart(user)
    merge_items(cart, data.get("items"))
    return JsonResponse({"user": user_payload(user), "cart": cart_payload(cart)}, status=201)


def login_problem(email):
    """Say why a sign-in failed.

    A single "email or password is incorrect" message blames the password even when the
    real problem is that there is no account yet, so each case gets its own sentence.
    """
    account = User.objects.filter(email=email).first()
    if account is None:
        return "We could not find an account with this email. Choose Create account to make one."
    if not account.is_active:
        return "This account is not active. Please contact the shop."
    return "The password is not correct. Please try again."


@require_POST
def login_view(request):
    data = read_json(request)
    if data is None:
        return json_error("Send the form as JSON.")

    email = text(data, "email", 254).lower()
    password = data.get("password", "")
    user = authenticate(request, username=email, password=password if isinstance(password, str) else "")
    if user is None:
        return json_error(login_problem(email), 401)

    login(request, user)
    cart = get_cart(user)
    merge_items(cart, data.get("items"))
    return JsonResponse({"user": user_payload(user), "cart": cart_payload(cart)})


@require_POST
def logout_view(request):
    logout(request)
    return JsonResponse({"ok": True})


@require_GET
def me(request):
    """Who is signed in, and what is in their cart."""
    if not request.user.is_authenticated:
        return JsonResponse({"user": None, "cart": None})
    return JsonResponse({"user": user_payload(request.user), "cart": cart_payload(get_cart(request.user))})


# --- Cart ---------------------------------------------------------------------

@api_login_required
@require_GET
def cart_detail(request):
    return JsonResponse({"cart": cart_payload(get_cart(request.user))})


@api_login_required
@require_POST
def cart_add(request):
    data = read_json(request)
    if data is None:
        return json_error("Send the form as JSON.")

    product = active_product(text(data, "slug", 80))
    if product is None:
        return json_error("That product is not available.", 404)

    quantity = whole_number(data.get("quantity", 1), 0)
    if quantity < 1:
        return json_error("Quantity must be one or more.")

    cart = get_cart(request.user)
    add_to_cart(cart, product, quantity)
    return JsonResponse({"cart": cart_payload(cart)})


@api_login_required
@require_http_methods(["PATCH", "DELETE"])
def cart_item(request, slug):
    """Change the quantity of one product, or remove it. Quantity 0 removes it."""
    cart = get_cart(request.user)
    item = cart.items.select_related("product").filter(product__slug=slug).first()
    if item is None:
        return json_error("That product is not in your cart.", 404)
    product = item.product

    if request.method == "DELETE":
        set_quantity(cart, product, 0)
    else:
        data = read_json(request)
        if data is None:
            return json_error("Send the form as JSON.")
        # A missing or unreadable number must not be taken for zero, which would remove the
        # product from the cart. Zero itself still removes it.
        quantity = whole_number(data.get("quantity"), None)
        if quantity is None or quantity < 0:
            return json_error("Enter a quantity of zero or more.", 400, {"quantity": ["Enter a quantity of zero or more."]})
        set_quantity(cart, product, quantity)
    return JsonResponse({"cart": cart_payload(cart)})


@api_login_required
@require_POST
def cart_merge(request):
    """Add a saved guest bag to the account cart."""
    data = read_json(request)
    if data is None:
        return json_error("Send the items as JSON.")
    cart = get_cart(request.user)
    merge_items(cart, data.get("items"))
    return JsonResponse({"cart": cart_payload(cart)})


# --- Orders -------------------------------------------------------------------

@api_login_required
@require_GET
def order_list(request):
    orders = Order.objects.filter(user=request.user).prefetch_related("items")[:50]
    return JsonResponse({"orders": [order_payload(order) for order in orders]})


@api_login_required
@require_POST
def order_create(request):
    """Place an order from the cart."""
    data = read_json(request)
    if data is None:
        return json_error("Send the form as JSON.")

    name = text(data, "name", 150)
    phone = text(data, "phone", 30)
    address = text(data, "address", 250)
    note = text(data, "note", 250)
    zone = DeliveryZone.objects.filter(pk=whole_number(data.get("zone_id"), 0)).first()
    payment_method = data.get("payment_method", "pay_on_delivery")

    # Bank transfer and OPay: the account the customer says they paid from.
    sender_bank = text(data, "sender_bank", 100)
    sender_name = text(data, "sender_name", 150)
    sender_account = text(data, "sender_account", 30)
    transfer_reference = text(data, "transfer_reference", 100)

    errors = {}
    if not name:
        errors["name"] = ["Please enter your name."]
    if not phone:
        errors["phone"] = ["Please enter a phone number."]
    if not address:
        errors["address"] = ["Please enter your delivery address."]
    if zone is None:
        errors["zone"] = ["Choose a delivery zone."]
    # A list or a number is not a way to pay; checking it against the choices needs text.
    if not isinstance(payment_method, str) or payment_method not in dict(Order.PAYMENT_CHOICES):
        errors["payment_method"] = ["Choose a payment method."]
    # payments.py checks the bank details, and returns the mistakes it finds.
    errors.update(check_sender_details(payment_method, sender_bank, sender_name, sender_account))
    if errors:
        return json_error("Please fix the errors below.", 400, errors)

    try:
        order = create_order(
            request.user,
            get_cart(request.user),
            name=name,
            phone=phone,
            address=address,
            note=note,
            zone=zone,
            payment_method=payment_method,
            sender_bank=sender_bank,
            sender_name=sender_name,
            sender_account=sender_account,
            transfer_reference=transfer_reference,
        )
    except ValidationError as exc:
        return json_error(" ".join(exc.messages))
    return JsonResponse({"order": order_payload(order)}, status=201)


@api_login_required
@require_GET
def order_detail(request, order_number):
    order = Order.objects.filter(user=request.user, order_number=order_number).prefetch_related("items").first()
    if order is None:
        return json_error("Order not found.", 404)
    return JsonResponse({"order": order_payload(order)})


# --- Security -----------------------------------------------------------------

def csrf_failure(request, reason=""):
    """Answer failed security checks with JSON on the API, and the normal page elsewhere."""
    if request.path.startswith("/api/"):
        return json_error("Security check failed. Reload the page and try again.", 403)
    return default_csrf_failure(request, reason)
