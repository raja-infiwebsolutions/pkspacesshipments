from django.core.management.base import BaseCommand
from django.db import transaction
from databaseandzohodata.models import Product, Country
from databaseandzohodata.zoho_client import ZohoClient
import logging
import time
import json
import os

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = "Populate ZohoProduct models with data from Zoho Books"

    def add_arguments(self, parser):
        parser.add_argument(
            '--use-sample-data',
            action='store_true',
            help='Use sample JSON data instead of live API calls',
        )
        parser.add_argument(
            '--start-page',
            type=int,
            default=1,
            help='Page number to start fetching from (default: 1)',
        )

    def handle(self, *args, **options):
        use_sample_data = options['use_sample_data']

        self.stdout.write("Starting ZohoProduct data population...")

        try:
            if use_sample_data:
                self.populate_from_sample_data()
            else:
                start_page = options['start_page']
                self.populate_from_api(start_page=start_page)

            self.stdout.write(self.style.SUCCESS("ZohoProduct data population completed successfully."))

        except Exception as e:
            self.stderr.write(self.style.ERROR(f"Error: {str(e)}"))
            logger.error(f"ZohoProduct population failed: {str(e)}")

    def populate_from_sample_data(self):
        """Populate products from sample JSON data"""
        sample_file = "D:\\pkspacesshipments\\jsons\\sample_item.json"

        if not os.path.exists(sample_file):
            self.stderr.write(f"Sample data file not found: {sample_file}")
            return

        with open(sample_file, 'r') as f:
            content = f.read()
        
        # Remove the "N objects imported automatically" line if present
        if content.startswith("18 objects imported") or content.startswith("17 objects imported"):
            json_start = content.find('\n')
            if json_start != -1:
                content = content[json_start+1:]
        
        try:
            data = json.loads(content)
        except json.JSONDecodeError as e:
            self.stderr.write(f"JSON parsing error: {str(e)}")
            return

        try:
            with transaction.atomic():
                item_data = data.get("item", {})
                self._create_or_update_product(item_data)
        except Exception as e:
            self.stdout.write(f"Error processing product: {str(e)}")
            logger.error(f"Error processing product: {str(e)}")

    def populate_from_api(self, start_page=1):
        """Populate products from live Zoho API"""
        client = ZohoClient()

        # Fetch items from Zoho Books with pagination
        page = start_page
        per_page = 200  # Max per page
        products_created = 0
        products_updated = 0

        while True:
            self.stdout.write(f"Fetching page {page} of items...")
            try:
                items_response = self._api_call_with_retry(
                    lambda: client.get("books/v3/items", params={"page": page, "per_page": per_page})
                )
            except Exception as e:
                self.stderr.write(f"Failed to fetch page {page}: {str(e)}")
                break

            if "items" not in items_response or not items_response["items"]:
                self.stdout.write("No more items found.")
                break

            self.stdout.write(f"Found {len(items_response['items'])} items on page {page}")

            for item_summary in items_response["items"]:
                item_id = item_summary["item_id"]
                # self.stdout.write(f"Processing item {item_id}") # Reduce verbosity if needed, but keeping for now

                try:
                    # Fetch full item details
                    item_detail = self._api_call_with_retry(
                        lambda: client.get(f"books/v3/items/{item_id}")
                    )

                    if "item" not in item_detail:
                        self.stdout.write(f"Item {item_id} details not found, skipping")
                        continue

                    item_data = item_detail["item"]
                    
                    # Wrap each item in its own transaction
                    with transaction.atomic():
                        result = self._create_or_update_product(item_data)
                        if result == "created":
                            products_created += 1
                        elif result == "updated":
                            products_updated += 1
                        
                except Exception as e:
                    self.stdout.write(f"Error processing item {item_id}: {str(e)}")
                    logger.error(f"Error processing item {item_id}: {str(e)}")
                    continue

            # Verify products are in database
            current_count = Product.objects.count()
            self.stdout.write(f"Page {page} completed. Total products in DB: {current_count}")
            page += 1

        final_count = Product.objects.count()
        self.stdout.write(f"\nFinal summary: Created: {products_created}, Updated: {products_updated}, Total in DB: {final_count}")

    def _create_or_update_product(self, item_data):
        """Create or update a ZohoProduct from item data"""
        item_id = item_data.get("item_id")
        if not item_id:
            self.stdout.write("Warning: item_id is missing, skipping")
            return None
            
        custom_fields = item_data.get("custom_field_hash", {})
        
        # Handle origin_country - lookup Country by name
        origin_country = None
        country_name = item_data.get("country_of_origin")
        if country_name:
            try:
                origin_country = Country.objects.get(name__iexact=country_name)
            except Country.DoesNotExist:
                # self.stdout.write(f"Warning: Country '{country_name}' not found for product {item_id}")
                pass # Suppress warning to avoid log spam, or keep it if crucial
            except Country.MultipleObjectsReturned:
                self.stdout.write(f"Warning: Multiple countries found for '{country_name}', skipping")

        try:
            product, created = Product.objects.update_or_create(
                item_id=item_id,
                defaults={
                    "name": (item_data.get("name", "") or "")[:255],
                    "sku": (item_data.get("sku", "") or "")[:100],
                    "description": item_data.get("description", ""),
                    "unit": (item_data.get("unit", "") or "")[:50],
                    "unit_price": item_data.get("rate"),
                    "brand": (item_data.get("brand", "") or "")[:255],
                    "manufacturer": (item_data.get("manufacturer", "") or "")[:255],
                    "category_name": (item_data.get("category_name", "") or "")[:255],
                    "status": (item_data.get("status", "") or "")[:50],
                    "crm_owner_id": (item_data.get("crm_owner_id", "") or "")[:100],
                    "tax_percentage": item_data.get("tax_percentage", 0),
                    "is_taxable": item_data.get("is_taxable", True),
                    "material": (custom_fields.get("cf_material", "") or "")[:255],
                    "color_finish": (custom_fields.get("cf_finish_color", "") or "")[:100],
                    "dimensions": (custom_fields.get("cf_product_dimension", "") or "")[:255],
                    "notes": custom_fields.get("cf_notes", ""),
                    "hs_code": (item_data.get("hs_code", "") or "")[:50],
                    "origin_country": origin_country,
                    "cost_price": item_data.get("purchase_rate", 0),
                    "has_image": bool(item_data.get("image_name")),
                }
            )

            if created:
                self.stdout.write(f"Created product: {product.name}")
                return "created"
            else:
                self.stdout.write(f"Updated product: {product.name}")
                return "updated"
        except Exception as e:
            self.stderr.write(f"Error saving product {item_id}: {str(e)}")
            logger.error(f"Error saving product {item_id}: {str(e)}")
            raise

    def _api_call_with_retry(self, api_call_func, max_retries=3, delay=2):
        """Make API call with retry logic"""
        for attempt in range(max_retries):
            try:
                return api_call_func()
            except Exception as e:
                if attempt < max_retries - 1:
                    self.stdout.write(f"API call failed (attempt {attempt + 1}), retrying in {delay}s: {str(e)}")
                    time.sleep(delay)
                    delay *= 2  # Exponential backoff
                else:
                    raise e