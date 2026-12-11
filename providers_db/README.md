# Cloud providers database (WP2)

SQLite database with cloud server configurations in Europe (Azure, AWS, GCP, OVHcloud). Every value has a source link and a collection date. It is used to get the provider dependent constants of the DaMoOp cost model, and it has a Streamlit page to look at the data, on its own or as a page of the DaMoOp app.

## How to run

```
python3 create_database.py      # builds providers.db with the collected data
python3 queries.py              # example queries
python3 damoop_constants.py     # constants + damoop_constants.json
python3 scraper_azure.py        # optional, adds today's Azure prices from the official API
```

Interface (needs `pip3 install -r requirements.txt` once):

```
python3 -m streamlit run providers_app.py
```

or inside DaMoOp: the "Cloud Providers" page of `streamlit run app.py` (see "DaMoOp page" below).

create_database.py resets the database to the collected data. Run the scraper after it if you want today's Azure prices on top.

## Files

- schema.sql: the 7 tables and the latest_prices view
- create_database.py: creates providers.db and inserts the data
- queries.py: examples (one data center + one server, compare a country, price history, cleanest data centers, prices on an older date, sources)
- damoop_constants.py: the 4 DaMoOp constants for a provider, region and server, and a JSON export of all of them
- scraper_azure.py: gets Azure prices from the Azure Retail Prices API and adds them as new rows
- providers_page.py: the interface (map, prices, servers, data centers, constants, history, sources)
- providers_app.py: runs providers_page.py on its own
- database_schema.drawio: the schema, open it with app.diagrams.net

## Tables

- data_source: title, link and collected_date of every source
- providers: Azure, AWS, GCP, OVHcloud
- countries: carbon of the electricity grid per country (gCO2 per kWh, 2025 average)
- regions: data centers, with city, country, PUE and coordinates for the map
- instance_types: servers with vCPU, RAM, local storage, network bandwidth, cpu and watts per vCPU
- prices: price per hour of one server in one region, one row per collection (history is kept)
- transfer_prices: price per GB sent between regions or to the internet
- latest_prices (view): newest price for each server + region, with its collected_date

## Price history and reproducibility

Prices are never updated. A new collection (by hand or with the scraper) adds a new data_source row with its date, and new price rows pointing to it.

Every result says which date it uses. The constants, the JSON and the interface take an "as of" date (today by default) and use the newest price collected on or before that date (`LATEST_AS_OF` in damoop_constants.py). Running again with the same date gives the same prices. The JSON file also stores the date it was made, the as-of date, the date of each price and the exchange rate used.

## DaMoOp constants

- cssdF (EUR per server per day) = price per hour x 24, in euros
- csrvE (kg CO2 per server per day) = (vcpu x watts per vcpu + ram x 0.392) x 24 / 1000 x PUE x grid carbon / 1000
- ccomF (EUR per GB) = transfer price between regions, in euros
- ccomE (kg CO2 per GB) = 0.001 kWh per GB x grid carbon / 1000

USD prices are converted with 1 USD = 0.92 EUR (end of november 2026).

Each configuration in the JSON has: the server (vCPU, RAM, storage, network, cpu, watts), the data center (region, city, country, coordinates, PUE, grid carbon), the price with its date and source, the sources of the PUE and grid carbon, and the 4 constants.

## Interface

- Overview: map of the data centers. "Colour by" chooses what the colour shows: grid carbon, PUE, grid carbon x PUE, the carbon of a server of a chosen size, or its price. Green = lowest third, orange = middle third, red = highest third, grey = no server of that size there.
- Prices: filter by provider, country and size, with source links
- Servers: all server types and their hardware
- Data centers: same choices as the map, as a sorted chart and a table
- DaMoOp constants: pick a provider, region and server, see the constants and the server / data center characteristics, download the JSON
- Price history: every price collected for one server in one region
- Sources: every reference

For the server dimensions, each data center uses its cheapest server of the chosen size.

## DaMoOp page

To show this as a page of the DaMoOp app, put `cloud_providers.py` in `views/` and add "Cloud Providers" to `app.py` (PAGES list, page_subtitles and the routing at the bottom). The page imports `providers_page.py` from this folder.

## What's in it for now

- 4 providers, 44 data centers in 14 countries
- 16 server types in 4 sizes: 1 vCPU / 1 GB (Azure B1s, what DaMoOp was calibrated on), 2 / 4, 2 / 8 and 4 / 16
- 3 collections: november (3 cities), 7 and 8 december (5 servers, all european regions), 11 december (11 more servers)
- grid carbon from Our World in Data / Ember (same source for every provider)
- PUE per data center when the provider publishes it (Google campuses, AWS and Azure Ireland), otherwise the provider average

## Limits

- only Azure is scraped for now, the other providers are collected by hand
- RAM speed is not published by any of the providers, network bandwidth is not published by Azure for these servers
- OVH b3 servers: same price everywhere, availability in each region not checked yet, storage size of b3-16 not published
- carbon only counts electricity, not the manufacturing of the hardware
