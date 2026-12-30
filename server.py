# Costco UK Fuel Prices
# Created and developed by Rob Moore
# Copyright (c) 2026 Rob Moore. Licensed under the MIT Licence.

from flask import Flask, jsonify, send_from_directory
from playwright.sync_api import sync_playwright
from datetime import datetime, timezone
from pathlib import Path

import re
import json
import threading
import time


# ==========================================
# CONFIGURATION
# ==========================================

app = Flask(__name__)

ROOT = Path(__file__).resolve().parent

REFRESH_INTERVAL = 300  # Five minutes
DISCOVERY_INTERVAL = 24 * 60 * 60  # Check Costco directory once a day

# Postcodes survive temporary scraping errors and server restarts.
POSTCODE_CACHE_FILE = ROOT / "warehouse_postcodes.json"
try:
    cached_postcodes = json.loads(POSTCODE_CACHE_FILE.read_text(encoding="utf-8"))
    if not isinstance(cached_postcodes, dict):
        cached_postcodes = {}
except (OSError, ValueError):
    cached_postcodes = {}

def remember_postcode(name, postcode):
    if not postcode:
        return
    cached_postcodes[name] = postcode
    temporary = POSTCODE_CACHE_FILE.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(cached_postcodes, indent=2), encoding="utf-8")
        temporary.replace(POSTCODE_CACHE_FILE)
    except OSError as error:
        print("Could not save postcode cache:", error)



# All 23 identified UK Costco fuel stations

LOCATIONS = [
    "Aberdeen",
    "Birmingham",
    "Bristol",
    "Chester",
    "Coventry",
    "Derby",
    "Edinburgh",
    "Gateshead",
    "Glasgow",
    "Gloucester",
    "Haydock",
    "Leeds",
    "Leicester",
    "Liverpool",
    "Manchester",
    "Oldham",
    "Reading",
    "Sheffield",
    "Southampton",
    "Stevenage",
    "Sunbury",
    "Thurrock",
    "Watford"
]


# ==========================================
# DATA STORAGE
# ==========================================

records = {}

for name in LOCATIONS:

    records[name] = {
        "location": name,
        "postcode": cached_postcodes.get(name),
        "phone": None,
        "unleaded": None,
        "premiumUnleaded": None,
        "premiumDiesel": None,
        "weekday": None,
        "saturday": None,
        "sunday": None,
        "updated": None,
        "status": "Waiting",
        "source": (
            "https://www.costco.co.uk/store-finder/" + name
        )
    }


state = {
    "running": False,
    "last_run": None,
    "next_run": None,
    "error": None,
    "discovery_status": "Not yet checked",
    "last_discovery": None
}

lock = threading.Lock()


# ==========================================
# EXTRACT INFORMATION FROM WEBPAGE
# ==========================================

