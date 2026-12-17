#!/usr/bin/env python3
"""Ask Warcraft Logs' public API what it has on Bonita Bluehair and his guild.

Run by hand from the Actions tab ("Warcraft Logs probe") once the two secrets are saved:

    WCL_CLIENT_ID=... WCL_CLIENT_SECRET=... python scripts/wcl_probe.py --dump wcl-dump

Warcraft Logs' v2 API is GraphQL behind an OAuth client-credentials token (a free client made at
https://www.warcraftlogs.com/api/clients). This prints what each question returns, so the tracker can be taught to
read raid logs: which address serves WoW: Forever, how his character and guild are found (Forever has no realms;
community notes say the ruleset stands in for one), which raids and bosses exist, and what reports and rankings
there are. It never prints the client ID, the secret or the token.
"""
import argparse
import base64
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

UA = "christmas-bet-tracker/1.0 (+https://bonitabluehair.com)"
TOKEN_URL = "https://www.warcraftlogs.com/oauth/token"
HOSTS = ["https://www.warcraftlogs.com", "https://forever.warcraftlogs.com", "https://fresh.warcraftlogs.com", "https://classic.warcraftlogs.com"]
FIRST, LAST, GUILD = "Bonita", "Bluehair", "Borazzo Bay Pirates"
NAMES = [f"{FIRST} {LAST}", f"{FIRST}-{LAST}", f"{FIRST}{LAST}", FIRST]
REGIONS = ["us", "US"]
SERVERS = ["normal", "forever", "pve", "forever-normal", "normal-us"]
DUMP = None


