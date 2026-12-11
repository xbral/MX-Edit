"""tone3000.py - TONE3000-Suche und .nam-Download fuer die NAM-Seite.

Nutzt die oeffentlichen Website-Endpunkte von tone3000.com (kein Login): die Such-RPC der
Website, die Modellliste (PostgREST) und den Datei-Endpunkt des Preview-Players. Das ist
NICHT die offizielle API (die OAuth und einen API-Key verlangt) - aendert TONE3000 seine
Website, kann das hier brechen. Der anon-Key unten ist der oeffentliche Schluessel der
Website (Rolle "anon", kein Secret) und liest nur die oeffentlichen Katalogdaten.

Ein Audio-Preview liefert TONE3000 nicht als Datei: der Player rendert das Modell im
Browser mit dem NAM-WASM-Engine. tone_url() oeffnet deshalb die Ton-Seite mit dem
offiziellen Preview-Player.

Downloads landen in einem eigenen Ordner unter dem System-Temp (tempfile), damit Windows,
macOS und Linux gleich funktionieren. drop_temp() raeumt Datei und Ordner wieder ab.
"""
import json, os, shutil, tempfile, time, urllib.error, urllib.parse, urllib.request

SITE = "https://www.tone3000.com"
API = "https://api.tone3000.com/rest/v1"
RPC_SEARCH = API + "/rpc/search_tones_a2"

# Oeffentlicher anon-Key der TONE3000-Website (steht so im Browser-Code der Seite).
ANON_KEY = ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
            "eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Imd6eWJpdW9weGtkeGJ5dG5vamRzIiwicm9sZSI6ImFub24iLCJpYXQiOjE3MzgwODIxNjUs"
            "ImV4cCI6MjA1MzY1ODE2NX0."
            "Gq66BJXjtLsqP2nAGXm9Xb9PAjoeZalWUj66K4nmVSU")
HEADERS = {
    "apikey": ANON_KEY,
    "Authorization": "Bearer " + ANON_KEY,
    "content-profile": "public",
    "Content-Type": "application/json",
    "User-Agent": "MX-Edit",
}
TIMEOUT = 20
MAX_BYTES = 30 * 1024 * 1024   # wie live.NAM_MAX_MB
PAGE_SIZE = 24


class T3KError(Exception):
    pass


def _request(url, payload=None, timeout=TIMEOUT):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=HEADERS,
                                 method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        try:
            msg = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            msg = ""
        raise T3KError("TONE3000: HTTP %d%s" % (e.code, (": " + msg) if msg else ""))
    except (urllib.error.URLError, OSError) as e:
        raise T3KError("TONE3000 is not reachable: %s" % e)


def _json(url, payload=None, timeout=TIMEOUT):
    raw = _request(url, payload, timeout)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise T3KError("TONE3000 returned an invalid reply: %s" % e)


def search(query="", page=1, page_size=PAGE_SIZE, order=None, format="nam"):
    """TONE3000-Captures suchen; liefert die Zeilen der Website-Suche.
    format: 'nam' oder 'ir'. order: 'trending', 'best-match', 'newest', ...
    (ohne Query: trending)."""
    query = (query or "").strip()
    payload = {
        "query_term": query,
        "page_number": max(1, int(page)),
        "page_size": max(1, min(int(page_size), PAGE_SIZE)),
        "order_by": order or ("best-match" if query else "trending"),
        "tag_names": None,
        "make_names": None,
        "gear_filters": None,
        "is_calibrated": False,
        "size_filters": None,
        "usernames": None,
        "platform_filter": "ir" if format == "ir" else "nam",
        "architecture_filter": "2",   # A2 wie der Standard der Website (bei IRs ignoriert)
        "verified_only": False,
    }
    rows = _json(RPC_SEARCH, payload)
    if not isinstance(rows, list):
        raise T3KError("TONE3000 returned an unexpected search reply.")
    return rows


def total(rows):
    return int(rows[0].get("total_count") or 0) if rows else 0


def models(tone_id):
    """Modelle eines Tones (id, name, model_url, architecture_version); oeffentlich lesbar."""
    q = urllib.parse.urlencode({"tone_id": "eq.%d" % int(tone_id),
                                "select": "id,name,model_url,architecture_version"})
    rows = _json(API + "/models?" + q)
    if not isinstance(rows, list):
        raise T3KError("TONE3000 returned an unexpected model list.")
    return rows


def tone_url(tone_id):
    """Ton-Seite mit dem Preview-Player (Laden/Anhoeren im Browser)."""
    return "%s/tones/%d#preview" % (SITE, int(tone_id))


def image_url(tone):
    """Bild des Tones (oder Avatar des Erstellers), sonst None. Die Roh-URL von
    assets.tone3000.com; die CDN-Resize-URL der Seite ist fuer andere Clients gesperrt (403)."""
    images = tone.get("images") or []
    return images[0] if images else tone.get("avatar_url")


def fetch_image(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": HEADERS["User-Agent"]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(4 * 1024 * 1024)
    except (urllib.error.URLError, OSError) as e:
        raise T3KError("Could not load the image: %s" % e)


def download(model, filename=None):
    """Modell-Datei (.nam) ueber den oeffentlichen Datei-Endpunkt des Preview-Players laden.
    Legt einen eigenen Ordner unter tempfile.gettempdir() an und liefert den Dateipfad.
    Der Aufrufer raeumt mit drop_temp() auf."""
    uri = str(model.get("model_url") or "")
    if not uri.startswith("r2://models/"):
        raise T3KError("This model has no downloadable file.")
    name = os.path.basename(uri)
    url = "%s/api/files/models/%d/%s" % (SITE, int(model["id"]), urllib.parse.quote(name))
    data = _request(url, timeout=45)
    if len(data) > MAX_BYTES:
        raise T3KError("The model is too large (%d MB)." % (len(data) // 1048576))
    if not data:
        raise T3KError("TONE3000 returned an empty model file.")
    directory = tempfile.mkdtemp(prefix="mx5-nam-")
    path = os.path.join(directory, filename or name)
    try:
        with open(path, "wb") as f:
            f.write(data)
    except OSError:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return path


def drop_temp(path):
    """Temp-Datei samt eigenem Download-Ordner loeschen (Fehler still ignorieren)."""
    try:
        os.remove(path)
    except OSError:
        pass
    directory = os.path.dirname(path)
    if os.path.basename(directory).startswith("mx5-nam-"):
        try:
            os.rmdir(directory)
        except OSError:
            pass


def clean_stale(max_age=24 * 3600):
    """Alte Download-Ordner eines abgestuerzten Laufs aus dem System-Temp entfernen."""
    root = tempfile.gettempdir()
    now = time.time()
    try:
        entries = os.listdir(root)
    except OSError:
        return
    for name in entries:
        if not name.startswith("mx5-nam-"):
            continue
        path = os.path.join(root, name)
        try:
            if os.path.isdir(path) and now - os.path.getmtime(path) > max_age:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass
