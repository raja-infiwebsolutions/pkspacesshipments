from django.core.management.base import BaseCommand
from django.db import models, transaction
from databaseandzohodata.models import Project, SalesOrder, SalesOrderItem, Product, Party, Country
from databaseandzohodata.zoho_client import ZohoClient
import logging
import time
import json
import os

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = "Populate Project models with data from Zoho"

    def add_arguments(self, parser):
        parser.add_argument(
            '--skip-details',
            action='store_true',
            help='Skip detailed sales order and item population, only create projects',
        )
        parser.add_argument(
            '--use-sample-data',
            action='store_true',
            help='Use sample JSON data instead of live API calls',
        )
        parser.add_argument(
            '--exporter-name',
            type=str,
            default='PK SPACES',
            help='Name of the default exporter party (default: PK SPACES)',
        )

    def handle(self, *args, **options):
        skip_details = options['skip_details']
        use_sample_data = options['use_sample_data']
        exporter_name = options['exporter_name']

        self.stdout.write("Starting Project data population...")

        try:
            if use_sample_data:
                self.populate_from_sample_data(skip_details, exporter_name)
            else:
                self.populate_from_api(skip_details, exporter_name)

            self.stdout.write(self.style.SUCCESS("Project data population completed successfully."))

        except Exception as e:
            self.stderr.write(self.style.ERROR(f"Error: {str(e)}"))
            logger.error(f"Project population failed: {str(e)}")

    def populate_from_sample_data(self, skip_details, exporter_name='PK SPACES'):
        """Populate projects from sample JSON data with correct mapping"""
        sample_file = "D:\\pkspacesshipments\\jsons\\sample_deals.json"

        if not os.path.exists(sample_file):
            self.stderr.write(f"Sample data file not found: {sample_file}")
            return

        with open(sample_file, 'r') as f:
            data = json.load(f)

        with transaction.atomic():
            # Get or create exporter party with provided name
            exporter, created = Party.objects.get_or_create(
                name=exporter_name,
                party_type="exporter",
                defaults={"address": "", "email": "", "phone": ""}
            )
            if created:
                self.stdout.write(f"Created exporter: {exporter_name}")
            else:
                self.stdout.write(f"Using existing exporter: {exporter_name}")

            for deal_data in data.get("data", []):
                deal_id = deal_data["id"]
                deal_number = deal_data.get("Deal_ID_Number")
                project_name = deal_data.get("Project_Name", "") or deal_data.get("Deal_Name", "")
                project_scope = deal_data.get("Project_Scope", "")
                description = deal_data.get("Description", "")
                project_location = deal_data.get("Project_Location", "")
                created_time = deal_data.get("Created_Time")

                # Validate deal_number is not None or empty
                if not deal_number:
                    self.stdout.write(f"Warning: Deal {deal_id} has no Deal_ID_Number, skipping")
                    continue

                # Validate project_name is not None or empty (fallback to Deal_Name if needed)
                if not project_name:
                    self.stdout.write(f"Warning: Deal {deal_id} has no Project_Name or Deal_Name, skipping")
                    continue

                deal_number_str = str(deal_number)
                
                # 1. Get or create BUYER party from Account_Name
                buyer = self._get_or_create_party_from_data(
                    deal_data.get("Account_Name"), 
                    "buyer"
                )
                
                # 2. Resolve destination_country from Project_Location
                destination_country = None
                if project_location:
                    try:
                        destination_country = Country.objects.get(name__iexact=project_location)
                    except Country.DoesNotExist:
                        self.stdout.write(f"Warning: Country '{project_location}' not found for project {deal_number}")
                
                # 3. Update or create project with correct mappings
                project, created = Project.objects.update_or_create(
                    zoho_deal_id=deal_id,
                    defaults={
                        "deal_number": deal_number_str,
                        "name": project_name,
                        "industry": (project_scope or "")[:100],
                        "export_purpose": (description or "")[:100],
                        "buyer": buyer,
                        "exporter": exporter,
                        "destination_country": destination_country,
                    }
                )
                
                if created:
                    self.stdout.write(f"Created project: {project_name} (deal #{deal_number})")
                else:
                    self.stdout.write(f"Updated project: {project_name} (deal #{deal_number})")

                if not skip_details:
                    # For sample data, we don't have detailed SO/item data
                    pass

    def _get_or_create_party_from_data(self, party_data, party_type):
        """Helper to create or get a party from Zoho data dict"""
        if not party_data:
            return None
        
        if not isinstance(party_data, dict):
            return None
        
        party_name = party_data.get("name")
        party_id = party_data.get("id", "")
        
        if not party_name:
            return None
        
        party, created = Party.objects.get_or_create(
            name=party_name,
            party_type=party_type,
            defaults={"zoho_id": party_id}
        )
        
        # Update zoho_id if not set
        if not party.zoho_id and party_id:
            party.zoho_id = party_id
            party.save()
        
        if created:
            self.stdout.write(f"  Created {party_type}: {party_name}")
        
        return party

    def populate_from_api(self, skip_details, exporter_name='PK SPACES'):
        """Populate projects from live Zoho API with correct mapping"""
        client = ZohoClient()
        
        # Get or create exporter party with provided name
        exporter, created = Party.objects.get_or_create(
            name=exporter_name,
            party_type="exporter",
            defaults={"address": "", "email": "", "phone": ""}
        )
        if created:
            self.stdout.write(f"Created exporter: {exporter_name}")
        else:
            self.stdout.write(f"Using existing exporter: {exporter_name}")

        # Fetch deals from Zoho CRM with retry logic
        deals_response = self._api_call_with_retry(lambda: client.get("crm/v2/Deals"))
        if "data" not in deals_response:
            self.stderr.write("No deals data found")
            return

        with transaction.atomic():
            for deal_data in deals_response["data"]:
                deal_id = deal_data["id"]
                deal_number = deal_data.get("Deal_ID_Number")
                project_name = deal_data.get("Project_Name", "") or deal_data.get("Deal_Name", "")
                project_scope = deal_data.get("Project_Scope", "")
                description = deal_data.get("Description", "")
                project_location = deal_data.get("Project_Location", "")

                # Validate deal_number is not None or empty
                if not deal_number:
                    self.stdout.write(f"Warning: Deal {deal_id} has no Deal_ID_Number, skipping")
                    continue

                # Validate project_name is not None or empty (fallback to Deal_Name if needed)
                if not project_name:
                    self.stdout.write(f"Warning: Deal {deal_id} has no Project_Name or Deal_Name, skipping")
                    continue

                deal_number_str = str(deal_number)
                
                # 1. Get or create BUYER party from Account_Name
                buyer = self._get_or_create_party_from_data(
                    deal_data.get("Account_Name"), 
                    "buyer"
                )
                
                # 2. Resolve destination_country from Project_Location
                destination_country = None
                if project_location:
                    try:
                        destination_country = Country.objects.get(name__iexact=project_location)
                    except Country.DoesNotExist:
                        self.stdout.write(f"Warning: Country '{project_location}' not found for project {deal_number}")
                
                # 3. Update or create project with correct mappings
                project, created = Project.objects.update_or_create(
                    zoho_deal_id=deal_id,
                    defaults={
                        "deal_number": deal_number_str,
                        "name": project_name,
                        "industry": (project_scope or "")[:100],
                        "export_purpose": (description or "")[:100],
                        "buyer": buyer,
                        "exporter": exporter,
                        "destination_country": destination_country,
                    }
                )
                
                if created:
                    self.stdout.write(f"Created project: {project_name} (deal #{deal_number})")
                else:
                    self.stdout.write(f"Updated project: {project_name} (deal #{deal_number})")

                if not skip_details:
                    # For API data, fetch detailed SO/item data
                    pass

            # Now fetch all sales orders and bind them to projects if not skipping details
            if not skip_details:
                self._fetch_and_bind_all_sos(client)

    def _fetch_and_bind_all_sos(self, client):
        """Fetch all sales orders and bind them to projects based on deal number"""
        self.stdout.write("Fetching all sales orders...")
        page = 1
        per_page = 200  # Max per page
        total_sos = 0

        while True:
            self.stdout.write(f"Fetching page {page} of sales orders...")
            so_response = self._api_call_with_retry(
                lambda: client.get("books/v3/salesorders", params={"page": page, "per_page": per_page})
            )

            if "salesorders" not in so_response or not so_response["salesorders"]:
                self.stdout.write("No more sales orders found.")
                break

            self.stdout.write(f"Found {len(so_response['salesorders'])} SOs on page {page}")

            for so_summary in so_response["salesorders"]:
                so_id = so_summary["salesorder_id"]
                self.stdout.write(f"Processing SO {so_id}")

                # Fetch full SO details
                so_detail = self._api_call_with_retry(
                    lambda: client.get(f"books/v3/salesorders/{so_id}")
                )

                if "salesorder" not in so_detail:
                    self.stdout.write(f"SO {so_id} details not found, skipping")
                    continue

                so_data = so_detail["salesorder"]
                deal_number = so_data.get("custom_field_hash", {}).get("cf_deal_id_number")

                if not deal_number:
                    self.stdout.write(f"SO {so_id} has no deal number, skipping")
                    continue

                # Find project by deal_number
                try:
                    project = Project.objects.get(deal_number=deal_number)
                    self.stdout.write(f"Binding SO {so_id} to project {project.name} (deal number {deal_number})")
                except Project.DoesNotExist:
                    self.stdout.write(f"No project found for deal number {deal_number}, skipping SO {so_id}")
                    continue

                total_sos += 1

                # Create SalesOrder
                sales_order, so_created = SalesOrder.objects.update_or_create(
                    zoho_id=so_id,
                    defaults={
                        "project": project,
                        "order_number": so_data["salesorder_number"],
                        "order_date": so_data.get("date"),
                        "incoterm": so_data.get("cf_incoterm", ""),
                    }
                )

                self.stdout.write(f"Created/Updated SO {so_data['salesorder_number']} for project {project.name}")

                for item_data in so_data.get("line_items", []):
                    item_id = item_data["item_id"]
                    self.stdout.write(f"Fetching item {item_id} for SO {so_id}")

                    # Fetch item details
                    item_detail = self._api_call_with_retry(
                        lambda: client.get(f"books/v3/items/{item_id}")
                    )

                    if "item" not in item_detail:
                        continue

                    i_data = item_detail["item"]
                    custom_fields = i_data.get("custom_field_hash", {})

                    # Create or update ZohoProduct
                    product, _ = Product.objects.update_or_create(
                        item_id=item_id,
                        defaults={
                            "name": i_data.get("name", "")[:255],
                            "sku": (i_data.get("sku", "") or "")[:100],
                            "description": i_data.get("description", ""),
                            "unit": (i_data.get("unit", "") or "")[:50],
                            "unit_price": i_data.get("rate"),
                            "brand": (i_data.get("brand", "") or "")[:255],
                            "manufacturer": (i_data.get("manufacturer", "") or "")[:255],
                            "category_name": (i_data.get("category_name", "") or "")[:255],
                            "status": (i_data.get("status", "") or "")[:50],
                            "crm_owner_id": (i_data.get("crm_owner_id", "") or "")[:100],
                            "tax_percentage": i_data.get("tax_percentage", 0),
                            "is_taxable": i_data.get("is_taxable", True),
                            "material": (custom_fields.get("cf_material", "") or "")[:255],
                            "color_finish": (custom_fields.get("cf_finish_color", "") or "")[:100],
                            "dimensions": (custom_fields.get("cf_product_dimension", "") or "")[:255],
                            "notes": custom_fields.get("cf_notes", ""),
                            "hs_code": (i_data.get("hs_code", "") or "")[:50],
                            "origin_country": i_data.get("country_of_origin") or None,
                            "cost_price": i_data.get("purchase_rate", 0),
                            "has_image": bool(i_data.get("image_name")),
                        }
                    )

                    # Create SalesOrderItem
                    SalesOrderItem.objects.update_or_create(
                        sales_order=sales_order,
                        product=product,
                        defaults={
                            "quantity": item_data.get("quantity", 0),
                            "unit": i_data.get("unit", ""),
                            "unit_price": item_data.get("rate", 0),
                            "zoho_line_item_id": item_data.get("line_item_id"),
                        }
                    )

                    self.stdout.write(f"Created/Updated item {i_data.get('name', '')} for SO {so_id}")

                # Update SO with item data - removed, no fields in model

            page += 1

        # Update project SO counts
        self.stdout.write("Updating total sales order counts for all projects...")
        for project in Project.objects.all():
            so_count = SalesOrder.objects.filter(project=project).count()
            # project.total_sales_orders = so_count  # Removed, field not in model
            # project.save()
            self.stdout.write(f"Updated {project.name} with {so_count} sales orders")

        self.stdout.write(f"Processed {total_sos} sales orders and updated project counts")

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