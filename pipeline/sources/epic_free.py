import os
import time
import urllib.request
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

STORE = "https://store-content-ipv4.ak.epicgames.com/api/en-US/content/products/"
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "state", "epic_free_cache.json")


def _load_cache():
    try:
        with open(CACHE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _save_cache(payload):
    try:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
    except Exception as exc:
        print("[epic_free] nao consegui gravar o cache: %s" % exc)


def _get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "geekdeal-digest/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))
