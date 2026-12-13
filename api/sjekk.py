"""
GET /api/sjekk  –  kalles av GitHub Actions hvert 5. minutt.

Sjekker om dollaren akkurat har krysset UNDER grensen din, og sender i så fall
push-varsel via ntfy.

Beskyttet med en hemmelig nøkkel (CRON_SECRET), så ikke hvem som helst kan
kalle den og spamme telefonen din.

Triks for å slippe en database: vi henter de to siste 5-minutterskursene.
Var den forrige over grensen og den nyeste under, har kursen nettopp krysset
grensen, og da varsler vi. Ligger den bare under, gjør vi ingenting.
"""

from http.server import BaseHTTPRequestHandler
import json
import os
import urllib.parse
import urllib.request


def hent_to_siste_kurser():
    parametere = urllib.parse.urlencode({
        "symbol": "USD/NOK",
        "interval": "5min",
        "outputsize": 2,
        "apikey": os.environ["TWELVEDATA_KEY"],
    })
    with urllib.request.urlopen(f"https://api.twelvedata.com/time_series?{parametere}", timeout=10) as svar:
        data = json.load(svar)

    if "values" not in data:
        raise RuntimeError(data.get("message", "Ukjent feil fra Twelve Data"))

    nyeste, forrige = data["values"][0], data["values"][1]   # nyeste kommer først
    return float(nyeste["close"]), float(forrige["close"]), nyeste["datetime"]


def hent_grense():
    """Leser grensen fra Upstash Redis. Faller tilbake på GRENSE i Vercel."""
    try:
        req = urllib.request.Request(
            os.environ["KV_REST_API_URL"],
            data=json.dumps(["GET", "grense"]).encode(),
            headers={"Authorization": f"Bearer {os.environ['KV_REST_API_TOKEN']}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as svar:
            lagret = json.load(svar)["result"]
        if lagret is not None:
            return float(lagret)
    except Exception:
        pass
    return float(os.environ["GRENSE"])


def send_push(tekst):
    req = urllib.request.Request(
        f"https://ntfy.sh/{os.environ['NTFY_EMNE']}",
        data=tekst.encode("utf-8"),
        headers={"Title": "Dollaren er billig!", "Tags": "moneybag", "Priority": "high"},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=10)


class handler(BaseHTTPRequestHandler):
    def svar(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # 1) Autentisering: har den som spør riktig nøkkel?
        if self.headers.get("Authorization") != f"Bearer {os.environ['CRON_SECRET']}":
            return self.svar(401, {"feil": "Ingen tilgang"})   # 401 = ikke autorisert

        try:
            grense = hent_grense()
            nyeste, forrige, tid = hent_to_siste_kurser()

            krysset_under = forrige >= grense > nyeste
            if krysset_under:
                send_push(f"1 USD = {nyeste:.4f} NOK (grense {grense} kr). {tid}")

            return self.svar(200, {
                "kurs": nyeste,
                "forrige": forrige,
                "grense": grense,
                "varsel_sendt": krysset_under,
            })
        except Exception as feil:
            return self.svar(502, {"feil": str(feil)})
