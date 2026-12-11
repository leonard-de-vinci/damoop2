import datetime
import json
import os
import sqlite3

import altair as alt
import pandas as pd
import streamlit as st

from damoop_constants import DAMOOP_CURRENT, LATEST_AS_OF, USD_TO_EUR, get_constants, kwh_per_day

DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "providers.db")

GREEN, ORANGE, RED, GREY = "#2e9e5b", "#e8a33d", "#d64545", "#9e9e9e"

# what the map and the data centers chart can show
DIMENSIONS = {
    "Grid carbon (gCO2/kWh)": "grid_carbon",
    "PUE": "pue",
    "Grid carbon x PUE (gCO2/kWh)": "carbon_with_pue",
    "Server carbon (kg CO2/day)": "server_carbon",   # needs a server size
    "Server price (EUR/day)": "server_price",         # needs a server size
}


def read(query, params=()):
    connection = sqlite3.connect(DATABASE)
    table = pd.read_sql_query(query, connection, params=params)
    connection.close()
    return table


def load_latest(as_of):
    # newest price of every server in every region collected on or before as_of
    latest = read(f"""
        SELECT providers.name AS provider, regions.code AS region, regions.city, countries.name AS country,
               instance_types.name AS server, instance_types.vcpu, instance_types.ram_gb,
               instance_types.watts_per_vcpu, regions.pue, countries.grid_carbon_gco2_per_kwh AS grid_carbon,
               latest.price_per_hour, latest.currency, latest.collected_date, data_source.url AS source
        FROM ({LATEST_AS_OF}) AS latest
        JOIN regions ON latest.region_id = regions.region_id
        JOIN countries ON regions.country_code = countries.country_code
        JOIN instance_types ON latest.instance_id = instance_types.instance_id
        JOIN providers ON regions.provider_id = providers.provider_id
        JOIN data_source ON latest.source_id = data_source.source_id
    """, (as_of,))
    # same unit for everyone so we can compare: euros per day, and kg CO2 per day
    latest["eur_per_day"] = latest.apply(
        lambda row: row["price_per_hour"] * 24 * (USD_TO_EUR if row["currency"] == "USD" else 1), axis=1).round(4)
    latest["kg_co2_per_day"] = latest.apply(
        lambda row: kwh_per_day(row["vcpu"], row["ram_gb"], row["watts_per_vcpu"], row["pue"])
        * row["grid_carbon"] / 1000, axis=1).round(5)
    return latest


def load_regions():
    return read("""
        SELECT providers.name AS provider, regions.code AS region, regions.city, countries.name AS country,
               regions.latitude, regions.longitude, countries.grid_carbon_gco2_per_kwh AS grid_carbon,
               regions.pue, countries.grid_carbon_gco2_per_kwh * regions.pue AS carbon_with_pue
        FROM regions
        JOIN countries ON regions.country_code = countries.country_code
        JOIN providers ON regions.provider_id = providers.provider_id
    """)


def size_label(size):
    return f"{size[0]} vCPU / {size[1]:g} GB"


def choose_dimension(latest, key, label):
    # dimension + server size (only used by the two "server" dimensions)
    col1, col2 = st.columns(2)
    name = col1.selectbox(label, list(DIMENSIONS), index=2, key=key + "_dimension")
    sizes = sorted(set(zip(latest["vcpu"], latest["ram_gb"])))
    size = None
    if DIMENSIONS[name] in ("server_carbon", "server_price"):
        size = col2.selectbox("Server size", sizes, index=sizes.index((2, 4)), format_func=size_label, key=key + "_size")
    return name, size


def data_center_values(regions, latest, dimension, size):
    table = regions.copy()
    column = DIMENSIONS[dimension]
    if column in ("grid_carbon", "pue", "carbon_with_pue"):
        table["value"] = table[column]
        table["server"] = None
        return table

    # for a server dimension: in each data center we take the cheapest server of the chosen size
    same_size = latest[(latest["vcpu"] == size[0]) & (latest["ram_gb"] == size[1])]
    cheapest = same_size.sort_values("eur_per_day").drop_duplicates(["provider", "region"])
    value = "eur_per_day" if column == "server_price" else "kg_co2_per_day"
    cheapest = cheapest[["provider", "region", "server", value]].rename(columns={value: "value"})
    return table.merge(cheapest, on=["provider", "region"], how="left")


