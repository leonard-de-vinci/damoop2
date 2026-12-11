import os
import sqlite3

# paths are relative to this file, so the script works from any folder
FOLDER = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(FOLDER, "providers.db")
SCHEMA = os.path.join(FOLDER, "schema.sql")

# (source_id, title, url, collected_date)
# 1 to 10 = first collection in november, 11 to 22 = 7 and 8 december, 23 to 33 = 11 december (more servers)
data_source = [
    (1, "Azure B1s pricing (azurespeed.com, data from Azure Retail Prices API)", "https://www.azurespeed.com/AzureVmPricing/Standard_B1s", "2026-11-23"),
    (2, "Azure B2s pricing (azurespeed.com, data from Azure Retail Prices API)", "https://www.azurespeed.com/AzureVmPricing/Standard_B2s", "2026-11-23"),
    (3, "AWS t3.medium pricing, Paris (doit.com)", "https://www.doit.com/compute/spot/eu-west-3/t3.medium", "2026-11-23"),
    (4, "AWS t3.medium pricing, Frankfurt (doit.com)", "https://www.doit.com/compute/spot/eu-central-1/t3.medium", "2026-11-23"),
    (5, "AWS t3.medium pricing, London (doit.com)", "https://www.doit.com/compute/spot/eu-west-2/t3.medium", "2026-11-23"),
    (6, "GCP e2-medium pricing (gcloud-compute.com)", "https://gcloud-compute.com/e2-medium.html", "2026-11-23"),
    (7, "Azure bandwidth pricing", "https://azure.microsoft.com/en-us/pricing/details/bandwidth/", "2026-11-09"),
    (8, "AWS EC2 on-demand pricing, data transfer section", "https://aws.amazon.com/ec2/pricing/on-demand/", "2026-11-09"),
    (9, "Google Cloud VPC network pricing", "https://cloud.google.com/vpc/network-pricing", "2026-11-09"),
    (10, "Cloud Carbon Footprint methodology (watts per vCPU, Azure PUE)", "https://www.cloudcarbonfootprint.org/docs/methodology/", "2026-11-09"),
    (11, "Azure B1s pricing, all regions (azurespeed.com)", "https://www.azurespeed.com/AzureVmPricing/Standard_B1s", "2026-12-07"),
    (12, "Azure B2s pricing, all regions (azurespeed.com)", "https://www.azurespeed.com/AzureVmPricing/Standard_B2s", "2026-12-07"),
    (13, "AWS t3.medium pricing and specs, all regions (aws-pricing.com)", "https://aws-pricing.com/t3.medium.html", "2026-12-07"),
    (14, "GCP e2-medium pricing and specs, all regions (gcloud-compute.com)", "https://gcloud-compute.com/e2-medium.html", "2026-12-07"),
    (15, "OVHcloud Public Cloud prices (d2-4, excl. VAT)", "https://www.ovhcloud.com/it/public-cloud/prices/", "2026-12-08"),
    (16, "OVHcloud pricing, network traffic included", "https://us.ovhcloud.com/public-cloud/pricing/", "2026-12-08"),
    (17, "Carbon intensity of electricity by country, 2025 (Our World in Data, from Ember)", "https://github.com/owid/energy-data", "2026-12-08"),
    (18, "Google data center efficiency (PUE per campus and fleet)", "https://www.datacenters.google/efficiency", "2026-12-07"),
    (19, "Cloud PUE comparing AWS, Azure and GCP regions (The New Stack, 2023 data)", "https://thenewstack.io/cloud-pue-comparing-aws-azure-and-gcp-global-regions/", "2026-12-08"),
    (20, "Green computing transparency indicators (OVHcloud PUE 2025)", "https://itnext.io/green-computing-the-transparency-indicators-05b9c751377e", "2026-12-08"),
    (21, "GreenKube power estimation (CCF watts per micro-architecture, OVH average)", "https://greenkubecloud.github.io/GreenKube/docs/power_estimation_methodology.html", "2026-12-08"),
    (22, "OVHcloud regions where d2-4 is available", "https://docs.ovhcloud.com/de/guides/public-cloud/containers-orchestration/managed-kubernetes/datacenters-nodes-storage-flavors", "2026-12-08"),
    (23, "Azure B2ms pricing and specs, all regions (azurespeed.com)", "https://www.azurespeed.com/AzureVmPricing/Standard_B2ms", "2026-12-11"),
    (24, "Azure D2s_v5 pricing and specs, all regions (azurespeed.com)", "https://www.azurespeed.com/AzureVmPricing/Standard_D2s_v5", "2026-12-11"),
    (25, "Azure D4s_v5 pricing and specs, all regions (azurespeed.com)", "https://www.azurespeed.com/AzureVmPricing/Standard_D4s_v5", "2026-12-11"),
    (26, "AWS t3.large pricing and specs, all regions (aws-pricing.com)", "https://aws-pricing.com/t3.large.html", "2026-12-11"),
    (27, "AWS m5.large pricing and specs, all regions (aws-pricing.com)", "https://aws-pricing.com/m5.large.html", "2026-12-11"),
    (28, "AWS m5.xlarge pricing and specs, all regions (aws-pricing.com)", "https://aws-pricing.com/m5.xlarge.html", "2026-12-11"),
    (29, "GCP e2-standard-2 pricing and specs, all regions (gcloud-compute.com)", "https://gcloud-compute.com/e2-standard-2.html", "2026-12-11"),
    (30, "GCP e2-standard-4 pricing and specs, all regions (gcloud-compute.com)", "https://gcloud-compute.com/e2-standard-4.html", "2026-12-11"),
    (31, "GCP n2-standard-2 pricing and specs, all regions (gcloud-compute.com)", "https://gcloud-compute.com/n2-standard-2.html", "2026-12-11"),
    (32, "OVHcloud Public Cloud prices (b3-8, b3-16, excl. VAT)", "https://www.ovhcloud.com/it/public-cloud/prices/", "2026-12-11"),
    (33, "OVHcloud Public Cloud prices, b3-8 storage (50 GB NVMe)", "https://www.ovhcloud.com/en-ca/public-cloud/prices/", "2026-12-09"),
]

