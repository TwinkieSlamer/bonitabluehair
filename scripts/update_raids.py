#!/usr/bin/env python3
"""Read Bonita Bluehair's raid logs from Warcraft Logs and save them to data/raids.json for the After 60 page.

Run every hour by .github/workflows/update.yml, after the Armory check:

    WCL_CLIENT_ID=... WCL_CLIENT_SECRET=... python scripts/update_raids.py

Warcraft Logs only knows about raids that somebody in the raid logged and uploaded. Its public API (v2, GraphQL) is
read with a client-credentials token from a free client (https://www.warcraftlogs.com/api/clients); the client's ID
and secret are repository Actions secrets and are never printed. WoW: Forever lives on forever.warcraftlogs.com, and a
character is found by region, ruleset (in place of a realm) and full name: US / normal / "Bonita Bluehair"
(scripts/wcl_probe.py is how that was found).

What it saves:
  * the raids and their bosses (Barrow Deeps, Hyjal Summit, Onyxia)
  * his rankings on each boss, as healer and as damage dealer
  * every log he appears in: the raid-boss pulls he was part of (kill or wipe, how long, how far the boss got), and
    his own numbers across them (healing, damage, deaths, top heals, percentile on each kill)
  * the dungeon runs in those logs: cleared or not, how long, his damage and healing with his share of the group's,
    deaths and top abilities

Only his own numbers are kept: other players in a log are not saved (his share of the group's damage or healing is
worked out here and only the percentage is saved). A log that finished more than 12 hours ago is
read once and kept. This script never fails the hourly run: on any problem it says so and leaves the file as it was.
"""
import argparse
import base64
import datetime as dt
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raids.json"
UA = "christmas-bet-tracker/1.0 (+https://bonitabluehair.com)"
TOKEN_URL = "https://www.warcraftlogs.com/oauth/token"
HOST = "https://forever.warcraftlogs.com"
NAME, SERVER, REGION = "Bonita Bluehair", "normal", "us"
PAGE = f"{HOST}/character/{REGION}/{SERVER}/{NAME.lower().replace(' ', '%20')}"
VERSION = 2          # raise to re-read every saved log after a change to what is kept
SETTLED_AFTER = 12   # hours after a log's end before it is taken as final
LOOSE_FIGHTS, LOOSE_MINUTES = 5, 10   # the least a dungeon visit without a timed run needs to count as one
LOOSE_GAP = 30       # minutes without a fight that split two such visits
DUNGEON_ZONE = 3000  # Warcraft Logs' "Dungeons" zone; its list of zones leaves it out, so it is asked for by number
DUMP = None


class Skip(Exception):
    """A reason to leave data/raids.json as it is."""