def parse(text, name):

    # Find postcode in Contact Details section

    contact = text.split(
        "Contact Details", 1
    )[-1].split(
        "Warehouse Opening Hours", 1
    )[0]

    postcode = re.search(
        r"\b[A-Z]{1,2}\d[A-Z\d]?\s+\d[A-Z]{2}\b",
        contact,
        re.IGNORECASE
    )

    # Warehouse telephone number from Costco's Contact Details section.
    # Restrict the search to contact details so fuel prices and hours
    # cannot be mistaken for telephone numbers.
    phone = None
    labelled_phone = re.search(
        r"(?:Telephone|Tel(?:ephone)?\.?|Phone(?: Number)?|Call us)"
        r"\s*:?\s*((?:\+44\s*\(0\)?|0)[\d\s()\-]{8,18}\d)",
        contact,
        re.IGNORECASE
    )
    if labelled_phone:
        candidate = labelled_phone.group(1).strip()
        digits = re.sub(r"\D", "", candidate)
        if 10 <= len(digits) <= 13:
            phone = candidate
    if phone is None:
        # Some warehouse pages list the number without a label.
        unlabelled = re.search(
            r"(?<!\d)(0[12378]\d{2,4}[\s-]?\d{3,4}[\s-]?\d{3,4})(?!\d)",
            contact
        )
        if unlabelled:
            candidate = unlabelled.group(1).strip()
            if 10 <= len(re.sub(r"\D", "", candidate)) <= 11:
                phone = candidate

    # Locate fuel station section

    fuel = text.split("Fuel Station", 1)[-1]

    if "Unleaded Petrol" not in fuel:
        raise ValueError(
            "Fuel station information not found"
        )

    # Extract fuel prices

    def price(label):

        match = re.search(
            re.escape(label) +
            r"\s*(\d{2,3}(?:\.\d)?)\b",
            fuel,
            re.IGNORECASE
        )

        if match:
            return float(match.group(1))

        return None

    # Extract opening hours

    def hours(label):

        match = re.search(
            label +
            r"\s*:\s*"
            r"(\d{1,2}:\d{2}\s*-\s*"
            r"\d{1,2}:\d{2})",
            fuel,
            re.IGNORECASE
        )

        if match:

            return re.sub(
                r"\s*-\s*",
                " - ",
                match.group(1)
            )

        return None

    # Build result

    row = {
        "phone": phone,
        "postcode": (
            postcode.group().upper()
            if postcode else None
        ),

        "unleaded": price(
            "Unleaded Petrol"
        ),

        "premiumUnleaded": price(
            "Premium Unleaded Petrol"
        ),

        "premiumDiesel": price(
            "Premium Diesel"
        ),

        "weekday": hours(
            r"Mon\s*-\s*Fri"
        ),

        "saturday": hours(
            r"Sat"
        ),

        "sunday": hours(
            r"Sun"
        )
    }

    # ======================================
    # VALIDATE ESSENTIAL INFORMATION
    # ======================================

    # Require postcode and all three prices.
    # Opening hours are optional.

    required_fields = [
        "unleaded",
        "premiumUnleaded",
        "premiumDiesel"
    ]

    for field in required_fields:

        if row[field] is None:

            raise ValueError(
                "Required information missing: " + field
            )

    # ======================================
    # HANDLE MISSING OPENING HOURS
    # ======================================

    # Gloucester does not currently publish
    # separate fuel station opening hours.

    for field in [
        "weekday",
        "saturday",
        "sunday"
    ]:

        if row[field] is None:
            row[field] = "Not published"

    return row


# ==========================================
# REFRESH ALL LOCATIONS
# ==========================================

def refresh_all():

    with lock:

        if state["running"]:
            return False

        state["running"] = True
        state["error"] = None

        for record in records.values():
            record["status"] = "Checking"

    try:

        with sync_playwright() as playwright:

            browser = playwright.chromium.launch(
                headless=True
            )

            try:

                for name in LOCATIONS:

                    url = records[name]["source"]

                    page = browser.new_page(
                        locale="en-GB"
                    )

                    try:

                        response = page.goto(
                            url,
                            wait_until="domcontentloaded",
                            timeout=45000
                        )

                        if (
                            response is not None
                            and response.status >= 400
                        ):

                            raise ValueError(
                                "HTTP " +
                                str(response.status)
                            )

                        # Wait for Costco's JavaScript
                        # to display the fuel prices.

                        page.get_by_text(
                            "Premium Diesel",
                            exact=True
                        ).first.wait_for(
                            state="visible",
                            timeout=25000
                        )

                        # Read the rendered webpage

                        text = page.locator(
                            "body"
                        ).inner_text(
                            timeout=10000
                        )

                        result = parse(
                            text,
                            name
                        )

                        # Preserve the last known postcode if Costco omits it.
                        if not result.get("postcode"):
                            result["postcode"] = records[name].get("postcode") or cached_postcodes.get(name)
                        remember_postcode(name, result.get("postcode"))

                        # Update successful result

                        with lock:

                            records[name].update(
                                result,
                                updated=(
                                    datetime.now(
                                        timezone.utc
                                    ).isoformat()
                                ),
                                status="OK"
                            )

                    except Exception as error:

                        # Keep previously successful data

                        with lock:

                            records[name]["status"] = (
                                "Error: " +
                                str(error)[:130]
                            )

                    finally:

                        page.close()

            finally:

                browser.close()

    except Exception as error:

        with lock:
            state["error"] = str(error)

    finally:

        with lock:

            state["last_run"] = (
                datetime.now(
                    timezone.utc
                ).isoformat()
            )

            state["next_run"] = (
                datetime.fromtimestamp(
                    time.time() + REFRESH_INTERVAL,
                    timezone.utc
                ).isoformat()
            )

            state["running"] = False

    return True


# ==========================================
# AUTOMATIC DISCOVERY OF NEW FUEL STATIONS
# ==========================================

