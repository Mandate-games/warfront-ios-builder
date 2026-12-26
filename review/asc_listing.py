#!/usr/bin/env python3
"""The App Store page of a version that is not on sale yet: words and pictures (owner 26 Dec 2026: "put new photos in Google Play
and Apple Play Store with the new game", "do whatever you got to do to update it all").
Apple changes pictures and descriptions only together with a new version. This fills in the page of VERSION:
  * everything is fetched, checked and drawn BEFORE anything at Apple is touched
  * TAKE_BACK=yes: a version that WAITS for review is taken out of the queue first (never one that is IN review); the
    workflow then sends the same build again with asc_submit.py, also when something here fails
  * only languages the page already has are written; name, subtitle, keywords and "What's New" stay as they are
  * pictures come from warfrontmandate.com/store/ (sha256 in store_plan.json)
No keys in here: KEY_ID, ISSUER, KEY_P8 come from the build's private download, as for asc_submit.py."""
import hashlib, json, os, subprocess, tempfile, time, urllib.request
from pathlib import Path
from asc_submit import APP, call
VERSION = os.environ["VERSION"]
BASE = "https://warfrontmandate.com/store/"
APPLE = {"en": ["en-US", "en-GB", "en-CA", "en-AU"], "de": ["de-DE"], "fr": ["fr-FR", "fr-CA"], "es": ["es-ES", "es-MX"], "zh-CN": ["zh-Hans"], "zh-TW": ["zh-Hant"], "ar": ["ar-SA"]}
OPEN = ("PREPARE_FOR_SUBMISSION", "DEVELOPER_REJECTED", "REJECTED", "METADATA_REJECTED", "INVALID_BINARY")
SIZES = (("phone", "APP_IPHONE_67", (1290, 2796)), ("ipad", "APP_IPAD_PRO_3GEN_129", (2048, 2732)))


def tell(line):
    print(line, flush=True)


