"""
/api/grense  –  se, legg til og fjern varselgrenser for USD/NOK.

  GET    /api/grense                       -> {"grenser": [9.5, 9.3]}   (åpen for alle)
  POST   /api/grense  {"grense": 9.3}      -> legger til en grense      (krever nøkkel)
  DELETE /api/grense  {"grense": 9.3}      -> fjerner en grense         (krever nøkkel)

Grensene lagres som en JSON-liste i Upstash Redis under nøkkelen «grenser».
"""

from http.server import BaseHTTPRequestHandler
import json
import os
import urllib.request

MIN_GRENSE, MAKS_GRENSE = 5.0, 20.0   # vern mot skrivefeil som 98 i stedet for 9.8
MAKS_ANTALL = 10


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


def hent_grenser():
    """Leser listen. Har vi ingen liste ennå, bruker vi den gamle enkeltgrensen."""
    lagret = redis("GET", "grenser")
    if lagret is not None:
        return json.loads(lagret)
    gammel = redis("GET", "grense") or os.environ.get("GRENSE")
    return [float(gammel)] if gammel else []


def lagre_grenser(grenser):
    grenser = sorted(set(grenser), reverse=True)   # ingen duplikater, høyeste først
    redis("SET", "grenser", json.dumps(grenser))
    return grenser


class handler(BaseHTTPRequestHandler):
    def svar(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def har_tilgang(self):
        return self.headers.get("Authorization") == f"Bearer {os.environ['CRON_SECRET']}"

    def les_grense(self):
        """Leser {"grense": 9,3} fra forespørselen. Returnerer tallet eller None."""
        try:
            lengde = int(self.headers.get("Content-Length", 0))
            innhold = json.loads(self.rfile.read(lengde) or b"{}")
            return round(float(str(innhold["grense"]).replace(",", ".")), 4)
        except (KeyError, ValueError, json.JSONDecodeError):
            return None

    # ---------- LES ----------
    def do_GET(self):
        try:
            return self.svar(200, {"grenser": hent_grenser()})
        except Exception as feil:
            return self.svar(502, {"feil": str(feil)})

    # ---------- LEGG TIL ----------
    def do_POST(self):
        if not self.har_tilgang():
            return self.svar(401, {"feil": "Feil nøkkel"})

        ny = self.les_grense()
        if ny is None:
            return self.svar(400, {"feil": 'Send JSON som {"grense": 9.3}'})
        if not MIN_GRENSE <= ny <= MAKS_GRENSE:
            return self.svar(400, {"feil": f"Grensen må være mellom {MIN_GRENSE} og {MAKS_GRENSE} kr"})

        try:
            grenser = hent_grenser()
            if ny in grenser:
                return self.svar(409, {"feil": f"{ny} finnes allerede", "grenser": grenser})  # 409 = konflikt
            if len(grenser) >= MAKS_ANTALL:
                return self.svar(400, {"feil": f"Maks {MAKS_ANTALL} grenser"})
            grenser = lagre_grenser(grenser + [ny])
            return self.svar(201, {"melding": f"La til {ny}", "grenser": grenser})          # 201 = opprettet
        except Exception as feil:
            return self.svar(502, {"feil": str(feil)})

    # ---------- FJERN ----------
    def do_DELETE(self):
        if not self.har_tilgang():
            return self.svar(401, {"feil": "Feil nøkkel"})

        fjern = self.les_grense()
        if fjern is None:
            return self.svar(400, {"feil": 'Send JSON som {"grense": 9.3}'})

        try:
            grenser = hent_grenser()
            if fjern not in grenser:
                return self.svar(404, {"feil": f"Fant ingen grense på {fjern}", "grenser": grenser})  # 404 = finnes ikke
            grenser = lagre_grenser([g for g in grenser if g != fjern])
            return self.svar(200, {"melding": f"Fjernet {fjern}", "grenser": grenser})
        except Exception as feil:
            return self.svar(502, {"feil": str(feil)})
