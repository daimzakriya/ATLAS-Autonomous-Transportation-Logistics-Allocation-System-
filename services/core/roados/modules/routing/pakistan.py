"""Built-in Pakistan corridor graph used when no OSRM server is configured.

HONESTY NOTE: node coordinates are approximate town/interchange locations and edges follow the general alignment of
major corridors (M-9, N-5, M-5, M-4, M-3, M-2, M-1, N-65, GT Road) through hand-placed waypoints. Geometry is
labelled APPROXIMATE_CORRIDOR and is NOT road-accurate. Enable the `routing` compose profile (OSRM with the
OpenStreetMap Pakistan extract) for real road-network geometry. Speeds are planning assumptions for loaded trucks,
not traffic data.
"""
from __future__ import annotations

# Planning speeds for heavy goods vehicles (km/h). Not live traffic.
ROAD_CLASS_SPEED_KPH = {"MOTORWAY": 65.0, "NATIONAL": 50.0, "URBAN": 25.0}

# code: (display name, lat, lon, province)
NODES: dict[str, tuple[str, float, float, str]] = {
    "KHI": ("Karachi", 24.8607, 67.0011, "Sindh"),
    "HYD": ("Hyderabad", 25.3960, 68.3578, "Sindh"),
    "HALA": ("Hala", 25.8147, 68.4227, "Sindh"),
    "SAKRAND": ("Sakrand", 26.1342, 68.2731, "Sindh"),
    "NAWABSHAH": ("Nawabshah", 26.2442, 68.4100, "Sindh"),
    "MORO": ("Moro", 26.6631, 68.0006, "Sindh"),
    "KANDIARO": ("Kandiaro", 27.0590, 68.2100, "Sindh"),
    "KHAIRPUR": ("Khairpur", 27.5295, 68.7592, "Sindh"),
    "SUKKUR": ("Sukkur", 27.7052, 68.8574, "Sindh"),
    "ROHRI": ("Rohri", 27.6919, 68.8955, "Sindh"),
    "GHOTKI": ("Ghotki", 28.0063, 69.3155, "Sindh"),
    "JACOBABAD": ("Jacobabad", 28.2769, 68.4514, "Sindh"),
    "RYK": ("Rahim Yar Khan", 28.4202, 70.2952, "Punjab"),
    "KHANPUR": ("Khanpur", 28.6453, 70.6567, "Punjab"),
    "ZAHIRPIR": ("Zahir Pir", 28.8120, 70.5240, "Punjab"),
    "AHMADPUR": ("Ahmadpur East", 29.1432, 71.2569, "Punjab"),
    "UCH": ("Uch Sharif", 29.2333, 71.0667, "Punjab"),
    "BAHAWALPUR": ("Bahawalpur", 29.3956, 71.6836, "Punjab"),
    "JALALPUR": ("Jalalpur Pirwala", 29.5050, 71.2210, "Punjab"),
    "MULTAN": ("Multan", 30.1575, 71.5249, "Punjab"),
    "KHANEWAL": ("Khanewal", 30.3017, 71.9321, "Punjab"),
    "ABDULHAKEEM": ("Abdul Hakeem", 30.5520, 72.1290, "Punjab"),
    "SAHIWAL": ("Sahiwal", 30.6682, 73.1114, "Punjab"),
    "OKARA": ("Okara", 30.8138, 73.4534, "Punjab"),
    "GOJRA": ("Gojra", 31.1487, 72.6866, "Punjab"),
    "FAISALABAD": ("Faisalabad", 31.4504, 73.1350, "Punjab"),
    "PINDIBHATTIAN": ("Pindi Bhattian", 31.8960, 73.2730, "Punjab"),
    "SHEIKHUPURA": ("Sheikhupura", 31.7131, 73.9783, "Punjab"),
    "LAHORE": ("Lahore", 31.5204, 74.3587, "Punjab"),
    "GUJRANWALA": ("Gujranwala", 32.1877, 74.1945, "Punjab"),
    "SIALKOT": ("Sialkot", 32.4945, 74.5229, "Punjab"),
    "GUJRAT": ("Gujrat", 32.5731, 74.0789, "Punjab"),
    "JHELUM": ("Jhelum", 32.9405, 73.7276, "Punjab"),
    "BHERA": ("Bhera", 32.4822, 72.9083, "Punjab"),
    "KALLARKAHAR": ("Kallar Kahar", 32.7783, 72.6997, "Punjab"),
    "RAWALPINDI": ("Rawalpindi", 33.5651, 73.0169, "Punjab"),
    "ISLAMABAD": ("Islamabad", 33.6844, 73.0479, "Islamabad Capital Territory"),
    "ATTOCK": ("Attock", 33.7660, 72.3609, "Punjab"),
    "NOWSHERA": ("Nowshera", 34.0153, 71.9747, "Khyber Pakhtunkhwa"),
    "PESHAWAR": ("Peshawar", 34.0151, 71.5249, "Khyber Pakhtunkhwa"),
    "SIBI": ("Sibi", 29.5430, 67.8773, "Balochistan"),
    "QUETTA": ("Quetta", 30.1798, 66.9750, "Balochistan"),
}