def get(name, want, folder):
    with urllib.request.urlopen(urllib.request.Request(BASE + name, headers={"User-Agent": "warfront-builder"}), timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != want:
        raise SystemExit("picture is not the one that was meant: " + name)
    (folder / name).write_bytes(data)


def upload(shot_set, name, data):
    made = call("POST", "/v1/appScreenshots", {"data": {"type": "appScreenshots", "attributes": {"fileName": name, "fileSize": len(data)},
                "relationships": {"appScreenshotSet": {"data": {"type": "appScreenshotSets", "id": shot_set}}}}})["data"]
    for op in made["attributes"]["uploadOperations"]:
        part = data[op["offset"]:op["offset"] + op["length"]]
        for turn in range(4):
            try:
                urllib.request.urlopen(urllib.request.Request(op["url"], data=part, method=op["method"], headers={h["name"]: h["value"] for h in op["requestHeaders"]}), timeout=300).read()
                break
            except OSError:
                if turn == 3:
                    raise
                time.sleep(5)
    call("PATCH", f"/v1/appScreenshots/{made['id']}", {"data": {"type": "appScreenshots", "id": made["id"], "attributes": {"uploaded": True, "sourceFileChecksum": hashlib.md5(data).hexdigest()}}})
    return made["id"]


def state_of(v):
    return call("GET", f"/v1/appStoreVersions/{v['id']}")["data"]["attributes"].get("appStoreState")


def main():
    plan = json.loads((Path(__file__).parent / "store_plan.json").read_text(encoding="utf-8"))
    vs = call("GET", f"/v1/apps/{APP}/appStoreVersions?filter[platform]=IOS&limit=5")["data"]
    v = next((x for x in vs if x["attributes"].get("versionString") == VERSION), None)
    if v is None:
        raise SystemExit("version " + VERSION + " is not at Apple: nothing changed")
    state = v["attributes"].get("appStoreState")
    tell(f"version {VERSION} {state}")
    if state not in OPEN and not (state == "WAITING_FOR_REVIEW" and os.environ.get("TAKE_BACK") == "yes"):
        raise SystemExit("its page cannot be changed now: nothing changed")
    locs = call("GET", f"/v1/appStoreVersions/{v['id']}/appStoreVersionLocalizations?limit=50")["data"]
    ours = {code: lang for lang in plan["texts"] for code in APPLE.get(lang, [lang])}
    pages = [(l, ours[l["attributes"]["locale"]]) for l in locs if l["attributes"]["locale"] in ours]
    tell("pages: " + " ".join(l["attributes"]["locale"] for l, _ in pages) + " | left alone: " + " ".join(l["attributes"]["locale"] for l in locs if l["attributes"]["locale"] not in ours))
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        for name, want in plan["files"].items():
            get(name, want, t)
        for lang in sorted({x for _, x in pages}):
            for group, _, (w, h) in SIZES:
                for shot in plan[group]:
                    out = t / f"out-{shot}-{lang}.jpg"
                    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(t / f"{shot}.jpg"), "-i", str(t / f"{shot}-{lang}.png"), "-filter_complex",
                                    f"[0][1]overlay=0:0,scale={w}:{h}:flags=lanczos", "-frames:v", "1", "-q:v", "2", "-pix_fmt", "yuvj444p", str(out)], check=True)
        tell(f"{len(list(t.glob('out-*.jpg')))} pictures drawn")
        if os.environ.get("DRAW_ONLY") == "yes":
            return
        if state == "WAITING_FOR_REVIEW":
            if state_of(v) != "WAITING_FOR_REVIEW":
                raise SystemExit("Apple has begun its review meanwhile: nothing changed")
            Path(os.environ.get("TAKEN", "taken")).write_text("yes")
            for s in call("GET", f"/v1/reviewSubmissions?filter[app]={APP}&filter[platform]=IOS&limit=20")["data"]:
                if s["attributes"].get("state") == "WAITING_FOR_REVIEW":
                    call("PATCH", f"/v1/reviewSubmissions/{s['id']}", {"data": {"type": "reviewSubmissions", "id": s["id"], "attributes": {"canceled": True}}})
                    tell("taken out of the review queue")
            for _ in range(30):
                state = state_of(v)
                if state in OPEN:
                    break
                time.sleep(20)
            tell("now " + str(state))
        new = []
        for loc, lang in pages:
            text = plan["texts"][lang]
            assert len(text["full"]) <= 4000 and len(text["short"]) <= 170
            call("PATCH", f"/v1/appStoreVersionLocalizations/{loc['id']}", {"data": {"type": "appStoreVersionLocalizations", "id": loc["id"],
                 "attributes": {"description": text["full"], "promotionalText": text["short"]}}})
            for s in call("GET", f"/v1/appStoreVersionLocalizations/{loc['id']}/appScreenshotSets?limit=50")["data"]:   # Apple fills the smaller sizes from the two large ones
                call("DELETE", f"/v1/appScreenshotSets/{s['id']}")
            for group, kind, _ in SIZES:
                s = call("POST", "/v1/appScreenshotSets", {"data": {"type": "appScreenshotSets", "attributes": {"screenshotDisplayType": kind},
                         "relationships": {"appStoreVersionLocalization": {"data": {"type": "appStoreVersionLocalizations", "id": loc["id"]}}}}})["data"]["id"]
                ids = [upload(s, f"{shot}-{lang}.jpg", (t / f"out-{shot}-{lang}.jpg").read_bytes()) for shot in plan[group]]
                call("PATCH", f"/v1/appScreenshotSets/{s}/relationships/appScreenshots", {"data": [{"type": "appScreenshots", "id": i} for i in ids]})
                new += [(s, loc["attributes"]["locale"], len(ids))]
            tell(f"page {loc['attributes']['locale']}: words and {len(plan['phone'])} + {len(plan['ipad'])} pictures")
        bad = []
        for s, code, want in new:      # Apple must have read every picture before the version can be sent
            for _ in range(40):
                states = [x["attributes"].get("assetDeliveryState", {}).get("state") for x in call("GET", f"/v1/appScreenshotSets/{s}/appScreenshots?limit=50")["data"]]
                if len(states) == want and all(x == "COMPLETE" for x in states) or "FAILED" in states:
                    break
                time.sleep(10)
            if states.count("COMPLETE") != want:
                bad.append((code, states))
        tell("all pictures read by Apple" if not bad else "NOT ready: " + str(bad))
    tell(f"READY: the App Store page of {VERSION} is filled in")


if __name__ == "__main__":
    main()
