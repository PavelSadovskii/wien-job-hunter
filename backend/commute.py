"""Vienna public transit commute estimator from U2 Lina-Loos-Platz (1220 Wien)."""

from __future__ import annotations

import math
import re
from typing import Any
from urllib.parse import quote_plus

# Default home coordinates: U2 Lina-Loos-Platz, 1220 Wien (Donaustadt)
DEFAULT_HOME_LAT = 48.2294
DEFAULT_HOME_LON = 16.4694
DEFAULT_HOME_LABEL = "U2 Lina-Loos-Platz, 1220 Wien"

# Realistic public transit estimates (minutes door-to-door) from U2 Lina-Loos-Platz
# Line U2 runs directly: Seestadt -> Aspern Nord -> Hausfeldstraße -> Aspernstraße ->
# Lina-Loos-Platz -> Donauspital -> Hardeggasse -> Stadlau -> Donaustadtbrücke ->
# Donaumarina -> Stadion -> Krieau -> Messe-Prater -> Praterstern -> Taborstraße ->
# Schottenring -> Schottentor -> Rathaus -> Volkstheater -> Museumsquartier -> Karlsplatz.
VIENNA_DISTRICTS: dict[str, dict[str, Any]] = {
    "1010": {"name": "1. Innere Stadt", "lat": 48.2082, "lon": 16.3738, "u2_min": 27, "note": "Прямая ветка U2 (Schottentor / Karlsplatz)"},
    "1020": {"name": "2. Leopoldstadt", "lat": 48.2167, "lon": 16.4000, "u2_min": 18, "note": "Прямая ветка U2 (Praterstern / Messe-Prater / Stadion)"},
    "1030": {"name": "3. Landstraße", "lat": 48.1981, "lon": 16.3948, "u2_min": 31, "note": "U2 + пересадка Praterstern / U3"},
    "1040": {"name": "4. Wieden", "lat": 48.1918, "lon": 16.3678, "u2_min": 32, "note": "Прямая ветка U2 до Karlsplatz"},
    "1050": {"name": "5. Margareten", "lat": 48.1879, "lon": 16.3536, "u2_min": 39, "note": "U2 до Karlsplatz + U4/трамвай"},
    "1060": {"name": "6. Mariahilf", "lat": 48.1956, "lon": 16.3502, "u2_min": 36, "note": "U2 до Museumsquartier / Volkstheater"},
    "1070": {"name": "7. Neubau", "lat": 48.2026, "lon": 16.3490, "u2_min": 34, "note": "Прямая ветка U2 (Volkstheater / Rathaus)"},
    "1080": {"name": "8. Josefstadt", "lat": 48.2108, "lon": 16.3474, "u2_min": 33, "note": "Прямая ветка U2 (Rathaus / Schottentor)"},
    "1090": {"name": "9. Alsergrund", "lat": 48.2252, "lon": 16.3563, "u2_min": 35, "note": "U2 до Schottentor / Schottenring"},
    "1100": {"name": "10. Favoriten", "lat": 48.1659, "lon": 16.3824, "u2_min": 44, "note": "U2 + U1 (Praterstern -> Hauptbahnhof/Reumannplatz)"},
    "1110": {"name": "11. Simmering", "lat": 48.1704, "lon": 16.4337, "u2_min": 42, "note": "U2 + S80/U3 через Erdberg/Simmering"},
    "1120": {"name": "12. Meidling", "lat": 48.1745, "lon": 16.3324, "u2_min": 47, "note": "U2 + S-Bahn / U6 через Praterstern"},
    "1130": {"name": "13. Hietzing", "lat": 48.1820, "lon": 16.2902, "u2_min": 56, "note": "U2 + U4 (далеко, ближе к границе 60 мин)"},
    "1140": {"name": "14. Penzing", "lat": 48.2008, "lon": 16.2718, "u2_min": 55, "note": "U2 + U3/U4 (запад Вены)"},
    "1150": {"name": "15. Rudolfsheim-Fünfhaus", "lat": 48.1972, "lon": 16.3282, "u2_min": 43, "note": "U2 + U3 (Westbahnhof)"},
    "1160": {"name": "16. Ottakring", "lat": 48.2124, "lon": 16.3108, "u2_min": 45, "note": "U2 + U3/трамвай"},
    "1170": {"name": "17. Hernals", "lat": 48.2256, "lon": 16.3125, "u2_min": 48, "note": "U2 + трамвай 43 / S45"},
    "1180": {"name": "18. Währing", "lat": 48.2325, "lon": 16.3315, "u2_min": 45, "note": "U2 + трамвай 40/41/42"},
    "1190": {"name": "19. Döbling", "lat": 48.2485, "lon": 16.3485, "u2_min": 44, "note": "U2 + U4 Heiligenstadt"},
    "1200": {"name": "20. Brigittenau", "lat": 48.2356, "lon": 16.3738, "u2_min": 31, "note": "U2 + S-Bahn/U6 (Handelskai / Dresdner Str.)"},
    "1210": {"name": "21. Floridsdorf", "lat": 48.2654, "lon": 16.4021, "u2_min": 33, "note": "Соседний район, автобус 26A/трамвай 26 или U2+U6"},
    "1220": {"name": "22. Donaustadt", "lat": 48.2294, "lon": 16.4694, "u2_min": 12, "note": "Твой район! Рядом с U2 Lina-Loos-Platz"},
    "1230": {"name": "23. Liesing", "lat": 48.1415, "lon": 16.2981, "u2_min": 64, "note": "Юго-запад Вены (~60-70 мин, часто >1 ч)"},
}

