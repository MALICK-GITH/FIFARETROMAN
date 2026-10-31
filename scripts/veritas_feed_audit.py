"""Audit lecture seule du flux 888Starz : quels marqueurs prouvent qu'un match est fini ?

Usage : python scripts/veritas_feed_audit.py
Écrit un échantillon brut dans backups/veritas-20261030/feed-sample.json
"""

import collections
import json
import os
import sys
import time
import urllib.request

URL = "https://starz-relay-dash.lovable.app/api/888/live?sports=85&count=200&lng=fr&country=96"
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backups", "veritas-20261030")


def fetch(url=URL, attempts=4):
    last = None
    for index in range(attempts):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "ORACXPRED-VERITAS-AUDIT/1.0"})
            with urllib.request.urlopen(request, timeout=25) as response:
                return json.loads(response.read().decode("utf-8", "replace"))
        except Exception as exc:  # réseau instable côté relais
            last = exc
            time.sleep(2 * (index + 1))
    raise SystemExit(f"flux injoignable : {last}")


def find_matches(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("Value", "matches", "data", "events", "results", "items", "response"):
            value = payload.get(key)
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
        for value in payload.values():
            if isinstance(value, dict):
                found = find_matches(value)
                if found:
                    return found
    return []


def tally(counter, value, limit=40):
    text = str(value)
    counter[text[:limit]] += 1


def main():
    payload = fetch()
    matches = find_matches(payload)

    print("Payload racine :", type(payload).__name__)
    if isinstance(payload, dict):
        print("Clés racine    :", sorted(payload.keys()))
    print("Matchs trouvés :", len(matches))

    key_counts = collections.Counter()
    hs_counts = collections.Counter()
    f_counts = collections.Counter()
    cps_counts = collections.Counter()
    sls_counts = collections.Counter()
    tn_counts = collections.Counter()
    tns_counts = collections.Counter()
    ss_counts = collections.Counter()
    sc_keys = collections.Counter()
    fs_shape = collections.Counter()
    timeline_keys = collections.Counter()

    score_without_finish = []
    finish_without_score = []

    for match in matches:
        if not isinstance(match, dict):
            continue
        key_counts.update(match.keys())
        tally(hs_counts, match.get("HS"))
        tally(f_counts, match.get("F"))
        tally(tn_counts, match.get("TN"))
        tally(tns_counts, match.get("TNS"))
        tally(ss_counts, match.get("SS"))
        sc = match.get("SC") if isinstance(match.get("SC"), dict) else {}
        sc_keys.update(sc.keys())
        tally(cps_counts, sc.get("CPS"))
        tally(sls_counts, sc.get("SLS"))
        fs = sc.get("FS")
        if isinstance(fs, dict):
            fs_shape["dict:" + ",".join(sorted(fs.keys()))] += 1
        elif isinstance(fs, (list, tuple)):
            fs_shape[f"list:{len(fs)}"] += 1
        elif fs is None:
            fs_shape["none"] += 1
        else:
            fs_shape[type(fs).__name__] += 1
        for key in ("CPS", "SLS", "TN", "TNS", "SS"):
            tally(timeline_keys, f"{key}={match.get(key) if key in match else sc.get(key)}")

        has_score = bool(fs)
        has_finish = match.get("HS") == 3 or match.get("F") is True
        if has_score and not has_finish:
            score_without_finish.append((match.get("ID") or match.get("I"), match.get("HT"), match.get("AT"), fs, match.get("HS"), sc.get("CPS"), sc.get("SLS")))
        if has_finish and not has_score:
            finish_without_score.append(match)

    def show(title, counter, top=12):
        print(f"\n{title}")
        if not counter:
            print("  (aucune valeur)")
        for value, count in counter.most_common(top):
            print(f"  {value!r:45} {count}")

    show("Clés de match rencontrées", key_counts, 60)
    show("HS (état)", hs_counts)
    show("F (drapeau fin)", f_counts)
    show("SC.CPS", cps_counts)
    show("SC.SLS", sls_counts)
    show("TN", tn_counts)
    show("TNS", tns_counts)
    show("SS", ss_counts)
    show("Clés de SC", sc_keys, 20)
    show("Forme de SC.FS", fs_shape, 20)

    print("\nScore présent sans marqueur de fin :", len(score_without_finish))
    for row in score_without_finish[:10]:
        print("  ", row)
    print("Marqueur de fin sans score        :", len(finish_without_score))

    if matches:
        print("\nExemple de match (brut) :")
        print(json.dumps(matches[0], ensure_ascii=False, indent=2)[:2500])

    os.makedirs(OUT_DIR, exist_ok=True)
    sample_path = os.path.join(OUT_DIR, "feed-sample.json")
    with open(sample_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)
    print("\nÉchantillon écrit :", sample_path)

    return 0


if __name__ == "__main__":
    sys.exit(main())