# (name, website)
providers = [
    ("Azure", "https://azure.microsoft.com"),
    ("AWS", "https://aws.amazon.com"),
    ("GCP", "https://cloud.google.com"),
    ("OVHcloud", "https://www.ovhcloud.com"),
]

# (country_code, name, grid_carbon_gco2_per_kwh, source_id)
countries = [
    ("AT", "Austria", 116.91, 17),
    ("BE", "Belgium", 149.82, 17),
    ("CH", "Switzerland", 39.22, 17),
    ("DE", "Germany", 329.65, 17),
    ("ES", "Spain", 153.60, 17),
    ("FI", "Finland", 57.47, 17),
    ("FR", "France", 41.44, 17),
    ("GB", "United Kingdom", 217.41, 17),
    ("IE", "Ireland", 256.54, 17),
    ("IT", "Italy", 284.78, 17),
    ("NL", "Netherlands", 253.56, 17),
    ("NO", "Norway", 28.11, 17),
    ("PL", "Poland", 588.60, 17),
    ("SE", "Sweden", 35.26, 17),
]

# (provider, code, city, country_code, latitude, longitude, pue, source_id)
# pue: per region when the provider publishes it, otherwise the provider's average
regions = [
    ("Azure", "francecentral", "Paris", "FR", 48.86, 2.35, 1.185, 10),
    ("Azure", "francesouth", "Marseille", "FR", 43.30, 5.37, 1.185, 10),
    ("Azure", "germanywestcentral", "Frankfurt", "DE", 50.11, 8.68, 1.185, 10),
    ("Azure", "germanynorth", "Berlin", "DE", 52.52, 13.40, 1.185, 10),
    ("Azure", "uksouth", "London", "GB", 51.51, -0.13, 1.185, 10),
    ("Azure", "ukwest", "Cardiff", "GB", 51.48, -3.18, 1.185, 10),
    ("Azure", "northeurope", "Dublin", "IE", 53.35, -6.26, 1.19, 19),
    ("Azure", "westeurope", "Amsterdam", "NL", 52.37, 4.90, 1.185, 10),
    ("Azure", "belgiumcentral", "Brussels", "BE", 50.85, 4.35, 1.185, 10),
    ("Azure", "swedencentral", "Gavle", "SE", 60.67, 17.14, 1.185, 10),
    ("Azure", "norwayeast", "Oslo", "NO", 59.91, 10.75, 1.185, 10),
    ("Azure", "norwaywest", "Stavanger", "NO", 58.97, 5.73, 1.185, 10),
    ("Azure", "switzerlandnorth", "Zurich", "CH", 47.38, 8.54, 1.185, 10),
    ("Azure", "switzerlandwest", "Geneva", "CH", 46.20, 6.14, 1.185, 10),
    ("Azure", "italynorth", "Milan", "IT", 45.46, 9.19, 1.185, 10),
    ("Azure", "spaincentral", "Madrid", "ES", 40.42, -3.70, 1.185, 10),
    ("Azure", "polandcentral", "Warsaw", "PL", 52.23, 21.01, 1.185, 10),
    ("Azure", "austriaeast", "Vienna", "AT", 48.21, 16.37, 1.185, 10),
    ("AWS", "eu-west-3", "Paris", "FR", 48.86, 2.35, 1.12, 19),
    ("AWS", "eu-central-1", "Frankfurt", "DE", 50.11, 8.68, 1.12, 19),
    ("AWS", "eu-west-2", "London", "GB", 51.51, -0.13, 1.12, 19),
    ("AWS", "eu-west-1", "Dublin", "IE", 53.35, -6.26, 1.10, 19),
    ("AWS", "eu-north-1", "Stockholm", "SE", 59.33, 18.07, 1.12, 19),
    ("AWS", "eu-south-1", "Milan", "IT", 45.46, 9.19, 1.12, 19),
    ("AWS", "eu-south-2", "Zaragoza", "ES", 41.65, -0.88, 1.12, 19),
    ("AWS", "eu-central-2", "Zurich", "CH", 47.38, 8.54, 1.12, 19),
    ("GCP", "europe-west9", "Paris", "FR", 48.86, 2.35, 1.09, 18),
    ("GCP", "europe-west3", "Frankfurt", "DE", 50.11, 8.68, 1.09, 18),
    ("GCP", "europe-west10", "Berlin", "DE", 52.52, 13.40, 1.09, 18),
    ("GCP", "europe-west2", "London", "GB", 51.51, -0.13, 1.09, 18),
    ("GCP", "europe-west1", "St. Ghislain", "BE", 50.47, 3.82, 1.08, 18),
    ("GCP", "europe-west4", "Eemshaven", "NL", 53.44, 6.83, 1.07, 18),
    ("GCP", "europe-north1", "Hamina", "FI", 60.57, 27.20, 1.09, 18),
    ("GCP", "europe-north2", "Stockholm", "SE", 59.33, 18.07, 1.09, 18),
    ("GCP", "europe-west6", "Zurich", "CH", 47.38, 8.54, 1.09, 18),
    ("GCP", "europe-west8", "Milan", "IT", 45.46, 9.19, 1.09, 18),
    ("GCP", "europe-west12", "Turin", "IT", 45.07, 7.69, 1.09, 18),
    ("GCP", "europe-southwest1", "Madrid", "ES", 40.42, -3.70, 1.09, 18),
    ("GCP", "europe-central2", "Warsaw", "PL", 52.23, 21.01, 1.09, 18),
    ("OVHcloud", "GRA11", "Gravelines", "FR", 50.99, 2.13, 1.24, 20),
    ("OVHcloud", "SBG5", "Strasbourg", "FR", 48.57, 7.75, 1.24, 20),
    ("OVHcloud", "DE1", "Limburg", "DE", 50.38, 8.06, 1.24, 20),
    ("OVHcloud", "UK1", "London", "GB", 51.48, 0.18, 1.24, 20),
    ("OVHcloud", "WAW1", "Warsaw", "PL", 52.23, 21.01, 1.24, 20),
]

