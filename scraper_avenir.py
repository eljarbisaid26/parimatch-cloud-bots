# -*- coding: utf-8 -*-
"""
scraper_avenir.py - Parimatch Cloud & IA
Aspiration 24h/24 des matchs à venir (Pré-match) et des cotes complètes Sisal/MDJS.
Intervalle : toutes les 30 minutes.
"""

import os
import re
import sys
import time
import json
import logging
import unicodedata
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
import requests

try:
    import config
except ImportError:
    config = None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [PREMATCH] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("scraper_avenir")

# --- Configuration Endpoints Sisal / MDJS ---
MDJS_HOST = "https://betting.sjmtech.ma"
MDJS_PREMATCH_BASE = f"{MDJS_HOST}/api/lettura-palinsesto-sport/palinsesto/prematch"
IMAGE_HOST = "https://betting.sjmtech.ma"

# --- Configuration Supabase ---
SUPABASE_URL = (
    os.environ.get("PRONO_SUPABASE_URL") or 
    os.environ.get("SUPABASE_URL") or 
    getattr(config, "SUPABASE_URL", None) or
    "https://dorsvzoopkaqeahlniae.supabase.co"
)
SUPABASE_KEY = (
    os.environ.get("PRONO_SUPABASE_SERVICE_ROLE_KEY") or 
    os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or 
    os.environ.get("SUPABASE_KEY") or
    getattr(config, "SUPABASE_SERVICE_ROLE_KEY", None) or
    getattr(config, "SUPABASE_KEY", None) or
    ""
)

INTERVAL_SEC = 30 * 60  # 30 minutes

def get_client_headers() -> Dict[str, str]:
    return {
        "User-Agent": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "fr-FR,fr;q=0.9,ar;q=0.8,en;q=0.7",
        "Origin": "https://www.coteetsport.ma",
        "Referer": "https://www.coteetsport.ma/"
    }

def get_supabase_headers() -> Dict[str, str]:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates"
    }

def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[-\s]+", "-", text)

def split_teams(desc: str):
    for sep in [" - ", " vs ", " VS ", " v "]:
        if sep in desc:
            p = desc.split(sep, 1)
            return p[0].strip(), p[1].strip()
    return desc.strip(), "Adversaire"

def parse_kickoff(raw_date) -> str:
    if not raw_date:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if isinstance(raw_date, str) and ("T" in raw_date or "-" in raw_date):
        try:
            clean = raw_date.replace("Z", "+00:00").strip()
            dt = datetime.fromisoformat(clean)
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            return raw_date[:19] + "Z" if len(raw_date) >= 19 else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        val = float(raw_date)
        ts_sec = (val / 1000.0) if val > 1e11 else val
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts_sec))
    except Exception:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def build_duo_image(sisal_id: str) -> str:
    return f"{IMAGE_HOST}/ns-images/duo/ma/{sisal_id}.png"

