import datetime
import json
import os
import sqlite3

# paths are relative to this file, so it works from any folder (also from damoop's app)
FOLDER = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(FOLDER, "providers.db")
JSON_FILE = os.path.join(FOLDER, "damoop_constants.json")

USD_TO_EUR = 0.92                 # 1 EUR = about 1.09 USD end of november 2026, damoop works in euros
USD_TO_EUR_DATE = "2026-11-30"
WATTS_PER_GB_RAM = 0.392          # from cloud carbon footprint (0.000392 kWh per GB per hour)
NETWORK_KWH_PER_GB = 0.001        # energy to send 1 GB over the network, also from CCF

# values that are hard coded right now in damoop's CostCalculation.jar (calibrated on azure B1s france)
# names: F = financial (euros), E = environmental (kg CO2), srv = server, com = network
# cssdF is actually the price per server per day even if the name says ssd, that's how it is in their code
DAMOOP_CURRENT = {
    "cssdF": 4.3512,
    "csrvE": 0.87671,
    "ccomF": 0.019,
    "ccomE": 0.011,
}

# same idea as the latest_prices view, but only looks at prices collected on or before a chosen date
# (the ? is that date). with the same date we always get the same prices, so a result can be reproduced
LATEST_AS_OF = """
    SELECT prices.*, data_source.collected_date
    FROM prices
    JOIN data_source ON prices.source_id = data_source.source_id
    WHERE prices.price_id = (
        SELECT p2.price_id
        FROM prices p2
        JOIN data_source d2 ON p2.source_id = d2.source_id
        WHERE p2.instance_id = prices.instance_id AND p2.region_id = prices.region_id
          AND d2.collected_date <= ?
        ORDER BY d2.collected_date DESC, p2.price_id DESC
        LIMIT 1
    )
"""


def today():
    return datetime.date.today().isoformat()


def to_euros(price, currency):
    if currency == "USD":
        return price * USD_TO_EUR
    return price


# electricity used by one server in one day, counting the cooling of the data center (pue)
def kwh_per_day(vcpu, ram_gb, watts_per_vcpu, pue):
    watts = vcpu * watts_per_vcpu + ram_gb * WATTS_PER_GB_RAM
    return watts * 24 / 1000 * pue


def get_constants(connection, provider, region_code, server, as_of=None):
    as_of = as_of or today()
    query = f"""
        SELECT latest.price_per_hour, latest.currency, latest.collected_date, price_source.url,
               instance_types.vcpu, instance_types.ram_gb, instance_types.storage_gb, instance_types.storage_type,
               instance_types.network_gbps, instance_types.cpu, instance_types.watts_per_vcpu,
               regions.city, regions.latitude, regions.longitude, regions.pue, pue_source.url,
               countries.name, countries.grid_carbon_gco2_per_kwh, carbon_source.url,
               transfer_prices.price_per_gb, transfer_prices.currency
        FROM ({LATEST_AS_OF}) AS latest
        JOIN data_source AS price_source ON latest.source_id = price_source.source_id
        JOIN regions ON latest.region_id = regions.region_id
        JOIN data_source AS pue_source ON regions.source_id = pue_source.source_id
        JOIN countries ON regions.country_code = countries.country_code
        JOIN data_source AS carbon_source ON countries.source_id = carbon_source.source_id
        JOIN instance_types ON latest.instance_id = instance_types.instance_id
        JOIN providers ON regions.provider_id = providers.provider_id
        JOIN transfer_prices ON transfer_prices.provider_id = providers.provider_id
        WHERE providers.name = ? AND regions.code = ? AND instance_types.name = ?
          AND transfer_prices.transfer_type = 'between_regions'
    """
    row = connection.execute(query, (as_of, provider, region_code, server)).fetchone()
    if row is None:
        return None

    (price, currency, collected_date, price_url,
     vcpu, ram_gb, storage_gb, storage_type, network_gbps, cpu, watts_per_vcpu,
     city, latitude, longitude, pue, pue_url,
     country, grid, carbon_url,
     transfer_price, transfer_currency) = row

    energy = kwh_per_day(vcpu, ram_gb, watts_per_vcpu, pue)

    # grid is in grams per kWh so /1000 to get kg like damoop
    return {
        "provider": provider,
        "server": {
            "name": server, "vcpu": vcpu, "ram_gb": ram_gb, "storage_gb": storage_gb,
            "storage_type": storage_type, "network_gbps": network_gbps, "cpu": cpu,
            "watts_per_vcpu": watts_per_vcpu,
        },
        "data_center": {
            "region": region_code, "city": city, "country": country,
            "latitude": latitude, "longitude": longitude, "pue": pue,
            "grid_carbon_gco2_per_kwh": grid,
        },
        "price": {
            "price_per_hour": price, "currency": currency,
            "collected_date": collected_date, "source": price_url,
        },
        "sources": {"pue": pue_url, "grid_carbon": carbon_url},
        "constants": {
            "cssdF": round(to_euros(price, currency) * 24, 6),                    # euros per server per day
            "csrvE": round(energy * grid / 1000, 6),                              # kg CO2 per server per day
            "ccomF": round(to_euros(transfer_price, transfer_currency), 6),       # euros per GB sent
            "ccomE": round(NETWORK_KWH_PER_GB * grid / 1000, 8),                  # kg CO2 per GB sent
        },
    }