# (provider, name, vcpu, ram_gb, storage_gb, storage_type, network_gbps, cpu, watts_per_vcpu, source_id)
# watts_per_vcpu = min + 50% of (max - min), from CCF
#   azure, gcp e2: cpu changes from one host to another (or not given) so we use the CCF provider average
#   aws t3 and m5: Skylake (0.64 to 4.05 W), gcp n2: Cascade Lake (0.64 to 3.80 W)
#   ovh: GreenKube average for OVH cpus (0.80 to 3.52 W)
# network_gbps for ovh = public network
instance_types = [
    ("Azure", "B1s", 1, 1, 4, "temporary SSD", None, "Intel Xeon (varies by host)", 2.27, 11),
    ("Azure", "B2s", 2, 4, 8, "temporary SSD", None, "Intel Xeon (varies by host)", 2.27, 12),
    ("AWS", "t3.medium", 2, 4, 0, "network disk only (EBS)", 5.0, "Intel Xeon Skylake", 2.345, 13),
    ("GCP", "e2-medium", 2, 4, 0, "network disk only (persistent disk)", 2.0, "Intel Broadwell/Haswell/Skylake or AMD Rome", 2.485, 14),
    ("OVHcloud", "d2-4", 2, 4, 50, "local SSD", 0.25, "not published", 2.159, 15),
    ("Azure", "B2ms", 2, 8, 16, "temporary SSD", None, "Intel Xeon (varies by host)", 2.27, 23),
    ("Azure", "D2s_v5", 2, 8, 0, "network disk only (managed disk)", None, "Intel Xeon (not given by source)", 2.27, 24),
    ("Azure", "D4s_v5", 4, 16, 0, "network disk only (managed disk)", None, "Intel Xeon (not given by source)", 2.27, 25),
    ("AWS", "t3.large", 2, 8, 0, "network disk only (EBS)", 5.0, "Intel Xeon Skylake", 2.345, 26),
    ("AWS", "m5.large", 2, 8, 0, "network disk only (EBS)", 10.0, "Intel Xeon Platinum 8175 (Skylake)", 2.345, 27),
    ("AWS", "m5.xlarge", 4, 16, 0, "network disk only (EBS)", 10.0, "Intel Xeon Platinum 8175 (Skylake)", 2.345, 28),
    ("GCP", "e2-standard-2", 2, 8, 0, "network disk only (persistent disk)", 4.0, "Intel Broadwell/Haswell/Skylake or AMD Rome", 2.485, 29),
    ("GCP", "e2-standard-4", 4, 16, 0, "network disk only (persistent disk)", 8.0, "Intel Broadwell/Haswell/Skylake or AMD Rome", 2.485, 30),
    ("GCP", "n2-standard-2", 2, 8, 0, "network disk only (persistent disk)", 10.0, "Intel Ice Lake or Cascade Lake", 2.22, 31),
    ("OVHcloud", "b3-8", 2, 8, 50, "local NVMe", 0.5, "not published", 2.159, 33),
    ("OVHcloud", "b3-16", 4, 16, None, "local NVMe (size not published)", 1.0, "not published", 2.159, 32),
]

