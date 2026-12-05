# Zhaevora: perfume shop with a Python back end

A working online shop for a small perfume business in Lagos. Customers create an account, browse the range, add to a cart and place an order. The server is written in Python with Django; the pages are plain HTML, CSS and JavaScript.

There are two pages. The **landing page** at `/` introduces the shop; it has no product list. The **shop page** at `/shop/` is where customers buy: every perfume, with filters and search, in a grid of cards with a price and an Add to cart button on each.

The shop name, products, brands, prices and photos are **samples**. The page does not say so; replace them before you sell anything.

## Run it

You need Python 3.10 or newer. It was built and tested on Python 3.13.

```
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver
```

Then open <http://127.0.0.1:8000/> for the landing page, and <http://127.0.0.1:8000/shop/> for the shop.

On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`.

`seed_demo` adds the 51 sample products, their photos and the delivery zones. Run it once on a new shop. It adds what is missing, and for a product that is already there it sets the fields back to the values in `seed/products.json` (price, stock and the rest); it never touches accounts, carts or orders. After you have changed products in the admin, do not run it again. `seed_demo --reset` deletes the products and their photos first, so use it only on a shop with no real orders. To add an owner account for the admin, run `seed_demo --admin` as well. It prints a password once, so save it.

### Showing the shop inside another site's frame

A preview panel usually shows the shop inside a frame on another site. The browser then treats the shop's cookies as third-party and may drop them, so accounts cannot stay signed in. There are two ways to cope. Both are for a preview only.

If the browser keeps partitioned cookies, start the server like this and open it over HTTPS:

```
DJANGO_ALLOW_FRAMING=1 \
DJANGO_COOKIE_PARTITIONED=1 \
DJANGO_SESSION_COOKIE_SAMESITE=None DJANGO_CSRF_COOKIE_SAMESITE=None \
DJANGO_SESSION_COOKIE_SECURE=1 DJANGO_CSRF_COOKIE_SECURE=1 \
.venv/bin/python manage.py runserver 0.0.0.0:8000
```

If it does not, carry the session in a header instead of a cookie. The page keeps the session key and sends it with every call:

```
DJANGO_ALLOW_FRAMING=1 DJANGO_PREVIEW_TOKEN_MODE=1 .venv/bin/python manage.py runserver 0.0.0.0:8000
```

In this second mode the admin pages do not work, because they still rely on cookies. Do not use either setting when the site is online.

In this second mode the sign-in is kept in the browser's storage for the preview address, so:

- opening the preview in a different place (a new tab opened by itself, a private window, or the frame of another site) can show the visitor as signed out. Nothing is lost: signing in again brings back the same account, cart and saved details;
- every open tab follows the same sign-in, so signing in or out in one tab is seen by the others.

### After changing the shop's script or stylesheet

The page links its stylesheet and its two scripts by names that carry a short code of their contents, for example `/assets/app.fd4d92338b.js`. When a file changes, the name changes with it, so a browser or a proxy that kept an old copy fetches the new file instead of running the old one. Online, `collectstatic` does the same for the files in `staticfiles/`.

## Where your data is kept

Accounts, carts, orders and saved addresses are stored in one file: `backend/db.sqlite3`. It is not in the zip and is not sent anywhere else. Back it up by copying the file. Deleting it removes every account and order; `manage.py seed_demo` only brings back the sample products.

The page never shows something as saved unless the server has answered that it was saved. After a save it shows what the server stored, and a reply that was already on its way cannot put the old value back on the screen.

When someone signs in, the page says which of these happened:

- there is no account with that email, so they should create one;
- the password is not correct;
- the account is not active.

## Bank transfer and OPay

Customers can pay three ways: on delivery, by bank transfer, or with OPay. The shop's account details live in one small file:

```
backend/store/payments.py
```

Open it and change the five lines in part 1 to your own bank and OPay details, then restart the server. The file is plain Python: variables, lists, dictionaries and `if`/`else`. The example numbers that come with it are not real accounts, and the checkout shows a warning until you replace them.

When a customer chooses bank transfer or OPay at checkout, the page shows:

- the amount to transfer, which follows the delivery zone;
- your account to pay, with a Copy button beside each line;
- the steps to follow;
- four boxes for the customer's own bank details: the bank or wallet they paid from, the account name, the account number (10 digits, or 11 for an OPay wallet) and the transaction reference, which is optional.

After the order is placed, the confirmation shows your account again with the order number as the reference, and what the customer typed. You find the same details in the admin under Orders, in the "Transfer details" section. The shop does not check that the money has arrived; match each order to your bank alert by hand.

## The profile

A signed-in customer opens the profile with the account button in the header. It has four tabs.

| Tab | What it does |
| --- | --- |
| Orders | Every order with its status. Open one to see its items and delivery details |
| Details | Change the name. The email is the sign-in name, so it is shown but cannot be changed here. A saved button says when the change has gone through |
| Addresses | Save up to 10 delivery addresses. Each has a label (Home, Office or Other), the person who receives the order, a phone number, the street, the delivery zone and a note. One address is the default, and checkout starts with it. A saved address appears in the list at once. Delete takes two clicks on the same button, and the message afterwards offers Undo |
| Password | Change the password by typing the current one. The customer stays signed in |

Saved addresses only fill in the checkout form. The code is in `backend/store/profile.py` for the rules and in `frontend/js/app.js` for the page.

## What a customer can do

- **Account:** create an account with an email and password, sign in and sign out.
- **Profile:** change the name and the password, and save delivery addresses. See [The profile](#the-profile).
- **Browse:** the shop page shows 24 perfumes at a time, with a Show more button for the rest. Search by name, brand or note; filter by category, brand, price and what is in stock; sort by featured, price or name. The filters are kept in the address, so a filtered view can be linked or bookmarked. Each product shows its notes, size, price, stock, where it came from and its NAFDAC number.
- **Cart:** add, change the quantity and remove. The number changes at once, before the server answers, and it can also be typed. There is no limit on how many of one product a customer can order, and a product with no stock left can still be ordered. A visitor who is not signed in keeps the cart in their browser; it moves into the account when they sign in or register.
- **Order:** choose a delivery zone, see the fee (free from ₦50,000), and pay on delivery, by bank transfer or with OPay. Placing an order gives an order number and reduces the stock. An order for more than the stock is accepted and marked for restocking, and the customer is told the shop will get the missing items first.
- **Order history:** every order is listed in the account, with its status.

## What the owner can do

Open <http://127.0.0.1:8000/admin/> and sign in with the owner account.

| Section | What you can change |
| --- | --- |
| Products | Add products, upload photos, change prices and stock, hide a product |
| Orders | See each order with its delivery details and, for a transfer, the account the customer paid from; change its status. An order for more than the stock is marked "Needs restock" |
| Delivery zones | Labels, fees and delivery times |
| Shop settings | Name, city, WhatsApp number, email, announcement, free-delivery threshold |

## How it is organised

```
frontend/            the two pages
  base.html          what both pages share: header, footer, cart, account and checkout windows
  index.html         the landing page, served at /
  shop.html          the shop page, served at /shop/
  css/styles.css     all styling
  js/app.js          shop behaviour: talks to the API. It serves both pages, so each looks up only the elements its page has
  js/content.js      guides, policy texts, message templates
  assets/            hero photo, the five category photos and a placeholder
