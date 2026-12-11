import os
import sqlite3

from damoop_constants import LATEST_AS_OF

DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "providers.db")

# latest_prices only has ids, so we join the other tables to get the real names
LATEST_CONFIGURATIONS = """
    SELECT providers.name, regions.code, regions.city, countries.name, instance_types.name,
           instance_types.vcpu, instance_types.ram_gb, latest_prices.price_per_hour,
           latest_prices.currency, latest_prices.collected_date
    FROM latest_prices
    JOIN regions ON latest_prices.region_id = regions.region_id
    JOIN countries ON regions.country_code = countries.country_code
    JOIN instance_types ON latest_prices.instance_id = instance_types.instance_id
    JOIN providers ON regions.provider_id = providers.provider_id
"""


def print_rows(rows):
    print(f"{'Provider':<9} {'Region':<19} {'City':<12} {'Country':<15} {'Server':<10} {'vCPU':>4} {'RAM':>4} "
          f"{'Price/h':>8} {'Cur':<4} {'Collected':<10}")
    for provider, code, city, country, server, vcpu, ram, price, currency, date in rows:
        print(f"{provider:<9} {code:<19} {city:<12} {country:<15} {server:<10} {vcpu:>4} {ram:>4g} "
              f"{price:>8.4f} {currency:<4} {date:<10}")


# answers "this data center + this server type"
def find_configuration(connection, region_code, server):
    query = LATEST_CONFIGURATIONS + " WHERE regions.code = ? AND instance_types.name = ?"
    print_rows(connection.execute(query, (region_code, server)).fetchall())


# every 2 vCPU / 4 GB server in one country, cheapest first
def compare_in_country(connection, country, vcpu, ram_gb):
    query = LATEST_CONFIGURATIONS + """
        WHERE countries.name = ? AND instance_types.vcpu = ? AND instance_types.ram_gb = ?
        ORDER BY latest_prices.price_per_hour
    """
    print_rows(connection.execute(query, (country, vcpu, ram_gb)).fetchall())


# all prices ever collected for one server in one region, to see the history
def price_history(connection, region_code, server):
    query = """
        SELECT data_source.collected_date, prices.price_per_hour, prices.currency, data_source.title
        FROM prices
        JOIN data_source ON prices.source_id = data_source.source_id
        JOIN regions ON prices.region_id = regions.region_id
        JOIN instance_types ON prices.instance_id = instance_types.instance_id
        WHERE regions.code = ? AND instance_types.name = ?
        ORDER BY data_source.collected_date
    """
    for date, price, currency, title in connection.execute(query, (region_code, server)).fetchall():
        print(f"{date}  {price:.4f} {currency}  ({title})")


# data centers with the cleanest electricity, grid carbon x pue = gCO2 for 1 kWh used by the servers
def cleanest_regions(connection, limit):
    query = """
        SELECT providers.name, regions.code, regions.city, countries.grid_carbon_gco2_per_kwh, regions.pue,
               countries.grid_carbon_gco2_per_kwh * regions.pue AS carbon_with_pue
        FROM regions
        JOIN countries ON regions.country_code = countries.country_code
        JOIN providers ON regions.provider_id = providers.provider_id
        ORDER BY carbon_with_pue
        LIMIT ?
    """
    print(f"{'Provider':<9} {'Region':<19} {'City':<12} {'Grid g/kWh':>10} {'PUE':>6} {'With PUE':>9}")
    for provider, code, city, grid, pue, total in connection.execute(query, (limit,)).fetchall():
        print(f"{provider:<9} {code:<19} {city:<12} {grid:>10.1f} {pue:>6.3f} {total:>9.1f}")


# same question as find_configuration but with the prices we had on a given date (reproducibility)
def find_configuration_as_of(connection, region_code, server, as_of):
    query = LATEST_CONFIGURATIONS.replace("FROM latest_prices", f"FROM ({LATEST_AS_OF}) AS latest_prices")
    query += " WHERE regions.code = ? AND instance_types.name = ?"
    print_rows(connection.execute(query, (as_of, region_code, server)).fetchall())


def show_sources(connection):
    rows = connection.execute("SELECT source_id, title, url, collected_date FROM data_source").fetchall()
    for source_id, title, url, collected_date in rows:
        print(f"[{source_id}] {title}, {url} (collected {collected_date})")


# this part only runs when we do python3 queries.py
if __name__ == "__main__":
    connection = sqlite3.connect(DATABASE)

    print("\n1. One data center and one server: AWS Frankfurt (eu-central-1), t3.medium\n")
    find_configuration(connection, "eu-central-1", "t3.medium")

    print("\n2. All 2 vCPU / 4 GB servers in France, cheapest first\n")
    compare_in_country(connection, "France", 2, 4)

    print("\n3. Price history: Azure B2s in francecentral\n")
    price_history(connection, "francecentral", "B2s")

    print("\n4. 10 data centers with the cleanest electricity\n")
    cleanest_regions(connection, 10)

    print("\n5. Same server, prices as they were on 2026-11-30 (to reproduce an older result)\n")
    find_configuration_as_of(connection, "francecentral", "B2s", "2026-11-30")

    print("\n6. Sources\n")
    show_sources(connection)

    connection.close()
