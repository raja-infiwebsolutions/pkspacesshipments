from django.conf import settings
from django.shortcuts import render
from django.http import JsonResponse,request
from .sync_service import ZohoSyncService
from .models import Project, SalesOrder , Country, Invoice
import requests
import json
import os
import time
from django.core.cache import cache
from django.views.decorators.http import require_POST
from django.core.management import call_command
from django.db import transaction
from django.db.utils import IntegrityError


def zoho_index(request):
    """Main index page for Zoho data"""
    return render(request, 'zohodata/index.html')

def sync_zoho(request):
    """Sync data from Zoho"""
    service = ZohoSyncService()
    results = service.sync_sales_orders()

    return JsonResponse({
        'status': 'completed',
        'results': results
    })

def projects_api(request):
    """API endpoint to get all projects with their details"""
    projects = Project.objects.all()
    data = []

    for project in projects:
        project_data = {
            'deal_number': project.deal_number,
            'name': project.name,
            'deal_owner_name': project.deal_owner_name,
            'deal_owner_email': project.deal_owner_email,
            'project_location': project.project_location,
            'project_scope': project.project_scope,
            'total_sales_orders': project.total_sales_orders,
            'sales_orders': []
        }

        # Add sales orders
        for so in project.sales_orders.all():
            so_data = {
                'so_id': so.so_id,
                'so_number': so.so_number,
                'origin_country': so.origin_country,
                'destination_country': so.destination_country,
                'exporter_name': so.exporter_name,
                'buyer_name': so.buyer_name,
                'manufacturer_name': so.manufacturer_name,
                'incoterm': so.incoterm,
                'consignee_name': so.consignee_name,
                'notify_party_name': so.notify_party_name,
                'notify_party_contact': so.notify_party_contact,
                'items': []
            }

            # Add items
            for item in so.items.all():
                item_data = {
                    'item_id': item.item_id,
                    'name': item.name,
                    'description': item.description,
                    'sku': item.sku,
                    'dimensions': item.dimensions,
                    'unit_of_measurement': item.unit_of_measurement,
                    'unit_rate': str(item.unit_rate) if item.unit_rate else None,
                    'color_finish': item.color_finish,
                    'hs_code': item.hs_code,
                    'origin_country': item.origin_country,
                    'manufacturer': item.manufacturer
                }
                so_data['items'].append(item_data)

            project_data['sales_orders'].append(so_data)

        data.append(project_data)

    return JsonResponse({'projects': data})

def sync_all_countries():
    COUNTRY_API_URL = os.getenv("COUNTRY_API_URL")
    headers = {
        "User-Agent": "Django-ZohoData/1.0",
        "Accept": "application/json",
    }

    response = requests.get(COUNTRY_API_URL, headers=headers, timeout=30)
    response.raise_for_status()

    countries_data = response.json()
    print(f"Total countries in API response: {len(countries_data)}")

    country_objects = []

    for item in countries_data:
        # ✅ Correct name
        name = item.get("name", {}).get("common")

        # ✅ Correct ISO codes
        iso2 = item.get("cca2")
        iso3 = item.get("cca3")
        numeric_code = item.get("ccn3", "")

        if not name or not iso2:
            continue

        # ✅ Currency
        currencies = item.get("currencies") or {}
        currency_code = next(iter(currencies.keys()), "")

        # ✅ Phone code
        idd = item.get("idd") or {}
        phone_code = ""
        if idd.get("root") and idd.get("suffixes"):
            phone_code = f"{idd['root']}{idd['suffixes'][0]}"

        region = item.get("region", "")
        subregion = item.get("subregion", "")

        country_objects.append(
            Country(
                name=name,
                iso2_code=iso2,
                iso3_code=iso3 or "",
                numeric_code=numeric_code or "",
                phone_code=phone_code,
                currency_code=currency_code,
                region=region,
                subregion=subregion,
                # is_eu=(region == "Europe"),
                # requires_customs=(iso2 != "US"),
                # is_active=True,
            )
        )

    print(f"Countries to create: {len(country_objects)}")

    Country.objects.bulk_create(
        country_objects,
        ignore_conflicts=True
    )

    return len(country_objects)

def sync_countries_view(request):
    """
    Fetch ALL countries from external API and save to DB.
    Admin / internal use only.
    """
    try:
        count = sync_all_countries()
    except requests.RequestException as e:
        return JsonResponse(
            {"error": f"API request failed: {str(e)}"},
            status=500
        )

    return JsonResponse({
        "status": "success",
        "countries_processed": count
    })

def sync_projects_view(request):
    """Sync projects from Zoho or sample data"""
    use_sample = request.GET.get('use_sample', 'false').lower() == 'true'
    exporter_name = request.GET.get('exporter_name', 'PK SPACES')
    try:
        if use_sample:
            call_command('populate_projects', use_sample_data=True, exporter_name=exporter_name)
        else:
            call_command('populate_projects', exporter_name=exporter_name)
        count = Project.objects.count()
        return JsonResponse({"status": "success", "message": f"Projects synced successfully. Total projects: {count}"})
    except Exception as e:
        import traceback
        error_detail = traceback.format_exc()
        return JsonResponse({"status": "error", "message": f"Sync failed: {str(e)}", "error_detail": error_detail}, status=500)

def sync_products_view(request):
    """Sync products from Zoho or sample data"""
    # Check if sync is already running
    lock_id = "products_sync_lock"
    acquire_lock = lambda: cache.add(lock_id, "true", timeout=60*15) # 15 minute lock
    release_lock = lambda: cache.delete(lock_id)

    if not acquire_lock():
        return JsonResponse({"status": "error", "message": "Sync is already in progress. Please wait."}, status=409)

    # Removed outer transaction to allow incremental saves by the command
    use_sample = request.GET.get('use_sample', 'false').lower() == 'true'
    start_page = int(request.GET.get('page', 1))
    
    try:
        if use_sample:
            call_command('populate_products', use_sample_data=True)
        else:
            call_command('populate_products', start_page=start_page)
        return JsonResponse({"status": "success", "message": "Products synced successfully"})
    except IntegrityError as e:
        return JsonResponse({"status": "error", "message": f"Duplicate product detected: {str(e)}"}, status=400)
    except Exception as e:
        return JsonResponse({"status": "error", "message": f"Sync failed: {str(e)}"}, status=500)
    finally:
        release_lock()

def sync_invoices_view(request):
    """Sync invoices for existing sales orders"""
    use_sample = request.GET.get('use_sample', 'false').lower() == 'true'
    try:
        if use_sample:
            call_command('fetch_invoices', use_sample_data=True)
        else:
            call_command('fetch_invoices')
        return JsonResponse({"status": "success", "message": "Invoices synced"})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)