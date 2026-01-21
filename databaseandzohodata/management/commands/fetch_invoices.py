from django.core.management.base import BaseCommand
from databaseandzohodata.models import SalesOrder, SalesOrderItem, Invoice, InvoiceItem, Product
from databaseandzohodata.zoho_client import ZohoClient
import logging
import time
import json
import os

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = "Fetch invoices related to existing sales orders in the database"

    def add_arguments(self, parser):
        parser.add_argument(
            '--use-sample-data',
            action='store_true',
            help='Use sample JSON data instead of live API calls',
        )
        parser.add_argument(
            '--batch-size',
            type=int,
            default=50,
            help='Number of sales orders to process in each batch',
        )

    def handle(self, *args, **options):
        use_sample_data = options['use_sample_data']
        batch_size = options['batch_size']

        self.stdout.write("Starting invoice fetching for existing sales orders...")

        try:
            if use_sample_data:
                self.fetch_from_sample_data()
            else:
                self.fetch_from_api(batch_size)

            self.stdout.write(self.style.SUCCESS("Invoice fetching completed successfully."))

        except Exception as e:
            self.stderr.write(self.style.ERROR(f"Error: {str(e)}"))
            logger.error(f"Invoice fetching failed: {str(e)}")

    def fetch_from_sample_data(self):
        """Fetch invoices from sample JSON data"""
        sample_file = "D:\\pkspacesshipments\\jsons\\sample_invoice_detail.json"

        if not os.path.exists(sample_file):
            self.stderr.write(f"Sample data file not found: {sample_file}")
            return

        with open(sample_file, 'r') as f:
            content = f.read()

        # Remove the extra text at the beginning if present
        if content.startswith("20 objects imported"):
            # Find the start of JSON
            json_start = content.find('{')
            if json_start != -1:
                content = content[json_start:]

        try:
            data = json.loads(content)
        except json.JSONDecodeError as e:
            self.stderr.write(f"JSON parsing error: {str(e)}")
            return

        invoice_data = data.get("invoice", {})
        salesorder_id = invoice_data.get("salesorder_id")

        if not salesorder_id:
            self.stderr.write("No salesorder_id found in sample invoice data")
            return

        # Check if sales order exists in DB
        try:
            sales_order = SalesOrder.objects.get(zoho_id=salesorder_id)
            self.stdout.write(f"Found matching sales order: {sales_order.order_number}")
        except SalesOrder.DoesNotExist:
            self.stderr.write(f"No sales order found with zoho_id: {salesorder_id}")
            return

        # Create invoice
        invoice, created = Invoice.objects.update_or_create(
            invoice_id=invoice_data["invoice_id"],
            defaults={
                "invoice_number": invoice_data["invoice_number"],
                "sales_order": sales_order,
                "export_date": invoice_data["date"],
                "reference_number": invoice_data.get("reference_number"),
            }
        )

        if created:
            self.stdout.write(f"Created invoice: {invoice.invoice_number}")
        else:
            self.stdout.write(f"Updated invoice: {invoice.invoice_number}")

        # Fetch and create packing list items from invoice line items
        self._create_packing_list_items(invoice, invoice_data.get("line_items", []))

    def fetch_from_api(self, batch_size):
        """Fetch invoices from Zoho API for existing sales orders"""
        client = ZohoClient()

        # Get all sales order IDs from database
        sales_orders = list(SalesOrder.objects.all().values_list('zoho_id', flat=True))
        total_so = len(sales_orders)

        if total_so == 0:
            self.stdout.write("No sales orders found in database")
            return

        self.stdout.write(f"Found {total_so} sales orders in database")

        # Create a set for faster lookup
        so_id_set = set(sales_orders)

        # Fetch all invoices and filter by sales order IDs
        invoices_created = 0
        invoices_updated = 0
        page = 1
        per_page = 200  # Max per page

        while True:
            self.stdout.write(f"Fetching invoices page {page}...")

            try:
                invoices_response = self._api_call_with_retry(
                    lambda: client.get("books/v3/invoices", params={"page": page, "per_page": per_page})
                )
            except Exception as e:
                self.stderr.write(f"Failed to fetch invoices page {page}: {str(e)}")
                break

            if "invoices" not in invoices_response or not invoices_response["invoices"]:
                self.stdout.write("No more invoices found.")
                break

            self.stdout.write(f"Found {len(invoices_response['invoices'])} invoices on page {page}")

            for invoice_summary in invoices_response["invoices"]:
                invoice_id = invoice_summary["invoice_id"]

                # Fetch full invoice details
                try:
                    invoice_detail = self._api_call_with_retry(
                        lambda: client.get(f"books/v3/invoices/{invoice_id}")
                    )
                except Exception as e:
                    self.stderr.write(f"Failed to fetch invoice {invoice_id}: {str(e)}")
                    continue

                if "invoice" not in invoice_detail:
                    continue

                inv_data = invoice_detail["invoice"]
                inv_so_id = inv_data.get("salesorder_id")

                # Check if this invoice belongs to one of our sales orders
                if inv_so_id and inv_so_id in so_id_set:
                    try:
                        sales_order = SalesOrder.objects.get(zoho_id=inv_so_id)

                        invoice, created = Invoice.objects.update_or_create(
                            invoice_id=inv_data["invoice_id"],
                            defaults={
                                "invoice_number": inv_data["invoice_number"],
                                "sales_order": sales_order,
                                "export_date": inv_data["date"],
                                "reference_number": inv_data.get("reference_number"),
                            }
                        )

                        if created:
                            invoices_created += 1
                            self.stdout.write(f"Created invoice: {invoice.invoice_number} for SO: {sales_order.order_number}")
                        else:
                            invoices_updated += 1
                            self.stdout.write(f"Updated invoice: {invoice.invoice_number} for SO: {sales_order.order_number}")

                        # Fetch and create packing list items from invoice line items
                        self._create_packing_list_items(invoice, inv_data.get("line_items", []))

                    except SalesOrder.DoesNotExist:
                        # This shouldn't happen since we checked the set, but just in case
                        continue

            page += 1

        self.stdout.write(f"Invoice fetching completed. Created: {invoices_created}, Updated: {invoices_updated}")

    def _create_packing_list_items(self, invoice, line_items):
        """Create invoice items from invoice line items"""
        if not line_items:
            return

        # Get the sales order linked to this invoice
        sales_order = invoice.sales_order
        if not sales_order:
            self.stdout.write(f"Warning: Invoice {invoice.invoice_number} has no associated sales order")
            return

        # Process line items
        for line_item in line_items:
            item_id = line_item.get("item_id")
            if not item_id:
                continue

            # Get product from database
            try:
                product = Product.objects.get(item_id=item_id)
            except Product.DoesNotExist:
                self.stdout.write(f"Warning: Product with item_id {item_id} not found")
                continue

            # Find matching sales order item for this product
            sales_order_item = None
            try:
                sales_order_item = SalesOrderItem.objects.get(
                    sales_order=sales_order,
                    product=product
                )
            except SalesOrderItem.DoesNotExist:
                self.stdout.write(f"Warning: No sales order item found for product {product.name} in SO {sales_order.order_number}")

            # Create invoice item
            quantity = line_item.get("quantity", 0)
            unit_price = line_item.get("rate", 0)
            hs_code = product.hs_code or ""

            invoice_item, item_created = InvoiceItem.objects.update_or_create(
                invoice=invoice,
                product=product,
                defaults={
                    "sales_order_item": sales_order_item,
                    "quantity": quantity,
                    "unit": product.unit or "",
                    "unit_price": unit_price,
                    "hs_code": hs_code[:50],
                    "origin_country": product.origin_country,
                    "net_weight": 0,
                    "gross_weight": 0,
                    "cbm": 0,
                    "zoho_line_item_id": line_item.get("line_item_id", ""),
                }
            )

            if item_created:
                self.stdout.write(f"Created invoice item: {product.name} (qty: {quantity})")
            else:
                self.stdout.write(f"Updated invoice item: {product.name} (qty: {quantity})")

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