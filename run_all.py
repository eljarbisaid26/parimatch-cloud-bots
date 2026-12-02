# -*- coding: utf-8 -*-
"""
run_all.py - Lance les 3 scripts en parallèle dans des threads séparés.
Idéal pour Railway avec 1 seul worker gratuit !
"""
import threading
import time
import subprocess
import sys

def run_script(script_name):
    while True:
        print(f"[ORCHESTRATEUR] Démarrage de {script_name}...")
        proc = subprocess.run([sys.executable, script_name])
        print(f"[ORCHESTRATEUR] {script_name} s'est arrêté avec le code {proc.returncode}. Redémarrage dans 5s...")
        time.sleep(5)

if __name__ == "__main__":
    scripts = ["scraper_avenir.py", "scraper_live.py", "scraper_scaner.py"]
    threads = []
    
    for s in scripts:
        t = threading.Thread(target=run_script, args=(s,), daemon=True)
        t.start()
        threads.append(t)
        time.sleep(2)  # Décalage de 2s au démarrage

    # Maintien du processus principal
    while True:
        time.sleep(3600)
