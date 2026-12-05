"""Tests for the API. Run them with: python manage.py test"""
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.sessions.backends.db import SessionStore
from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from . import payments
from .models import Address, DeliveryZone, Order, Product, ShopSettings, User

PASSWORD = "Str0ngPassphrase!"
REGISTRATION = {"name": "Adebayo Okafor", "email": "adebayo@example.com", "phone": "08012345678", "password": PASSWORD}


def post(client, url, data=None, **extra):
    return client.post(url, data=json.dumps(data or {}), content_type="application/json", **extra)


def make_product(slug="salt-neroli", **changes):
    fields = {
        "slug": slug,
        "brand": "Lagoon Atelier",
        "name": "Salt & Neroli",
        "type": "edp",
        "type_label": "Eau de parfum",
        "size": "50 ml",
        "price": 28000,
        "alt": "A glass bottle",
        "notes_top": "Neroli",
        "notes_heart": "Sea salt",
        "notes_base": "White musk",
        "summary": "Bright and clean.",
        "alcohol": True,
        "label": "In stock: ships from us",
        "supplier": "Bought from the brand.",
        "nafdac": "",
        "stock": 5,
        "featured": 1,
    }
    fields.update(changes)
    return Product.objects.create(**fields)


def make_zone(label="Lagos Island", fee=4500):
    return DeliveryZone.objects.create(label=label, fee=fee, eta="Same day", sort_order=1)


class PageTests(TestCase):
    """Two separate pages: the landing page at / and the shop at /shop/."""

    def test_home_page_loads(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Zhaevora")

    def test_the_landing_page_is_not_the_shop(self):
        response = self.client.get("/")
        self.assertContains(response, 'data-page="landing"')
        self.assertContains(response, 'href="/shop/"')
        for shop_only in ('id="shopGrid"', 'id="searchInput"', 'id="categoryPills"', 'id="sortSelect"'):
            self.assertNotContains(response, shop_only)

    def test_the_shop_page_lists_the_products_and_not_the_landing(self):
        response = self.client.get("/shop/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-page="shop"')
        self.assertContains(response, 'id="shopGrid"')
        self.assertContains(response, 'id="categoryPills"')
        self.assertContains(response, 'id="brandFilters"')
        self.assertContains(response, 'id="searchInput"')
        for landing_only in ('id="brandGrid"', 'id="guidesGrid"', 'id="requestForm"', 'id="partnerBtn"'):
            self.assertNotContains(response, landing_only)

    def test_both_pages_carry_the_cart_and_the_account(self):
        for url in ("/", "/shop/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                for element_id in ("bagBtn", "bagDrawer", "accountModal", "authModal", "checkoutModal", "toast"):
                    self.assertContains(response, f'id="{element_id}"')

    def test_the_shop_page_is_only_reachable_at_its_own_address(self):
        self.assertEqual(self.client.get("/shop").status_code, 301)
        self.assertEqual(self.client.get("/shop/index.html").status_code, 404)


class ProductTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.oil = make_product(slug="oud-oil", name="Oud Oil No. 7", type="oil", price=18000, featured=2, notes_base="Sandalwood")
        cls.edp = make_product()

    def test_list_shows_active_products(self):
        make_product(slug="hidden", is_active=False)
        data = self.client.get("/api/products/").json()
        self.assertEqual({p["slug"] for p in data["products"]}, {"oud-oil", "salt-neroli"})
        self.assertTrue(data["products"][0]["in_stock"])

    def test_filter_search_and_sort(self):
        self.assertEqual(len(self.client.get("/api/products/?type=oil").json()["products"]), 1)
        self.assertEqual(len(self.client.get("/api/products/?q=sandalwood").json()["products"]), 1)
        self.assertEqual(len(self.client.get("/api/products/?q=zzzz").json()["products"]), 0)
        cheapest = self.client.get("/api/products/?sort=price_asc").json()["products"][0]
        self.assertEqual(cheapest["slug"], "oud-oil")
        dearest = self.client.get("/api/products/?sort=price_desc").json()["products"][0]
        self.assertEqual(dearest["slug"], "salt-neroli")

    def test_filter_by_brand_price_and_stock(self):
        make_product(slug="cola", name="Cola", brand="Kola Grove", price=12000, stock=0)
        slugs = lambda query: {p["slug"] for p in self.client.get("/api/products/" + query).json()["products"]}
        self.assertEqual(slugs("?brand=Kola+Grove"), {"cola"})
        self.assertEqual(slugs("?brand=Kola+Grove&brand=Lagoon+Atelier"), {"cola", "oud-oil", "salt-neroli"})
        self.assertEqual(slugs("?brand=Kola+Grove,Lagoon+Atelier&brand=cola"), {"cola", "oud-oil", "salt-neroli"})
        self.assertEqual(slugs("?brand=Nobody"), set())
        self.assertEqual(slugs("?min_price=20000"), {"salt-neroli"})
        self.assertEqual(slugs("?max_price=20000"), {"oud-oil", "cola"})
        self.assertEqual(slugs("?min_price=12000&max_price=18000"), {"oud-oil", "cola"})
        self.assertEqual(slugs("?min_price=abc&max_price=-5"), {"oud-oil", "salt-neroli", "cola"})
        self.assertEqual(slugs("?in_stock=1"), {"oud-oil", "salt-neroli"})
        self.assertEqual(slugs("?in_stock=nonsense"), {"oud-oil", "salt-neroli", "cola"})
        self.assertEqual(slugs("?type=oil&brand=Lagoon+Atelier&max_price=20000"), {"oud-oil"})

    def test_sort_by_name(self):
        make_product(slug="cola", name="Cola")
        order = [p["slug"] for p in self.client.get("/api/products/?sort=name").json()["products"]]
        self.assertEqual(order, ["cola", "oud-oil", "salt-neroli"])

    def test_limit_offset_and_total(self):
        data = self.client.get("/api/products/?limit=1").json()
        self.assertEqual(len(data["products"]), 1)
        self.assertEqual(data["total"], 2)
        first = self.client.get("/api/products/?limit=1&offset=0").json()["products"][0]["slug"]
        second = self.client.get("/api/products/?limit=1&offset=1").json()["products"][0]["slug"]
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.client.get("/api/products/?limit=1&offset=9").json()["products"]), 0)
        # A limit that is not a sensible number is ignored, and so is a negative offset.
        self.assertEqual(len(self.client.get("/api/products/?limit=99999").json()["products"]), 2)
        self.assertEqual(len(self.client.get("/api/products/?limit=abc&offset=-3").json()["products"]), 2)
        self.assertEqual(len(self.client.get("/api/products/?offset=1").json()["products"]), 1)

    def test_the_range_in_brief(self):
        make_product(slug="cola", brand="Kola Grove", type="oil", stock=0)
        data = self.client.get("/api/brands/").json()
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["brands"], [{"name": "Kola Grove", "count": 1}, {"name": "Lagoon Atelier", "count": 2}])
        self.assertEqual({t["code"]: t["count"] for t in data["types"]}, {"edp": 1, "edt": 0, "oil": 2, "set": 0, "gift": 0})
        self.assertEqual({t["label"] for t in data["types"] if t["count"]}, {"Eau de parfum", "Oils and attars"})

    def test_detail_and_missing_product(self):
        data = self.client.get("/api/products/salt-neroli/").json()["product"]
        self.assertEqual(data["notes"]["top"], "Neroli")
        self.assertEqual(self.client.get("/api/products/nope/").status_code, 404)
        self.assertEqual(self.client.get("/api/products/hidden/").status_code, 404)


