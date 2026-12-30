"""
generate_aviation.py

Genera un aviation.json ESTRUCTURAT (JSON real)
a partir de l'API oficial NOAA Aviation Weather Center.

Aquesta versió:
✅ construeix dicts Python
✅ genera JSON vàlid
✅ compatible amb metar-taf-obs.html
✅ reintents NOAA/AviationWeather
✅ només publica si canvia algun issued METAR/TAF
✅ actualitza data/aviation_last.json com a cache al repo
"""

import json
import os
import requests
import time
from datetime import datetime, timezone

# ─────────────────────────────────────────────
# CONFIGURACIÓ
# ─────────────────────────────────────────────

AIRPORTS = {
    "LEGE": "Girona – Costa Brava",
    "LEBL": "Barcelona – El Prat",
}

METAR_URL = "https://aviationweather.gov/api/data/metar"
TAF_URL   = "https://aviationweather.gov/api/data/taf"

PUBLISH_URL = "https://www.joandecorts.io/update_aviation.php"
PUBLISH_KEY = os.environ.get("AVIATION_PUBLISH_KEY", "")
if not PUBLISH_KEY:
    raise SystemExit("Falta el secret AVIATION_PUBLISH_KEY")
print("SECRET PROTECTION: variable configurada")

CACHE_PATH = os.path.join("data", "aviation_last.json")

# ─────────────────────────────────────────────
# FUNCIONS AUXILIARS
# ─────────────────────────────────────────────

def get_json(url, params, retries=3, timeout=30):
    """Crida NOAA i retorna JSON.

    NOAA/AviationWeather a vegades triga a respondre. Fem alguns reintents
    abans de fallar perquè el workflow no peti per un timeout puntual.
    """
    last_error = None

    for attempt in range(1, retries + 1):
        try:
            r = requests.get(
                url,
                params=params,
                headers={"Accept": "application/json"},
                timeout=timeout
            )
            r.raise_for_status()

            print("STATUS:", r.status_code)
            print("CONTENT-TYPE:", r.headers.get("content-type"))
            print("URL:", r.url)
            print("BODY:", r.text[:300])

            return r.json()
        except requests.exceptions.RequestException as e:
            last_error = e
            print(f"⚠️ Intent {attempt}/{retries} fallit per {url}: {e}")

            if attempt < retries:
                time.sleep(5 * attempt)

    raise last_error


def parse_metar(raw):
    """Converteix el METAR NOAA en un objecte senzill."""
    if not raw:
        return None

    return {
        "issued": raw.get("reportTime"),
        "raw": raw.get("rawOb"),
        "fields": {
            "category": raw.get("fltCat"),
            "visibility_m": 10000 if raw.get("visib") == "6+" else None,
            "ceiling_ft": raw.get("clds", [{}])[0].get("base") if raw.get("clds") else None,
            "wind": {
                "dir": str(raw.get("wdir")).zfill(3) if raw.get("wdir") is not None else None,
                "speed_kt": raw.get("wspd"),
                "gust_kt": None,
            },
            "temp_c": raw.get("temp"),
            "dewpoint_c": raw.get("dewp"),
            "qnh_hpa": raw.get("altim"),
        }
    }


def parse_taf(raw):
    """Converteix el TAF NOAA en objecte simple."""
    if not raw:
        return None

    return {
        "issued": raw.get("issueTime"),
        "raw": raw.get("rawTAF"),
    }


def load_cached_payload():
    """Llegeix data/aviation_last.json si existeix."""
    if not os.path.exists(CACHE_PATH):
        print(f"ℹ️ Cache no trobada: {CACHE_PATH}")
        return None

    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"⚠️ No puc llegir la cache {CACHE_PATH}: {e}")
        return None


def issued_signature(payload):
    """Retorna una signatura estable dels issued METAR/TAF per aeroport."""
    if not payload:
        return None

    signature = []

    for airport in payload.get("airports", []):
        icao = airport.get("icao")
        metar = airport.get("metar") or {}
        taf = airport.get("taf") or {}

        signature.append({
            "icao": icao,
            "metar_issued": metar.get("issued"),
            "taf_issued": taf.get("issued"),
        })

    return sorted(signature, key=lambda x: x.get("icao") or "")


