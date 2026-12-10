import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


squid_fallback = load("squid-fallback")
daily = load("daily-release")


class SquidFallbackTests(unittest.TestCase):
    def _sample_lock(self, squid_sha, squid_ref):
        components = {
            "core": {"repository": "Corfirean/azerothcore-wotlk-coa", "sha": "a" * 40, "ref": "coa-bots"},
            "bots": {"repository": "Corfirean/mod-coa-playerbots", "sha": "b" * 40, "ref": "master"},
            "scaling": {"repository": "Corfirean/mod-coa-content-scaling", "sha": "c" * 40, "ref": "main"},
            "squid": {"repository": "Zyth45/mod-playerbots", "sha": squid_sha, "ref": squid_ref},
            "dungeon-clear": {"repository": "Corfirean/mod-dungeon-clear", "sha": "d" * 40, "ref": "main"},
        }
        return {
            "schema": 1,
            "components": components,
            "snapshot": daily.snapshot(components),
            "upgradeSources": [{"role": "stable-1", "tag": "server-0.261209.1"}],
        }

    def test_resolve_finds_distinct_previous_stable_squid(self):
        new_sha = "1" * 40
        old_sha = "2" * 40
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "release-lock.json"
            lock_path.write_text(json.dumps(self._sample_lock(new_sha, "v3.4.7")), encoding="utf-8")
            prev_lock = self._sample_lock(old_sha, "v3.4.6")
            release = {
                "assets": [
                    {
                        "name": "release-lock.json",
                        "browser_download_url": "https://github.com/Corfirean/coa-server-build/releases/download/server-0.261209.1/release-lock.json",
                    }
                ]
            }
            with patch.object(squid_fallback, "_api", return_value=release), patch.object(
                squid_fallback, "_fetch_release_asset", return_value=prev_lock
            ):
                res = squid_fallback.resolve_fallback(lock_path, repo="Corfirean/coa-server-build")
        self.assertTrue(res["available"])
        self.assertEqual(res["fallbackSha"], old_sha)
        self.assertEqual(res["fallbackRef"], "v3.4.6")
        self.assertEqual(res["failedRef"], "v3.4.7")
        self.assertEqual(res["sourceTag"], "server-0.261209.1")

    def test_resolve_rejects_same_squid_sha(self):
        sha = "1" * 40
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "release-lock.json"
            lock_path.write_text(json.dumps(self._sample_lock(sha, "v3.4.7")), encoding="utf-8")
            prev_lock = self._sample_lock(sha, "v3.4.7")
            release = {
                "assets": [
                    {
                        "name": "release-lock.json",
                        "browser_download_url": "https://github.com/Corfirean/coa-server-build/releases/download/server-0.261209.1/release-lock.json",
                    }
                ]
            }
            with patch.object(squid_fallback, "_api", return_value=release), patch.object(
                squid_fallback, "_fetch_release_asset", return_value=prev_lock
            ):
                res = squid_fallback.resolve_fallback(lock_path, repo="Corfirean/coa-server-build")
        self.assertFalse(res["available"])

    def test_apply_updates_squid_and_recomputes_snapshot(self):
        new_sha = "1" * 40
        old_sha = "2" * 40
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "release-lock.json"
            lock = self._sample_lock(new_sha, "v3.4.7")
            lock["components"]["squid"]["patch"] = "patches/squid.patch"
            lock["components"]["squid"]["patchSha256"] = "0" * 64
            lock_path.write_text(json.dumps(lock), encoding="utf-8")

            updated = squid_fallback.apply_fallback(
                lock_path,
                old_sha,
                "v3.4.6",
                failed_sha=new_sha,
                failed_ref="v3.4.7",
                source_tag="server-0.261209.1",
            )
            reloaded = json.loads(lock_path.read_text(encoding="utf-8"))
        self.assertEqual(reloaded["components"]["squid"]["sha"], old_sha)
        self.assertEqual(reloaded["components"]["squid"]["ref"], "v3.4.6")
        self.assertNotIn("patch", reloaded["components"]["squid"])
        self.assertEqual(reloaded["snapshot"], daily.snapshot(reloaded["components"]))
        self.assertEqual(updated["squidFallback"]["fallbackSha"], old_sha)
        self.assertEqual(updated["squidFallback"]["failedRef"], "v3.4.7")


if __name__ == "__main__":
    unittest.main()