def add_colors(table):
    # green = lowest third of the values, orange = middle third, red = highest third
    rank = table["value"].rank(pct=True)
    table["color"] = rank.apply(lambda r: GREEN if r <= 1 / 3 else (ORANGE if r <= 2 / 3 else RED))
    table.loc[table["value"].isna(), "color"] = GREY
    return table


def legend(table):
    parts = []
    for color, name in [(GREEN, "green"), (ORANGE, "orange"), (RED, "red")]:
        values = table[table["color"] == color]["value"]
        if len(values) > 0:
            parts.append(f"{name}: {values.min():.4g} to {values.max():.4g}")
    missing = (table["color"] == GREY).sum()
    if missing:
        parts.append(f"grey: no server of that size ({missing})")
    return ", ".join(parts)


def render():
    if not os.path.exists(DATABASE):
        st.error("providers.db not found, run python3 create_database.py in the providers_db folder first")
        return

    # every result depends on this date: same date = same prices, so results can be reproduced
    as_of = st.date_input("Prices as of", datetime.date.today(), key="providers_as_of").isoformat()
    st.caption(f"Uses the newest price collected on or before {as_of}. Keep this date to get the same results again.")

    latest = load_latest(as_of)
    regions = load_regions()
    if len(latest) == 0:
        st.warning("No prices collected on or before this date")
        return

    tabs = st.tabs(["Overview", "Prices", "Servers", "Data centers", "DaMoOp constants", "Price history", "Sources"])

    with tabs[0]:
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Providers", regions["provider"].nunique())
        col2.metric("Data centers", len(regions))
        col3.metric("Server types", latest["server"].nunique())
        col4.metric("Newest price used", latest["collected_date"].max())

        st.subheader("Data centers on the map")
        dimension, size = choose_dimension(latest, "overview", "Colour by")
        map_data = add_colors(data_center_values(regions, latest, dimension, size))
        st.caption(f"{dimension}{' for ' + size_label(size) if size else ''}. {legend(map_data)}")
        st.map(map_data, latitude="latitude", longitude="longitude", color="color", size=25000)

    with tabs[1]:
        st.subheader("Latest price of each server in each data center")
        col1, col2, col3 = st.columns(3)
        providers = sorted(latest["provider"].unique())
        chosen_providers = col1.multiselect("Provider", providers, default=providers)
        chosen_countries = col2.multiselect("Country", sorted(latest["country"].unique()))
        sizes = sorted(set(zip(latest["vcpu"], latest["ram_gb"])))
        chosen_size = col3.selectbox("Size", sizes, index=sizes.index((2, 4)), format_func=size_label)

        table = latest[latest["provider"].isin(chosen_providers)]
        table = table[(table["vcpu"] == chosen_size[0]) & (table["ram_gb"] == chosen_size[1])]
        if chosen_countries:
            table = table[table["country"].isin(chosen_countries)]
        table = table.sort_values("eur_per_day")
        columns = ["provider", "region", "city", "country", "server", "eur_per_day", "price_per_hour", "currency",
                   "collected_date", "source"]
        st.dataframe(table[columns], hide_index=True, column_config={"source": st.column_config.LinkColumn("source")})

        if len(table) > 0:
            chart = table.copy()
            chart["label"] = chart["provider"] + " " + chart["server"] + " " + chart["city"] + " (" + chart["region"] + ")"
            # horizontal bars sorted from cheapest to most expensive
            bars = alt.Chart(chart).mark_bar().encode(
                x=alt.X("eur_per_day", title="EUR per day"),
                y=alt.Y("label", sort="x", title=None, axis=alt.Axis(labelLimit=320)),
                color="provider")
            st.altair_chart(bars)

    with tabs[2]:
        st.subheader("Server types and their hardware")
        servers = read("""
            SELECT providers.name AS provider, instance_types.name AS server, vcpu, ram_gb, storage_gb, storage_type,
                   network_gbps, cpu, watts_per_vcpu, data_source.url AS source
            FROM instance_types
            JOIN providers ON instance_types.provider_id = providers.provider_id
            JOIN data_source ON instance_types.source_id = data_source.source_id
            ORDER BY vcpu, ram_gb, providers.name
        """)
        st.dataframe(servers, hide_index=True, column_config={"source": st.column_config.LinkColumn("source")})
        st.caption("Empty storage_gb or network_gbps = not published by the provider. "
                   "RAM speed is not published by any of the 4 providers.")

    with tabs[3]:
        st.subheader("Data centers compared")
        dimension, size = choose_dimension(latest, "datacenters", "Compare by")
        table = add_colors(data_center_values(regions, latest, dimension, size))
        table = table.dropna(subset=["value"]).sort_values("value")
        table["label"] = table["provider"] + " " + table["city"] + " (" + table["region"] + ")"
        bars = alt.Chart(table).mark_bar().encode(
            x=alt.X("value", title=dimension),
            y=alt.Y("label", sort="x", title=None, axis=alt.Axis(labelLimit=320)),
            color="provider")
        st.altair_chart(bars)
        shown = ["provider", "region", "city", "country", "grid_carbon", "pue", "carbon_with_pue"]
        if size:
            shown += ["server", "value"]
        st.dataframe(table[shown], hide_index=True)
        st.caption("grid_carbon = gCO2 per kWh of electricity in the country (2025 average). "
                   "carbon_with_pue = grid_carbon x PUE. For the server dimensions, each data center uses "
                   "its cheapest server of the chosen size.")

    with tabs[4]:
        st.subheader("DaMoOp constants for a chosen configuration")
        col1, col2, col3 = st.columns(3)
        provider = col1.selectbox("Provider", sorted(latest["provider"].unique()))
        region = col2.selectbox("Region", sorted(latest[latest["provider"] == provider]["region"].unique()))
        options = latest[(latest["provider"] == provider) & (latest["region"] == region)]
        server = col3.selectbox("Server", sorted(options["server"].unique()))

        connection = sqlite3.connect(DATABASE)
        result = get_constants(connection, provider, region, server, as_of)
        connection.close()

        place = result["data_center"]
        hardware = result["server"]
        st.caption(f"{place['city']}, {place['country']} (PUE {place['pue']}, grid {place['grid_carbon_gco2_per_kwh']} "
                   f"gCO2/kWh). {hardware['vcpu']} vCPU, {hardware['ram_gb']:g} GB RAM. "
                   f"Price collected on {result['price']['collected_date']}.")
        names = {"cssdF": "EUR per server per day", "csrvE": "kg CO2 per server per day",
                 "ccomF": "EUR per GB sent", "ccomE": "kg CO2 per GB sent"}
        columns = st.columns(4)
        for column, (key, label) in zip(columns, names.items()):
            column.metric(f"{key} ({label})", f"{result['constants'][key]:.6g}")
            column.caption(f"DaMoOp today: {DAMOOP_CURRENT[key]}")

        document = dict(result, prices_as_of=as_of)
        st.code(json.dumps(document, indent=2), language="json")
        st.download_button("Download this configuration (JSON)", json.dumps(document, indent=2),
                           file_name=f"constants_{provider}_{region}_{server}_{as_of}.json")

    with tabs[5]:
        st.subheader("All prices collected for one server in one region")
        col1, col2 = st.columns(2)
        # opens on azure B2s in paris because it has prices from several dates
        server_list = sorted(latest["server"].unique())
        server = col1.selectbox("Server ", server_list, index=server_list.index("B2s") if "B2s" in server_list else 0)
        region_list = sorted(latest[latest["server"] == server]["region"].unique())
        default = region_list.index("francecentral") if "francecentral" in region_list else 0
        region = col2.selectbox("Region ", region_list, index=default)
        history = read("""
            SELECT data_source.collected_date, prices.price_per_hour, prices.currency, data_source.title, data_source.url
            FROM prices
            JOIN data_source ON prices.source_id = data_source.source_id
            JOIN regions ON prices.region_id = regions.region_id
            JOIN instance_types ON prices.instance_id = instance_types.instance_id
            WHERE instance_types.name = ? AND regions.code = ?
            ORDER BY data_source.collected_date, prices.price_id
        """, (server, region))
        st.dataframe(history, hide_index=True, column_config={"url": st.column_config.LinkColumn("url")})
        st.caption("A new collection or scraper run adds new rows, the old prices stay. "
                   "The other tabs use the newest one on or before the chosen date.")

    with tabs[6]:
        st.subheader("Where every value comes from")
        sources = read("SELECT source_id, title, url, collected_date FROM data_source ORDER BY source_id")
        st.dataframe(sources, hide_index=True, column_config={"url": st.column_config.LinkColumn("url")})