# Named neighborhoods & Vienna commuter belt hubs
LANDMARK_COMMUTE: dict[str, tuple[int, str, str]] = {
    "seestadt": (11, "1220", "Прямая ветка U2 (Seestadt, 3 остановки)"),
    "aspern": (8, "1220", "Прямая ветка U2 (Aspernstraße/Aspern Nord)"),
    "donauspital": (7, "1220", "Прямая ветка U2 (1 остановка)"),
    "stadlau": (11, "1220", "Прямая ветка U2 (Stadlau)"),
    "kagran": (20, "1220", "Автобус 26A / U1 Kagran (1220)"),
    "donauzentrum": (20, "1220", "ТЦ Donau Zentrum, 1220 Wien"),
    "donau city": (24, "1220", "U2 + U1 Kaisermühlen / Donau City"),
    "kaisermühlen": (24, "1220", "1220 Wien, Kaisermühlen"),
    "praterstern": (21, "1020", "Прямая ветка U2 до Praterstern"),
    "prater": (19, "1020", "Прямая ветка U2 (Messe-Prater)"),
    "stadion": (15, "1020", "Прямая ветка U2 (Stadion / Stadion Center)"),
    "schottentor": (27, "1010", "Прямая ветка U2 до Schottentor"),
    "karlsplatz": (31, "1010", "Прямая ветка U2 до Karlsplatz"),
    "stephansplatz": (29, "1010", "U2 + 1 остановка / пешком"),
    "hauptbahnhof": (38, "1100", "U2 + U1 / S-Bahn до Wien Hbf"),
    "westbahnhof": (41, "1150", "U2 + U3 до Westbahnhof"),
    "erdberg": (33, "1030", "U2 + U3 Erdberg"),
    "st. marx": (35, "1030", "U2 + S7/трамвай St. Marx"),
    "gasometer": (37, "1110", "U2 + U3 Gasometer"),
    "floridsdorf": (33, "1210", "Соседний 21-й район (Floridsdorf)"),
    "millennium city": (31, "1200", "U2 + S-Bahn Handelskai"),
    "flughafen wien": (49, "Schwechat", "U2 + S7 / автобус до аэропорта"),
    "schwechat": (44, "Schwechat", "Пригород Вены (Schwechat)"),
    "gerasdorf": (35, "NÖ", "Пригород на севере от 1220/1210"),
    "groß-enzersdorf": (25, "NÖ", "Автобус 26A прямо от Aspernstraße"),
    "klosterneuburg": (58, "NÖ", "Пригород Вены (~55-65 мин)"),
    "vösendorf": (62, "NÖ", "SCS / Vösendorf (~60-70 мин)"),
    "brunn am gebirge": (66, "NÖ", "Пригород южнее Вены (>60 мин)"),
    "mödling": (68, "NÖ", "Пригород южнее Вены (>60 мин)"),
    "wiener neudorf": (65, "NÖ", "IZ NÖ-Süd (~65 мин)"),
}

