import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
import poe2c as P  # noqa: E402

LOG = """2026/12/12 10:51:20 77406656 3ef23347 [INFO Client 29396] Connecting to instance server at 1.2.3.4:6112
2026/12/12 10:51:26 77406656 3ef23347 [DEBUG Client 29396] Generating level 3 area "G1_2" with seed 37209
2026/12/12 10:51:27 77406656 3ef23347 [DEBUG Client 29396] [SCENE] Set Source [(null)]
2026/12/12 10:51:27 77406656 3ef23347 [DEBUG Client 29396] [SCENE] Set Source [The Riverbank]
2026/12/12 10:55:01 77406656 3ef23347 [INFO Client 29396] : Olli (Ranger) is now level 4
2026/12/12 10:55:02 77406656 3ef23347 [INFO Client 29396] @From Bob: is now level 99 lol
2026/12/12 10:56:00 77406656 3ef23347 [INFO Client 29396] : Other (Warrior) is now level 50
2026/12/12 10:57:00 77406656 3ef23347 [INFO Client 29396] : Olli has been slain.
2026/12/12 10:58:00 77406656 3ef23347 [INFO Client 29396] @From <GUILD> Seller: Hi, I would like to buy your Divine Orb
"""


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        P.set_home(self.tmp)
        self.docs = os.path.join(self.tmp, "docs")
        os.makedirs(os.path.join(self.docs, "BuildPlanner"))

    def test_client_parse(self):
        st = P.parse_client(LOG.splitlines(), char="Olli")
        self.assertEqual(st["zone"], "The Riverbank")
        self.assertEqual(st["area_level"], 3)
        self.assertEqual(st["level"], 4)
        self.assertEqual(st["cls"], "Ranger")
        self.assertEqual(st["deaths"], 1)
        self.assertEqual([w["who"] for w in st["whispers"]], ["Bob", "Seller"])

    def test_client_first_level_wins_without_char(self):
        st = P.parse_client(LOG.splitlines())
        self.assertEqual(st["char"], "Other")     # без імені — останній левел-ап у журналі

    def test_filter_path(self):
        self.assertEqual(P.filter_path("3-STRICT", "DEFAULT"), "NeverSink's filter 2 - 3-STRICT.filter")
        self.assertEqual(P.filter_path("0-SOFT", "DARKMODE"),
                         "(STYLE) DARKMODE/NeverSink's filter 2 - 0-SOFT (darkmode) .filter")
        with self.assertRaises(RuntimeError):
            P.filter_path("../x", "DEFAULT")

    def test_valid_filter(self):
        good = b"# NeverSink's Indepth Loot Filter\n" + b"Show\n  BaseType \"X\"\n" * 2000
        self.assertTrue(P._valid_filter(good))
        self.assertFalse(P._valid_filter(b"<html>404</html>" * 3000))

    def test_install_filter_offline_cache(self):
        p = mock.patch.object(P, "filter_latest", lambda: {"tag": "1.0.0a"})
        p.start()
        self.addCleanup(p.stop)
        path = P.filter_path("1-REGULAR", "DEFAULT")
        cf = os.path.join(P.CACHE, "filters", "1.0.0a", path.replace("'", "_").replace(" ", "_"))
        os.makedirs(os.path.dirname(cf), exist_ok=True)
        with open(cf, "wb") as f:
            f.write(b"# NeverSink\nShow\n" * 3000)
        r = P.install_filter("1-REGULAR", "DEFAULT", self.docs)
        self.assertTrue(r["first"])
        self.assertTrue(os.path.isfile(os.path.join(self.docs, "NeverSink's filter 2 - 1-REGULAR.filter")))
        self.assertEqual(r["name"], "NeverSink's filter 2 - 1-REGULAR")
        self.assertEqual(P.load_json(os.path.join(P.DATA, "filter.json"))["tag"], "1.0.0a")

    def test_save_and_plan_build(self):
        b = {"name": "Titan Warrior", "author": "GGG", "ascendancy": "Warrior1",
             "passives": ["melee17", {"id": "s1", "level_interval": [1, 14],
                                      "additional_text": "<m>{<red>{Strength +5}}"}],
             "skills": [{"id": "Metadata/Items/Gems/SkillGemEarthquake", "level_interval": [3, 30],
                         "support_skills": ["Metadata/Items/Gems/SupportGemFastForward"]}],
             "inventory_slots": [{"inventory_id": "Weapon1", "additional_text": "<silver>{Any Mace}"}]}
        s = P.save_build(json.dumps(b), docs=self.docs)
        self.assertEqual(s["file"], "Titan Warrior.build")
        self.assertEqual(s["class"], "Titan")
        s2 = P.save_build(json.dumps(b), docs=self.docs)
        self.assertEqual(s2["file"], "Titan Warrior (2).build")
        plan = P.read_build("Titan Warrior.build", self.docs)["plan"]
        self.assertEqual(plan["skills"][0]["name"], "Earthquake")
        self.assertEqual(plan["skills"][0]["supports"], ["Compressed Duration I"])   # SupportGemFastForward у грі
        self.assertEqual(plan["passive_notes"][0]["note"], "Strength +5")
        self.assertEqual(plan["gear"][0]["note"], "Any Mace")
        self.assertEqual(plan["passives_total"], 2)
        self.assertEqual(len(P.list_builds(self.docs)), 2)
        P.delete_build("Titan Warrior (2).build", self.docs)
        self.assertEqual(len(P.list_builds(self.docs)), 1)

    def test_bad_build(self):
        with self.assertRaises(RuntimeError):
            P.save_build("<html>", docs=self.docs)
        with self.assertRaises(RuntimeError):
            P.save_build("[1,2]", docs=self.docs)

    def test_build_name_sanitized(self):
        s = P.save_build(json.dumps({"name": "../../evil/<x>"}), docs=self.docs)
        self.assertNotIn("/", s["file"])
        self.assertTrue(os.path.isfile(os.path.join(self.docs, "BuildPlanner", s["file"])))

    def test_import_download_only_from_downloads(self):
        dl = os.path.join(self.tmp, "Downloads")
        os.makedirs(dl)
        p = os.path.join(dl, "Ice Shot.build")
        with open(p, "w") as f:
            json.dump({"name": "Ice Shot"}, f)
        self.assertEqual(P.downloads()[0]["name"], "Ice Shot")
        self.assertEqual(P.import_download(p, self.docs)["builds"][0]["file"], "Ice Shot.build")
        self.assertEqual(P.downloads(), [])               # уже встановлене не показуємо
        outside = os.path.join(self.tmp, "x.build")
        with open(outside, "w") as f:
            f.write("{}")
        with self.assertRaises(RuntimeError):
            P.import_download(outside, self.docs)

    def test_https_only(self):
        with self.assertRaises(RuntimeError):
            P.import_build_url("file:///etc/passwd", self.docs)

    def test_locate(self):
        steam = os.path.join(self.tmp, "Steam")
        lib = os.path.join(steam, "steamapps")
        os.makedirs(os.path.join(lib, "common", "Path of Exile 2", "logs"))
        os.makedirs(os.path.join(lib, "compatdata", P.APPID, "pfx"))
        with open(os.path.join(lib, f"appmanifest_{P.APPID}.acf"), "w") as f:
            f.write('"AppState"\n{\n\t"installdir"\t\t"Path of Exile 2"\n}\n')
        loc = P.locate(steam)
        self.assertTrue(loc["install"].endswith("Path of Exile 2"))
        self.assertTrue(loc["docs"].endswith(os.path.join("My Games", "Path of Exile 2")))
        self.assertEqual(loc["client"], "")

    def test_ssl_ctx_uses_system_bundle_or_certifi(self):
        with mock.patch.dict(os.environ, {"SSL_CERT_FILE": ""}),                 mock.patch.object(P.os.path, "isfile", return_value=False):
            ctx = P._ssl_ctx()              # без системних сертифікатів — certifi або дефолт, без винятку
        self.assertIsNotNone(ctx)

    def test_redirect_to_http_rejected(self):
        h = P._HttpsOnly()
        with self.assertRaises(RuntimeError):
            h.redirect_request(None, None, 302, "", {}, "http://127.0.0.1:8080/json/version")
        with self.assertRaises(RuntimeError):
            h.redirect_request(None, None, 302, "", {}, "https://localhost/x")

    def test_local_urls_rejected(self):
        with self.assertRaises(RuntimeError):
            P.import_build_url("https://127.0.0.1/x.build", self.docs)

    def test_filter_latest_negative_cache(self):
        calls = []

        def boom(_):
            calls.append(1)
            raise OSError("offline")
        with mock.patch.object(P, "_gh_api", boom):
            with self.assertRaises(OSError):
                P.filter_latest()
            with self.assertRaises(RuntimeError):
                P.filter_latest()          # другий раз — без мережевого запиту
        self.assertEqual(len(calls), 1)
        st = P.filter_status(self.docs)
        self.assertIsNone(st["latest"])

    def test_locate_compat_in_other_library(self):
        steam = os.path.join(self.tmp, "Steam")
        lib = os.path.join(steam, "steamapps")
        sd = os.path.join(self.tmp, "SD")
        os.makedirs(os.path.join(lib, "common", "Path of Exile 2"))
        os.makedirs(os.path.join(sd, "steamapps", "compatdata", P.APPID, "pfx"))
        with open(os.path.join(lib, f"appmanifest_{P.APPID}.acf"), "w") as f:
            f.write('"installdir" "Path of Exile 2"')
        with open(os.path.join(lib, "libraryfolders.vdf"), "w") as f:
            f.write('"libraryfolders" { "1" { "path" "%s" } }' % sd.replace("\\", "\\\\"))
        loc = P.locate(steam)
        self.assertTrue(loc["compat"].startswith(sd))

    def test_build_without_name_gets_name(self):
        s = P.save_build(json.dumps({"skills": []}), name="My Build", docs=self.docs)
        data = P.load_json(os.path.join(self.docs, "BuildPlanner", s["file"]))
        self.assertEqual(data["name"], "My Build")

    def test_delete_without_docs(self):
        with mock.patch.object(P, "locate", return_value={"docs": ""}):
            with self.assertRaises(RuntimeError):
                P.delete_build("x.build", docs="")

    def test_prices_kind_whitelist(self):
        with self.assertRaises(RuntimeError):
            P.prices("../x")

    def _dl(self):
        dl = os.path.join(self.tmp, "Downloads")
        os.makedirs(dl, exist_ok=True)
        return dl

    def test_mobalytics_zip_and_filter_bundle(self):
        import zipfile
        dl = self._dl()
        z = os.path.join(dl, "[1.0] Trinity Cyclone - Duelist.zip")
        with zipfile.ZipFile(z, "w") as f:
            for i, stage in enumerate(("Act 1", "Endgame")):
                f.writestr(f"{stage} - Trinity.build", json.dumps(
                    {"name": f"{stage} - [1.0] Trinity Cyc", "author": "Ronarray", "ascendancy": "Duelist1",
                     "link": "https://mobalytics.gg/poe-2/builds/x"}))
            f.writestr("../evil.build", json.dumps({"name": "evil"}))
            f.writestr("readme.txt", "x")
        flt = os.path.join(dl, "config.filter")
        with open(flt, "w") as f:
            f.write("# NeverSink's filter\nShow\n  Rarity Unique\n")
        items = P.downloads()
        kinds = sorted(i["kind"] for i in items)
        self.assertEqual(kinds, ["filter", "zip"])
        r = P.import_bundle([z, flt], self.docs)
        files = sorted(b["file"] for b in r["builds"])
        self.assertIn("Act 1 - Trinity Cyclone.build", files)       # назва з сайту (ім'я ZIP)
        self.assertIn("evil.build", files)                 # «../evil.build» — лише ім'я, назва не з цього сайту
        self.assertFalse(os.path.exists(os.path.join(self.docs, "evil.build")))
        self.assertEqual(r["filter"], "[1.0] Trinity Cyclone")
        self.assertEqual(r["command"], "/itemfilter [1.0] Trinity Cyclone")
        self.assertTrue(os.path.isfile(os.path.join(self.docs, "[1.0] Trinity Cyclone.filter")))
        self.assertIn("Master at Arms", [b.get("class") for b in P.list_builds(self.docs)])
        # повторне встановлення — перезапис, не «(2)»
        os.utime(z, (1, 2))
        P.import_bundle([z], self.docs)
        self.assertEqual(len(P.list_builds(self.docs)), 3)

    def test_zip_limits_and_non_build_zip(self):
        import zipfile
        dl = self._dl()
        big = os.path.join(dl, "many.zip")
        with zipfile.ZipFile(big, "w") as f:
            for i in range(P.MAX_ZIP_ENTRIES + 1):
                f.writestr(f"{i}.build", "{}")
        other = os.path.join(dl, "Optiscaler.zip")
        with zipfile.ZipFile(other, "w") as f:
            f.writestr("a.dll", "x")
        self.assertEqual(P.downloads(), [])
        with self.assertRaises(RuntimeError):
            P.import_bundle([big], self.docs)

    def test_bad_filter_rejected(self):
        dl = self._dl()
        p = os.path.join(dl, "x.filter")
        with open(p, "w") as f:
            f.write("<html>nope</html>")
        self.assertEqual(P.downloads(), [])
        with self.assertRaises(RuntimeError):
            P.import_bundle([p], self.docs)

    def test_ascendancy_fallback(self):
        self.assertEqual(P.ascendancy_name("Duelist1"), "Master at Arms")
        self.assertEqual(P.ascendancy_name("Spirit2"), "Spirit · асцендансі 2")

    def test_game_filter_from_ini(self):
        with open(os.path.join(self.docs, "poe2_production_Config.ini"), "w", encoding="utf-8-sig") as f:
            f.write("[UI]\nitem_filter=Decky.filter\nitem_filter_loaded_successfully=Decky.filter\n")
        self.assertEqual(P.game_filter(self.docs), {"selected": "Decky.filter", "loaded": "Decky.filter"})

    def test_league_from_economy(self):
        with mock.patch.object(P, "http_get", return_value=json.dumps(
                [{"id": "HC X"}, {"id": "Conquerors of Wraeclast"}]).encode()):
            self.assertEqual(P.league(), "Conquerors of Wraeclast")

    def test_activate_filter_keeps_bom_and_keys(self):
        ini = os.path.join(self.docs, "poe2_production_Config.ini")
        with open(ini, "wb") as f:
            f.write(b"\xef\xbb\xbf[DISPLAY]\nrenderer_type=DirectX12\n[UI]\nitem_filter=Other.filter\nfoo=1\n")
        with open(os.path.join(self.docs, "Decky.filter"), "w") as f:
            f.write("Show\n")
        with mock.patch.object(P, "game_running", return_value=None):
            P.activate_filter(None, self.docs)
        raw = open(ini, "rb").read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"item_filter=Decky.filter\nfoo=1", raw)
        self.assertIn(b"renderer_type=DirectX12", raw)
        self.assertTrue(os.path.isfile(ini + ".p2c.bak"))
        with mock.patch.object(P, "game_running", return_value={"pid": 1, "t": 0}):
            with self.assertRaises(RuntimeError):
                P.activate_filter(None, self.docs)

    def test_activate_filter_adds_ui_key(self):
        ini = os.path.join(self.docs, "poe2_production_Config.ini")
        with open(ini, "w", newline="") as f:
            f.write("[UI]\r\nbar=2\r\n[AUDIO]\r\nx=1\r\n")
        with open(os.path.join(self.docs, "Build-Ron.filter"), "w") as f:
            f.write("Show\n")
        with mock.patch.object(P, "game_running", return_value=None):
            P.activate_filter("Build-Ron", self.docs)
        txt = open(ini, newline="").read()
        self.assertIn("[UI]\r\nbar=2\r\nitem_filter=Build-Ron.filter\r\n[AUDIO]", txt)

    def test_status_reload_needed(self):
        with open(os.path.join(self.docs, "poe2_production_Config.ini"), "w") as f:
            f.write("item_filter=decky.FILTER\n")
        with open(os.path.join(self.docs, "Decky.filter"), "w") as f:
            f.write("Show\n")
        with mock.patch.object(P, "game_running", return_value={"pid": 1, "t": 0}), \
                mock.patch.object(P, "filter_latest", side_effect=RuntimeError("x")):
            st = P.filter_status(self.docs)
        self.assertTrue(st["active"] and st["running"] and st["reload_needed"])

    def test_zip_then_filter_separately(self):
        import zipfile
        dl = self._dl()
        z = os.path.join(dl, "[1.0] Ice Shot  Rain - Deadeye Build.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("Act 1.build", json.dumps({"name": "Act 1", "author": "Ronarray"}))
        P.import_bundle([z], self.docs)
        flt = os.path.join(dl, "config (1).filter")
        with open(flt, "w") as f:
            f.write("Show\n")
        r = P.import_bundle([flt], self.docs)
        self.assertEqual(r["filter"], "[1.0] Ice Shot - Rain")
        # оновлення NeverSink не губить фільтр під білд
        with mock.patch.object(P, "fetch_filter", return_value=(b"x", "1.0")):
            P.install_filter("1-REGULAR", "DEFAULT", self.docs)
        self.assertEqual(P.load_json(os.path.join(P.DATA, "filter.json"))["custom"]["name"], "[1.0] Ice Shot - Rain")
        with open(os.path.join(self.docs, "poe2_production_Config.ini"), "w") as f:
            f.write("item_filter=[1.0] Ice Shot - Rain.filter\n")
        with mock.patch.object(P, "game_running", return_value=None), \
                mock.patch.object(P, "filter_latest", side_effect=RuntimeError("x")):
            st = P.filter_status(self.docs)
        self.assertTrue(st["custom_active"])
        self.assertFalse(st["active"])

    def test_corrupt_zip_does_not_break_list(self):
        dl = self._dl()
        with open(os.path.join(dl, "bad.zip"), "wb") as f:
            f.write(b"PK\x03\x04garbage" * 10)
        with open(os.path.join(dl, "ok.build"), "w") as f:
            json.dump({"name": "ok"}, f)
        self.assertEqual([d["name"] for d in P.downloads()], ["ok"])

    def test_failed_file_not_offered_again(self):
        dl = self._dl()
        junk = os.path.join(dl, "junk.build")
        open(junk, "w").close()
        good = os.path.join(dl, "good.build")
        with open(good, "w") as f:
            json.dump({"name": "good"}, f)
        r = P.import_bundle([junk, good], self.docs)
        self.assertEqual(len(r["builds"]), 1)
        self.assertEqual(len(r["errors"]), 1)
        self.assertEqual(P.downloads(), [])

    def test_build_update_tracking(self):
        import zipfile
        dl = self._dl()
        link = "https://mobalytics.gg/poe-2/builds/trinity"

        def mk(name, act1_text, t):
            z = os.path.join(dl, name)
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("Act 1 - Trinity.build", json.dumps({"name": "Act 1 - Trinity", "author": "Ron", "link": link,
                                                                  "skills": [act1_text]}))
                f.writestr("Endgame - Trinity.build", json.dumps({"name": "Endgame - Trinity", "author": "Ron", "link": link}))
            os.utime(z, (t, t))
            return z
        r = P.import_bundle([mk("Trinity a.zip", "x", 100)], self.docs)
        self.assertEqual(r["update"][0]["new"], True)
        self.assertEqual(r["update"][0]["name"], "Trinity a")
        r = P.import_bundle([mk("Trinity a.zip", "x", 200)], self.docs)
        self.assertEqual((r["update"][0]["new"], r["update"][0]["changed"]), (False, 0))
        r = P.import_bundle([mk("Trinity a.zip", "y", 300)], self.docs)
        self.assertEqual(r["update"][0]["changed"], 1)
        tb = P.tracked_builds(self.docs)
        self.assertEqual((tb[0]["link"], tb[0]["files"], tb[0]["due"]), (link, 2, False))
        tr = P.load_json(os.path.join(P.DATA, P.TRACK))
        tr[link]["checked"] -= 8 * 86400
        P.save_json(os.path.join(P.DATA, P.TRACK), tr)
        self.assertTrue(P.tracked_builds(self.docs)[0]["due"])
        for f in os.listdir(os.path.join(self.docs, "BuildPlanner")):
            os.remove(os.path.join(self.docs, "BuildPlanner", f))
        self.assertEqual(P.tracked_builds(self.docs), [])      # видалений з гри — не нагадуємо

    def test_group_names(self):
        self.assertEqual(P._group_name(["Ice Strike - Invoker"]), "Ice Strike - Invoker")
        self.assertEqual(P._group_name(["Act 1 - Trinity"]), "Trinity")
        self.assertEqual(P._group_name(["Act 1 - X - Trinity", "Endgame - X - Trinity"]), "X - Trinity")

    def test_stale_stages_and_mark_checked(self):
        link = "https://mobalytics.gg/poe-2/builds/t"
        mk = lambda n: json.dumps({"name": n, "link": link + "#v1"})
        a = [P.save_build(mk("Act 1 - T"), "Act 1 - T", self.docs, overwrite=True),
             P.save_build(mk("Endgame - T"), "Endgame - T", self.docs, overwrite=True)]
        P._track_builds(a)
        b = [P.save_build(mk("Act 1 - T"), "Act 1 - T", self.docs, overwrite=True),
             P.save_build(mk("Act 2 - T"), "Act 2 - T", self.docs, overwrite=True)]
        u = P._track_builds(b)[0]
        self.assertEqual((u["link"], u["added"], u["stale"]), (link, 1, ["Endgame - T.build"]))
        tr = P.load_json(os.path.join(P.DATA, P.TRACK))
        tr[link]["checked"] -= 9 * 86400
        P.save_json(os.path.join(P.DATA, P.TRACK), tr)
        self.assertTrue(P.tracked_builds(self.docs)[0]["due"])
        P.mark_checked(link)
        self.assertFalse(P.tracked_builds(self.docs)[0]["due"])

    def test_preexisting_build_not_new(self):
        raw = json.dumps({"name": "Act 1 - Z", "link": "https://x.test/z"})
        P.save_build(raw, "Act 1 - Z", self.docs)
        u = P._track_builds([P.save_build(raw, "Act 1 - Z", self.docs, overwrite=True)])[0]
        self.assertFalse(u["new"])

    def test_corrupt_tracking_file(self):
        P.save_json(os.path.join(P.DATA, P.TRACK), [1, 2])
        self.assertEqual(P.tracked_builds(self.docs), [])
        P.save_json(os.path.join(P.DATA, P.TRACK), {"https://x": 5})
        self.assertEqual(P.tracked_builds(self.docs), [])
        b = P.save_build(json.dumps({"name": "Q", "link": "https://x"}), "Q", self.docs)
        self.assertEqual(len(P._track_builds([b])), 1)

    def test_mobalytics_url_rejected(self):
        with self.assertRaises(RuntimeError):
            P.import_build_url("https://mobalytics.gg/poe-2/builds/x", self.docs)

    def test_site_names(self):
        t = P.site_title("[1.0] Trinity Cyclone  Worldcutter - Master At Arms Duelist Build - League Starter to Endgame")
        self.assertEqual(t, "[1.0] Trinity Cyclone / Worldcutter - Master At Arms Duelist Build - League Starter to Endgame")
        self.assertEqual(P.site_build_name("Endgame - [1.0] Trinity Cyclone / Worldc", t), "Endgame - Trinity Cyclone / Worldcutter")
        long = P.site_build_name("Early Endgame - [1.0] Trinity Cyclone / ".strip(), t)
        self.assertLessEqual(len(long.encode()), P.MAX_BUILD_NAME)
        self.assertTrue(long.startswith("Early Endgame - Trinity"))
        self.assertEqual(P.ns_name("0-SOFT", "DARKMODE"), "NeverSink's filter 2 - 0-SOFT (darkmode)")

    def test_migrate_decky_to_neversink_name(self):
        with open(os.path.join(self.docs, "Decky.filter"), "w") as f:
            f.write("Show\n")
        with open(os.path.join(self.docs, "poe2_production_Config.ini"), "w") as f:
            f.write("[UI]\nitem_filter=Decky.filter\n")
        P.save_json(os.path.join(P.DATA, "filter.json"), {"strictness": "1-REGULAR", "style": "DEFAULT"})
        with mock.patch.object(P, "game_running", return_value=None):
            name = P.migrate_filter_name(self.docs)
        self.assertEqual(name, "NeverSink's filter 2 - 1-REGULAR")
        self.assertFalse(os.path.exists(os.path.join(self.docs, "Decky.filter")))
        self.assertEqual(P.game_filter(self.docs)["selected"], name + ".filter")

    def test_new_strictness_switches_active_filter(self):
        P.save_json(os.path.join(P.DATA, "filter.json"), {"name": "NeverSink's filter 2 - 1-REGULAR"})
        with open(os.path.join(self.docs, "NeverSink's filter 2 - 1-REGULAR.filter"), "w") as f:
            f.write("Show\n")
        with open(os.path.join(self.docs, "poe2_production_Config.ini"), "w") as f:
            f.write("[UI]\nitem_filter=NeverSink's filter 2 - 1-REGULAR.filter\n")
        with mock.patch.object(P, "fetch_filter", return_value=(b"Show\n", "1.0")), \
                mock.patch.object(P, "game_running", return_value=None):
            r = P.install_filter("3-STRICT", "DEFAULT", self.docs)
        self.assertEqual(r["switch"], "switched")
        self.assertEqual(P.game_filter(self.docs)["selected"], "NeverSink's filter 2 - 3-STRICT.filter")
        self.assertFalse(os.path.exists(os.path.join(self.docs, "NeverSink's filter 2 - 1-REGULAR.filter")))
        with mock.patch.object(P, "fetch_filter", return_value=(b"Show\n", "1.0")), \
                mock.patch.object(P, "game_running", return_value={"pid": 1, "t": 0}):
            r = P.install_filter("4-VERY-STRICT", "DEFAULT", self.docs)
        self.assertEqual(r["switch"], "pending")          # гра йде — старий файл лишається
        self.assertTrue(os.path.exists(os.path.join(self.docs, "NeverSink's filter 2 - 3-STRICT.filter")))

    def test_stage_variants_do_not_collide(self):
        import zipfile
        dl = self._dl()
        z = os.path.join(dl, "[1.0] Trinity Cyclone  Worldcutter - Duelist.zip")
        with zipfile.ZipFile(z, "w") as f:
            for v in ("Budget", "Juiced"):
                f.writestr(f"{v}.build", json.dumps({"name": f"Endgame - {v} - [1.0] Trinity Cyclon"}))
        r = P.import_bundle([z], self.docs)
        self.assertEqual(len({b["file"] for b in r["builds"]}), 2)
        names = sorted(P.load_json(os.path.join(self.docs, "BuildPlanner", b["file"]))["name"] for b in r["builds"])
        self.assertTrue(all(len(n.encode()) <= P.MAX_BUILD_NAME for n in names))

    def test_non_mobalytics_zip_keeps_names(self):
        import zipfile
        dl = self._dl()
        z = os.path.join(dl, "builds.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("a.build", json.dumps({"name": "Ice Shot Deadeye"}))
            f.writestr("b.build", json.dumps({"name": "Spark Stormweaver"}))
        r = P.import_bundle([z], self.docs)
        self.assertEqual(sorted(b["name"] for b in r["builds"]), ["Ice Shot Deadeye", "Spark Stormweaver"])

    def test_finish_pending_after_game_closed(self):
        old, new = "NeverSink's filter 2 - 1-REGULAR", "NeverSink's filter 2 - 3-STRICT"
        for n in (old, new):
            with open(os.path.join(self.docs, n + ".filter"), "w") as f:
                f.write("Show\n")
        with open(os.path.join(self.docs, "poe2_production_Config.ini"), "w") as f:
            f.write(f"[UI]\nitem_filter={old}.filter\n")
        P.save_json(os.path.join(P.DATA, "filter.json"), {"name": new, "pending_old": old})
        with mock.patch.object(P, "game_running", return_value=None):
            self.assertEqual(P.finish_pending(self.docs), "done")
        self.assertEqual(P.game_filter(self.docs)["selected"], new + ".filter")
        self.assertFalse(os.path.exists(os.path.join(self.docs, old + ".filter")))

    def test_users_own_neversink_file_backed_up(self):
        n = "NeverSink's filter 2 - 1-REGULAR"
        with open(os.path.join(self.docs, n + ".filter"), "w") as f:
            f.write("Show # мої правки\n")
        with mock.patch.object(P, "fetch_filter", return_value=(b"Show\n", "1.0")), \
                mock.patch.object(P, "game_running", return_value=None):
            P.install_filter("1-REGULAR", "DEFAULT", self.docs)
        self.assertTrue(os.path.isfile(os.path.join(self.docs, n + ".filter.p2c.bak")))

    def test_session_town_relogin_act(self):
        L = [
            "2026/12/12 13:00:00 1 a [INFO Client 1] ***** LOG FILE OPENING *****",
            "2026/12/12 13:00:01 1 a [INFO Client 1] : Old (Monk) is now level 9",
            "2026/12/12 13:41:00 1 a ***** LOG FILE OPENING *****",
            "2026/12/12 13:42:00 1 a [DEBUG Client 360] Generating level 1 area \"G1_1\" with seed 1",
            "2026/12/12 13:42:01 1 a [INFO Client 360] : DarthRev_ (Witch) is now level 2",
            "2026/12/12 13:42:40 1 a [DEBUG Client 360] Generating level 15 area \"G1_town\" with seed 2",
            "2026/12/12 13:42:41 1 a [DEBUG Client 360] [SCENE] Set Source [Clearfell Encampment]",
            "2026/12/12 13:42:42 1 a [DEBUG Client 360] [SCENE] Set Source [Act 1]",
        ]
        st = P.parse_client(P.session_lines(L))
        self.assertEqual((st["char"], st["level"], st["town"], st["zone"]), ("DarthRev_", 2, True, "Clearfell Encampment"))
        L.append("2026/12/12 14:00:15 1 a [INFO Client 360] Async connecting to fra.login.pathofexile2.com:20481")
        st = P.parse_client(P.session_lines(L))
        self.assertIsNone(st["char"])

    def test_stage_for_level(self):
        for n in ("Lvl 1-23 - Trinity", "Lvl 23-46 - Trinity", "Endgame - Trinity"):
            P.save_build(json.dumps({"name": n}), n, self.docs)
        self.assertEqual(P.stage_for(30, self.docs)["name"], "Lvl 23-46 - Trinity")
        self.assertEqual(P.stage_for(80, self.docs)["name"], "Endgame - Trinity")
        self.assertIsNone(P.stage_for(None, self.docs))

    def test_client_source_prefers_latest(self):
        logs = os.path.join(self.tmp, "logs")
        os.makedirs(logs)
        c, l = os.path.join(logs, "Client.txt"), os.path.join(logs, "LatestClient.txt")
        for x in (c, l):
            open(x, "w").close()
        self.assertEqual(P.client_source(c), l)
        os.remove(l)
        self.assertEqual(P.client_source(c), c)

    def test_build_plan_link_https_only(self):
        self.assertEqual(P.build_plan({"name": "x", "link": "steam://run/1"})["link"], "")
        self.assertEqual(P.build_plan({"name": "x", "link": "https://a.b/c"})["link"], "https://a.b/c")

    def test_stage_for_skips_other_class(self):
        P.save_build(json.dumps({"name": "Lvl 23-46 - Trinity", "ascendancy": "Duelist1"}), "a", self.docs)
        P.save_build(json.dumps({"name": "Lvl 20-40 - Blood Mage", "ascendancy": "Witch2"}), "b", self.docs)
        self.assertEqual(P.stage_for(30, self.docs, "Witch")["name"], "Lvl 20-40 - Blood Mage")
        self.assertIsNone(P.stage_for(30, self.docs, "Ranger"))

    def test_migrate_without_settings_reads_header(self):
        with open(os.path.join(self.docs, "Decky.filter"), "w") as f:
            f.write("# NeverSink's Indepth Loot Filter\n# VERSION:  1.0.0a\n# TYPE:     1-REGULAR\n# STYLE:    DEFAULT\nShow\n")
        with open(os.path.join(self.docs, "poe2_production_Config.ini"), "w") as f:
            f.write("[UI]\nitem_filter=Decky.filter\n")
        with mock.patch.object(P, "game_running", return_value=None):
            self.assertEqual(P.migrate_filter_name(self.docs), "NeverSink's filter 2 - 1-REGULAR")
        st = P.load_json(os.path.join(P.DATA, "filter.json"))
        self.assertEqual((st["strictness"], st["tag"]), ("1-REGULAR", "1.0.0a"))

    def test_recover_state_from_selected_neversink(self):
        n = "NeverSink's filter 2 - 0-SOFT (darkmode)"
        with open(os.path.join(self.docs, n + ".filter"), "w") as f:
            f.write("# VERSION:  1.0.0a\n# TYPE:     0-SOFT\n# STYLE:    darkmode\nShow\n")
        with open(os.path.join(self.docs, "poe2_production_Config.ini"), "w") as f:
            f.write("[UI]\nitem_filter=" + n + ".filter\n")
        with mock.patch.object(P, "game_running", return_value=None):
            st = P.filter_status(self.docs)
        self.assertTrue(st["installed"] and st["active"])
        self.assertEqual((st["name"], st["strictness"], st["style"]), (n, "0-SOFT", "DARKMODE"))

    def test_migrate_foreign_type_keeps_decky(self):
        with open(os.path.join(self.docs, "Decky.filter"), "w") as f:
            f.write("# TYPE: CUSTOM\nShow\n")
        with mock.patch.object(P, "game_running", return_value=None):
            self.assertEqual(P.migrate_filter_name(self.docs), "")
        self.assertTrue(os.path.isfile(os.path.join(self.docs, "Decky.filter")))

    def test_summary_base_class_and_link(self):
        b = P.save_build(json.dumps({"name": "Lvl 1-23 - T", "ascendancy": "Duelist1",
                                     "link": "https://mobalytics.gg/x"}), "x", self.docs)
        s = P.list_builds(self.docs)[0]
        self.assertEqual((s["base"], s["class"], s["link"]), ("Duelist", "Master at Arms", "https://mobalytics.gg/x"))
        self.assertEqual(b["file"], "x.build")

    def test_build_now_tracker(self):
        b = {"name": "Lvl 1-23 - T", "ascendancy": "Duelist1",
             "skills": [{"id": "Metadata/Items/Gems/SkillGemCyclone", "level_interval": [10, 100],
                         "support_skills": ["Metadata/Items/Gems/SupportGemBrutality"]},
                        {"id": "Metadata/Items/Gems/SkillGemShieldCharge", "level_interval": [14, 100]},
                        {"id": "Metadata/Items/Gems/SkillGemTrinity", "level_interval": [58, 100]}],
             "inventory_slots": [{"inventory_id": "Weapon1", "level_interval": [1, 100], "additional_text": "Keen Greatsword\n1. +# Life"},
                                 {"inventory_id": "Helm1", "unique_name": "Blood Price", "level_interval": [30, 100]}],
             "passives": [{"id": "x", "level_interval": [10, 20], "additional_text": "<red>{Take Strength}"}]}
        P.save_build(json.dumps(b), "Lvl 1-23 - T", self.docs)
        t = P.build_now(12, "Duelist", self.docs)
        self.assertEqual([g["name"] for g in t["now"]], ["Cyclone"])
        self.assertEqual(t["now"][0]["supports"], ["Brutality I"])   # офіційна назва з gem_names.json
        self.assertEqual([g["name"] for g in t["soon"]], ["Shield Charge"])
        self.assertEqual([{k: g[k] for k in ("slot", "unique", "hint", "inv")} for g in t["gear"]],
                         [{"slot": "Зброя", "unique": "", "hint": "Keen Greatsword", "inv": "Weapon1"}])
        self.assertEqual(P.gear_lines(t["gear"])[0].split(" — ")[0], "Зброя: Keen Greatsword")
        self.assertEqual(t["notes"], ["Take Strength"])
        self.assertIsNone(P.build_now(12, "Witch", self.docs))

    def test_map_runs_and_summary(self):
        L = [
            '2026/12/12 20:00:00 1 a [DEBUG Client 1] Generating level 70 area "HideoutFelled" with seed 1',
            '2026/12/12 20:01:00 1 a [DEBUG Client 1] Generating level 70 area "MapBluff" with seed 2',
            '2026/12/12 20:01:01 1 a [DEBUG Client 1] [SCENE] Set Source [Bluff]',
            '2026/12/12 20:03:00 1 a [INFO Client 1] : Olli has been slain.',
            '2026/12/12 20:06:00 1 a [DEBUG Client 1] Generating level 70 area "HideoutFelled" with seed 3',
            '2026/12/12 20:06:01 1 a [DEBUG Client 1] [SCENE] Set Source [Felled Hideout]',
            '2026/12/12 20:07:00 1 a [DEBUG Client 1] Generating level 71 area "MapWetlands" with seed 4',
            '2026/12/12 20:07:01 1 a [DEBUG Client 1] [SCENE] Set Source [Wetlands]',
        ]
        runs = P.map_runs(L, "Olli")
        self.assertEqual([r["name"] for r in runs], ["Bluff", "Wetlands"])
        self.assertEqual((runs[0]["dur"], runs[0]["deaths"]), (301, 1))      # без часу в схованці
        self.assertTrue(runs[1]["open"])
        t0 = P._ts(L[2])
        sm = P.map_summary(runs, [(t0 + 60, 5.0), (t0 - 3600, 99.0)])
        self.assertEqual((sm["maps"], sm["avg_s"], sm["deaths"], sm["checked_n"], sm["checked_ex"]), (2, 301, 1, 1, 5.0))


if __name__ == "__main__":
    unittest.main()
