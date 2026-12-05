"""Add the demo shop settings, delivery zones and sample products.

    python manage.py seed_demo            add or update the demo data
    python manage.py seed_demo --reset    delete the products and their photos first, then add them
    python manage.py seed_demo --admin    also create an owner account for /admin/
"""
import json
import secrets
import shutil
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from store.models import DeliveryZone, Product, ShopSettings, User

SEED_DIR = Path(__file__).resolve().parents[2] / "seed"

ZONES = [
    {"label": "Lagos Island: VI, Ikoyi, Lekki 1", "fee": 4500, "eta": "Same day", "sort_order": 1},
    {"label": "Mainland: Ikeja, Surulere, Yaba", "fee": 4000, "eta": "Same day", "sort_order": 2},
    {"label": "Lekki, Ajah, Sangotedo", "fee": 7000, "eta": "Same day", "sort_order": 3},
    {"label": "Agege, Ikorodu, Badagry", "fee": 6500, "eta": "Next working day", "sort_order": 4},
    {"label": "Another city in Nigeria", "fee": None, "eta": "2 to 5 working days", "sort_order": 5},
]


class Command(BaseCommand):
    help = "Add the demo shop settings, delivery zones and sample products."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete the existing products and their uploaded photos first.",
        )
        parser.add_argument("--admin", action="store_true", help="Also create an owner account (admin@example.com).")

    def handle(self, *args, **options):
        shop = ShopSettings.load()
        self.stdout.write(f"Shop settings ready: {shop.name}, {shop.city}.")

        for zone in ZONES:
            label = zone["label"]
            DeliveryZone.objects.update_or_create(label=label, defaults={k: v for k, v in zone.items() if k != "label"})
        self.stdout.write(f"Delivery zones ready: {DeliveryZone.objects.count()}.")

        if options["reset"]:
            Product.objects.all().delete()
            self.stdout.write("Existing products deleted.")
            # No product points at these photos any more, so remove them. Otherwise every
            # reset leaves another copy of each photo behind.
            photos = Path(settings.MEDIA_ROOT) / "products"
            removed = 0
            if photos.is_dir():
                for old_photo in photos.iterdir():
                    if old_photo.is_file():
                        old_photo.unlink()
                        removed += 1
            self.stdout.write(f"Old product photos removed: {removed}.")

        rows = json.loads((SEED_DIR / "products.json").read_text(encoding="utf-8"))
        added = updated = 0
        for position, row in enumerate(rows, start=1):
            notes = row.get("notes", {})
            defaults = {
                "brand": row["brand"],
                "name": row["name"],
                "type": row["type"],
                "type_label": row["type_label"],
                "size": row["size"],
                "price": row["price"],
                "alt": row["alt"],
                "notes_top": notes.get("top", ""),
                "notes_heart": notes.get("heart", ""),
                "notes_base": notes.get("base", ""),
                "summary": row["summary"],
                "alcohol": row.get("alcohol", True),
                "label": row.get("label", "In stock: ships from us"),
                "supplier": row["supplier"],
                "nafdac": row.get("nafdac", ""),
                "stock": row.get("stock", 0),
                "featured": row.get("featured", position),
                "is_active": True,
            }
            product, was_created = Product.objects.update_or_create(slug=row["slug"], defaults=defaults)
            added += was_created
            updated += not was_created

            # A row may name its photo ("image"); otherwise the photo is named after the slug.
            image_path = SEED_DIR / "images" / row.get("image", f"p-{row['slug']}.jpg")
            if image_path.exists() and (was_created or not product.image):
                self.attach_photo(product, image_path)

        self.stdout.write(self.style.SUCCESS(f"Products: {added} added, {updated} updated."))

        if options["admin"]:
            self.create_admin()

        self.stdout.write("Next: python manage.py runserver")

    def attach_photo(self, product, image_path):
        """Point a product at its photo. Several sizes of one scent share a single photo file."""
        name = f"products/{image_path.name}"
        target = Path(settings.MEDIA_ROOT) / name
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(image_path, target)
        if product.image.name != name:
            product.image.name = name
            product.save(update_fields=["image"])

    def create_admin(self):
        email = "admin@example.com"
        if User.objects.filter(email=email).exists():
            self.stdout.write(f"Owner account {email} already exists.")
            return
        password = secrets.token_urlsafe(12)
        User.objects.create_superuser(email=email, password=password)
        self.stdout.write(self.style.SUCCESS(f"Owner account created. Email: {email}  Password: {password}"))
        self.stdout.write("Save this password now. It is not shown again.")