def preserve_latest_reports(payload, cached_payload):
    """Evita regressions temporals METAR/TAF per aeroport."""
    def issued_time(report):
        if not isinstance(report, dict) or not report.get("raw"):
            return None
        try:
            stamp = datetime.fromisoformat(report["issued"].replace("Z", "+00:00"))
            return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
        except (KeyError, TypeError, ValueError, AttributeError):
            return None

    previous = {
        airport["icao"]: airport
        for airport in (cached_payload or {}).get("airports", [])
    }

    for airport in payload["airports"]:
        icao = airport["icao"]
        old_airport = previous.get(icao, {})
        for kind in ("metar", "taf"):
            old = old_airport.get(kind)
            new = airport.get(kind)
            old_time = issued_time(old)
            new_time = issued_time(new)

            if old_time is not None and (new_time is None or new_time <= old_time):
                airport[kind] = old
                if new_time is None or new_time < old_time:
                    print(f"ANTI-ROLLBACK PRO: {icao} {kind.upper()} - conservat {old['issued']}")
            elif new_time is None:
                airport[kind] = None
            else:
                print(f"ANTI-ROLLBACK PRO: {icao} {kind.upper()} - acceptat {new['issued']}")

    return payload


def has_new_data(new_payload, old_payload):
    """Decideix si cal publicar comparant issued METAR/TAF."""
    new_sig = issued_signature(new_payload)
    old_sig = issued_signature(old_payload)

    if old_sig is None:
        print("✅ No hi ha signatura anterior: publico.")
        return True

    if new_sig != old_sig:
        print("✅ Detectat canvi d'issued: publico.")
        print("Anterior:", old_sig)
        print("Nou:", new_sig)
        return True

    print("⏭️ Mateixos issued METAR/TAF: no publico.")
    return False


def save_cache(payload):
    """Guarda la còpia local que després commitejarà el workflow."""
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)

    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"✅ Cache actualitzada: {CACHE_PATH}")


def publish_payload(payload):
    """Publica el JSON a Nominalia amb Auto Retry PRO."""
    retry_status = {500, 501, 502, 503, 504, 520, 521, 522, 523, 524}
    retry_delays = (5, 10, 20, 45)
    max_attempts = 5

    for attempt in range(1, max_attempts + 1):
        print(f"🚀 AUTO RETRY PRO: intent {attempt}/{max_attempts}")
        started_utc = datetime.now(timezone.utc).isoformat()
        started = time.monotonic()
        try:
            r = requests.post(
                PUBLISH_URL,
                params={"key": PUBLISH_KEY},
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=30,
                allow_redirects=False
            )
            status = r.status_code
            print(f"PUBLICATION HTTP: {status}")
            ray = r.headers.get("CF-RAY", "")
            # Accept only the expected Ray ID format; never log arbitrary headers.
            ray_id, sep, edge = ray.partition("-")
            valid_ray = (sep and len(ray_id) == 16 and
                         all(c in "0123456789abcdefABCDEF" for c in ray_id) and
                         len(edge) == 3 and edge.isascii() and edge.isalpha())
            print("=== NETWORK INTELLIGENCE PRO ===")
            print(f"UTC: {started_utc}")
            print(f"ATTEMPT: {attempt}/{max_attempts}")
            print(f"HTTP: {status}")
            print(f"CF-RAY: {ray if valid_ray else 'N/A'}")
            print(f"CF-EDGE: {edge.upper() if valid_ray else 'N/A'}")
            print(f"RESPONSE-TIME: {time.monotonic() - started:.3f} s")
            print("================================")
            if status == 200 and r.text.strip() == "OK":
                print("✅ JSON estructurat publicat correctament")
                return
            if status not in retry_status:
                raise RuntimeError(f"Publicació no confirmada: HTTP {status}")
            reason = f"HTTP {status}"
        except requests.exceptions.SSLError:
            raise RuntimeError("Error SSL: publicació cancel·lada") from None
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            reason = type(exc).__name__
        except requests.exceptions.RequestException:
            raise RuntimeError("Error de publicació no recuperable") from None

        if attempt == max_attempts:
            raise RuntimeError(f"Publicació fallida després de {max_attempts} intents: {reason}")
        delay = retry_delays[attempt - 1]
        print(f"⚠️ Error transitori: {reason}. Reintent en {delay} segons.")
        time.sleep(delay)


# ─────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────

def main():
    airports_out = []

    for icao, name in AIRPORTS.items():
        metar_raw = get_json(METAR_URL, {"ids": icao, "format": "json"})
        taf_raw   = get_json(TAF_URL,   {"ids": icao, "format": "json"})

        metar = parse_metar(metar_raw[0]) if metar_raw else None
        taf   = parse_taf(taf_raw[0])     if taf_raw else None

        airports_out.append({
            "icao": icao,
            "name": name,
            "metar": metar,
            "taf": taf
        })

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "airports": airports_out
    }

    cached_payload = load_cached_payload()
    payload = preserve_latest_reports(payload, cached_payload)

    if not has_new_data(payload, cached_payload):
        return

    publish_payload(payload)
    save_cache(payload)


if __name__ == "__main__":
    main()
