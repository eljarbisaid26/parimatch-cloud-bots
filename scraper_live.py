# -*- coding: utf-8 -*-
"""
scraper_live.py - Parimatch Cloud & IA
Synchronisation 24h/24 des scores en direct, des minutes de jeu et clôture automatique des matchs.
Intervalle : toutes les 30 secondes.
"""

import os
import sys
import time
import json
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional
import requests

try:
    import config
except ImportError:
    config = None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [LIVE] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("scraper_live")

MDJS_HOST = "https://betting.sjmtech.ma"
MDJS_LIVE_BASE = f"{MDJS_HOST}/api/lettura-palinsesto-sport/palinsesto/live"
IMAGE_HOST = "https://betting.sjmtech.ma"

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

INTERVAL_SEC = 30  # 30 secondes pour un direct réactif

def get_client_headers() -> Dict[str, str]:
    return {
        "User-Agent": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.coteetsport.ma",
        "Referer": "https://www.coteetsport.ma/"
    }

def get_supabase_headers() -> Dict[str, str]:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json"
    }

def build_duo_image(sisal_id: str) -> str:
    return f"{IMAGE_HOST}/ns-images/duo/ma/{sisal_id}.png"

def cloturer_matchs_termines(live_ids: set):
    if not SUPABASE_KEY:
        return
    try:
        url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/matches"
        headers = get_supabase_headers()
        r = requests.get(f"{url}?status=eq.LIVE&select=sisal_id,kickoff,score_home,score_away", headers=headers, timeout=10)
        if r.status_code != 200:
            return

        db_live = r.json() or []
        now_ts = time.time()
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        for row in db_live:
            sid = row.get("sisal_id")
            if sid not in live_ids:
                ko = row.get("kickoff") or ""
                try:
                    ko_clean = ko.replace("Z", "+00:00")
                    ko_ts = datetime.fromisoformat(ko_clean).timestamp()
                except Exception:
                    ko_ts = now_ts

                if (now_ts - ko_ts) >= (105 * 60):
                    sh = row.get("score_home")
                    sa = row.get("score_away")
                    score_str = f"{sh} - {sa}" if (sh is not None and sa is not None) else "Terminé"
                    requests.patch(
                        f"{url}?sisal_id=eq.{sid}",
                        headers=headers,
                        json={
                            "status": "FINISHED",
                            "final_score": score_str,
                            "updated_at": now_iso
                        },
                        timeout=5
                    )
                    logger.info(f"🏁 Match #{sid} clôturé (FINISHED) avec le score final : {score_str}")
    except Exception as e:
        logger.warning(f"⚠️ Erreur clôture matchs : {e}")

def run_live_cycle() -> int:
    url_tree = f"{MDJS_LIVE_BASE}/alberatura"
    url_scores = f"{MDJS_LIVE_BASE}/v1/top-match?offerId=0"

    try:
        r_tree = requests.get(url_tree, headers=get_client_headers(), timeout=15)
        if r_tree.status_code != 200:
            return 0
        tree = r_tree.json() or {}
        ev_map = tree.get("avvenimentoFeMap") or {}

        top_scores = {}
        try:
            r_top = requests.get(url_scores, headers=get_client_headers(), timeout=10)
            if r_top.status_code == 200:
                top_data = r_top.json()
                def walk(n):
                    if not n or not isinstance(n, (dict, list)): return
                    if isinstance(n, list):
                        for item in n: walk(item)
                        return
                    if n.get("codiceAvvenimento") and (n.get("livescore") or n.get("infoLive")):
                        top_scores[str(n["codiceAvvenimento"])] = n.get("livescore") or n.get("infoLive")
                    for k in n: walk(n[k])
                walk(top_data)
        except Exception:
            pass

        live_ids = set()
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        updated = 0

        url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/matches"
        headers = get_supabase_headers()

        for ev_id, ev in ev_map.items():
            if str(ev.get("codiceDisciplina") or "") != "1":
                continue
            home = (ev.get("firstCompetitor") or {}).get("description") or ""
            away = (ev.get("secondCompetitor") or {}).get("description") or ""
            if not home or not away:
                continue

            cod_avv = str(ev.get("codiceAvvenimento") or ev_id)
            live_ids.add(cod_avv)

            ls = top_scores.get(cod_avv) or ev.get("livescore") or ev.get("infoLive") or {}
            sh, sa = None, None
            minute = ls.get("minuto") or ls.get("minute")
            period = ls.get("descrizioneFase") or ls.get("period") or "LIVE"

            for s in (ls.get("scoreList") or []):
                if str(s.get("type") or "").lower() == "current":
                    if s.get("team1") is not None: sh = int(s["team1"])
                    if s.get("team2") is not None: sa = int(s["team2"])

            if sh is None:
                sh = ls.get("punteggioPartecipante1")
            if sa is None:
                sa = ls.get("punteggioPartecipante2")

            final_score = f"{sh} - {sa}" if (sh is not None and sa is not None) else None

            patch_data = {
                "status": "LIVE",
                "score_home": sh,
                "score_away": sa,
                "final_score": final_score,
                "live_minute": str(minute) if minute is not None else None,
                "live_period": str(period) if period is not None else None,
                "updated_at": now_iso,
                "raw": {
                    "is_live": True,
                    "duo_image": build_duo_image(cod_avv)
                }
            }

            if SUPABASE_KEY:
                try:
                    r_patch = requests.patch(f"{url}?sisal_id=eq.{cod_avv}", headers=headers, json=patch_data, timeout=5)
                    if r_patch.status_code in [200, 204]:
                        updated += 1
                except Exception:
                    pass

        if updated > 0 or len(live_ids) > 0:
            logger.info(f"🔴 {updated} matchs actualisés en direct ({len(live_ids)} matchs LIVE détectés).")
        
        cloturer_matchs_termines(live_ids)
        return updated
    except Exception as e:
        logger.warning(f"⚠️ Erreur cycle LIVE : {e}")
        return 0

if __name__ == "__main__":
    logger.info("==================================================")
    logger.info("⚡ BOT LIVE & SCORES DÉMARRÉ 24H/24")
    logger.info(f"🔗 Supabase : {SUPABASE_URL}")
    logger.info(f"⏱️ Fréquence : Toutes les {INTERVAL_SEC} secondes")
    logger.info("==================================================")

    while True:
        try:
            run_live_cycle()
        except Exception as e:
            logger.error(f"⚠️ Exception inattendue cycle LIVE : {e}")
        
        time.sleep(INTERVAL_SEC)