backend/             the Django project
  manage.py
  config/            settings and URLs
  store/             the shop app
    models.py        User, ShopSettings, DeliveryZone, Product, Cart, CartItem, Order, OrderItem, Address
    payments.py      your bank and OPay details, and the rules for paying by transfer
    services.py      the cart and checkout rules
    views.py         the page and the JSON API
    profile.py       the profile: name, password, saved addresses
    serializers.py   turns database rows into JSON
    admin.py         the admin pages
    middleware.py    the preview modes and a development-only CSRF adjustment
    tests.py         87 tests
    seed/            51 sample products (products.json) and their 19 photos
```

## The API

The page loads everything from `/api/`. Requests that change something must send the CSRF token from the `csrftoken` cookie in the `X-CSRFToken` header.

| Method and path | What it does |
| --- | --- |
| `GET /api/config/` | Shop name, contact details, delivery zones, free-delivery threshold, the three payment methods and the account to pay for a transfer |
| `GET /api/products/?type=&q=&sort=&brand=&min_price=&max_price=&in_stock=&limit=&offset=` | The range. `type` is `edp`, `edt`, `oil`, `set` or `gift`; `sort` is `featured`, `price_asc`, `price_desc` or `name`; `brand` can be repeated; `in_stock=1` leaves out products with no stock; `limit` (up to 200) and `offset` page through the list. The reply is `{"products": [...], "total": N}`, where `total` counts everything that matches the filters |
| `GET /api/products/<slug>/` | One product |
| `GET /api/brands/` | The range in brief: `total`, each brand with its number of products, and each type with its number of products |
| `POST /api/auth/register/` | Create an account and sign in. Send `name`, `email`, `phone`, `password` and `items` (the cart saved in the browser) |
| `POST /api/auth/login/` | Sign in. Send `email`, `password` and `items` |
| `POST /api/auth/logout/` | Sign out |
| `GET /api/auth/me/` | Who is signed in, and their cart |
| `GET /api/cart/` | The cart |
| `POST /api/cart/items/` | Add a product: `slug`, `quantity`. A product with no stock can be added |
| `PATCH /api/cart/items/<slug>/` | Change the quantity: `quantity` (0 removes it; a missing or unreadable number is refused and changes nothing). The quantity is not limited by the stock |
| `DELETE /api/cart/items/<slug>/` | Remove a product |
| `POST /api/cart/merge/` | Add a saved guest cart to the account cart |
| `GET /api/orders/` | The customer's orders |
| `POST /api/orders/create/` | Place an order: `name`, `phone`, `address`, `note`, `zone_id`, `payment_method`. For a transfer also send `sender_bank`, `sender_name`, `sender_account` and, if they have it, `transfer_reference` |
| `GET /api/orders/<order_number>/` | One order |
| `GET /api/profile/` | The signed-in customer's details and saved addresses |
| `PATCH /api/profile/details/` | Change `name` |
| `POST /api/profile/password/` | Change the password: `current_password`, `new_password`, `confirm_password` |
| `POST /api/profile/addresses/` | Save an address: `label` (Home, Office or Other), `recipient_name`, `phone`, `street`, `zone_id`, `note`, `is_default` |
| `PATCH /api/profile/addresses/<id>/` | Change a saved address |
| `POST /api/profile/addresses/<id>/default/` | Make it the address used at checkout |
| `DELETE /api/profile/addresses/<id>/delete/` | Delete a saved address |

`payment_method` is `pay_on_delivery`, `bank_transfer` or `opay`. Errors come back as `{"error": "..."}`, with a per-field `errors` object when a form field is wrong. A customer can only see their own orders.

An order carries `needs_restock` when it asks for more than the stock. The stock never goes below zero.

There is no maximum quantity for one product. `MAX_ITEM_QUANTITY` in `backend/store/services.py` is 9,999 and only stops a typing mistake from filling the database.

Every `/api/profile/` address needs a signed-in customer and answers `401` without one. A customer can only see and change their own saved addresses. The first address saved becomes the default; deleting the default moves it to the newest address left.

## Tests

```
cd backend
.venv/bin/python manage.py test
```

The 87 tests cover the two pages, the product filters, the sample range, accounts, the cart, orders, bank transfer and OPay, the profile, the security checks, the two preview modes, the script links and the admin pages.

## Before you sell anything

- Replace the sample products, brands, prices and photos, and enter the real NAFDAC registration number for each product.
- Put your real bank and OPay details in `backend/store/payments.py`, and check the warning has gone from the checkout.
- Add your WhatsApp number and email in Shop settings.
- Have a lawyer review the policy texts in `frontend/js/content.js`.
- Check the delivery fees against what your riders charge.
- Put the site online properly: set `DJANGO_DEBUG=0`, a long random `DJANGO_SECRET_KEY` and `DJANGO_ALLOWED_HOSTS=yourdomain.com`, run `manage.py collectstatic`, and serve it with a production server such as Gunicorn behind HTTPS. The product photos in `backend/media/` must be served by your web server or moved to cloud storage.

## What is not built yet

- No card payment. Orders are paid on delivery, by bank transfer or with OPay.
- The shop does not check that a transfer has arrived. The owner matches each order to the bank alert by hand, using the bank details the customer typed.
- No emails or text messages are sent. The confirmation is shown on the page, and the owner sees the order in the admin.
- No password reset. The owner can change a customer's password in the admin.
- The database is SQLite, which is fine for a small shop. Move to PostgreSQL when the orders grow.