# (provider, instance, region_code, price_per_hour, currency, source_id)
# november collection (3 cities), kept as history
prices_november = [
    ("Azure", "B1s", "francecentral", 0.0118, "USD", 1),
    ("Azure", "B1s", "germanywestcentral", 0.0120, "USD", 1),
    ("Azure", "B1s", "uksouth", 0.0118, "USD", 1),
    ("Azure", "B2s", "francecentral", 0.0472, "USD", 2),
    ("Azure", "B2s", "germanywestcentral", 0.0480, "USD", 2),
    ("Azure", "B2s", "uksouth", 0.0472, "USD", 2),
    ("AWS", "t3.medium", "eu-west-3", 0.0472, "USD", 3),
    ("AWS", "t3.medium", "eu-central-1", 0.0480, "USD", 4),
    ("AWS", "t3.medium", "eu-west-2", 0.0472, "USD", 5),
    ("GCP", "e2-medium", "europe-west9", 0.0389, "USD", 6),
    ("GCP", "e2-medium", "europe-west3", 0.0432, "USD", 6),
    ("GCP", "e2-medium", "europe-west2", 0.0432, "USD", 6),
]

# december collection (all european regions)
azure_b1s = {"francecentral": 0.0118, "francesouth": 0.0169, "germanywestcentral": 0.0120, "germanynorth": 0.0156,
             "uksouth": 0.0118, "ukwest": 0.0118, "northeurope": 0.0113, "westeurope": 0.0120,
             "belgiumcentral": 0.0120, "swedencentral": 0.0108, "norwayeast": 0.0132, "norwaywest": 0.0172,
             "switzerlandnorth": 0.0132, "switzerlandwest": 0.01714, "italynorth": 0.0120, "spaincentral": 0.0114,
             "polandcentral": 0.0120, "austriaeast": 0.0120}
