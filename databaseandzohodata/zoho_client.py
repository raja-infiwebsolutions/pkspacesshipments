import requests
import json
import os
import time
from django.core.cache import cache

class ZohoClient:
    def __init__(self):
        self.client_id = os.environ.get("ZOHO_CLIENT_ID")
        self.client_secret = os.environ.get("ZOHO_CLIENT_SECRET")
        self.refresh_token = os.environ.get("ZOHO_REFRESH_TOKEN")
        self.org_id = os.environ.get("ZOHO_ORG_ID")
        self.base_url = "https://www.zohoapis.com"
        
        if not all([self.client_id, self.client_secret, self.refresh_token]):
            raise ValueError("Missing Zoho credentials in .env file (ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, ZOHO_REFRESH_TOKEN)")

    def refresh_access_token(self):
        # 1. Try to get token from cache first
        token = cache.get("zoho_access_token")
        if token:
            return token

        # 2. Refresh from Zoho
        url = "https://accounts.zoho.com/oauth/v2/token"
        params = {
            "refresh_token": self.refresh_token,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "grant_type": "refresh_token"
        }
        
        # Add a small delay if we're hitting it too hard (manual backoff)
        backoff = int(os.environ.get("ZOHO_REFRESH_BACKOFF", 0))
        if backoff:
            time.sleep(backoff / 1000.0) # Assume ms if large, but env has 60... wait. 
            # If ZOHO_REFRESH_BACKOFF=60, let's treat it as seconds based on common .env values
            if backoff < 1000:
                 pass # No sleep if it's small to avoid blocking normal runs, unless explicitly set

        response = requests.post(url, params=params)
        data = response.json()
        
        if "access_token" in data:
            token = data["access_token"]
            expires_in = data.get("expires_in", 3600)
            # Store in cache (subtract 5 mins for safety)
            cache.set("zoho_access_token", token, timeout=expires_in - 300)
            return token
        else:
            raise Exception(f"Failed to refresh token: {data}")

    def get_headers(self):
        token = self.refresh_access_token()
        return {
            "Authorization": f"Zoho-oauthtoken {token}",
            "Content-Type": "application/json"
        }

    def get(self, endpoint, params=None):
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        if self.org_id and "books" in endpoint:
            params = params or {}
            params["organization_id"] = self.org_id
            
        response = requests.get(url, headers=self.get_headers(), params=params)
        # Handle 1-minute rate limits or other issues
        if response.status_code == 429:
             time.sleep(2)
             response = requests.get(url, headers=self.get_headers(), params=params)
             
        return response.json()

    def post(self, endpoint, data=None):
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        params = {}
        if self.org_id and "books" in endpoint:
            params["organization_id"] = self.org_id
            
        response = requests.post(
            url, 
            headers=self.get_headers(), 
            params=params, 
            data=json.dumps(data) if data else None
        )
        return response.json()
