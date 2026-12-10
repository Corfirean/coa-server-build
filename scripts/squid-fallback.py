"""Resolve and apply a fallback to the last stable SQUID revision when a new SQUID tag fails SDK qualification."""

import argparse
import base64
import importlib.util
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

DEFAULT_REPO = "Corfirean/coa-server-build"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
RELEASE_TAG_RE = re.compile(r"^server-\d+\.\d+\.\d+$")


def _load_daily():
    spec = importlib.util.spec_from_file_location("daily", Path(__file__).with_name("daily-release.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _api(path):
    return json.loads(subprocess.check_output(["gh", "api", path], text=True))


def _fetch_release_asset(url, repo):
    if not url.startswith(f"https://github.com/{repo}/releases/download/"):
        raise RuntimeError(f"Release lock asset URL escaped repository {repo}: {url}")
    with urllib.request.urlopen(url, timeout=120) as response:
        raw = response.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise RuntimeError("Downloaded release-lock.json exceeds size limit")
    return json.loads(raw.decode("utf-8-sig"))


def _stable_tag_from_channels(repo, ref="channels"):
    raw = _api(f"repos/{repo}/contents/stable.json?ref={ref}")
    envelope = json.loads(base64.b64decode(raw["content"]).decode("utf-8"))
    pointer = json.loads(envelope["payload"])
    tag = pointer["releaseTag"]
    if not RELEASE_TAG_RE.fullmatch(tag):
        raise RuntimeError(f"Invalid stable channel tag: {tag}")
    return tag


def _find_stable_tag(lock, repo):
    for src in lock.get("upgradeSources", []):
        if src.get("role") == "stable-1" and src.get("tag"):
            return src["tag"]
    return _stable_tag_from_channels(repo)


def resolve_fallback(lock_path, repo=None):
    repo = repo or os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO
    lock = json.loads(Path(lock_path).read_text(encoding="utf-8-sig"))
    current = lock["components"]["squid"]
    current_sha = current.get("sha", "")
    current_ref = current.get("ref", "")

    source_tag = _find_stable_tag(lock, repo)
    release = _api(f"repos/{repo}/releases/tags/{source_tag}")
    assets = {a["name"]: a for a in release.get("assets", [])}
    lock_asset = assets.get("release-lock.json")
    if not lock_asset:
        return {
            "available": False,
            "sourceTag": source_tag,
            "failedSha": current_sha,
            "failedRef": current_ref,
            "reason": f"Release {source_tag} has no release-lock.json asset",
        }

    prev_lock = _fetch_release_asset(lock_asset["browser_download_url"], repo)
    prev_squid = prev_lock.get("components", {}).get("squid", {})
    prev_sha = prev_squid.get("sha", "")
    prev_ref = prev_squid.get("ref", "") or prev_sha
    available = bool(SHA_RE.fullmatch(prev_sha)) and prev_sha != current_sha
    result = {
        "available": available,
        "sourceTag": source_tag,
        "failedSha": current_sha,
        "failedRef": current_ref,
        "fallbackSha": prev_sha,
        "fallbackRef": prev_ref,
    }
    if not available:
        result["reason"] = "Previous stable release uses the same or invalid SQUID SHA"
    return result


def apply_fallback(lock_path, sha, ref, failed_sha="", failed_ref="", source_tag=""):
    if not SHA_RE.fullmatch(sha):
        raise RuntimeError(f"Invalid fallback SQUID SHA: {sha}")
    path = Path(lock_path)
    lock = json.loads(path.read_text(encoding="utf-8-sig"))
    squid = lock["components"]["squid"]
    failed_sha = failed_sha or squid.get("sha", "")
    failed_ref = failed_ref or squid.get("ref", "")
    squid["sha"] = sha
    squid["ref"] = ref or sha
    squid.pop("patch", None)
    squid.pop("patchSha256", None)

    daily = _load_daily()
    lock["snapshot"] = daily.snapshot(lock["components"])
    lock["squidFallback"] = {
        "failedSha": failed_sha,
        "failedRef": failed_ref,
        "fallbackSha": sha,
        "fallbackRef": squid["ref"],
        "sourceTag": source_tag,
    }
    path.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    return lock


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("resolve")
    p_res.add_argument("--lock", required=True, type=Path)
    p_res.add_argument("--repo", default=None)

    p_app = sub.add_parser("apply")
    p_app.add_argument("--lock", required=True, type=Path)
    p_app.add_argument("--sha", required=True)
    p_app.add_argument("--ref", default="")
    p_app.add_argument("--failed-sha", default="")
    p_app.add_argument("--failed-ref", default="")
    p_app.add_argument("--source-tag", default="")

    args = parser.parse_args()
    if args.cmd == "resolve":
        print(json.dumps(resolve_fallback(args.lock, repo=args.repo)))
    elif args.cmd == "apply":
        updated = apply_fallback(
            args.lock,
            args.sha,
            args.ref,
            failed_sha=args.failed_sha,
            failed_ref=args.failed_ref,
            source_tag=args.source_tag,
        )
        print(updated["snapshot"])


if __name__ == "__main__":
    main()
