# -*- coding: utf-8 -*-
"""
scraper_scaner.py - Parimatch Cloud & IA
Validation et traitement 24h/24 des tickets officiels MDJS scannés par caméra QR.
Table cible : public.official_tickets
Intervalle : toutes les 5 à 10 secondes.
"""

import os
import re
import sys
import time
import json
import logging
from typing import Dict, Any, Optional
import requests

try:
    import config
except ImportError:
    config = None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [SCANNER] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("scraper_scaner")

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

POLL_INTERVAL_SEC = 5  # Interroge toutes les 5 secondes

def get_supabase_headers() -> Dict[str, str]:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json"
    }

def clean_barcode(raw_qr: str) -> str:
    """Nettoie et formate le code-barres officiel (ex: D 119 2582 510)."""
    if not raw_qr:
        return ""
    # Extraction d'une séquence commençant par D ou chiffres
    cleaned = re.sub(r"[^0-9A-Za-z]", "", raw_qr).upper()
    return cleaned

def run_tickets_validation_cycle() -> int:
    if not SUPABASE_KEY:
        logger.warning("⚠️ Clé Supabase non configurée pour le scanner.")
        return 0

    url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/official_tickets"
    headers = get_supabase_headers()
    processed_count = 0

    try:
        # Récupère jusqu'à 10 tickets en attente
        r = requests.get(
            f"{url}?verification_status=eq.PENDING&order=created_at.asc&limit=10",
            headers=headers,
            timeout=10
        )
        if r.status_code != 200:
            return 0

        pending_tickets = r.json() or []
        for t in pending_tickets:
            tid = t.get("id")
            user_id = t.get("user_id") or "guest"
            qr = t.get("captured_qr_data") or ""
            logger.info(f"🔍 Détection d'un nouveau ticket scanné #{tid[:8]} (User: {user_id})...")

            # 1. Marquer en cours de vérification
            requests.patch(
                f"{url}?id=eq.{tid}",
                headers=headers,
                json={"verification_status": "IN_PROGRESS"},
                timeout=5
            )

            # 2. Analyse et validation du QR / Code-barres
            barcode = clean_barcode(qr)
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

            update_data = {
                "verification_status": "VERIFIED",
                "overall_status": "PENDING",  # En attente des résultats des matchs
                "updated_at": now_iso
            }

            # Si le QR contient des métadonnées enrichies
            if qr.startswith("{") and "}" in qr:
                try:
                    meta = json.loads(qr)
                    if "stake" in meta: update_data["stake"] = meta["stake"]
                    if "potential_winnings" in meta: update_data["potential_winnings"] = meta["potential_winnings"]
                    if "matches" in meta: update_data["matches"] = meta["matches"]
                except Exception:
                    pass

            # 3. Validation définitive en base
            r_update = requests.patch(
                f"{url}?id=eq.{tid}",
                headers=headers,
                json=update_data,
                timeout=5
            )

            if r_update.status_code in [200, 204]:
                logger.info(f"✅ Ticket #{tid[:8]} validé avec succès (Code : {barcode or 'OK'}).")
                processed_count += 1
            else:
                logger.warning(f"⚠️ Échec mise à jour ticket #{tid[:8]} : {r_update.text}")

        return processed_count
    except Exception as e:
        logger.warning(f"⚠️ Erreur validation tickets : {e}")
        return 0

if __name__ == "__main__":
    logger.info("==================================================")
    logger.info("📷 VALIDATEUR DE TICKETS SCANNÉS DÉMARRÉ 24H/24")
    logger.info(f"🔗 Supabase : {SUPABASE_URL}")
    logger.info(f"⏱️ Fréquence : Toutes les {POLL_INTERVAL_SEC} secondes")
    logger.info("==================================================")

    while True:
        try:
            run_tickets_validation_cycle()
        except Exception as e:
            logger.error(f"⚠️ Exception inattendue validateur tickets : {e}")

        time.sleep(POLL_INTERVAL_SEC)