def save_dump(name, data):
    if DUMP is not None:
        DUMP.mkdir(parents=True, exist_ok=True)
        (DUMP / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def token():
    cid = os.environ.get("WCL_CLIENT_ID", "").strip()
    secret = os.environ.get("WCL_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        raise Skip("WCL_CLIENT_ID and WCL_CLIENT_SECRET are not set, so raid logs were not read.")
    req = urllib.request.Request(
        TOKEN_URL, data=b"grant_type=client_credentials",
        headers={"Authorization": "Basic " + base64.b64encode(f"{cid}:{secret}".encode()).decode(),
                 "Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())["access_token"]
    except urllib.error.HTTPError as e:
        raise Skip(f"Warcraft Logs refused the client ID and secret (HTTP {e.code}).")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
        raise Skip(f"Could not get a Warcraft Logs token ({type(e).__name__}).")


def gql(tok, query, variables=None, what="a question"):
    """One GraphQL request. Returns its data, or raises Skip with the reason."""
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(HOST + "/api/v2/client", data=body, headers={
        "Authorization": "Bearer " + tok, "Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                doc = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise Skip("Warcraft Logs' hourly limit is used up; trying again next hour.")
            if attempt == 2 or e.code < 500:
                raise Skip(f"Warcraft Logs answered HTTP {e.code} to {what}.")
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            if attempt == 2:
                raise Skip(f"Could not reach Warcraft Logs for {what} ({type(e).__name__}).")
        time.sleep(3)
    if doc.get("errors"):
        raise Skip(f"Warcraft Logs rejected {what}: {str(doc['errors'][0].get('message'))[:200]}")
    time.sleep(0.2)
    return doc.get("data") or {}


def to_rankings(z):
    """One zoneRankings reply as a list per boss: kills, best amount, best and median percentile, fastest kill."""
    out = []
    for r in (z or {}).get("rankings") or []:
        enc = r.get("encounter") or {}
        if not enc.get("id"):
            continue
        out.append({"enc": enc["id"], "kills": r.get("totalKills") or 0, "best": round(r.get("bestAmount") or 0, 1),
                    "pct": None if r.get("rankPercent") is None else round(r["rankPercent"], 1),
                    "median": None if r.get("medianPercent") is None else round(r["medianPercent"], 1),
                    "fastest": round((r.get("fastestKill") or 0) / 1000), "spec": r.get("spec")})
    return out


def top_three(row):
    """His three biggest abilities in a damage or healing row, without the "(Rank 10)" some names carry."""
    sums = {}
    for a in row.get("abilities") or []:
        name = re.sub(r"\s*\(Rank \d+\)$", "", a.get("name") or "")
        sums[name] = sums.get(name, 0) + (a.get("total") or 0)
    return [{"name": n, "total": t} for n, t in sorted(sums.items(), key=lambda x: -x[1])[:3]]


def his_row(table):
    """His entry in a damage or healing table, or None."""
    entries = ((table or {}).get("data") or {}).get("entries") if isinstance(table, dict) else None
    return next((e for e in entries or [] if e.get("name") == NAME), None)


def his_parse(rank, metric):
    """His line in one fight's rankings: percentile and amount, or None."""
    for group in ((rank or {}).get("roles") or {}).values():
        for c in (group or {}).get("characters") or []:
            if c.get("name") == NAME:
                return {"enc": (rank.get("encounter") or {}).get("id"), "metric": metric, "spec": c.get("spec"),
                        "amount": round(c.get("amount") or 0, 1), "pct": c.get("rankPercent"), "fight": rank.get("fightID")}
    return None


def find_runs(fights, me, dungeons):
    """The dungeon runs he was in, as (dungeon id, name, fights, timed).

    A full run is one entry covering the whole dungeon, with a cleared flag. Sometimes a log has no such entry for
    a run, only separate fights, so those are gathered by the dungeon they happened in. A few stray fights
    just before or after a timed run are not a run."""
    ids = {name.lower(): i for i, name in dungeons.items()}

    def is_dungeon(where):   # "Blackrock Spire" and "Dire Maul" are one place in the game but several dungeons here
        return bool(where) and (where == "scarlet monastery" or any(where in name for name in ids))

    runs, loose = [], []

    def close():
        if len(loose) >= LOOSE_FIGHTS and loose[-1]["endTime"] - loose[0]["startTime"] >= LOOSE_MINUTES * 60000:
            name = loose[0]["gameZone"]["name"]
            runs.append((ids.get(name.lower()), name, list(loose), False))
        loose.clear()

    for f in sorted(fights, key=lambda f: f.get("startTime") or 0):
        if me not in (f.get("friendlyPlayers") or []):
            continue
        if f.get("encounterID") in dungeons:
            close()
            runs.append((f["encounterID"], dungeons[f["encounterID"]], [f], True))
            continue
        where = ((f.get("gameZone") or {}).get("name") or "").lower()
        if f.get("encounterID") or not is_dungeon(where):
            close()
            continue
        if loose and (loose[0]["gameZone"]["name"].lower() != where or f["startTime"] - loose[-1]["endTime"] > LOOSE_GAP * 60000):
            close()
        loose.append(f)
    close()
    return runs


def read_runs(tok, code, start, found):
    """His numbers in each dungeon run of one log."""
    parts = []
    for i, (_, _, fights, _) in enumerate(found):
        ids = "[" + ",".join(str(int(f["id"])) for f in fights) + "]"
        parts += [f"r{i}_{key}: table(dataType: {kind}, fightIDs: {ids})"
                  for key, kind in (("heal", "Healing"), ("dmg", "DamageDone"), ("deaths", "Deaths"))]
    q = "query($code: String!) { reportData { report(code: $code) { %s } } }" % " ".join(parts)
    d = ((gql(tok, q, {"code": code}, f"his dungeon runs in log {code}").get("reportData") or {}).get("report")) or {}
    out, dump = [], []
    for i, (enc, name, fights, timed) in enumerate(found):
        first, last = fights[0], fights[-1]
        run = {"enc": enc, "name": name, "t": start + first["startTime"], "dur": round((last["endTime"] - first["startTime"]) / 1000),
               "timed": timed, "done": bool(first.get("kill")) if timed else None}
        for key in ("heal", "dmg"):
            table = d.get(f"r{i}_{key}")
            entries = ((table or {}).get("data") or {}).get("entries") or [] if isinstance(table, dict) else []
            row, everyone = his_row(table), sum(e.get("total") or 0 for e in entries)
            if not row:
                continue
            total = row.get("total") or 0
            run[key] = {"total": total, "share": round(total / everyone * 100, 1) if everyone else None,
                        "top": top_three(row)}
            if key == "heal":
                run[key]["over"] = row.get("overheal") or 0
            if "-" in str(row.get("icon")):   # a plain "Druid" means the log couldn't tell his spec
                run.setdefault("spec", str(row["icon"]).split("-")[-1])
            dump.append({"run": i, "kind": key, "his": row, "everyone": everyone, "players": len(entries)})
        deaths = ((d.get(f"r{i}_deaths") or {}).get("data") or {}).get("entries") if isinstance(d.get(f"r{i}_deaths"), dict) else None
        if deaths is not None:
            run["deaths"] = sum(1 for e in deaths if e.get("name") == NAME)
        out.append(run)
    save_dump(f"runs-{code}", dump)
    return out


def read_report(tok, meta, raid_bosses, dungeons):
    """One log: the raid-boss pulls and dungeon runs he was in, and his numbers across them."""
    code = meta["code"]
    base = {"v": VERSION, "code": code, "title": meta.get("title"), "start": meta.get("startTime"), "end": meta.get("endTime"),
            "zone": meta.get("zone"), "pulls": []}
    q = """query($code: String!) { reportData { report(code: $code) {
      fights { id name encounterID kill startTime endTime size bossPercentage friendlyPlayers gameZone { name } }
      masterData { actors(type: "Player") { id name } } } } }"""
    rep = ((gql(tok, q, {"code": code}, f"log {code}").get("reportData") or {}).get("report")) or {}
    save_dump(f"report-{code}", rep)
    me = next((a.get("id") for a in ((rep.get("masterData") or {}).get("actors")) or [] if a.get("name") == NAME), None)
    fights = [f for f in rep.get("fights") or [] if f.get("encounterID") in raid_bosses
              and (me is None or f.get("friendlyPlayers") is None or me in f["friendlyPlayers"])]
    start = meta.get("startTime") or 0
    found = find_runs(rep.get("fights") or [], me, dungeons) if me is not None else []
    if found:
        base["runs"] = read_runs(tok, code, start, found)
    if me is None or not fights:
        return base
    base["pulls"] = [{"enc": f["encounterID"], "name": f.get("name"), "t": start + (f.get("startTime") or 0),
                      "dur": round(((f.get("endTime") or 0) - (f.get("startTime") or 0)) / 1000), "kill": bool(f.get("kill")),
                      "pct": None if f.get("kill") else f.get("bossPercentage"), "size": f.get("size")} for f in fights]
    ids, kills = [f["id"] for f in fights], [f["id"] for f in fights if f.get("kill")]
    q = """query($code: String!, $ids: [Int], $kills: [Int]) { reportData { report(code: $code) {
      heal: table(dataType: Healing, fightIDs: $ids)
      dmg: table(dataType: DamageDone, fightIDs: $ids)
      deaths: table(dataType: Deaths, fightIDs: $ids)
      hps: rankings(fightIDs: $kills, playerMetric: hps)
      dps: rankings(fightIDs: $kills, playerMetric: dps) } } }"""
    d = ((gql(tok, q, {"code": code, "ids": ids, "kills": kills or [-1]}, f"his numbers in log {code}").get("reportData") or {}).get("report")) or {}
    save_dump(f"numbers-{code}", {k: (v if k in ("hps", "dps") else {"his": his_row(v) if k != "deaths" else None,
              "totalTime": ((v or {}).get("data") or {}).get("totalTime") if isinstance(v, dict) else None,
              "deathNames": [e.get("name") for e in (((v or {}).get("data") or {}).get("entries") or [])] if k == "deaths" and isinstance(v, dict) else None})
              for k, v in d.items()})
    total_ms = sum(((f.get("endTime") or 0) - (f.get("startTime") or 0)) for f in fights)
    for key, field in (("heal", "heal"), ("dmg", "dmg")):
        row = his_row(d.get(key))
        if row:
            base[field] = {"total": row.get("total") or 0, "ms": total_ms}
            if key == "heal":
                base[field]["over"] = row.get("overheal") or 0
                base["spells"] = top_three(row)
            if row.get("icon"):
                base.setdefault("spec", str(row["icon"]).split("-")[-1])
            if row.get("itemLevel"):
                base["ilvl"] = row["itemLevel"]
    deaths = ((d.get("deaths") or {}).get("data") or {}).get("entries") if isinstance(d.get("deaths"), dict) else None
    base["deaths"] = sum(1 for e in deaths or [] if e.get("name") == NAME)
    parses = []
    for metric in ("hps", "dps"):
        for rank in ((d.get(metric) or {}).get("data")) or [] if isinstance(d.get(metric), dict) else []:
            p = his_parse(rank, metric)
            if p and p["amount"] > 0:
                parses.append(p)
    if parses:
        base["parses"] = parses
    return base


def main(argv=None):
    global DUMP
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--dump", help="also save the raw replies about him here (for looking at, not for the site)")
    ap.add_argument("--min-gap", type=int, default=0, help="skip if the last read was under this many minutes ago")
    args = ap.parse_args(argv)
    out = pathlib.Path(args.out)
    DUMP = pathlib.Path(args.dump) if args.dump else None
    try:
        old = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    except ValueError:
        old = {}
    now = dt.datetime.now(dt.timezone.utc)
    if args.min_gap and old.get("checkedAt"):
        try:
            last = dt.datetime.strptime(old["checkedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
            if now - last < dt.timedelta(minutes=args.min_gap):
                print(f"Raid logs were read {int((now - last).total_seconds() // 60)} minutes ago. Skipping.")
                return 0
        except ValueError:
            pass
    try:
        tok = token()
        world = gql(tok, "{ worldData { zones { id name encounters { id name } } dungeons: zone(id: %d) { id name encounters { id name } } } }"
                    % DUNGEON_ZONE, what="the raid list").get("worldData") or {}
        zones = [z for z in world.get("zones") or [] if z.get("encounters") and "dungeon" not in str(z.get("name")).lower()]
        dungeons = {e["id"]: e["name"] for e in (world.get("dungeons") or {}).get("encounters") or []}
        save_dump("dungeons", dungeons)
        if not zones:
            raise Skip("Warcraft Logs listed no raids.")
        raid_bosses = {e["id"] for z in zones for e in z["encounters"]}
        fields = " ".join(f"z{z['id']}_{m}: zoneRankings(zoneID: {int(z['id'])}, metric: {m})" for z in zones for m in ("hps", "dps"))
        q = """query($name: String!, $server: String!, $region: String!) { characterData { character(name: $name, serverSlug: $server, serverRegion: $region) {
          id name recentReports(limit: 40) { total data { code title startTime endTime zone { id name } } } %s } } }""" % fields
        c = ((gql(tok, q, {"name": NAME, "server": SERVER, "region": REGION}, "his character").get("characterData") or {}).get("character"))
        save_dump("character", c)
        if not c:
            raise Skip("Warcraft Logs has no character called Bonita Bluehair on US Normal (no logs yet, or his page is hidden).")
        rankings = {str(z["id"]): {m: to_rankings(c.get(f"z{z['id']}_{m}")) for m in ("hps", "dps")} for z in zones}
        sizes = {str(z["id"]): (c.get(f"z{z['id']}_hps") or {}).get("size") for z in zones}
        kept = {r["code"]: r for r in old.get("reports") or [] if r.get("v") == VERSION}
        reports, read = [], 0
        for meta in (c.get("recentReports") or {}).get("data") or []:
            have = kept.get(meta["code"])
            settled = (meta.get("endTime") or 0) < (now.timestamp() - SETTLED_AFTER * 3600) * 1000
            if have and have.get("final") and have.get("end") == meta.get("endTime"):
                reports.append(have)
                continue
            rep = read_report(tok, meta, raid_bosses, dungeons)
            rep["final"] = settled
            reports.append(rep)
            read += 1
        # Logs that have dropped off his recent list stay.
        seen = {r["code"] for r in reports}
        reports += [r for r in kept.values() if r["code"] not in seen]
        reports.sort(key=lambda r: r.get("start") or 0)
    except Skip as why:
        print(f"{why} data/raids.json left as it was.")
        return 0
    data = {
        "checkedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "page": PAGE, "logs": HOST + "/reports/",
        "zones": [{"id": z["id"], "name": z["name"], "size": sizes.get(str(z["id"])),
                   "encounters": [{"id": e["id"], "name": e["name"]} for e in z["encounters"]]} for z in zones],
        "rankings": rankings, "reports": reports,
    }
    same = {k: v for k, v in data.items() if k != "checkedAt"} == {k: v for k, v in old.items() if k != "checkedAt"}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    pulls = sum(len(r["pulls"]) for r in reports)
    runs = sum(len(r.get("runs") or []) for r in reports)
    print(f"Raid logs: {len(reports)} logs with him in them, {pulls} raid-boss pulls, {runs} dungeon runs, {read} read just now."
          + ("" if not same else " Nothing new."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