# Other Austrian cities (clearly > 60 min from Vienna)
NON_VIENNA_CITIES = (
    "linz", "graz", "salzburg", "innsbruck", "klagenfurt", "villach",
    "wels", "st. pölten", "dornbirn", "bregenz", "steyr", "feldkirch",
    "leoben", "krems", "traun", "amstetten", "kapfenberg", "hallein",
    "kufstein", "eisenstadt", "oberösterreich", "steiermark", "tirol",
    "vorarlberg", "kärnten", "salzburg", "burgenland", "münchen", "berlin",
    "zürich", "zurich", "frankfurt", "hamburg", "stuttgart", "köln",
)

DISTRICT_NAME_TO_PLZ = {
    "innere stadt": "1010",
    "leopoldstadt": "1020",
    "landstraße": "1030",
    "landstrasse": "1030",
    "wieden": "1040",
    "margareten": "1050",
    "mariahilf": "1060",
    "neubau": "1070",
    "josefstadt": "1080",
    "alsergrund": "1090",
    "favoriten": "1100",
    "simmering": "1110",
    "meidling": "1120",
    "hietzing": "1130",
    "penzing": "1140",
    "rudolfsheim": "1150",
    "fünfhaus": "1150",
    "ottakring": "1160",
    "hernals": "1170",
    "währing": "1180",
    "waehring": "1180",
    "döbling": "1190",
    "doebling": "1190",
    "brigittenau": "1200",
    "floridsdorf": "1210",
    "donaustadt": "1220",
    "liesing": "1230",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def build_route_url(origin_label: str, destination: str) -> str:
    if not destination:
        return ""
    dest = destination if "wien" in destination.lower() or "vienna" in destination.lower() else f"{destination}, Wien, Austria"
    return (
        "https://www.google.com/maps/dir/?api=1"
        f"&origin={quote_plus(origin_label)}"
        f"&destination={quote_plus(dest)}"
        "&travelmode=transit"
    )


def estimate_commute(
    location: str,
    description: str = "",
    is_remote: bool = False,
    home_label: str = DEFAULT_HOME_LABEL,
    home_lat: float = DEFAULT_HOME_LAT,
    home_lon: float = DEFAULT_HOME_LON,
) -> dict[str, Any]:
    """Estimate transit commute time in minutes from U2 Lina-Loos-Platz (or custom home)."""
    if is_remote:
        return {
            "commute_minutes": 0,
            "district": "Remote",
            "commute_note": "Удалённая работа (0 мин в пути)",
            "commute_route_url": "",
            "is_vienna_area": True,
        }

    loc_raw = (location or "").strip()
    combined = f"{loc_raw}\n{(description or '')[:1200]}".lower()
    loc_low = loc_raw.lower()

    is_default_home = abs(home_lat - DEFAULT_HOME_LAT) < 0.015 and abs(home_lon - DEFAULT_HOME_LON) < 0.015

    # 1. Check explicit Vienna postal code (1010 - 1230) in location first, then description
    plz_match = re.search(r"\b(10[1-9]0|11[0-9]0|12[0-3]0)\b", loc_raw)
    if not plz_match:
        plz_match = re.search(r"\b(10[1-9]0|11[0-9]0|12[0-3]0)\b", combined)
    if plz_match:
        plz = plz_match.group(1)
        info = VIENNA_DISTRICTS[plz]
        if is_default_home:
            minutes = info["u2_min"]
            note = f"{info['name']} · {info['note']}"
        else:
            km = haversine_km(home_lat, home_lon, info["lat"], info["lon"])
            minutes = max(10, int(round(8 + km * 3.2)))
            note = f"{info['name']} (~{km:.1f} км по прямой)"
        return {
            "commute_minutes": minutes,
            "district": f"{plz} Wien ({info['name']})",
            "commute_note": note,
            "commute_route_url": build_route_url(home_label, loc_raw or f"{plz} Wien"),
            "is_vienna_area": True,
        }

    # 2. Check specific Vienna landmarks / stations / nearby towns
    for keyword, (mins, dist_code, note) in LANDMARK_COMMUTE.items():
        if keyword in loc_low or (keyword in combined and ("wien" in combined or "vienna" in combined)):
            return {
                "commute_minutes": mins,
                "district": dist_code,
                "commute_note": note,
                "commute_route_url": build_route_url(home_label, loc_raw or keyword),
                "is_vienna_area": True,
            }

    # 3. Check district names in location
    for dname, plz in DISTRICT_NAME_TO_PLZ.items():
        if dname in loc_low or (dname in combined and ("wien" in combined or "vienna" in combined)):
            info = VIENNA_DISTRICTS[plz]
            return {
                "commute_minutes": info["u2_min"],
                "district": f"{plz} Wien ({info['name']})",
                "commute_note": f"{info['name']} · {info['note']}",
                "commute_route_url": build_route_url(home_label, loc_raw or f"{plz} Wien"),
                "is_vienna_area": True,
            }

    # 4. Check generic "Wien" / "Vienna" without district
    if re.search(r"\b(wien|vienna)\b", loc_low):
        # Check district number pattern like "Wien 22" or "22. Bezirk"
        bez = re.search(r"\b([1-9]|1[0-9]|2[0-3])\.\s*bezirk\b|\bwien\s+([1-9]|1[0-9]|2[0-3])\b", combined)
        if bez:
            num = int(bez.group(1) or bez.group(2))
            plz = f"{1000 + num * 10}"
            if plz in VIENNA_DISTRICTS:
                info = VIENNA_DISTRICTS[plz]
                return {
                    "commute_minutes": info["u2_min"],
                    "district": f"{plz} Wien ({info['name']})",
                    "commute_note": f"{info['name']} · {info['note']}",
                    "commute_route_url": build_route_url(home_label, f"{plz} Wien"),
                    "is_vienna_area": True,
                }
        return {
            "commute_minutes": 35,
            "district": "Wien (район не указан)",
            "commute_note": "Вена (среднее ~25–45 мин от U2 Lina-Loos-Platz — проверь адрес)",
            "commute_route_url": build_route_url(home_label, loc_raw or "Wien"),
            "is_vienna_area": True,
        }

    # 5. Check clearly non-Vienna cities
    for city in NON_VIENNA_CITIES:
        if re.search(rf"\b{re.escape(city)}\b", loc_low):
            return {
                "commute_minutes": 150,
                "district": loc_raw or city.title(),
                "commute_note": f"Вне Вены ({loc_raw}) — больше 60 мин в пути",
                "commute_route_url": build_route_url(home_label, loc_raw),
                "is_vienna_area": False,
            }

    # Unknown location
    return {
        "commute_minutes": None,
        "district": loc_raw or "Не указано",
        "commute_note": "Точный адрес не указан — проверь маршрут по ссылке",
        "commute_route_url": build_route_url(home_label, loc_raw) if loc_raw else "",
        "is_vienna_area": True,
    }
