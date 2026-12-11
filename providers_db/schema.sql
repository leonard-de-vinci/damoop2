-- every table that has a number in it points to data_source, so we always know where a value comes from
-- if the same page is collected again later, it gets a new row with a new collected_date
CREATE TABLE data_source (
    source_id       INTEGER PRIMARY KEY,
    title           TEXT NOT NULL,
    url             TEXT NOT NULL,
    collected_date  TEXT NOT NULL      -- YYYY-MM-DD
);

CREATE TABLE providers (
    provider_id  INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    website      TEXT
);

-- carbon of the electricity grid depends on the country, not on the provider
CREATE TABLE countries (
    country_code              TEXT PRIMARY KEY,   -- ex: FR, DE
    name                      TEXT NOT NULL,
    grid_carbon_gco2_per_kwh  REAL NOT NULL,      -- grams of CO2 for 1 kWh of electricity (yearly average)
    source_id                 INTEGER REFERENCES data_source(source_id)
);

-- one row = one data center (region) of one provider
CREATE TABLE regions (
    region_id     INTEGER PRIMARY KEY,
    provider_id   INTEGER NOT NULL REFERENCES providers(provider_id),
    code          TEXT NOT NULL,    -- name the provider uses, ex: francecentral, eu-west-3
    city          TEXT NOT NULL,
    country_code  TEXT NOT NULL REFERENCES countries(country_code),
    latitude      REAL,             -- approximate, only used for the map
    longitude     REAL,
    pue           REAL NOT NULL,    -- extra energy used by this data center (cooling etc), 1.10 = +10%
    source_id     INTEGER REFERENCES data_source(source_id)   -- source of the pue
);

-- server types with their hardware, the price is in prices because it depends on the region
CREATE TABLE instance_types (
    instance_id     INTEGER PRIMARY KEY,
    provider_id     INTEGER NOT NULL REFERENCES providers(provider_id),
    name            TEXT NOT NULL,
    vcpu            INTEGER NOT NULL,
    ram_gb          REAL NOT NULL,
    storage_gb      REAL,            -- local disk that comes with the server, 0 = only network disks, NULL = not published
    storage_type    TEXT,
    network_gbps    REAL,            -- max network bandwidth, NULL when the provider doesn't publish it
    cpu             TEXT,
    watts_per_vcpu  REAL NOT NULL,   -- avg power of 1 vCPU at 50% load, depends on the cpu
    source_id       INTEGER REFERENCES data_source(source_id)
);

-- price of one server type in one region, collected at a given date
-- we never update a price, a new collection = new rows, so we keep the history
CREATE TABLE prices (
    price_id        INTEGER PRIMARY KEY,
    instance_id     INTEGER NOT NULL REFERENCES instance_types(instance_id),
    region_id       INTEGER NOT NULL REFERENCES regions(region_id),
    price_per_hour  REAL NOT NULL,   -- on-demand, linux
    currency        TEXT NOT NULL,   -- USD or EUR
    source_id       INTEGER NOT NULL REFERENCES data_source(source_id)
);

-- cost of sending data, same for the whole provider in europe
CREATE TABLE transfer_prices (
    transfer_id    INTEGER PRIMARY KEY,
    provider_id    INTEGER NOT NULL REFERENCES providers(provider_id),
    transfer_type  TEXT NOT NULL,    -- between_regions or internet
    price_per_gb   REAL NOT NULL,
    currency       TEXT NOT NULL,
    source_id      INTEGER REFERENCES data_source(source_id)
);

-- newest price for each server + region (most recent collected_date, if same date the last row added)
-- collected_date is kept in the result so we always know which date a price comes from
-- to reproduce a result later, damoop_constants.LATEST_AS_OF does the same thing for a chosen date
CREATE VIEW latest_prices AS
SELECT prices.*, data_source.collected_date
FROM prices
JOIN data_source ON prices.source_id = data_source.source_id
WHERE prices.price_id = (
    SELECT p2.price_id
    FROM prices p2
    JOIN data_source d2 ON p2.source_id = d2.source_id
    WHERE p2.instance_id = prices.instance_id AND p2.region_id = prices.region_id
    ORDER BY d2.collected_date DESC, p2.price_id DESC
    LIMIT 1
);