azure_b2s = {"francecentral": 0.0472, "francesouth": 0.0676, "germanywestcentral": 0.0480, "germanynorth": 0.0624,
             "uksouth": 0.0472, "ukwest": 0.0470, "northeurope": 0.0450, "westeurope": 0.0480,
             "belgiumcentral": 0.0480, "swedencentral": 0.0432, "norwayeast": 0.0528, "norwaywest": 0.0686,
             "switzerlandnorth": 0.0528, "switzerlandwest": 0.06866, "italynorth": 0.0480, "spaincentral": 0.0458,
             "polandcentral": 0.0480, "austriaeast": 0.0480}
aws_t3_medium = {"eu-west-3": 0.0472, "eu-central-1": 0.0480, "eu-west-2": 0.0472, "eu-west-1": 0.0456,
                 "eu-north-1": 0.0432, "eu-south-1": 0.0479, "eu-south-2": 0.0456, "eu-central-2": 0.0528}
gcp_e2_medium = {"europe-west9": 0.0389, "europe-west3": 0.0432, "europe-west10": 0.0432, "europe-west2": 0.0432,
                 "europe-west1": 0.0369, "europe-west4": 0.0369, "europe-north1": 0.0369, "europe-north2": 0.0352,
                 "europe-west6": 0.0439, "europe-west8": 0.0389, "europe-west12": 0.0432,
                 "europe-southwest1": 0.0395, "europe-central2": 0.0405}
# ovh has the same price in every european region, in euros without VAT
ovh_d2_4 = {"GRA11": 0.0206, "SBG5": 0.0206, "DE1": 0.0206, "UK1": 0.0206, "WAW1": 0.0206}

# 11 december collection: more server types (2 vCPU / 8 GB and 4 vCPU / 16 GB)
# a server is only added in a region if the source lists a price there
azure_b2ms = {"francecentral": 0.0944, "francesouth": 0.1350, "germanywestcentral": 0.0960, "germanynorth": 0.1250,
              "uksouth": 0.0944, "ukwest": 0.0940, "northeurope": 0.0910, "westeurope": 0.0960,
              "belgiumcentral": 0.0960, "swedencentral": 0.0864, "norwayeast": 0.1060, "norwaywest": 0.1370,
              "switzerlandnorth": 0.1056, "switzerlandwest": 0.13774, "italynorth": 0.0960, "spaincentral": 0.0915,
              "polandcentral": 0.0960, "austriaeast": 0.0960}
azure_d2s_v5 = {"francecentral": 0.1120, "francesouth": 0.1460, "germanywestcentral": 0.1150, "germanynorth": 0.1500,
                "uksouth": 0.1110, "ukwest": 0.1160, "northeurope": 0.1070, "westeurope": 0.1150,
                "belgiumcentral": 0.1150, "swedencentral": 0.1020, "norwayeast": 0.1270, "norwaywest": 0.1640,
                "switzerlandnorth": 0.1270, "switzerlandwest": 0.1640, "italynorth": 0.1120, "spaincentral": 0.1070,
                "polandcentral": 0.1150, "austriaeast": 0.1150}
azure_d4s_v5 = {"francecentral": 0.2240, "francesouth": 0.2910, "germanywestcentral": 0.2300, "germanynorth": 0.2990,
                "uksouth": 0.2220, "ukwest": 0.2320, "northeurope": 0.2140, "westeurope": 0.2300,
                "belgiumcentral": 0.2300, "swedencentral": 0.2040, "norwayeast": 0.2530, "norwaywest": 0.3290,
                "switzerlandnorth": 0.2530, "switzerlandwest": 0.3290, "italynorth": 0.2240, "spaincentral": 0.2140,
                "polandcentral": 0.2300, "austriaeast": 0.2300}