# (from, to, road class, corridor label, intermediate (lat, lon) waypoints)
EDGES: list[tuple[str, str, str, str, list[tuple[float, float]]]] = [
    ("KHI", "HYD", "MOTORWAY", "M-9 corridor", [(24.95, 67.09), (25.05, 67.40), (25.17, 67.80), (25.30, 68.12)]),
    ("HYD", "HALA", "NATIONAL", "N-5 corridor", [(25.60, 68.38)]),
    ("HALA", "SAKRAND", "NATIONAL", "N-5 corridor", []),
    ("SAKRAND", "NAWABSHAH", "URBAN", "Nawabshah link", []),
    ("SAKRAND", "MORO", "NATIONAL", "N-5 corridor", [(26.40, 68.12)]),
    ("MORO", "KANDIARO", "NATIONAL", "N-5 corridor", [(26.85, 68.10)]),
    ("KANDIARO", "KHAIRPUR", "NATIONAL", "N-5 corridor", [(27.29, 68.51)]),
    ("KHAIRPUR", "SUKKUR", "NATIONAL", "N-5 corridor", [(27.62, 68.82)]),
    ("SUKKUR", "ROHRI", "URBAN", "Indus crossing", []),
    ("ROHRI", "GHOTKI", "MOTORWAY", "M-5 corridor", [(27.86, 69.11)]),
    ("GHOTKI", "RYK", "MOTORWAY", "M-5 corridor", [(28.17, 69.73), (28.31, 70.13)]),
    ("RYK", "ZAHIRPIR", "MOTORWAY", "M-5 corridor", []),
    ("ZAHIRPIR", "UCH", "MOTORWAY", "M-5 corridor", [(29.02, 70.80)]),
    ("UCH", "JALALPUR", "MOTORWAY", "M-5 corridor", []),
    ("JALALPUR", "MULTAN", "MOTORWAY", "M-5 corridor", [(29.85, 71.40)]),
    ("RYK", "KHANPUR", "NATIONAL", "N-5 corridor", []),
    ("KHANPUR", "AHMADPUR", "NATIONAL", "N-5 corridor", []),
    ("AHMADPUR", "BAHAWALPUR", "NATIONAL", "N-5 corridor", []),
    ("BAHAWALPUR", "MULTAN", "NATIONAL", "N-5 corridor", [(29.53, 71.63), (29.85, 71.58)]),
    ("MULTAN", "KHANEWAL", "NATIONAL", "N-5 corridor", []),
    ("KHANEWAL", "SAHIWAL", "NATIONAL", "N-5 corridor", [(30.44, 72.35), (30.53, 72.69)]),
    ("SAHIWAL", "OKARA", "NATIONAL", "N-5 corridor", []),
    ("OKARA", "LAHORE", "NATIONAL", "N-5 corridor", [(31.02, 73.85), (31.30, 74.10)]),
    ("MULTAN", "ABDULHAKEEM", "MOTORWAY", "M-4 corridor", [(30.35, 71.80)]),
    ("ABDULHAKEEM", "GOJRA", "MOTORWAY", "M-4 corridor", [(30.85, 72.40)]),
    ("GOJRA", "FAISALABAD", "MOTORWAY", "M-4 corridor", []),
    ("FAISALABAD", "PINDIBHATTIAN", "MOTORWAY", "M-3 corridor", [(31.68, 73.20)]),
    ("FAISALABAD", "SHEIKHUPURA", "NATIONAL", "Faisalabad-Sheikhupura road", [(31.55, 73.55)]),
    ("PINDIBHATTIAN", "SHEIKHUPURA", "MOTORWAY", "M-2 corridor", [(31.83, 73.62)]),
    ("SHEIKHUPURA", "LAHORE", "MOTORWAY", "M-2 corridor", [(31.62, 74.20)]),
    ("PINDIBHATTIAN", "BHERA", "MOTORWAY", "M-2 corridor", [(32.19, 73.03)]),
    ("BHERA", "KALLARKAHAR", "MOTORWAY", "M-2 corridor", []),
    ("KALLARKAHAR", "ISLAMABAD", "MOTORWAY", "M-2 corridor", [(33.05, 72.72), (33.35, 72.85), (33.60, 72.95)]),
    ("ISLAMABAD", "RAWALPINDI", "URBAN", "Islamabad-Rawalpindi", []),
    ("LAHORE", "GUJRANWALA", "NATIONAL", "GT Road (N-5)", [(31.80, 74.26), (31.97, 74.22)]),
    ("GUJRANWALA", "GUJRAT", "NATIONAL", "GT Road (N-5)", [(32.44, 74.12)]),
    ("GUJRAT", "JHELUM", "NATIONAL", "GT Road (N-5)", [(32.81, 73.86)]),
    ("JHELUM", "RAWALPINDI", "NATIONAL", "GT Road (N-5)", [(33.03, 73.60), (33.25, 73.30)]),
    ("RAWALPINDI", "ATTOCK", "NATIONAL", "GT Road (N-5)", [(33.74, 72.79), (33.82, 72.69)]),
    ("ATTOCK", "NOWSHERA", "NATIONAL", "GT Road (N-5)", [(33.89, 72.24)]),
    ("NOWSHERA", "PESHAWAR", "NATIONAL", "GT Road (N-5)", []),
    ("ISLAMABAD", "PESHAWAR", "MOTORWAY", "M-1 corridor", [(33.80, 72.65), (33.97, 72.32), (34.04, 71.95)]),
    ("GUJRANWALA", "SIALKOT", "NATIONAL", "Gujranwala-Sialkot road", [(32.33, 74.35)]),
    ("SUKKUR", "JACOBABAD", "NATIONAL", "N-65 corridor", [(27.95, 68.64)]),
    ("JACOBABAD", "SIBI", "NATIONAL", "N-65 corridor", [(28.90, 68.10)]),
    ("SIBI", "QUETTA", "NATIONAL", "N-65 corridor", [(29.90, 67.40)]),
]


def city_lookup() -> dict[str, tuple[float, float]]:
    return {name.lower(): (lat, lon) for name, lat, lon, _ in NODES.values()}