# constants for every server + region that has a price on that date, saved in a json file for the platform
def export_json(connection, filename=JSON_FILE, as_of=None):
    as_of = as_of or today()
    query = f"""
        SELECT providers.name, regions.code, instance_types.name
        FROM ({LATEST_AS_OF}) AS latest
        JOIN regions ON latest.region_id = regions.region_id
        JOIN instance_types ON latest.instance_id = instance_types.instance_id
        JOIN providers ON regions.provider_id = providers.provider_id
        ORDER BY providers.name, regions.code, instance_types.name
    """
    results = []
    for provider, region, server in connection.execute(query, (as_of,)).fetchall():
        results.append(get_constants(connection, provider, region, server, as_of))

    # the dates at the top are what is needed to get the exact same file again later
    document = {
        "generated_on": today(),
        "prices_as_of": as_of,
        "usd_to_eur": {"rate": USD_TO_EUR, "date": USD_TO_EUR_DATE},
        "damoop_current": DAMOOP_CURRENT,
        "configurations": results,
    }
    with open(filename, "w") as file:
        json.dump(document, file, indent=2)
    return len(results)


def print_constants(name, constants):
    print(f"{name:<44} {constants['cssdF']:>10.4f} {constants['csrvE']:>10.5f} "
          f"{constants['ccomF']:>10.4f} {constants['ccomE']:>11.7f}")


if __name__ == "__main__":
    connection = sqlite3.connect(DATABASE)

    print(f"\nPrices as of {today()} (newest price collected on or before this date)")
    print(f"\n{'':<44} {'cssdF':>10} {'csrvE':>10} {'ccomF':>10} {'ccomE':>11}")
    print(f"{'':<44} {'EUR/day':>10} {'kg/day':>10} {'EUR/GB':>10} {'kg/GB':>11}")
    print_constants("DaMoOp today", DAMOOP_CURRENT)

    choices = [
        ("Azure", "francecentral", "B1s"),
        ("Azure", "francecentral", "B2s"),
        ("AWS", "eu-west-3", "t3.medium"),
        ("GCP", "europe-west9", "e2-medium"),
        ("OVHcloud", "GRA11", "d2-4"),
        ("AWS", "eu-west-3", "m5.xlarge"),
        ("GCP", "europe-west3", "e2-standard-4"),
        ("GCP", "europe-central2", "e2-standard-4"),
    ]
    for provider, region, server in choices:
        result = get_constants(connection, provider, region, server)
        if result is None:
            print("No data for", provider, region, server)
        else:
            label = f"{provider} {server} {result['data_center']['city']} ({result['price']['collected_date']})"
            print_constants(label, result["constants"])

    count = export_json(connection)
    print(f"\nSaved constants for {count} configurations in {os.path.basename(JSON_FILE)}")

    connection.close()