aws_t3_large = {"eu-west-3": 0.0944, "eu-central-1": 0.096, "eu-west-2": 0.0944, "eu-west-1": 0.0912,
                "eu-north-1": 0.0864, "eu-south-1": 0.0958, "eu-south-2": 0.0912, "eu-central-2": 0.1056}
aws_m5_large = {"eu-west-3": 0.112, "eu-central-1": 0.115, "eu-west-2": 0.111, "eu-west-1": 0.107,
                "eu-north-1": 0.102, "eu-south-1": 0.112, "eu-south-2": 0.107, "eu-central-2": 0.127}
aws_m5_xlarge = {"eu-west-3": 0.224, "eu-central-1": 0.23, "eu-west-2": 0.222, "eu-west-1": 0.214,
                 "eu-north-1": 0.204, "eu-south-1": 0.224, "eu-south-2": 0.214, "eu-central-2": 0.253}
gcp_e2_standard_2 = {"europe-west9": 0.0777, "europe-west3": 0.0863, "europe-west10": 0.0863, "europe-west2": 0.0863,
                     "europe-west1": 0.0737, "europe-west4": 0.0738, "europe-north1": 0.0738, "europe-north2": 0.0704,
                     "europe-west6": 0.0878, "europe-west8": 0.0777, "europe-west12": 0.0864,
                     "europe-southwest1": 0.0791, "europe-central2": 0.0811}
gcp_e2_standard_4 = {"europe-west9": 0.1555, "europe-west3": 0.1727, "europe-west10": 0.1727, "europe-west2": 0.1727,
                     "europe-west1": 0.1474, "europe-west4": 0.1475, "europe-north1": 0.1476, "europe-north2": 0.1407,
                     "europe-west6": 0.1756, "europe-west8": 0.1555, "europe-west12": 0.1729,
                     "europe-southwest1": 0.1582, "europe-central2": 0.1622}
# n2 is not available in europe-north2 (stockholm)
gcp_n2_standard_2 = {"europe-west9": 0.1127, "europe-west3": 0.1251, "europe-west10": 0.1251, "europe-west2": 0.1251,
                     "europe-west1": 0.1068, "europe-west4": 0.1069, "europe-north1": 0.1069,
                     "europe-west6": 0.1272, "europe-west8": 0.1127, "europe-west12": 0.1253,
                     "europe-southwest1": 0.1146, "europe-central2": 0.1175}
# ovh: same price everywhere, availability of b3 per region not checked yet
ovh_b3_8 = {"GRA11": 0.0512, "SBG5": 0.0512, "DE1": 0.0512, "UK1": 0.0512, "WAW1": 0.0512}
ovh_b3_16 = {"GRA11": 0.1023, "SBG5": 0.1023, "DE1": 0.1023, "UK1": 0.1023, "WAW1": 0.1023}

prices_december = []
for region, price in azure_b1s.items():
    prices_december.append(("Azure", "B1s", region, price, "USD", 11))
for region, price in azure_b2s.items():
    prices_december.append(("Azure", "B2s", region, price, "USD", 12))
for region, price in aws_t3_medium.items():
    prices_december.append(("AWS", "t3.medium", region, price, "USD", 13))
for region, price in gcp_e2_medium.items():
    prices_december.append(("GCP", "e2-medium", region, price, "USD", 14))
for region, price in ovh_d2_4.items():
    prices_december.append(("OVHcloud", "d2-4", region, price, "EUR", 15))

# (prices dict, provider, server, currency, source_id) for the 11 december collection
new_servers = [
    (azure_b2ms, "Azure", "B2ms", "USD", 23),
    (azure_d2s_v5, "Azure", "D2s_v5", "USD", 24),
    (azure_d4s_v5, "Azure", "D4s_v5", "USD", 25),
    (aws_t3_large, "AWS", "t3.large", "USD", 26),
    (aws_m5_large, "AWS", "m5.large", "USD", 27),
    (aws_m5_xlarge, "AWS", "m5.xlarge", "USD", 28),
    (gcp_e2_standard_2, "GCP", "e2-standard-2", "USD", 29),
    (gcp_e2_standard_4, "GCP", "e2-standard-4", "USD", 30),
    (gcp_n2_standard_2, "GCP", "n2-standard-2", "USD", 31),
    (ovh_b3_8, "OVHcloud", "b3-8", "EUR", 32),
    (ovh_b3_16, "OVHcloud", "b3-16", "EUR", 32),
]
for prices_by_region, provider, server, currency, source in new_servers:
    for region, price in prices_by_region.items():
        prices_december.append((provider, server, region, price, currency, source))

