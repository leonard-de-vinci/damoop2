import datetime
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "providers.db")

# official azure api, public and no account needed
# docs: https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices
API_URL = "https://prices.azure.com/api/retail/prices"


def download_prices(sku):
    # only virtual machines, this server size, pay as you go
    api_filter = f"serviceName eq 'Virtual Machines' and armSkuName eq '{sku}' and priceType eq 'Consumption'"
    url = API_URL + "?$filter=" + urllib.parse.quote(api_filter)

    items = []
    # the api gives max 1000 rows per page, NextPageLink is the next page (None at the end)
    while url:
        data = get_page(url)
        items += data["Items"]
        url = data.get("NextPageLink")
        time.sleep(1)  # small pause between pages so azure doesn't block us
    return items


def get_page(url):
    # azure answers 429 (too many requests) if we call it too fast, then we wait and try again
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code != 429:
                raise
            wait = int(error.headers.get("Retry-After") or 10 * (attempt + 1))
            print(f"  azure says too many requests, waiting {wait} s and trying again")
            time.sleep(wait)
    raise Exception("still blocked by azure (429) after 5 tries, wait a few minutes and run again")


def is_linux_on_demand(item):
    # the api also returns windows, spot and low priority prices, we only want normal linux
    if "Windows" in item["productName"]:
        return False
    if "Spot" in item["skuName"] or "Low Priority" in item["skuName"]:
        return False
    return item["unitOfMeasure"] == "1 Hour"


def scrape():
    connection = sqlite3.connect(DATABASE)
    connection.execute("PRAGMA foreign_keys = ON")

    # azure regions and servers already in the database
    regions = dict(connection.execute(
        "SELECT regions.code, regions.region_id FROM regions JOIN providers USING (provider_id) "
        "WHERE providers.name = 'Azure'").fetchall())
    servers = connection.execute(
        "SELECT instance_types.name, instance_types.instance_id FROM instance_types JOIN providers USING (provider_id) "
        "WHERE providers.name = 'Azure'").fetchall()

    # one new data_source row for this run, all the new prices will point to it
    today = datetime.date.today().isoformat()
    cursor = connection.execute(
        "INSERT INTO data_source (title, url, collected_date) VALUES (?, ?, ?)",
        ("Azure Retail Prices API (scraper_azure.py)", API_URL, today))
    source_id = cursor.lastrowid

    added = 0
    for name, instance_id in servers:
        sku = "Standard_" + name
        print("Downloading", sku, "...")
        for item in download_prices(sku):
            if item["armRegionName"] in regions and is_linux_on_demand(item):
                connection.execute(
                    "INSERT INTO prices (instance_id, region_id, price_per_hour, currency, source_id) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (instance_id, regions[item["armRegionName"]], item["retailPrice"], item["currencyCode"], source_id))
                added += 1
        time.sleep(2)  # pause between the two servers too

    if added == 0:
        # nothing found, we don't keep an empty source
        connection.rollback()
        print("No prices found, database not changed")
    else:
        connection.commit()
        print(f"Added {added} new Azure prices (source {source_id}, collected {today})")
    connection.close()


if __name__ == "__main__":
    try:
        scrape()
    except Exception as error:
        # no internet, api down... the database is not changed because we never committed
        print("Scraping failed:", error)
