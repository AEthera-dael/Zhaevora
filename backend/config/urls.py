"""Address book for the whole site."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from store import views

admin.site.site_header = "Perfume shop administration"
admin.site.site_title = "Perfume shop admin"
admin.site.index_title = "Shop"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("store.urls")),
    path("", views.index, name="index"),
    path("shop/", views.shop, name="shop"),
]

# Uploaded product photos. Django serves them only while DEBUG is on; online, your
# web server or hosting service serves the media folder.
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# The page links its stylesheet and scripts by a name that carries a code of their contents,
# so an old cached copy is never used. It uses these addresses while DEBUG is on; online it
# links the files that collectstatic has named in the same way.
urlpatterns += [path("assets/<str:name>", views.serve_asset, name="asset")]