# (provider, transfer_type, price_per_gb, currency, source_id)
# ovh doesn't charge network traffic in europe
transfer_prices = [
    ("Azure", "between_regions", 0.02, "USD", 7),
    ("Azure", "internet", 0.087, "USD", 7),
    ("AWS", "between_regions", 0.02, "USD", 8),
    ("AWS", "internet", 0.09, "USD", 8),
    ("GCP", "between_regions", 0.02, "USD", 9),
    ("GCP", "internet", 0.12, "USD", 9),
    ("OVHcloud", "between_regions", 0.0, "EUR", 16),
    ("OVHcloud", "internet", 0.0, "EUR", 16),
]


# small helpers so the data above can use names (Azure, B2s, francecentral) instead of id numbers
def provider_id(connection, name):
    return connection.execute("SELECT provider_id FROM providers WHERE name = ?", (name,)).fetchone()[0]


def region_id(connection, provider, code):
    query = "SELECT region_id FROM regions WHERE provider_id = ? AND code = ?"
    return connection.execute(query, (provider_id(connection, provider), code)).fetchone()[0]


def instance_id(connection, provider, name):
    query = "SELECT instance_id FROM instance_types WHERE provider_id = ? AND name = ?"
    return connection.execute(query, (provider_id(connection, provider), name)).fetchone()[0]


def insert_prices(connection, rows):
    for provider, instance, region, price, currency, source in rows:
        connection.execute(
            "INSERT INTO prices (instance_id, region_id, price_per_hour, currency, source_id) VALUES (?, ?, ?, ?, ?)",
            (instance_id(connection, provider, instance), region_id(connection, provider, region), price, currency, source))


def create_database():
    # delete the old db so we don't get duplicate rows if we run the script twice
    if os.path.exists(DATABASE):
        os.remove(DATABASE)

    connection = sqlite3.connect(DATABASE)
    # sqlite doesn't check foreign keys by default, this turns it on
    connection.execute("PRAGMA foreign_keys = ON")

    with open(SCHEMA) as file:
        connection.executescript(file.read())

    # order matters: data_source, providers and countries first because the other tables point to them
    connection.executemany("INSERT INTO data_source VALUES (?, ?, ?, ?)", data_source)
    connection.executemany("INSERT INTO providers (name, website) VALUES (?, ?)", providers)
    connection.executemany("INSERT INTO countries VALUES (?, ?, ?, ?)", countries)

    for provider, code, city, country, lat, lon, pue, source in regions:
        connection.execute(
            "INSERT INTO regions (provider_id, code, city, country_code, latitude, longitude, pue, source_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (provider_id(connection, provider), code, city, country, lat, lon, pue, source))

    for provider, name, vcpu, ram, storage, storage_type, network, cpu, watts, source in instance_types:
        connection.execute(
            "INSERT INTO instance_types (provider_id, name, vcpu, ram_gb, storage_gb, storage_type, network_gbps, "
            "cpu, watts_per_vcpu, source_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (provider_id(connection, provider), name, vcpu, ram, storage, storage_type, network, cpu, watts, source))

    # november first then december, same as if we had collected them one after the other
    insert_prices(connection, prices_november)
    insert_prices(connection, prices_december)

    for provider, transfer_type, price, currency, source in transfer_prices:
        connection.execute(
            "INSERT INTO transfer_prices (provider_id, transfer_type, price_per_gb, currency, source_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (provider_id(connection, provider), transfer_type, price, currency, source))

    connection.commit()
    connection.close()


create_database()
print("Database created:", os.path.basename(DATABASE))
print(len(data_source), "sources,", len(providers), "providers,", len(countries), "countries,", len(regions), "regions,",
      len(instance_types), "instance types,", len(prices_november) + len(prices_december), "prices,",
      len(transfer_prices), "transfer prices")
