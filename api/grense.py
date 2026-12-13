"""
/api/grense  –  les eller endre varselgrensen.

  GET  /api/grense                    -> {"grense": 9.8}          (åpen for alle)
  POST /api/grense  {"grense": 9.8}   -> {"grense": 9.8, ...}     (krever nøkkel)

Grensen lagres i Upstash Redis, en liten database som også er et HTTP-API.
Vi sender kommandoer som JSON-lister, f.eks. ["SET", "grense", "9.8"].
"""

from http.server import BaseHTTPRequestHandler
import json
import os
import urllib.request

MIN_GRENSE, MAKS_GRENSE = 5.0, 20.0   # vern mot skrivefeil som 98 i stedet for 9.8


def redis(*kommando):
    """Sender én Redis-kommando til Upstash og returnerer resultatet."""
    req = urllib.request.Request(
        os.environ["KV_REST_API_URL"],
        data=json.dumps(kommando).encode(),
        headers={"Authorization": f"Bearer {os.environ['KV_REST_API_TOKEN']}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as svar:
        return json.load(svar)["result"]


def hent_grense():
    lagret = redis("GET", "grense")
    return float(lagret) if lagret is not None else float(os.environ.get("GRENSE", 0))


class handler(BaseHTTPRequestHandler):
    def svar(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---------- LES ----------
    def do_GET(self):
        try:
            return self.svar(200, {"grense": hent_grense()})
        except Exception as feil:
            return self.svar(502, {"feil": str(feil)})

    # ---------- ENDRE ----------
    def do_POST(self):
        # 1) Autentisering
        if self.headers.get("Authorization") != f"Bearer {os.environ['CRON_SECRET']}":
            return self.svar(401, {"feil": "Feil nøkkel"})

        # 2) Les og valider det som ble sendt inn
        try:
            lengde = int(self.headers.get("Content-Length", 0))
            innhold = json.loads(self.rfile.read(lengde) or b"{}")
            ny = float(str(innhold["grense"]).replace(",", "."))   # godtar både 9,8 og 9.8
        except (KeyError, ValueError, json.JSONDecodeError):
            return self.svar(400, {"feil": 'Send JSON som {"grense": 9.8}'})   # 400 = ugyldig forespørsel

        if not MIN_GRENSE <= ny <= MAKS_GRENSE:
            return self.svar(400, {"feil": f"Grensen må være mellom {MIN_GRENSE} og {MAKS_GRENSE} kr"})

        # 3) Lagre
        try:
            gammel = hent_grense()
            redis("SET", "grense", str(ny))
            return self.svar(200, {"grense": ny, "forrige_grense": gammel, "melding": "Grense oppdatert"})
        except Exception as feil:
            return self.svar(502, {"feil": str(feil)})