class AccountTests(TestCase):
    def test_register_signs_the_customer_in(self):
        response = post(self.client, "/api/auth/register/", REGISTRATION)
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["user"]["email"], "adebayo@example.com")
        self.assertEqual(body["user"]["name"], "Adebayo Okafor")
        self.assertEqual(self.client.get("/api/auth/me/").json()["user"]["email"], "adebayo@example.com")
        user = User.objects.get(email="adebayo@example.com")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertNotEqual(user.password, PASSWORD)  # stored hashed, never as plain text

    def test_register_email_is_case_insensitive(self):
        post(self.client, "/api/auth/register/", REGISTRATION)
        response = post(self.client, "/api/auth/register/", {**REGISTRATION, "email": "Adebayo@Example.com"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json()["errors"])

    def test_register_rejects_bad_input(self):
        for changes, field in [
            ({"name": ""}, "name"),
            ({"email": "not-an-email"}, "email"),
            ({"password": "short"}, "password"),
            ({"password": "12345678"}, "password"),
        ]:
            with self.subTest(field=field, changes=changes):
                response = post(self.client, "/api/auth/register/", {**REGISTRATION, **changes})
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json()["errors"])
        self.assertEqual(User.objects.count(), 0)

    def test_login_and_logout(self):
        post(self.client, "/api/auth/register/", REGISTRATION)
        post(self.client, "/api/auth/logout/")
        self.assertIsNone(self.client.get("/api/auth/me/").json()["user"])

        response = post(self.client, "/api/auth/login/", {"email": "ADEBAYO@example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["email"], "adebayo@example.com")

        self.assertEqual(post(self.client, "/api/auth/logout/").status_code, 200)
        self.assertIsNone(self.client.get("/api/auth/me/").json()["user"])

    def test_login_with_wrong_password_fails(self):
        post(self.client, "/api/auth/register/", REGISTRATION)
        post(self.client, "/api/auth/logout/")
        response = post(self.client, "/api/auth/login/", {"email": "adebayo@example.com", "password": "wrong-password"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "The password is not correct. Please try again.")
        self.assertIsNone(self.client.get("/api/auth/me/").json()["user"])

    def test_login_with_an_email_that_has_no_account_says_so(self):
        # The message must not blame the password when there is no account to sign in to.
        response = post(self.client, "/api/auth/login/", {"email": "nobody@example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["error"],
            "We could not find an account with this email. Choose Create account to make one.",
        )

    def test_login_to_a_disabled_account_says_so(self):
        post(self.client, "/api/auth/register/", REGISTRATION)
        post(self.client, "/api/auth/logout/")
        User.objects.filter(email="adebayo@example.com").update(is_active=False)
        response = post(self.client, "/api/auth/login/", {"email": "adebayo@example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "This account is not active. Please contact the shop.")

    def test_register_with_an_odd_guest_bag_still_signs_the_customer_in(self):
        # A number too large to count must be skipped. Crashing here would leave an account
        # that nobody is signed in to, and the next attempt would say the email already exists.
        make_product()
        body = (
            '{"name": "Adebayo Okafor", "email": "adebayo@example.com", "phone": "08012345678",'
            f' "password": "{PASSWORD}", "items": [{{"slug": "salt-neroli", "quantity": 1e999}}]}}'
        )
        response = self.client.post("/api/auth/register/", data=body, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["cart"]["items"], [])
        self.assertEqual(self.client.get("/api/auth/me/").json()["user"]["email"], "adebayo@example.com")


class CartTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.product = make_product(stock=5)

    def sign_in(self):
        post(self.client, "/api/auth/register/", REGISTRATION)

    def test_cart_needs_an_account(self):
        self.assertEqual(self.client.get("/api/cart/").status_code, 401)
        self.assertEqual(post(self.client, "/api/cart/items/", {"slug": "salt-neroli"}).status_code, 401)
        self.assertEqual(self.client.get("/api/orders/").status_code, 401)

    def test_add_change_and_remove(self):
        self.sign_in()
        cart = post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 2}).json()["cart"]
        self.assertEqual(cart["count"], 2)
        self.assertEqual(cart["subtotal"], 56000)
        self.assertEqual(cart["items"][0]["line_total"], 56000)

        cart = self.client.patch(
            "/api/cart/items/salt-neroli/", data=json.dumps({"quantity": 1}), content_type="application/json"
        ).json()["cart"]
        self.assertEqual(cart["count"], 1)

        cart = self.client.delete("/api/cart/items/salt-neroli/").json()["cart"]
        self.assertEqual(cart["items"], [])

    def test_quantity_is_not_limited_by_stock(self):
        self.sign_in()
        cart = post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 99}).json()["cart"]
        self.assertEqual(cart["count"], 99)  # only 5 in stock, but the customer may order 99

        cart = self.client.patch(
            "/api/cart/items/salt-neroli/", data=json.dumps({"quantity": 250}), content_type="application/json"
        ).json()["cart"]
        self.assertEqual(cart["count"], 250)

    def test_the_safety_limit_is_far_above_a_real_order(self):
        self.sign_in()
        cart = post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 100000}).json()["cart"]
        self.assertEqual(cart["count"], 9999)

    def test_the_safety_limit_also_applies_to_an_item_already_in_the_cart(self):
        self.sign_in()
        post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 9990})
        cart = post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 100}).json()["cart"]
        self.assertEqual(cart["count"], 9999)

    def test_adding_to_an_item_already_in_the_cart_is_one_statement(self):
        """The database adds to the number it holds, so adds that arrive together both count."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from .services import add_to_cart, get_cart

        user = User.objects.create_user(email="adebayo@example.com", password=PASSWORD)
        cart = get_cart(user)
        add_to_cart(cart, self.product, 1)
        with CaptureQueriesContext(connection) as queries:
            item = add_to_cart(cart, self.product, 2)
        updates = [query["sql"] for query in queries.captured_queries if query["sql"].upper().startswith("UPDATE")]
        self.assertEqual(len(updates), 1)
        self.assertIn('"quantity" + ', updates[0])  # the sum starts from the stored number
        self.assertEqual(item.quantity, 3)

    def test_a_missing_or_unreadable_quantity_leaves_the_cart_alone(self):
        self.sign_in()
        post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 3})
        for body in ({}, {"quantity": "three"}, {"quantity": None}, {"quantity": -1}):
            with self.subTest(body=body):
                response = self.client.patch(
                    "/api/cart/items/salt-neroli/", data=json.dumps(body), content_type="application/json"
                )
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/api/cart/").json()["cart"]["count"], 3)  # nothing was removed

        cart = self.client.patch(
            "/api/cart/items/salt-neroli/", data=json.dumps({"quantity": 0}), content_type="application/json"
        ).json()["cart"]
        self.assertEqual(cart["items"], [])  # zero still removes it

    def test_a_number_too_large_to_count_is_refused(self):
        self.sign_in()
        response = self.client.post(
            "/api/cart/items/", data='{"slug": "salt-neroli", "quantity": 1e999}', content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/api/cart/").json()["cart"]["count"], 0)

    def test_cart_add_rejects_fractional_and_boolean_quantities(self):
        self.sign_in()
        for quantity in (1.5, True):
            with self.subTest(quantity=quantity):
                response = post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": quantity})
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/api/cart/").json()["cart"]["count"], 0)

    def test_an_odd_guest_bag_is_brought_over_without_crashing(self):
        self.sign_in()
        post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 2})
        post(self.client, "/api/auth/logout/")
        body = (
            '{"email": "adebayo@example.com",'
            f' "password": "{PASSWORD}",'
            ' "items": [{"slug": "salt-neroli", "quantity": 1e999}, {"slug": ["salt-neroli"], "quantity": 1},'
            ' {"slug": "salt-neroli", "quantity": 1}]}'
        )
        response = self.client.post("/api/auth/login/", data=body, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["cart"]["count"], 3)  # only the last entry counts

    def test_a_product_with_no_stock_can_still_be_added(self):
        make_product(slug="gone", stock=0)
        self.sign_in()
        response = post(self.client, "/api/cart/items/", {"slug": "gone"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(post(self.client, "/api/cart/items/", {"slug": "missing"}).status_code, 404)

    def test_a_hidden_product_can_still_be_removed_from_the_cart(self):
        self.sign_in()
        post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 2})
        self.product.is_active = False
        self.product.save(update_fields=["is_active"])

        response = self.client.delete("/api/cart/items/salt-neroli/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["cart"]["items"], [])

    def test_guest_bag_is_brought_over_at_sign_up(self):
        self.sign_in()
        post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 2})
        post(self.client, "/api/auth/logout/")

        items = [{"slug": "salt-neroli", "quantity": 1}, {"slug": "unknown", "quantity": 3}, "rubbish"]
        response = post(self.client, "/api/auth/login/", {"email": "adebayo@example.com", "password": PASSWORD, "items": items})
        self.assertEqual(response.json()["cart"]["count"], 3)  # 2 already there + 1 from the guest bag


class OrderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.product = make_product(stock=5)
        cls.zone = make_zone()

    def set_threshold(self, amount):
        shop = ShopSettings.load()
        shop.free_delivery_threshold = amount
        shop.save()

    def setUp(self):
        self.set_threshold(0)  # the zone fee applies unless a test says otherwise
        post(self.client, "/api/auth/register/", REGISTRATION)
        post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 2})

    def checkout(self, **changes):
        data = {
            "name": "Adebayo Okafor",
            "phone": "08012345678",
            "address": "12 Admiralty Way, Lekki Phase 1",
            "note": "Blue gate",
            "zone_id": self.zone.id,
            "payment_method": "pay_on_delivery",
        }
        data.update(changes)
        return post(self.client, "/api/orders/create/", data)

    def test_checkout_creates_the_order_and_empties_the_cart(self):
        response = self.checkout()
        self.assertEqual(response.status_code, 201)
        order = response.json()["order"]
        self.assertTrue(order["order_number"].startswith("SF-"))
        self.assertEqual(order["status"], "pending")
        self.assertEqual(order["subtotal"], 56000)
        self.assertEqual(order["delivery"]["fee"], 4500)
        self.assertEqual(order["total"], 60500)
        self.assertEqual(order["items"][0]["name"], "Salt & Neroli")
        self.assertEqual(order["items"][0]["quantity"], 2)
        self.assertFalse(order["needs_restock"])

        self.assertEqual(self.client.get("/api/cart/").json()["cart"]["items"], [])
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)  # 5 in stock, 2 sold

    def test_order_keeps_the_price_if_the_product_changes_later(self):
        self.checkout()
        self.product.price = 99000
        self.product.save()
        order = self.client.get("/api/orders/").json()["orders"][0]
        self.assertEqual(order["items"][0]["unit_price"], 28000)
        self.assertEqual(order["total"], 60500)

    def test_free_delivery_over_the_threshold(self):
        self.set_threshold(50000)
        order = self.checkout().json()["order"]
        self.assertEqual(order["delivery"]["fee"], 0)
        self.assertEqual(order["total"], 56000)

    def test_quoted_zone_has_no_fee_yet(self):
        other = make_zone(label="Another city", fee=None)
        order = self.checkout(zone_id=other.id).json()["order"]
        self.assertIsNone(order["delivery"]["fee"])
        self.assertEqual(order["total"], 56000)

    def test_checkout_rejects_missing_details(self):
        for field, value in [("name", ""), ("phone", ""), ("address", ""), ("zone_id", 999), ("payment_method", "crypto")]:
            with self.subTest(field=field):
                response = self.checkout(**{field: value})
                self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.client.get("/api/cart/").json()["cart"]["count"], 2)  # nothing was lost

    def test_an_order_for_more_than_the_stock_is_accepted_and_flagged(self):
        self.product.stock = 1
        self.product.save()
        response = self.checkout()  # the cart holds 2, only 1 is in stock
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["order"]["needs_restock"])
        self.assertEqual(Order.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 0)  # never below zero

    def test_an_order_within_the_stock_is_not_flagged(self):
        order = self.checkout().json()["order"]
        self.assertFalse(order["needs_restock"])
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)

    def test_empty_cart_cannot_be_ordered(self):
        self.client.delete("/api/cart/items/salt-neroli/")
        response = self.checkout()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "Your cart is empty.")

    def test_values_that_are_not_text_or_numbers_are_refused(self):
        for field, value in [
            ("payment_method", []),
            ("payment_method", {}),
            ("zone_id", 1e999),
            ("zone_id", 1.5),
            ("zone_id", True),
        ]:
            with self.subTest(field=field, value=value):
                response = self.checkout(**{field: value})
                self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.client.get("/api/cart/").json()["cart"]["count"], 2)  # nothing was lost

    def test_customers_only_see_their_own_orders(self):
        order_number = self.checkout().json()["order"]["order_number"]
        post(self.client, "/api/auth/logout/")
        post(self.client, "/api/auth/register/", {**REGISTRATION, "email": "someone-else@example.com"})

        self.assertEqual(self.client.get("/api/orders/").json()["orders"], [])
        self.assertEqual(self.client.get(f"/api/orders/{order_number}/").status_code, 404)
        self.assertEqual(self.client.get("/api/orders/SF-20261203-ZZZZ/").status_code, 404)


class RequestBodyTests(TestCase):
    """A body the server cannot read is refused with a message, never with a crash."""

    def register(self, body):
        return self.client.post("/api/auth/register/", data=body, content_type="application/json")

    def test_a_body_nested_far_too_deep_is_refused(self):
        response = self.register("[" * 100000 + "]" * 100000)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "Send the form as JSON.")
        self.assertEqual(User.objects.count(), 0)

    def test_text_that_cannot_be_stored_is_refused(self):
        body = '{"name": "Adebayo \\ud800", "email": "adebayo@example.com", "password": "Str0ngPassphrase!"}'
        response = self.register(body)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "Send the form as JSON.")
        self.assertEqual(User.objects.count(), 0)

    def test_an_emoji_written_as_a_pair_is_kept(self):
        body = '{"name": "Adebayo \\ud83d\\ude00", "email": "adebayo@example.com", "password": "Str0ngPassphrase!"}'
        response = self.register(body)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(User.objects.get().get_full_name(), "Adebayo \U0001f600")


class DatabaseTests(TestCase):
    def test_a_transaction_takes_the_write_lock_when_it_starts(self):
        # Two orders placed at the same moment must not both read the cart first, or the
        # second fails with "database is locked". See DATABASES in settings.py.
        from django.db import connection

        self.assertEqual(connection.settings_dict["OPTIONS"].get("transaction_mode"), "IMMEDIATE")


STANDARD_MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]


class SecurityTests(TestCase):
    """The API is protected against fake requests from other websites."""

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)

    def token(self):
        self.client.get("/")
        return self.client.cookies["csrftoken"].value

    def test_post_without_token_is_rejected(self):
        response = post(self.client, "/api/auth/register/", REGISTRATION)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "Security check failed. Reload the page and try again.")
        self.assertEqual(User.objects.count(), 0)

    def test_post_with_token_is_accepted(self):
        response = post(self.client, "/api/auth/register/", REGISTRATION, headers={"X-CSRFToken": self.token()})
        self.assertEqual(response.status_code, 201)

    @override_settings(DEBUG=True)
    def test_https_origin_on_the_same_host_is_accepted_in_development(self):
        headers = {"X-CSRFToken": self.token(), "Origin": "https://testserver"}
        response = post(self.client, "/api/auth/register/", REGISTRATION, headers=headers)
        self.assertEqual(response.status_code, 201)

    @override_settings(DEBUG=True)
    def test_another_site_is_rejected(self):
        headers = {"X-CSRFToken": self.token(), "Origin": "https://evil.example"}
        response = post(self.client, "/api/auth/register/", REGISTRATION, headers=headers)
        self.assertEqual(response.status_code, 403)

    @override_settings(MIDDLEWARE=STANDARD_MIDDLEWARE)
    def test_online_the_standard_check_is_used(self):
        headers = {"X-CSRFToken": self.token(), "Origin": "https://testserver"}
        response = post(self.client, "/api/auth/register/", REGISTRATION, headers=headers)
        self.assertEqual(response.status_code, 403)  # an https origin on a plain http request


PARTITIONED_MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "store.middleware.PartitionedCookiesMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]

PREVIEW_COOKIES = {
    "SESSION_COOKIE_SECURE": True,
    "SESSION_COOKIE_SAMESITE": "None",
    "CSRF_COOKIE_SECURE": True,
    "CSRF_COOKIE_SAMESITE": "None",
}


class PartitionedCookieTests(TestCase):
    """The preview server can mark its cookies so a framed preview keeps working."""

    def test_secure_cross_site_cookies_are_marked(self):
        with override_settings(MIDDLEWARE=PARTITIONED_MIDDLEWARE, **PREVIEW_COOKIES):
            page = self.client.get("/")
            self.assertTrue(page.cookies["csrftoken"].OutputString().endswith("; Partitioned"))
            self.assertIn("SameSite=None", page.cookies["csrftoken"].OutputString())

            response = post(self.client, "/api/auth/register/", REGISTRATION)
            self.assertEqual(response.status_code, 201)
            self.assertTrue(response.cookies["sessionid"].OutputString().endswith("; Partitioned"))
            self.assertTrue(response.cookies["csrftoken"].OutputString().endswith("; Partitioned"))
            # The value and attributes are unchanged.
            self.assertEqual(response.cookies["sessionid"].value, self.client.cookies["sessionid"].value)
            self.assertEqual(response.cookies["sessionid"]["path"], "/")
            self.assertTrue(response.cookies["sessionid"]["httponly"])

    def test_other_cookies_are_left_alone(self):
        with override_settings(MIDDLEWARE=PARTITIONED_MIDDLEWARE, **PREVIEW_COOKIES):
            response = self.client.get("/")
            response.set_cookie("other", "value", secure=True, samesite="None")
            self.assertNotIn("Partitioned", response.cookies["other"].OutputString())

    def test_ordinary_cookies_are_not_marked(self):
        with override_settings(MIDDLEWARE=PARTITIONED_MIDDLEWARE):
            response = self.client.get("/")
            self.assertNotIn("Partitioned", response.cookies["csrftoken"].OutputString())

    def test_off_by_default(self):
        response = self.client.get("/")
        self.assertNotIn("Partitioned", response.cookies["csrftoken"].OutputString())


PREVIEW_MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "store.middleware.PreviewSessionMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "store.middleware.PreviewCsrfMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]


@override_settings(PREVIEW_TOKEN_MODE=True, MIDDLEWARE=PREVIEW_MIDDLEWARE)
class PreviewTokenTests(TestCase):
    """A preview can carry the session in a header, for a browser that keeps no cookies."""

    def setUp(self):
        self.product = make_product(stock=5)
        self.zone = make_zone()

    def call(self, method, url, data=None, key=None):
        """One request from a browser that sends and stores no cookies at all."""
        client = Client(enforce_csrf_checks=True)
        headers = {"X-Preview-Session": key} if key else {}
        if method == "GET":
            return client.get(url, headers=headers)
        return client.post(url, data=json.dumps(data or {}), content_type="application/json", headers=headers)

    def test_a_preview_never_keeps_a_copy_of_either_page(self):
        for url in ("/", "/shop/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url)["Cache-Control"], "no-store")

    def test_first_call_hands_out_a_session_key(self):
        response = self.call("GET", "/api/auth/me/")
        key = response["X-Preview-Session"]
        self.assertTrue(key)
        self.assertIsNone(response.json()["user"])
        self.assertIsNone(self.call("GET", "/api/auth/me/", key=key).json()["user"])

    def test_only_the_account_calls_start_a_session(self):
        # The calls a page makes when it loads must not each start a session of their own.
        self.assertNotIn("X-Preview-Session", self.call("GET", "/api/products/"))
        self.assertNotIn("X-Preview-Session", self.call("GET", "/api/config/"))
        key = self.call("GET", "/api/auth/me/")["X-Preview-Session"]
        self.assertEqual(self.call("GET", "/api/products/", key=key)["X-Preview-Session"], key)

    def test_sign_up_cart_order_and_sign_out_with_only_the_header(self):
        key = self.call("GET", "/api/auth/me/")["X-Preview-Session"]

        response = self.call("POST", "/api/auth/register/", REGISTRATION, key=key)
        self.assertEqual(response.status_code, 201)
        signed_in = response["X-Preview-Session"]
        self.assertNotEqual(signed_in, key)  # the key changes when the customer signs in
        self.assertIsNone(self.call("GET", "/api/auth/me/", key=key).json()["user"])  # the old key is dead
        self.assertEqual(self.call("GET", "/api/auth/me/", key=signed_in).json()["user"]["email"], "adebayo@example.com")

        cart = self.call("POST", "/api/cart/items/", {"slug": "salt-neroli", "quantity": 2}, key=signed_in).json()["cart"]
        self.assertEqual(cart["count"], 2)

        order = self.call(
            "POST",
            "/api/orders/create/",
            {
                "name": "Adebayo Okafor",
                "phone": "08012345678",
                "address": "12 Admiralty Way",
                "zone_id": self.zone.id,
                "payment_method": "pay_on_delivery",
            },
            key=signed_in,
        ).json()["order"]
        self.assertEqual(order["items"][0]["quantity"], 2)
        orders = self.call("GET", "/api/orders/", key=signed_in).json()["orders"]
        self.assertEqual(orders[0]["order_number"], order["order_number"])

        response = self.call("POST", "/api/auth/logout/", key=signed_in)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.call("GET", "/api/auth/me/", key=response["X-Preview-Session"]).json()["user"])

    def test_a_form_without_the_key_is_rejected(self):
        response = self.call("POST", "/api/auth/register/", REGISTRATION)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(User.objects.count(), 0)

    def test_a_made_up_key_is_rejected(self):
        response = self.call("POST", "/api/auth/register/", REGISTRATION, key="x" * 32)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(User.objects.count(), 0)

    def test_a_session_without_the_preview_mark_gets_no_exemption(self):
        User.objects.create_user(email="owner@example.com", password=PASSWORD)
        client = Client(enforce_csrf_checks=True)
        self.assertTrue(client.login(username="owner@example.com", password=PASSWORD))
        key = client.cookies["sessionid"].value

        response = post(client, "/api/cart/items/", {"slug": "salt-neroli"}, headers={"X-Preview-Session": key})
        self.assertEqual(response.status_code, 403)  # a normal session still needs the CSRF cookie

        store = SessionStore(key)
        store["preview"] = True
        store.save()
        response = post(client, "/api/cart/items/", {"slug": "salt-neroli"}, headers={"X-Preview-Session": key})
        self.assertEqual(response.status_code, 200)


class AdminTests(TestCase):
    def test_owner_can_open_the_control_panel(self):
        User.objects.create_superuser(email="owner@example.com", password=PASSWORD)
        self.assertTrue(self.client.login(username="owner@example.com", password=PASSWORD))
        for url in [
            "/admin/",
            "/admin/store/product/",
            "/admin/store/product/add/",
            "/admin/store/order/",
            "/admin/store/user/",
            "/admin/store/user/add/",
            "/admin/store/shopsettings/",
            "/admin/store/deliveryzone/",
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_customers_cannot_open_the_control_panel(self):
        post(self.client, "/api/auth/register/", REGISTRATION)
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_setting_the_delivery_fee_updates_the_total(self):
        User.objects.create_superuser(email="owner@example.com", password=PASSWORD)
        self.assertTrue(self.client.login(username="owner@example.com", password=PASSWORD))
        customer = User.objects.create_user(email="adebayo@example.com", password=PASSWORD)
        zone = make_zone(fee=None)
        order = Order.objects.create(
            user=customer,
            customer_name="Adebayo Okafor",
            phone="08012345678",
            address="12 Admiralty Way",
            delivery_zone=zone.label,
            delivery_eta=zone.eta,
            delivery_fee=None,
            subtotal=28000,
            total=28000,
        )
        response = self.client.post(f"/admin/store/order/{order.pk}/change/", {
            "order_number": order.order_number,
            "status": "pending",
            "payment_method": "pay_on_delivery",
            "needs_restock": "",
            "customer_name": order.customer_name,
            "phone": order.phone,
            "address": order.address,
            "note": "",
            "delivery_zone": zone.label,
            "delivery_eta": zone.eta,
            "delivery_fee": "7000",
            "sender_bank": "",
            "sender_name": "",
            "sender_account": "",
            "transfer_reference": "",
            "items-TOTAL_FORMS": "0",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "_save": "Save",
        })
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.delivery_fee, 7000)
        self.assertEqual(order.total, 35000)  # the subtotal plus the fee just set


class AssetLinkTests(TestCase):
    """The page links its stylesheet and scripts by names that change with the files."""

    def test_the_code_changes_when_a_file_changes(self):
        from .assets import asset_version

        first = asset_version()
        self.assertRegex(first, r"^[0-9a-f]{10}$")
        with mock.patch.object(Path, "read_bytes", return_value=b"something else"):
            self.assertNotEqual(asset_version(), first)

    @override_settings(DEBUG=True)
    def test_the_page_links_the_current_files(self):
        from .assets import asset_version

        version = asset_version()
        for url in ("/", "/shop/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, f"/assets/app.{version}.js")
                self.assertContains(response, f"/assets/content.{version}.js")
                self.assertContains(response, f"/assets/styles.{version}.css")

    def test_online_the_page_links_the_static_files(self):
        for url in ("/", "/shop/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, 'src="/static/js/app.js"')
                self.assertNotContains(response, 'src="/assets/')

    def test_the_link_sends_the_file(self):
        from .assets import asset_version

        response = self.client.get(f"/assets/app.{asset_version()}.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/javascript")
        self.assertEqual(response["Cache-Control"], "public, max-age=31536000, immutable")
        self.assertIn(b"X-Preview-Session", b"".join(response.streaming_content))
        response.close()

    def test_other_names_are_not_served(self):
        for name in ("app.js", "app.abcdefghij.js", "settings.1234567890.js", "app.1234567890.png"):
            self.assertEqual(self.client.get(f"/assets/{name}").status_code, 404)
        # Any well-formed code is accepted: it is only there to make the name unique.
        self.assertEqual(self.client.get("/assets/app.0000000000.js").status_code, 200)


class TransferPaymentTests(TestCase):
    """Bank transfer and OPay: the account to pay, and the account the customer paid from."""

    def setUp(self):
        self.product = make_product(stock=5)
        self.zone = make_zone()
        post(self.client, "/api/auth/register/", REGISTRATION)
        post(self.client, "/api/cart/items/", {"slug": "salt-neroli", "quantity": 2})

    def checkout(self, **changes):
        data = {
            "name": "Adebayo Okafor",
            "phone": "08012345678",
            "address": "12 Admiralty Way",
            "zone_id": self.zone.id,
            "payment_method": "bank_transfer",
            "sender_bank": "GTBank",
            "sender_name": "Adebayo Okafor",
            "sender_account": "0123456789",
            "transfer_reference": "TRF-9988",
        }
        data.update(changes)
        return post(self.client, "/api/orders/create/", data)

    def test_the_three_ways_to_pay_are_offered(self):
        offered = self.client.get("/api/config/").json()["payments"]
        self.assertEqual([method["code"] for method in offered["methods"]], ["pay_on_delivery", "bank_transfer", "opay"])
        self.assertTrue(offered["details_are_examples"])  # the example numbers are still in payments.py

    def test_bank_transfer_shows_the_account_and_the_steps(self):
        transfer = self.client.get("/api/config/").json()["payments"]["transfer"]["bank_transfer"]
        self.assertEqual(transfer["account"][0]["value"], payments.BANK_NAME)
        self.assertEqual(transfer["account"][1]["value"], payments.BANK_ACCOUNT_NAME)
        self.assertEqual(transfer["account"][2]["value"], payments.BANK_ACCOUNT_NUMBER)
        self.assertTrue(transfer["steps"])

    def test_opay_shows_the_opay_number(self):
        transfer = self.client.get("/api/config/").json()["payments"]["transfer"]["opay"]
        self.assertEqual(transfer["account"][0]["value"], payments.OPAY_ACCOUNT_NAME)
        self.assertEqual(transfer["account"][1]["value"], payments.OPAY_NUMBER)

    def test_bank_transfer_order_keeps_the_details_the_customer_typed(self):
        response = self.checkout()
        self.assertEqual(response.status_code, 201)
        order = response.json()["order"]
        self.assertEqual(order["payment_method"], "bank_transfer")
        self.assertEqual(order["payment_method_label"], "Bank transfer")
        self.assertEqual(
            order["payment"]["sender"],
            {"bank": "GTBank", "name": "Adebayo Okafor", "account": "0123456789", "reference": "TRF-9988"},
        )
        self.assertEqual(order["payment"]["transfer"]["account"][2]["value"], payments.BANK_ACCOUNT_NUMBER)
        saved = Order.objects.get(order_number=order["order_number"])
        self.assertEqual(saved.sender_bank, "GTBank")
        self.assertEqual(saved.sender_account, "0123456789")
        self.assertEqual(saved.transfer_reference, "TRF-9988")

    def test_opay_order_keeps_the_details_the_customer_typed(self):
        response = self.checkout(payment_method="opay", sender_bank="OPay", sender_account="08030000000")
        self.assertEqual(response.status_code, 201)
        order = response.json()["order"]
        self.assertEqual(order["payment_method_label"], "OPay transfer")
        self.assertEqual(order["payment"]["sender"]["bank"], "OPay")
        self.assertEqual(order["payment"]["sender"]["account"], "08030000000")

    def test_a_transfer_needs_the_bank_details(self):
        for field in ("sender_bank", "sender_name", "sender_account"):
            with self.subTest(field=field):
                response = self.checkout(**{field: ""})
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json()["errors"])
        self.assertEqual(Order.objects.count(), 0)

    def test_the_account_number_must_be_10_or_11_digits(self):
        for value in ("123", "012345678901", "01234abcde"):
            with self.subTest(value=value):
                response = self.checkout(sender_account=value)
                self.assertEqual(response.status_code, 400)
                self.assertIn("sender_account", response.json()["errors"])

    def test_the_account_number_must_use_ordinary_digits(self):
        # Full-width, Arabic-Indic and superscript digits are "digits" to Python but not to a bank.
        for value in ("１２３４５６７８９０", "٠١٢٣٤٥٦٧٨٩", "²²²²²²²²²²"):
            with self.subTest(value=value):
                response = self.checkout(sender_account=value)
                self.assertEqual(response.status_code, 400)
                self.assertIn("sender_account", response.json()["errors"])
        self.assertEqual(Order.objects.count(), 0)

    def test_the_transaction_reference_is_optional(self):
        response = self.checkout(transfer_reference="")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["order"]["payment"]["sender"]["reference"], "")

    def test_pay_on_delivery_needs_no_bank_details(self):
        response = self.checkout(payment_method="pay_on_delivery", sender_bank="", sender_name="", sender_account="")
        self.assertEqual(response.status_code, 201)
        order = response.json()["order"]
        self.assertEqual(order["payment"]["sender"]["bank"], "")
        self.assertIsNone(order["payment"]["transfer"])

    def test_pay_on_delivery_never_keeps_bank_details(self):
        response = self.checkout(payment_method="pay_on_delivery")  # the form still had them
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Order.objects.get().sender_bank, "")


class ProfileTests(TestCase):
    """The signed-in customer's profile: their name, saved addresses and password."""

    def setUp(self):
        self.zone = make_zone()
        post(self.client, "/api/auth/register/", REGISTRATION)

    def patch(self, url, data):
        return self.client.patch(url, data=json.dumps(data), content_type="application/json")

    def address(self, **changes):
        data = {
            "label": "Home",
            "recipient_name": "Adebayo Okafor",
            "phone": "08012345678",
            "street": "12 Admiralty Way",
            "zone_id": self.zone.id,
            "note": "Blue gate",
        }
        data.update(changes)
        return post(self.client, "/api/profile/addresses/", data)

    # --- Details ---

    def test_profile_shows_the_details_and_no_addresses(self):
        data = self.client.get("/api/profile/").json()
        self.assertEqual(data["user"]["email"], "adebayo@example.com")
        self.assertEqual(data["addresses"], [])
        self.assertNotIn("bank_accounts", data)

    def test_profile_needs_a_signed_in_customer(self):
        post(self.client, "/api/auth/logout/")
        self.assertEqual(self.client.get("/api/profile/").status_code, 401)
        self.assertEqual(post(self.client, "/api/profile/addresses/", {}).status_code, 401)

    def test_change_the_name(self):
        response = self.patch("/api/profile/details/", {"name": "Adaeze Okafor"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["name"], "Adaeze Okafor")
        user = User.objects.get(email="adebayo@example.com")
        self.assertEqual((user.first_name, user.last_name), ("Adaeze", "Okafor"))
        self.assertEqual(user.phone, "08012345678")  # the phone number is not touched here

    def test_the_name_cannot_be_empty(self):
        response = self.patch("/api/profile/details/", {"name": "  "})
        self.assertEqual(response.status_code, 400)
        self.assertIn("name", response.json()["errors"])

    # --- Saved addresses ---

    def test_the_first_address_saved_is_the_default(self):
        response = self.address()
        self.assertEqual(response.status_code, 201)
        [saved] = response.json()["addresses"]
        self.assertTrue(saved["is_default"])
        self.assertEqual(saved["street"], "12 Admiralty Way")
        self.assertEqual(saved["zone"], self.zone.label)
        self.assertEqual(saved["zone_id"], self.zone.id)

    def test_a_second_address_is_not_the_default_unless_asked(self):
        self.address()
        listed = self.address(label="Office", street="1 Broad Street").json()["addresses"]
        self.assertEqual([item["label"] for item in listed], ["Home", "Office"])  # the default comes first
        self.assertTrue(listed[0]["is_default"])
        self.assertFalse(listed[1]["is_default"])

        listed = self.address(label="Other", street="3 Marina", is_default=True).json()["addresses"]
        self.assertEqual([item["label"] for item in listed], ["Other", "Office", "Home"])
        self.assertEqual([item["is_default"] for item in listed], [True, False, False])

    def test_make_an_address_the_default(self):
        self.address()
        office = self.address(label="Office", street="1 Broad Street").json()["addresses"][0]
        listed = post(self.client, f"/api/profile/addresses/{office['id']}/default/").json()["addresses"]
        self.assertTrue(listed[0]["is_default"])
        self.assertEqual(listed[0]["id"], office["id"])

    def test_edit_an_address(self):
        home = self.address().json()["addresses"][0]
        response = self.patch(
            f"/api/profile/addresses/{home['id']}/",
            {"label": "Office", "recipient_name": "Adaeze", "phone": "08030000000", "street": "1 Broad Street", "zone_id": self.zone.id, "note": ""},
        )
        self.assertEqual(response.status_code, 200)
        [saved] = response.json()["addresses"]
        self.assertEqual((saved["label"], saved["recipient_name"], saved["street"]), ("Office", "Adaeze", "1 Broad Street"))
        self.assertTrue(saved["is_default"])  # editing does not change which address is the default

    def test_delete_an_address(self):
        home = self.address().json()["addresses"][0]
        response = self.client.delete(f"/api/profile/addresses/{home['id']}/delete/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["addresses"], [])

    def test_deleting_the_default_moves_it_to_the_newest_left(self):
        home = self.address().json()["addresses"][0]  # the default
        self.address(label="Office", street="1 Broad Street")
        other = self.address(label="Other", street="3 Marina").json()["addresses"][1]  # the newest

        listed = self.client.delete(f"/api/profile/addresses/{home['id']}/delete/").json()["addresses"]
        self.assertEqual([item["label"] for item in listed], ["Other", "Office"])
        self.assertTrue(listed[0]["is_default"])
        self.assertEqual(listed[0]["id"], other["id"])

    def test_an_address_needs_its_fields(self):
        for field, value in [("recipient_name", ""), ("phone", ""), ("street", ""), ("zone_id", 999), ("label", "Castle")]:
            with self.subTest(field=field):
                response = self.address(**{field: value})
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json()["errors"])
        self.assertEqual(Address.objects.count(), 0)

    def test_one_customer_cannot_touch_another_customers_address(self):
        mine = self.address().json()["addresses"][0]
        post(self.client, "/api/auth/logout/")
        post(self.client, "/api/auth/register/", {**REGISTRATION, "email": "someone@example.com"})

        self.assertEqual(self.client.get("/api/profile/").json()["addresses"], [])
        self.assertEqual(self.client.delete(f"/api/profile/addresses/{mine['id']}/delete/").status_code, 404)
        self.assertEqual(post(self.client, f"/api/profile/addresses/{mine['id']}/default/").status_code, 404)
        self.assertEqual(Address.objects.count(), 1)

    def test_a_customer_can_save_ten_addresses(self):
        for number in range(10):
            self.assertEqual(self.address(street=f"{number} Street").status_code, 201)
        self.assertEqual(self.address(street="11th Street").status_code, 400)
        self.assertEqual(Address.objects.count(), 10)

    # --- Password ---

    def test_change_the_password(self):
        response = post(self.client, "/api/profile/password/", {
            "current_password": PASSWORD, "new_password": "Another-Strong-Passphrase!", "confirm_password": "Another-Strong-Passphrase!",
        })
        self.assertEqual(response.status_code, 200)
        post(self.client, "/api/auth/logout/")
        self.assertEqual(post(self.client, "/api/auth/login/", {"email": "adebayo@example.com", "password": PASSWORD}).status_code, 401)
        self.assertEqual(post(self.client, "/api/auth/login/", {"email": "adebayo@example.com", "password": "Another-Strong-Passphrase!"}).status_code, 200)

    def test_the_customer_stays_signed_in_after_changing_the_password(self):
        post(self.client, "/api/profile/password/", {
            "current_password": PASSWORD, "new_password": "Another-Strong-Passphrase!", "confirm_password": "Another-Strong-Passphrase!",
        })
        self.assertEqual(self.client.get("/api/profile/").json()["user"]["email"], "adebayo@example.com")

    def test_the_current_password_must_be_right(self):
        response = post(self.client, "/api/profile/password/", {
            "current_password": "not-my-password", "new_password": "Another-Strong-Passphrase!", "confirm_password": "Another-Strong-Passphrase!",
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("current_password", response.json()["errors"])
        self.assertTrue(User.objects.get(email="adebayo@example.com").check_password(PASSWORD))

    def test_the_two_new_passwords_must_match(self):
        response = post(self.client, "/api/profile/password/", {
            "current_password": PASSWORD, "new_password": "Another-Strong-Passphrase!", "confirm_password": "Something-Else-Entirely!",
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("confirm_password", response.json()["errors"])

    def test_a_weak_new_password_is_refused(self):
        response = post(self.client, "/api/profile/password/", {
            "current_password": PASSWORD, "new_password": "password", "confirm_password": "password",
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("new_password", response.json()["errors"])
        self.assertTrue(User.objects.get(email="adebayo@example.com").check_password(PASSWORD))


class SeedTests(TestCase):
    """The sample range: enough perfumes to fill a shop page, each with its photo."""

    @classmethod
    def setUpClass(cls):
        # The seed copies photos into the media folder, so give it a folder of its own here.
        cls.media = tempfile.TemporaryDirectory()
        cls.settings = override_settings(MEDIA_ROOT=cls.media.name)
        cls.settings.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.settings.disable()
        cls.media.cleanup()

    def test_the_seed_fills_the_shop(self):
        call_command("seed_demo", verbosity=0)
        products = Product.objects.all()
        self.assertGreaterEqual(products.count(), 40)
        self.assertEqual(products.filter(is_active=True).count(), products.count())
        self.assertEqual(set(products.values_list("type", flat=True)), {"edp", "edt", "oil", "set", "gift"})
        self.assertGreaterEqual(products.values("brand").distinct().count(), 5)
        for product in products:
            self.assertTrue(product.image, product.slug)
            # Sizes of one scent share one photo file, so no dated copy of it is made.
            self.assertRegex(product.image.name, r"^products/p-[a-z0-9-]+\.jpg$")

    def test_seeding_twice_changes_nothing(self):
        call_command("seed_demo", verbosity=0)
        before = list(Product.objects.order_by("slug").values_list("slug", "price", "stock", "image"))
        call_command("seed_demo", verbosity=0)
        self.assertEqual(list(Product.objects.order_by("slug").values_list("slug", "price", "stock", "image")), before)