def directory_names(text):
    """Extract warehouse names from numbered Costco locator results."""
    names = set()
    # The locator lists numbered entries followed by a name and miles.
    pattern = r"(?m)^\s*(?:\d+\s*\n\s*)?([A-Za-z][A-Za-z '&-]{1,55})\s*\(\d+(?:\.\d+)?\s*miles?\)"
    for match in re.finditer(pattern, text, re.IGNORECASE):
        name = match.group(1).strip()
        if name and name.lower() not in ('find a warehouse', 'store details'):
            names.add(name)
    return names


def discover_new_stations():
    """Add only warehouses whose own page confirms a fuel station.

    Existing stations are never deleted on a failed lookup.
    """
    with lock:
        state['discovery_status'] = 'Checking Costco warehouse directory'
    added = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page(locale='en-GB')
                response = page.goto('https://www.costco.co.uk/store-finder',
                                     wait_until='domcontentloaded', timeout=45000)
                if response is not None and response.status >= 400:
                    raise ValueError('Warehouse directory HTTP ' + str(response.status))
                page.wait_for_timeout(4000)
                text = page.locator('body').inner_text(timeout=15000)
                names = directory_names(text)
                # The locator may change its layout; don't treat an empty
                # directory as evidence that any existing site has closed.
                if not names:
                    raise ValueError('No warehouse entries found in directory')
                for name in sorted(names):
                    with lock:
                        known = any(k.casefold() == name.casefold() for k in records)
                    if known:
                        continue
                    warehouse = browser.new_page(locale='en-GB')
                    try:
                        url = 'https://www.costco.co.uk/store-finder/' + name.replace(' ', '%20')
                        reply = warehouse.goto(url, wait_until='domcontentloaded', timeout=45000)
                        if reply is not None and reply.status >= 400:
                            continue
                        warehouse.wait_for_timeout(2000)
                        details = warehouse.locator('body').inner_text(timeout=15000)
                        if 'Fuel Station' not in details or 'Unleaded Petrol' not in details:
                            continue
                        parsed = parse(details, name)
                        record = {
                            'location': name, 'postcode': None, 'phone': None,
                            'unleaded': None, 'premiumUnleaded': None,
                            'premiumDiesel': None, 'weekday': None,
                            'saturday': None, 'sunday': None, 'updated': None,
                            'status': 'Waiting', 'source': url
                        }
                        record.update(parsed)
                        if not record.get('postcode'):
                            record['postcode'] = cached_postcodes.get(name)
                        remember_postcode(name, record.get('postcode'))
                        record['updated'] = datetime.now(timezone.utc).isoformat()
                        record['status'] = 'OK'
                        with lock:
                            if name not in records:
                                records[name] = record
                                LOCATIONS.append(name)
                                added.append(name)
                    except Exception as error:
                        print('Discovery skipped', name, str(error)[:120])
                    finally:
                        warehouse.close()
                page.close()
            finally:
                browser.close()
        with lock:
            state['discovery_status'] = ('Discovery complete; added ' +
                                         str(len(added)) + ' fuel station(s)')
            state['last_discovery'] = datetime.now(timezone.utc).isoformat()
    except Exception as error:
        with lock:
            state['discovery_status'] = 'Discovery unavailable: ' + str(error)[:150]
    return added


def discovery_scheduler():
    while True:
        discover_new_stations()
        time.sleep(DISCOVERY_INTERVAL)


# ==========================================
# AUTOMATIC REFRESH SCHEDULER
# ==========================================

def scheduler():

    while True:

        refresh_all()

        time.sleep(REFRESH_INTERVAL)


# ==========================================
# WEBSITE ROUTES
# ==========================================

@app.get("/")
def index():

    return send_from_directory(
        ROOT,
        "index.html"
    )


@app.get("/api/fuel")
def api():

    with lock:

        return jsonify({
            "rows": list(records.values()),
            **state
        })


@app.post("/api/refresh")
def refresh():

    with lock:

        if state["running"]:

            return jsonify({
                "message": "Refresh already running"
            })

    threading.Thread(
        target=refresh_all,
        daemon=True
    ).start()

    return jsonify({
        "message": "Refresh started"
    })


# ==========================================
# START SERVER
# ==========================================


@app.get("/sw.js")
def service_worker():
    response = send_from_directory(ROOT, "sw.js")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/"
    return response

if __name__ == "__main__":

    threading.Thread(target=discovery_scheduler, daemon=True).start()

    threading.Thread(
        target=scheduler,
        daemon=True
    ).start()

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
        use_reloader=False
    )
