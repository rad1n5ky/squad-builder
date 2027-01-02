"""The whole app but the page, on a made-up install (fake_install.py) with the real Diamond Dynasty server code.

Set SQUAD_TEST_PACKAGES to Fastball's tools/packages folder.
"""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import fake_install  # noqa: E402
from sblib import app, install, window  # noqa: E402

PACKAGES = os.environ.get("SQUAD_TEST_PACKAGES", "")


@unittest.skipUnless(PACKAGES and Path(PACKAGES, "dd.py").is_file(), "SQUAD_TEST_PACKAGES: no server code")
class Squads(unittest.TestCase):
    PS5 = KIT = False

    @classmethod
    def setUpClass(cls):
        cls.made = tempfile.TemporaryDirectory()
        cls.model = fake_install.make(PACKAGES, Path(cls.made.name) / "model", ps5=cls.PS5, kit=cls.KIT)

    @classmethod
    def tearDownClass(cls):
        cls.made.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Games" / "DD"
        shutil.copytree(self.model, self.root)
        patch = mock.patch.dict(os.environ, APPDATA=str(Path(tmp.name) / "appdata"))
        patch.start()
        self.addCleanup(patch.stop)
        self.state = app.State()
        self.addCleanup(self.state.close)
        self.assertEqual(self.state.pick(str(self.root)), dict(ok=True))
        self.save = self.state.install.save
        self.start = self.ask("load")
        self.cards = {card["id"]: card for card in self.start["cards"]}

    def ask(self, op, refused=False, **rest):
        answer = self.state.ask(op, **rest)
        self.assertEqual("error" in answer, refused, answer.get("error"))
        self.assertNotIn("unexpected", answer)
        return answer

    def files(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file() and p != self.save}

    @staticmethod
    def spots(answer):
        return {(row["group"], row["index"]): (row["id"], row["at"]) for row in answer["squad"]["rows"]}

    def free(self, answer, fits):
        """The best card that fits and whose player isn't in the squad."""
        players = {row["player"] for row in answer["squad"]["rows"]}
        return next(c for c in self.cards.values() if c["player"] not in players and fits(c))

    def test_the_squad_and_the_cards(self):
        self.assertEqual([len([k for k in self.spots(self.start) if k[0] == g]) for g in
                          ("lineup", "bench", "starters", "relief")], [9, 4, 5, 8])
        self.assertGreater(len(self.cards), 1500)
        self.assertEqual(len({c["series"] for c in self.cards.values()}), 6)
        self.assertEqual(self.start["team"], "Cascadia Testers")

    def test_adding_moving_and_undo(self):
        before = self.spots(self.start)
        new = self.free(self.start, lambda c: c["spot"] == 8)
        index = next(i for (g, i), (_, at) in before.items() if g == "lineup" and at == 8)
        added = self.ask("assign", item=new["id"], group="lineup", index=index)
        self.assertEqual(self.spots(added)["lineup", index], (new["id"], 8))
        self.assertEqual(sum(self.spots(added)[k] != before[k] for k in before), 1)

        field = self.spots(self.ask("move", **{"from": ["lineup", 0], "to": ["lineup", 1]}))
        was = self.spots(added)
        self.assertEqual(field["lineup", 0], (was["lineup", 0][0], was["lineup", 1][1]))    # new position, same turn
        self.assertEqual(field["lineup", 1], (was["lineup", 1][0], was["lineup", 0][1]))
        order = self.spots(self.ask("move", order=True, **{"from": ["lineup", 0], "to": ["lineup", 1]}))
        self.assertEqual((order["lineup", 0], order["lineup", 1]), (field["lineup", 1], field["lineup", 0]))
        bench = self.spots(self.ask("move", **{"from": ["bench", 2], "to": ["lineup", 4]}))
        self.assertEqual((bench["bench", 2][0], bench["lineup", 4]), (order["lineup", 4][0], (order["bench", 2][0], order["lineup", 4][1])))
        for _ in range(4):
            last = self.ask("undo")
        self.assertEqual(self.spots(last), before)
        self.assertEqual(last["undo"], "")
        self.ask("undo", refused=True)

    def test_positions_are_marked(self):
        for fits, test in ((1, lambda c: 6 in c["second"]), (2, lambda c: c["spot"] not in (0, 6) and 6 not in c["second"])):
            index = next(i for (g, i), (_, at) in self.spots(self.start).items() if g == "lineup" and at == 6)
            card = self.free(self.start, test)
            row = next(r for r in self.ask("assign", item=card["id"], group="lineup", index=index)["squad"]["rows"] if r["id"] == card["id"])
            self.assertEqual((row["fits"], row["at"]), (fits, 6))

    def test_what_the_game_would_refuse(self):
        content = self.save.read_bytes()
        starter = self.free(self.start, lambda c: c["starter"])
        hitter = self.free(self.start, lambda c: c["spot"] == 3)
        self.assertIn("can't play", self.ask("assign", True, item=starter["id"], group="lineup", index=0)["error"])
        self.assertIn("can't play", self.ask("assign", True, item=starter["id"], group="relief", index=0)["error"])
        self.assertIn("can't play", self.ask("assign", True, item=hitter["id"], group="starters", index=0)["error"])
        self.assertIn("change places", self.ask("move", True, **{"from": ["starters", 0], "to": ["relief", 0]})["error"])
        self.ask("assign", True, item=5, group="lineup", index=0)
        self.ask("assign", True, item=hitter["id"], group="lineup", index=9)
        self.ask("delete", True, index=0)
        inside = {row["player"]: row for row in self.start["squad"]["rows"]}
        other = next(c for c in self.cards.values() if c["player"] in inside and c["id"] != inside[c["player"]]["id"] and c["spot"])
        spot = inside[other["player"]]
        elsewhere = next(row for row in inside.values() if row["group"] == "lineup" and row is not spot)
        self.assertIn("already", self.ask("assign", True, item=other["id"], group="lineup", index=elsewhere["index"])["error"])
        self.assertEqual(self.save.read_bytes(), content)
        self.ask("assign", item=other["id"], group=spot["group"], index=spot["index"])      # in his own place it's fine

    def test_squads(self):
        best = self.ask("best")
        self.assertGreater(best["squad"]["stats"]["ovr"], self.start["squad"]["stats"]["ovr"])
        two = self.ask("copy", name="Second")
        self.assertEqual([(q["name"], q["active"]) for q in two["squads"]], [("Testers", False), ("Second", True)])
        self.assertEqual(self.spots(two), self.spots(best))
        three = self.ask("new", name="Third")
        self.assertEqual(self.spots(three), self.spots(self.start))                 # the starter team
        self.assertEqual(self.spots(self.ask("use", index=1)), self.spots(best))
        self.assertEqual(self.ask("rename", name="Two")["squads"][1]["name"], "Two")
        gone = self.ask("delete", index=1)
        self.assertEqual([q["name"] for q in gone["squads"]], ["Testers", "Third"])
        back = self.ask("undo")
        self.assertEqual([(q["name"], q["active"]) for q in back["squads"]], [("Testers", False), ("Two", True), ("Third", False)])
        self.assertEqual(self.spots(back), self.spots(best))
        for _ in range(back["room"] - 3):
            self.ask("new")
        self.assertIn("10", self.ask("new", True)["error"])
        self.state.close()
        self.assertEqual(len(self.ask("load")["squads"]), 10)

    def test_who_is_in_which_squad(self):
        players = {row["player"] for row in self.start["squad"]["rows"]}
        self.assertEqual(set(self.start["squads"][0]["players"]), players)
        self.ask("new", name="Third")
        best = self.ask("best")
        self.assertEqual(set(best["squads"][0]["players"]), players)             # the first squad, now not in use
        self.assertEqual(set(best["squads"][1]["players"]), {row["player"] for row in best["squad"]["rows"]})
        self.assertNotEqual(best["squads"][0]["players"], best["squads"][1]["players"])

    def test_only_the_squads_change_and_only_in_the_save(self):
        files, before = self.files(), json.loads(self.save.read_text(encoding="utf-8"))
        self.ask("best")
        self.ask("copy")
        after = json.loads(self.save.read_text(encoding="utf-8"))
        self.assertEqual(self.files(), files)
        changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        self.assertLessEqual(changed, {"squad", "unlocked_squad", "squad_builds", "touched"})

    def test_the_team(self):
        files, before = self.files(), json.loads(self.save.read_text(encoding="utf-8"))
        lists = self.ask("lists")
        kit = next(row for row in lists["uniforms"] if row["name"].endswith("City Connect") and row["club"] == 13)
        self.assertEqual(len(lists["uniforms"]), 120)
        self.assertEqual(kit["art"], "game/UNI_C13-CC1H")
        self.assertIn([1200, "Tacoma"], lists["voices"]["audio_comm_location"])
        self.ask("team", values=dict(name=" Orcas ", abbreviation="ORC", primary_hue=152, audio_comm_name=2297))
        self.ask("uniform", side="home", item=kit["id"])
        bat = lists["gear"]["0"][0]["id"]
        self.ask("gear", slot=0, item=bat)
        answer = self.ask("gear", slot=14, item=lists["gear"]["14"][0]["id"])
        self.assertEqual(answer["team"], "Cascadia Orcas")
        details = answer["details"]
        self.assertEqual((details["texts"]["abbreviation"], details["colors"][0], details["voices"]["audio_comm_name"]), ("ORC", 152, 2297))
        self.assertEqual(details["uniforms"]["home"], dict(created=False, club=13, uniform=kit["id"], mixed=False))
        self.assertTrue(details["uniforms"]["away"]["created"])
        self.assertEqual(details["gear"]["0"], bat)
        after = json.loads(self.save.read_text(encoding="utf-8"))
        self.assertEqual(after["team"]["home_uniform_id"], 13 | kit["id"] << 16 | kit["id"] << 32 | kit["id"] << 48)
        self.assertLessEqual({key for key in before.keys() | after.keys() if before.get(key) != after.get(key)},
                             {"team", "team_equipment", "touched"})
        self.assertEqual(self.files(), files)
        self.assertTrue(self.ask("uniform", side="home", item=0)["details"]["uniforms"]["home"]["created"])
        while answer["undo"]:
            answer = self.ask("undo")
        self.assertEqual(answer["details"], self.start["details"])

    def test_pictures_are_the_current_ones_and_your_own_go_first(self):
        def art():
            lists = app.with_pictures(self.state.install, self.ask("lists"))
            return next(row["art"] for row in lists["uniforms"] if row["file"] == "UNI_C13-CC1H")

        def read(address):
            return app.item_file(self.state.install, address.partition("?")[0]).read_bytes()
        stock, first = self.state.install.romfs / "CROSS" / "LIVE" / "UNI_C13-CC1H.WEBP", art()
        self.assertEqual((first, art() == first), (art(), True))
        self.assertTrue(first.startswith("game/UNI_C13-CC1H?"))
        stock.write_bytes(b"another picture")
        second = art()
        self.assertNotEqual(second, first)
        self.assertEqual(read(second), b"another picture")
        folder = app.data_dir() / "kits"
        folder.mkdir()
        (folder / "uni_c13-cc1h.webp").write_bytes(b"mine")
        (folder / "notes.txt").write_bytes(b"no picture")
        self.assertTrue(art().startswith("own/UNI_C13-CC1H?"))
        self.assertEqual(read(art()), b"mine")
        (folder / "UNI_C13-CC1H.png").write_bytes(b"mine too")
        self.assertEqual(read(art()), b"mine too")
        self.assertIsNone(app.item_file(self.state.install, "own/notes"))
        self.assertIsNone(app.item_file(self.state.install, "own/../settings"))
        stock.unlink()                                          # a uniform without a picture in the game can get one, too
        self.state.close()
        self.ask("load")
        self.assertTrue(art().startswith("own/"))
        for file in folder.iterdir():
            file.unlink()
        self.assertEqual(art(), "")
        self.assertEqual(stock.exists(), False)

    def test_the_server_sends_the_picked_kits_to_the_game(self):
        """Seattle (club 13) at home and on the road, over a road kit of another club saved before."""
        kits = {row["name"]: row for row in self.ask("lists")["uniforms"] if row["club"] == 13}
        other = next(row for row in self.ask("lists")["uniforms"] if row["club"] == 20)
        home, road = (next(row["id"] for name, row in kits.items() if name.endswith(kind)) for kind in ("City Connect", "Alternate 1"))
        self.ask("uniform", side="away", item=other["id"])
        self.ask("uniform", side="home", item=home)
        shown = self.ask("uniform", side="away", item=road)["details"]["uniforms"]
        self.assertEqual([(shown[side]["club"], shown[side]["uniform"], shown[side]["mixed"]) for side in ("home", "away")],
                         [(13, home, False), (13, road, False)])
        self.state.close()
        code = ("import sys, json, pathlib\nsys.path.insert(0, sys.argv[1])\nimport dd\n"
                "team = dd.DiamondDynasty(pathlib.Path(sys.argv[3]), dd.load_catalogue(pathlib.Path(sys.argv[2])), {}).team_attrs()\n"
                "print(json.dumps([team['home_uniform_team_id'], team['away_uniform_team_id']]))")
        place = self.state.install
        sent = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(place.packages), str(place.romfs / "FRONTEND" / "STATS"),
                               str(self.save)], capture_output=True, text=True, env={**os.environ, "DD_CONTENT": str(place.content)})
        self.assertEqual(sent.returncode, 0, sent.stderr)
        self.assertEqual(json.loads(sent.stdout), [13 | kit << 16 | kit << 32 | kit << 48 for kit in (home, road)])

    def test_team_details_the_game_would_refuse(self):
        content = self.save.read_bytes()
        for values in (dict(name=""), dict(name="x" * 25), dict(abbreviation="ABCDE"), dict(primary_hue=361), dict(primary_brightness=256)):
            self.ask("team", True, values=values)
        self.ask("uniform", True, side="home", item=99999)
        self.ask("uniform", True, side="left", item=0)
        self.ask("gear", True, slot=0, item=99999)
        self.ask("gear", True, slot=3, item=0)
        self.ask("team", values=dict(name="Testers"))           # nothing new, nothing saved
        self.assertEqual(self.save.read_bytes(), content)

    def test_only_owned_uniforms_without_unlock_all_equipment(self):
        cfg = self.state.install.data.parent.parent / "mlb.cfg"
        cfg.write_text(cfg.read_text(encoding="utf-8") + "MLB_DD_UNLOCK_ALL_COSMETICS=0\n", encoding="utf-8")
        self.ask("load")
        if "def owned(" in (self.state.install.packages / "dd_cosmetics.py").read_text(encoding="utf-8"):
            self.assertEqual(self.ask("lists")["uniforms"], [])

    def test_a_backup_before_the_first_change(self):
        content = self.save.read_bytes()
        kept = lambda: sorted(self.state.backups().glob("*.json"))
        self.assertEqual(kept(), [])
        self.ask("best")
        self.ask("copy")
        self.assertEqual([p.read_bytes() for p in kept()], [content])

    def test_a_save_that_the_game_wrote_in_between(self):
        self.ask("best")
        state = json.loads(self.save.read_text(encoding="utf-8"))
        state["stubs_test"] = 12345
        self.save.write_text(json.dumps(state), encoding="utf-8")
        answer = self.ask("move", **{"from": ["lineup", 0], "to": ["lineup", 1]})
        self.assertTrue(answer["stale"])
        self.assertEqual(answer["undo"], "")
        self.assertNotIn("stale", self.ask("move", **{"from": ["lineup", 0], "to": ["lineup", 1]}))
        self.assertEqual(json.loads(self.save.read_text(encoding="utf-8"))["stubs_test"], 12345)

    def test_nothing_while_the_game_runs(self):
        content = self.save.read_bytes()
        with mock.patch.object(install, "game_running", lambda: "mlb.exe"):
            self.assertIn("running", self.ask("best", True)["error"])
            self.ask("load")
        self.assertEqual(self.save.read_bytes(), content)

    def test_only_owned_cards_without_unlock_all_cards(self):
        cfg = self.state.install.data.parent.parent / "mlb.cfg"
        cfg.write_text("MLB_DIAMOND_DYNASTY=1\nMLB_DD_UNLOCK_ALL_CARDS=0\n", encoding="utf-8")
        answer = self.ask("load")
        self.assertFalse(answer["unlocked"])
        self.assertEqual(len(answer["cards"]), 26)

    def test_the_server_program_takes_the_squad(self):
        """What the app wrote is what the game would be sent at its next start."""
        shown = self.spots(self.ask("best"))
        self.state.close()
        again = self.ask("load")
        self.assertEqual(self.spots(again), shown)

    def test_the_page_answers_only_itself(self):
        server = app.Server(("127.0.0.1", 0), None)
        port = server.server_address[1]
        server.RequestHandlerClass = app.make_handler(self.state, port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def call(method, path, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request(method, path, body, {name.replace("_", "-"): value for name, value in headers.items()})
            answer = c.getresponse()
            return answer.status, answer.read()

        self.assertEqual(call("GET", "/")[0], 200)
        self.assertEqual(call("GET", "/icon")[0], 200)
        self.assertEqual(call("GET", "/art/../../secret")[0], 404)
        self.assertEqual(call("GET", "/item/game/UNI_C13-HOME")[0], 200)
        for path in ("game/../../FRONTEND", "game/UNI_C13-NONE", "site/../../x", "other/UNI_C13-HOME"):
            self.assertEqual(call("GET", "/item/" + path)[0], 404)
        self.assertEqual(call("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(call("POST", "/api/best", "{}", Origin="http://evil.example")[0], 403)
        self.assertIn("cards", json.loads(call("POST", "/api/load", "{}")[1]))


class Window(unittest.TestCase):
    def test_the_app_ends_with_its_last_window(self):
        windows = app.Windows()
        windows.RELOAD = 1
        server = app.Server(("127.0.0.1", 0), None)
        port = server.server_address[1]
        server.RequestHandlerClass = app.make_handler(mock.Mock(), port, windows)
        serving = threading.Thread(target=server.serve_forever, daemon=True)
        serving.start()
        self.addCleanup(server.server_close)

        def opened():
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request("GET", "/api/open")
            answer = c.getresponse()
            self.assertEqual((answer.status, answer.getheader("Content-Type")), (200, "text/event-stream"))
            return c, answer

        def close(pair):
            for part in reversed(pair):
                part.close()
        threading.Thread(target=windows.wait, args=(server.shutdown,), daemon=True).start()
        first, second = opened(), opened()
        close(first)
        time.sleep(2.5)
        self.assertTrue(serving.is_alive())             # one is still there
        close(second)
        third = opened()                                # a reload
        time.sleep(2.5)
        self.assertTrue(serving.is_alive())
        close(third)
        serving.join(5)
        self.assertFalse(serving.is_alive())

    def test_which_browsers_have_app_windows(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("chrome.exe", "firefox.exe"):
                Path(folder, name).write_bytes(b"")
            self.assertEqual(window.program(f'"{Path(folder, "chrome.exe")}" --single-argument %1'), Path(folder, "chrome.exe"))
            for command in (f'"{Path(folder, "firefox.exe")}" -url "%1"', f'"{Path(folder, "msedge.exe")}" %1', "", None):
                self.assertIsNone(window.program(command))


class SquadsOnPS5(Squads):
    PS5 = True


class SquadsOnPS5Kit(Squads):
    PS5 = KIT = True


class Finding(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in ("Games/A/packages/dd.py", "Games/A/game/romfs/FRONTEND/STATS/PLAYERS_LIVE.BIN", "Games/A/Fastball.exe",
                     "Desktop/FastballX/dd-kit/server/packages/dd.py", "Desktop/FastballX/dd-start.cmd",
                     "Desktop/FastballX/game/app0/FRONTEND/STATS/PLAYERS_LIVE.BIN",
                     "Desktop/FastballX/engine/python/python.exe", "Games/None/mlb.exe"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(b"")

    def test_from_the_folder_one_inside_or_one_above(self):
        a = self.root / "Games" / "A"
        for folder in (a, a / "game", a / "packages", f'"{a}"', self.root / "Games"):
            self.assertEqual(install.find(folder).root, a)
        self.assertEqual(install.find(a).launcher.name, "Fastball.exe")
        for folder in ("", "A", self.root / "Games" / "None", self.root / "missing"):
            self.assertIsNone(install.find(folder))

    def test_the_ps5_version(self):
        found = install.find(self.root / "Desktop" / "FastballX")
        self.assertEqual((found.kind, found.python.name, found.launcher.name), ("FastballX", "python.exe", "dd-start.cmd"))
        self.assertEqual(found.data, found.root / "game" / "profile" / "offline-packages")

    def test_the_newer_ps5_layout_comes_first(self):
        root = self.root / "Desktop" / "FastballX"
        for name in ("engine/server/packages/dd.py", "FastballX.exe"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(b"")
        found = install.find(root)
        self.assertEqual((found.packages, found.content), (root / "engine" / "server" / "packages", root / "content"))
        self.assertEqual(found.launcher.name, "FastballX.exe")

    def test_searching(self):
        self.assertEqual([i.kind for i in install.search([self.root])], ["FastballX", "Fastball"])


if __name__ == "__main__":
    unittest.main()