def save(name, data):
    if DUMP is not None and data is not None:
        DUMP.mkdir(parents=True, exist_ok=True)
        (DUMP / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def token():
    cid = os.environ.get("WCL_CLIENT_ID", "").strip()
    secret = os.environ.get("WCL_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        sys.exit("WCL_CLIENT_ID and WCL_CLIENT_SECRET are not set. Save both as repository Actions secrets (see the README).")
    req = urllib.request.Request(
        TOKEN_URL, data=b"grant_type=client_credentials",
        headers={"Authorization": "Basic " + base64.b64encode(f"{cid}:{secret}".encode()).decode(),
                 "Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read())
            detail = f"{err.get('error')}: {err.get('error_description') or err.get('message')}"
        except ValueError:
            detail = "no readable reason"
        sys.exit(f"Warcraft Logs refused the client ID and secret: HTTP {e.code} ({detail}). Check the two secrets were pasted whole.")
    print(f"Token granted: type {body.get('token_type')}, lasts {body.get('expires_in')} seconds.")
    return body["access_token"]


def gql(tok, host, query, variables=None):
    """One GraphQL question. Returns (http status, data or None, list of error messages)."""
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(host + "/api/v2/client", data=body, headers={
        "Authorization": "Bearer " + tok, "Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except (urllib.error.URLError, TimeoutError) as e:
        return 0, None, [str(e)]
    time.sleep(0.25)
    try:
        doc = json.loads(raw)
    except ValueError:
        return status, None, [f"not JSON: {raw[:120]!r}"]
    errs = [str(e.get("message"))[:300] for e in doc.get("errors") or []]
    return status, doc.get("data"), errs


def short(v, n=700):
    s = json.dumps(v, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + f"... ({len(s)} characters)"


def main():
    global DUMP
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump")
    args = ap.parse_args()
    DUMP = pathlib.Path(args.dump) if args.dump else None
    tok = token()

    print("\n== 1. Which address serves WoW: Forever (zones and regions on each)")
    forever_host, zones_by_host = None, {}
    for host in HOSTS:
        st, data, errs = gql(tok, host, "{ worldData { expansions { id name } zones { id name encounters { id name } } regions { id name compactName slug } } rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn } }")
        w = (data or {}).get("worldData") or {}
        zones = w.get("zones") or []
        zones_by_host[host] = zones
        print(f"\n  {host}: HTTP {st}{' errors ' + short(errs, 300) if errs else ''}")
        if not w:
            continue
        print(f"    expansions: {short(w.get('expansions'), 400)}")
        print(f"    regions: {short(w.get('regions'), 400)}")
        print(f"    rate limit: {short((data or {}).get('rateLimitData'), 200)}")
        print(f"    {len(zones)} zones; the last 12: {short([{'id': z.get('id'), 'name': z.get('name'), 'bosses': len(z.get('encounters') or [])} for z in zones[-12:]], 1200)}")
        names = " | ".join(str(z.get("name")) for z in zones)
        if forever_host is None and any(k in names for k in ("Barrow Deeps", "Hyjal Summit")):
            forever_host = host
            save("zones", zones)
    if forever_host is None:
        forever_host = HOSTS[0]
        print(f"\n  No address listed the Forever raids (Barrow Deeps, Hyjal Summit). Carrying on with {forever_host}.")
    else:
        print(f"\n  WoW: Forever raids are listed on {forever_host}:")
        for z in zones_by_host[forever_host]:
            if any(k in str(z.get("name")) for k in ("Barrow", "Hyjal", "Onyxia")):
                print(f"    zone {z.get('id')} {z.get('name')}: {short([(e.get('id'), e.get('name')) for e in z.get('encounters') or []], 900)}")
    host = forever_host

    print("\n== 2. Servers in the US region (Forever has rulesets, not realms)")
    st, data, errs = gql(tok, host, "{ worldData { regions { id slug compactName servers(limit: 100) { total data { id name slug normalizedName } } } } }")
    servers = list(SERVERS)
    for r in ((data or {}).get("worldData") or {}).get("regions") or []:
        got = ((r.get("servers") or {}).get("data")) or []
        print(f"  region {r.get('slug')} ({r.get('compactName')}): {(r.get('servers') or {}).get('total')} servers; first 40: {short([s.get('slug') for s in got[:40]], 900)}")
        if str(r.get("slug")).lower() == "us":
            servers += [s.get("slug") for s in got if s.get("slug") and any(k in s["slug"] for k in ("normal", "forever", "pvp", "hardcore", "pve"))]
    if errs:
        print(f"  errors: {short(errs, 400)}")
    servers = list(dict.fromkeys(servers))

    print("\n== 3. His character")
    q_char = """query($name: String!, $server: String!, $region: String!) {
      characterData { character(name: $name, serverSlug: $server, serverRegion: $region) {
        id canonicalID name level classID hidden guildRank
        server { name slug region { slug compactName } }
        faction { name }
        guilds { id name server { slug region { slug } } }
        recentReports(limit: 15) { total data { code title startTime endTime zone { id name } owner { name } guild { id name } } }
      } } }"""
    found = None
    for region in REGIONS:
        for server in servers:
            for name in NAMES:
                st, data, errs = gql(tok, host, q_char, {"name": name, "server": server, "region": region})
                c = ((data or {}).get("characterData") or {}).get("character")
                if errs and not c:
                    print(f"  {region}/{server}/{name!r}: {short(errs, 200)}")
                if c:
                    print(f"  FOUND at region {region!r}, server {server!r}, name {name!r}: {short({k: c.get(k) for k in ('id', 'name', 'level', 'classID', 'hidden', 'server', 'guilds')}, 700)}")
                    found = {"region": region, "server": server, "name": name, "character": c}
                    break
            if found:
                break
        if found:
            break
    if not found:
        print(f"  Not found under any of {len(REGIONS) * len(servers) * len(NAMES)} region/server/name combinations. He may have no logs, or the lookup is different.")
    else:
        save("character", found)
        rr = (found["character"].get("recentReports") or {})
        print(f"  recent reports: {rr.get('total')}")
        for r in rr.get("data") or []:
            print(f"    {r.get('code')} {time.strftime('%Y-%m-%d %H:%M', time.gmtime((r.get('startTime') or 0) / 1000))} UTC  zone {short(r.get('zone'), 80)}  {r.get('title')!r}  by {(r.get('owner') or {}).get('name')!r}")
        v = {"name": found["name"], "server": found["server"], "region": found["region"]}
        for label, field in (("zone rankings (damage)", "zoneRankings(metric: dps)"), ("zone rankings (healing)", "zoneRankings(metric: hps)"), ("zone rankings (default)", "zoneRankings")):
            st, data, errs = gql(tok, host, "query($name: String!, $server: String!, $region: String!) { characterData { character(name: $name, serverSlug: $server, serverRegion: $region) { z: %s } } }" % field, v)
            z = (((data or {}).get("characterData") or {}).get("character") or {}).get("z")
            print(f"  {label}: {'errors ' + short(errs, 300) if errs else short(z, 1500)}")
            save("rankings-" + label.split("(")[1].rstrip(")"), z)

    print("\n== 4. His guild's reports")
    q_rep = """query($g: String!, $server: String!, $region: String!) {
      reportData { reports(guildName: $g, guildServerSlug: $server, guildServerRegion: $region, limit: 15) {
        total has_more_pages data { code title startTime endTime zone { id name } owner { name } } } } }"""
    guild_reports = None
    for region in REGIONS:
        for server in ([found["server"]] if found else servers):
            st, data, errs = gql(tok, host, q_rep, {"g": GUILD, "server": server, "region": region})
            reps = ((data or {}).get("reportData") or {}).get("reports")
            if errs:
                print(f"  {region}/{server}: {short(errs, 200)}")
            if reps and reps.get("data"):
                guild_reports = reps
                print(f"  {GUILD!r} at {region}/{server}: {reps.get('total')} reports")
                break
        if guild_reports:
            break
    if not guild_reports:
        print(f"  No reports found for {GUILD!r}.")
    else:
        save("guild-reports", guild_reports)
        for r in guild_reports["data"]:
            print(f"    {r.get('code')} {time.strftime('%Y-%m-%d %H:%M', time.gmtime((r.get('startTime') or 0) / 1000))} UTC  zone {short(r.get('zone'), 80)}  {r.get('title')!r}")

    print("\n== 5. One report in full: fights, and his own numbers in it")
    code = None
    if found and ((found["character"].get("recentReports") or {}).get("data")):
        code = found["character"]["recentReports"]["data"][0]["code"]
    elif guild_reports:
        code = guild_reports["data"][0]["code"]
    if not code:
        print("  No report to open.")
    else:
        q_report = """query($code: String!) { reportData { report(code: $code) {
          title startTime endTime zone { id name }
          fights { id name encounterID kill startTime endTime difficulty size bossPercentage fightPercentage }
          masterData { actors(type: "Player") { id name type subType server } }
        } } }"""
        st, data, errs = gql(tok, host, q_report, {"code": code})
        rep = ((data or {}).get("reportData") or {}).get("report") or {}
        print(f"  report {code}: HTTP {st}{' errors ' + short(errs, 400) if errs else ''}")
        fights = rep.get("fights") or []
        bosses = [f for f in fights if f.get("encounterID")]
        print(f"  {len(fights)} fights, {len(bosses)} of them boss pulls: {short([(f.get('name'), 'kill' if f.get('kill') else 'wipe', round(((f.get('endTime') or 0) - (f.get('startTime') or 0)) / 1000)) for f in bosses], 1200)}")
        actors = ((rep.get("masterData") or {}).get("actors")) or []
        him = [a for a in actors if str(a.get("name") or "").lower().startswith(FIRST.lower())]
        print(f"  {len(actors)} players; him: {short(him, 300)}")
        save("report", {"code": code, "title": rep.get("title"), "zone": rep.get("zone"), "fights": fights, "him": him, "players": len(actors)})
        kills = [f["id"] for f in bosses if f.get("kill")]
        if him and kills:
            for label, dtype in (("damage done", "DamageDone"), ("healing done", "Healing"), ("deaths", "Deaths")):
                st, data, errs = gql(tok, host, "query($code: String!, $ids: [Int]) { reportData { report(code: $code) { t: table(dataType: %s, fightIDs: $ids) } } }" % dtype, {"code": code, "ids": kills})
                t = (((data or {}).get("reportData") or {}).get("report") or {}).get("t")
                entries = ((t or {}).get("data") or {}).get("entries") if isinstance(t, dict) else None
                mine = [e for e in entries or [] if str(e.get("name") or "").lower().startswith(FIRST.lower())]
                print(f"  {label} over {len(kills)} kills: {'errors ' + short(errs, 300) if errs else str(len(entries or [])) + ' rows; his row: ' + short([{k: e.get(k) for k in ('name', 'type', 'icon', 'total', 'activeTime', 'itemLevel')} for e in mine], 500)}")
                save("table-" + dtype, {"his": mine, "rows": len(entries or []), "totalTime": ((t or {}).get("data") or {}).get("totalTime") if isinstance(t, dict) else None})
            st, data, errs = gql(tok, host, "query($code: String!, $ids: [Int]) { reportData { report(code: $code) { r: rankings(fightIDs: $ids) } } }", {"code": code, "ids": kills})
            r = (((data or {}).get("reportData") or {}).get("report") or {}).get("r")
            print(f"  rankings for those kills: {'errors ' + short(errs, 300) if errs else short(r, 1200)}")
            save("report-rankings", r)

    st, data, errs = gql(tok, host, "{ rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn } }")
    print(f"\nRate limit after this run: {short((data or {}).get('rateLimitData'), 200)}")
    print(f"RESULT: host {host}; character {'found as ' + repr(found['name']) + ' on ' + found['region'] + '/' + found['server'] if found else 'not found'}; guild reports {'found' if guild_reports else 'not found'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
