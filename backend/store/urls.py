"""API addresses, all under /api/."""
from django.urls import path

from . import profile, views

urlpatterns = [
    path("config/", views.config_view, name="api-config"),
    path("products/", views.product_list, name="api-products"),
    path("products/<slug:slug>/", views.product_detail, name="api-product"),
    path("brands/", views.brand_list, name="api-brands"),
    path("auth/register/", views.register, name="api-register"),
    path("auth/login/", views.login_view, name="api-login"),
    path("auth/logout/", views.logout_view, name="api-logout"),
    path("auth/me/", views.me, name="api-me"),
    path("cart/", views.cart_detail, name="api-cart"),
    path("cart/items/", views.cart_add, name="api-cart-add"),
    path("cart/items/<slug:slug>/", views.cart_item, name="api-cart-item"),
    path("cart/merge/", views.cart_merge, name="api-cart-merge"),
    path("orders/", views.order_list, name="api-orders"),
    path("orders/create/", views.order_create, name="api-order-create"),
    path("orders/<str:order_number>/", views.order_detail, name="api-order"),
    # The customer's profile: their name, saved addresses and password.
    path("profile/", profile.profile_detail, name="api-profile"),
    path("profile/details/", profile.profile_update, name="api-profile-update"),
    path("profile/password/", profile.password_change, name="api-profile-password"),
    path("profile/addresses/", profile.address_add, name="api-address-add"),
    path("profile/addresses/<int:address_id>/", profile.address_edit, name="api-address-edit"),
    path("profile/addresses/<int:address_id>/default/", profile.address_default, name="api-address-default"),
    path("profile/addresses/<int:address_id>/delete/", profile.address_delete, name="api-address-delete"),
]
