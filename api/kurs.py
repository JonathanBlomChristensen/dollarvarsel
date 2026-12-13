"""
GET /api/kurs  –  ditt eget, offentlige API-endepunkt.

Henter USD/NOK fra Twelve Data og svarer med en enkel JSON:
  {"kurs": 10.1234, "endring_prosent": -0.12, "tidspunkt": "...", "marked_apent": true}

Vercel gjør hver .py-fil i mappen api/ om til en egen adresse.
Filen må ha en klasse som heter «handler».
"""

from http.server import BaseHTTPRequestHandler
import json
import os
import urllib.parse
import urllib.request


def redis(*kommando):
    req = urllib.request.Request(
        os.environ["KV_REST_API_URL"],
        data=json.dumps(kommando).encode(),
        headers={"Authorization": f"Bearer {os.environ['KV_REST_API_TOKEN']}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as svar:
        return json.load(svar)["result"]


def hent_grenser():
    """Leser grenselisten fra Upstash Redis. Faller tilbake på GRENSE i Vercel."""
    try:
        lagret = redis("GET", "grenser")
        if lagret is not None:
            return json.loads(lagret)
        gammel = redis("GET", "grense")
        if gammel is not None:
            return [float(gammel)]
    except Exception:
        pass
    return [float(os.environ["GRENSE"])] if os.environ.get("GRENSE") else []


def hent_kurs():
    """Kaller Twelve Data (et annet API) og plukker ut det vi trenger."""
    parametere = urllib.parse.urlencode({
        "symbol": "USD/NOK",
        "timezone": "Europe/Oslo",                # tidspunkter i norsk tid
        "apikey": os.environ["TWELVEDATA_KEY"],   # hentes fra Vercel, ikke fra koden
    })
    with urllib.request.urlopen(f"https://api.twelvedata.com/quote?{parametere}", timeout=10) as svar:
        data = json.load(svar)

    if "close" not in data:                       # Twelve Data svarer med en feilmelding
        raise RuntimeError(data.get("message", "Ukjent feil fra Twelve Data"))

    return {
        "kurs": round(float(data["close"]), 4),
        "endring_prosent": round(float(data.get("percent_change") or 0), 2),
        "tidspunkt": data.get("datetime"),
        "tidsstempel": data.get("last_quote_at") or data.get("timestamp"),  # Unix-sekunder
        "marked_apent": data.get("is_market_open"),
        "grenser": hent_grenser(),
    }


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            data, status = hent_kurs(), 200          # 200 = OK
        except Exception as feil:
            data, status = {"feil": str(feil)}, 502  # 502 = feil hos tjenesten vi spurte

        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        # Vercel kan gjenbruke svaret i 60 sek. Sparer kall mot Twelve Data
        # hvis mange åpner nettsiden samtidig.
        self.send_header("Cache-Control", "s-maxage=30")
        self.end_headers()
        self.wfile.write(body)