def absolute_url(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return f"{IMAGE_HOST}{path if path.startswith('/') else '/' + path}"

def categorize_market(str_val: str) -> str:
    rules = [
        (re.compile(r"MI-?TEMPS|1ERE|2EME|1ÈRE|2ÈME|HALFTIME", re.I), "Mi-temps"),
        (re.compile(r"SCORE EXACT|SCORE CORRECT|RESULTAT EXACT", re.I), "Scores"),
        (re.compile(r"JOUEUR|BUTEUR|MARQUEUR|CARTON|TIRS|CORNER", re.I), "Joueurs & stats"),
        (re.compile(r"BUT|GOAL|OVER|UNDER|PLUS DE|MOINS DE|TOTAL|LES DEUX", re.I), "Buts"),
        (re.compile(r"1X2|DOUBLE CHANCE|RESULTAT|VAINQUEUR|HANDICAP", re.I), "Populaires")
    ]
    for pattern, cat in rules:
        if pattern.search(str_val):
            return cat
    return "Autres"

def fetch_prematch_competitions() -> List[Dict[str, Any]]:
    url = f"{MDJS_PREMATCH_BASE}/alberaturaPrematch"
    try:
        r = requests.get(url, headers=get_client_headers(), timeout=20)
        r.raise_for_status()
        root = r.json()
        comps = {}

        cm = root.get("classificationMap") or {}
        for cid, c in cm.items():
            if str(c.get("sportId") or c.get("disciplinaId") or "") != "1":
                continue
            country = c.get("description") or c.get("descrizione") or "International"
            country_logo = c.get("urlIcon") or c.get("urlIcona")
            is_intl = (country.upper() in ["MONDE", "INTERNATIONAL", "EUROPE", "AFRIQUE", "AMERIQUE", "ASIE"] or "INT" in country.upper())

            for m in (c.get("manifestazioneKeyDataList") or []):
                k = str(m.get("key") or m.get("manifestazioneKey") or "")
                if k:
                    comps[k] = {
                        "key": k,
                        "league": m.get("descrizione") or "",
                        "logo": absolute_url(m.get("urlIcona") or m.get("urlIcon")),
                        "country": country,
                        "country_logo": absolute_url(country_logo),
                        "is_international": is_intl
                    }

        counts = root.get("eventsNumberByManifestazioneTutti") or {}
        active_comps = [c for k, c in comps.items() if int(counts.get(k) or 0) > 0 or not counts]
        return active_comps
    except Exception as e:
        logger.error(f"❌ Erreur alberaturaPrematch : {e}")
        return []

def fetch_competition_fixtures(comp_key: str) -> List[Dict[str, Any]]:
    url = f"{MDJS_PREMATCH_BASE}/schedaManifestazione/0/{comp_key}?deep=true"
    try:
        r = requests.get(url, headers=get_client_headers(), timeout=20)
        if r.status_code != 200:
            return []
        j = r.json()
        if not j:
            return []

        evs = {}
        for e in (j.get("avvenimentoFeList") or []):
            aid = e.get("codiceAvvenimento")
            if not aid:
                continue
            evs[aid] = {
                "id": str(aid),
                "key": e.get("key") or f"1-{aid}",
                "desc": e.get("descrizione") or "",
                "date": e.get("data"),
                "comp_key": comp_key,
                "markets": []
            }

        sm = j.get("scommessaMap") or {}
        im = j.get("infoAggiuntivaMap") or {}
        seen = set()

        for ik, info in im.items():
            aid = info.get("codiceAvvenimento")
            if aid not in evs:
                continue

            m_code = info.get("codiceScommessa")
            sc = sm.get(str(m_code)) or {}
            m_name = (info.get("descrizione") or sc.get("descrizione") or "").strip()
            dedupe = f"{aid}-{m_code}-{m_name}"
            if dedupe in seen:
                continue
            seen.add(dedupe)

            outcomes = []
            for item in (info.get("esitoList") or []):
                rows = item if isinstance(item, list) else [item]
                for es in rows:
                    if not es or not isinstance(es, dict):
                        continue
                    quota = es.get("quota")
                    if quota is None:
                        continue
                    try:
                        q_val = float(quota)
                        if q_val > 100:
                            q_val /= 100.0
                        if q_val > 1.0:
                            lbl = (es.get("descrizione") or es.get("desc") or "").strip()
                            eid = es.get("codiceEsito")
                            outcomes.append({
                                "selection_id": eid,
                                "id": eid,
                                "name": lbl,
                                "label": lbl,
                                "odd": round(q_val, 2),
                                "raw_quota": quota
                            })
                    except Exception:
                        pass

            if outcomes:
                cat = categorize_market(m_name)
                evs[aid]["markets"].append({
                    "market_id": m_code,
                    "code": m_code,
                    "market_name": m_name,
                    "label": m_name,
                    "category": cat,
                    "group": cat,
                    "threshold": "",
                    "outcomes": outcomes,
                    "selections": outcomes
                })

        return [v for v in evs.values() if v["markets"]]
    except Exception:
        return []

def run_prematch_cycle() -> int:
    logger.info("🚀 Début du cycle d'aspiration Pré-match...")
    comps = fetch_prematch_competitions()
    if not comps:
        logger.warning("⚠️ Aucune compétition trouvée.")
        return 0

    total_matches = []
    total_markets = 0

    for c in comps:
        fixtures = fetch_competition_fixtures(c["key"])
        for f in fixtures:
            home, away = split_teams(f["desc"])
            ko_iso = parse_kickoff(f.get("date"))
            markets = f.get("markets") or []
            total_markets += len(markets)

            total_matches.append({
                "sisal_id": f["id"],
                "home_team": home,
                "away_team": away,
                "country_name": c["country"],
                "country_flag": c["country_logo"],
                "league_name": c["league"],
                "competition_key": c["key"],
                "competition_logo": c["logo"],
                "is_international": c["is_international"],
                "kickoff": ko_iso,
                "status": "UPCOMING",
                "all_odds": markets,
                "raw": {
                    "event_key": f.get("key"),
                    "match_slug": f"{slugify(home)}-vs-{slugify(away)}",
                    "duo_image": build_duo_image(f["id"]),
                    "markets_available": len(markets)
                },
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            })

    if not total_matches or not SUPABASE_KEY:
        logger.info(f"✨ {len(total_matches)} matchs préparés (sans enregistrement base).")
        return len(total_matches)

    saved = 0
    url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/matches"
    headers = get_supabase_headers()

    for i in range(0, len(total_matches), 50):
        chunk = total_matches[i:i + 50]
        try:
            r = requests.post(f"{url}?on_conflict=sisal_id", headers=headers, json=chunk, timeout=30)
            if r.status_code in [200, 201, 204]:
                saved += len(chunk)
        except Exception as e:
            logger.error(f"❌ Erreur sauvegarde lot : {e}")

    logger.info(f"✅ [SUCCÈS] {saved} matchs et {total_markets} marchés synchronisés en base.")
    return saved

if __name__ == "__main__":
    logger.info("==================================================")
    logger.info("📡 BOT PRÉ-MATCH DÉMARRÉ 24H/24")
    logger.info(f"🔗 Supabase : {SUPABASE_URL}")
    logger.info(f"⏱️ Fréquence : Toutes les 30 minutes")
    logger.info("==================================================")

    while True:
        try:
            run_prematch_cycle()
        except Exception as e:
            logger.error(f"⚠️ Exception inattendue cycle pré-match : {e}")
        
        logger.info(f"💤 Pause de 30 minutes avant le prochain cycle pré-match...")
        time.sleep(INTERVAL_SEC)
