"""Opens an install's Diamond Dynasty save with the install's own server code, and changes its squads.

Squad Builder starts this file as a program of its own, with the Python that came with the game's server:

    python -I -B -X utf8 worker.py <packages folder> <game files folder> <offline-packages folder> <backup folder>

The rules (who may play where, which cards can be used, how the overall is worked out) are therefore exactly the ones
the game gets, whatever version of the server the install has. The server itself isn't started, and none of the steps
it takes at a start (rosters, pictures, item list) are taken here: nothing in the install but dd-state.json is ever written. Before the first change the save is
copied to the backup folder.

One JSON object a line comes in on standard input ({"op": ..., ...}) and one goes out for each. Everything the server's
code logs goes to standard error. Standard library only.
"""
import copy
import json
import os
import shutil
import sys
import time
import traceback
import xml.etree.ElementTree as ET
from pathlib import Path

GROUPS = ("lineup", "bench", "starters", "relief")
KEPT = ("squad", "unlocked_squad", "squad_builds", "team", "team_equipment")      # the parts of the save that this app changes
TEXTS = {"location": 24, "name": 24, "abbreviation": 4}     # as long as the server takes them
COLORS = tuple(f"{which}_{part}" for which in ("primary", "secondary", "tertiary") for part in ("hue", "saturation", "brightness"))
VOICES = ("audio_comm_location", "audio_comm_name")
CREATED = 10000             # home/away_uniform_id of the uniform made in the game's own editor
GEAR = {0: "Bat", 14: "Socks"}
MAX_UNDO = 50
BACKUPS = 20                # of an install's save; the oldest goes first
HITTING = ("contact_left", "contact_right", "power_left", "power_right", "plate_vision", "plate_discipline",
           "batting_clutch", "speed", "base_stealing", "fielding_ability", "arm_strength", "arm_accuracy",
           "reaction_time", "blocking", "bunting_ability", "drag_bunting_ability")
PITCHING = ("stamina", "hits_per_bf_left", "hits_per_bf_right", "k_per_bf_left", "k_per_bf_right", "bb_per_bf",
            "hr_per_bf", "pitching_clutch", "pitch_control", "pitch_velocity", "pitch_movement")


class Refused(Exception):
    """Something the player is told; nothing was changed."""


def whole(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


class Squads:
    def __init__(self, packages, romfs, data, backups):
        self.packages, self.romfs, self.data, self.backups = map(Path, (packages, romfs, data, backups))
        self.path = self.data / "dd-state.json"
        sys.path.insert(0, str(self.packages))
        import dd
        import dd_economy
        import ddbridge
        self.dd, self.bridge, self.Error = dd, ddbridge, dd_economy.DDRequestError
        for part in ("builds_reply", "builds_state", "snapshot"):
            if not hasattr(ddbridge, part):
                raise Refused("This install's Diamond Dynasty server is too old for Squad Builder. Update Fastball.")
        stats = self.romfs / "FRONTEND" / "STATS"
        players = dd.load_players(stats)
        records = dd.load_card_records()
        self.listed = bool(records)
        self.catalogue = dd.load_catalogue(stats, players=players, records=records)
        self.undo = []
        self.open()

    # ---- the save --------------------------------------------------------------------------------------------------

    def settings(self):
        """The server's own reading of its settings: dd-settings.json, then mlb.cfg (settings.ini in FastballX)."""
        try:
            found = json.loads((self.data / "dd-settings.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            found = {}
        found = found if isinstance(found, dict) else {}
        found.update(self.bridge.cfg_settings(self.data))
        return found

    def settings_stamp(self):
        root = self.data.parent.parent
        return [self.stamp(p) for p in (self.data / "dd-settings.json", root / "mlb.cfg", root / "settings.ini")]

    @staticmethod
    def stamp(path):
        try:
            found = os.stat(path)
            return found.st_mtime_ns, found.st_size
        except OSError:
            return None

    def open(self):
        self.seen, self.set = self.stamp(self.path), self.settings_stamp()
        if self.seen is None:
            raise Refused("There is no Diamond Dynasty team in this install yet. Make one in the game first.")
        unlock = self.settings().get("unlock_all_cards")
        cards, squad, reward = self.catalogue
        self.team = self.dd.DiamondDynasty(
            self.path, (dict(cards), copy.deepcopy(squad), reward), {},
            unlock_setting=self.data / "unlock-all-cards.json",
            unlock_all_cards=None if unlock is None else bool(unlock))
        self.team.romfs = self.romfs
        self.bridge.DD, self.bridge.ROMFS, self.bridge.SETTINGS = self.team, self.romfs, self.settings()
        if not self.team.has_team:
            raise Refused("There is no Diamond Dynasty team in this install yet. Make one in the game first.")
        self.undo.clear()
        self.kept = False

    def keep(self):
        """A copy of the save as the game left it, once before the first change."""
        if self.kept:
            return
        self.backups.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.path, self.backups / time.strftime("dd-state %Y-%m-%d %H%M%S.json"))
        self.kept = True
        for old in sorted(self.backups.glob("dd-state *.json"))[:-BACKUPS]:
            old.unlink(missing_ok=True)

    def fresh(self):
        """Loads the save again if the game (or anything else) has written it. -> whether it had."""
        if self.stamp(self.path) == self.seen and self.settings_stamp() == self.set:
            return False
        self.open()
        return True

    def parts(self):
        return {key: copy.deepcopy(self.team.state[key]) for key in KEPT if key in self.team.state}

    def put(self, parts, held):
        """These squads into the save, everything else in it as it is."""
        state = {key: value for key, value in self.team.state.items() if key not in KEPT}
        self.team.unlocked_squad = held
        self.team.save(dict(state, **parts))

    def change(self, label, action):
        """One change of the squads, which Undo takes back. If it fails, the squads stay as they were."""
        self.keep()
        before, held = self.parts(), copy.deepcopy(self.team.unlocked_squad)
        try:
            action()
        except Exception as error:
            if self.parts() != before:
                self.put(before, held)
            self.seen = self.stamp(self.path)
            if isinstance(error, self.Error):
                raise Refused(str(error)) from None
            raise
        self.seen = self.stamp(self.path)
        if self.parts() != before:
            self.undo.append((label, before, held))
            del self.undo[:-MAX_UNDO]

    # ---- what the page shows ---------------------------------------------------------------------------------------

    def grown(self, card):
        return self.team.grown(card) if hasattr(self.team, "grown") else card

    def art(self, card):
        """The card whose picture is shown: a Live card of the disc has the website's Live card of the same player."""
        if card.imported is not None:
            return card.imported["uuid"]
        return self.live.get(card.player_id, "")

    def view(self, card, fields=None):
        fields = fields or self.grown(card).fields()
        tags = self.team.card_tags(card)
        source = card.imported or {}
        pitches = source.get("pitches") or {}
        pitches = pitches.get("pitches") or [] if isinstance(pitches, dict) else []
        hitter = card.position > 0
        return dict(
            id=card.item, player=card.player_id, first=card.first, last=card.last,
            name=source.get("name") or f"{card.first} {card.last}", pos=fields["display_position"],
            spot=card.position, starter=bool(card.starter),
            second=[spot for spot in range(1, 9) if card.secondary(spot)],
            ovr=whole(fields["rank"]), rarity=tags["filter_rarity"], series=tags["filter_series"] or "",
            year=whole(fields.get("series_year")), team=tags["filter_team"] or "",
            short=str(fields.get("team_short_name") or ""), bats=tags["filter_bats"], throws=tags["filter_throws"],
            art=self.art(card), disc=card.imported is None, ratings=[whole(fields.get(name)) for name in (HITTING if hitter else PITCHING)],
            pitches=[[p.get("name"), whole(p.get("speed")), whole(p.get("usage"))] for p in pitches],
            parallel=whole(fields.get("seq_level")))

    def cards(self):
        """Every card that may go into a squad: all of them with "Unlock all cards", or else the player's own."""
        best = {}
        for card in self.team.cards.values():
            if card.imported is not None and card.imported["series"] == "Live" and (
                    card.player_id not in best or card.rank > best[card.player_id].rank):
                best[card.player_id] = card
        self.live = {player: card.imported["uuid"] for player, card in best.items()}
        self.shown = {item: self.view(self.team.cards[item]) for item in self.team.playable(self.team.state)
                      if item in self.team.cards}
        return sorted(self.shown.values(), key=lambda row: (-row["ovr"], row["last"].casefold(), row["id"]))

    def squad(self):
        """The squad in use, as the game's My Squad gets it."""
        holder = ET.Element("response")
        self.team.lineup(holder)
        lineups = holder.find("arena_lineups")
        stats = lineups.find("stats").attrib
        rows = []
        for group in GROUPS:
            for index, row in enumerate(lineups.find(group)):
                card = self.team.cards[int(row.get("item_id"))]
                spot = int(row.get("new_position"))
                fits = 0 if spot in (0, 9, card.position) or group != "lineup" else 1 if card.secondary(spot) else 2
                rows.append(dict(self.view(card, dict(row.attrib)), group=group, index=index, at=spot, fits=fits,
                                 captain=row.get("captain") == "1"))
        return dict(rows=rows, stats={key: whole(stats.get(key)) for key in ("ovr", "con", "pwr", "spd", "def", "pit")})

    def squads(self):
        state = self.team.state
        builds = self.bridge.builds_state(state)
        out = []
        for index, entry in enumerate(builds["list"]):
            if index == builds["active"]:
                squad = self.team.active_squad()
            else:
                squad = (entry.get("loaned") if self.team.unlock_all_cards else None) or entry["squad"]
            items = [item for item, _ in squad["lineup"]] + squad["bench"] + squad["starters"] + squad["relief"]
            players = sorted({self.team.cards[item].player_id for item in items if item in self.team.cards})
            out.append(dict(index=index, name=entry["name"], players=players, ovr=self.bridge.build_ovr(dict(squad=squad)),
                            active=index == builds["active"]))
        return out

    def state(self):
        team = self.team.state["team"]
        return dict(team=f'{team.get("location", "")} {team.get("name", "")}'.strip(), squads=self.squads(),
                    room=getattr(self.bridge, "MAX_BUILDS", 10), squad=self.squad(),
                    unlocked=bool(self.team.unlock_all_cards), listed=self.listed,
                    details=self.details(), undo=self.undo[-1][0] if self.undo else "")

    # ---- the team ------------------------------------------------------------------------------------------------------

    def details(self):
        """Name and Details, Uniform Selection and Team Equipment, as the save has them."""
        team = self.team.state["team"]
        hues = [whole(team.get(name)) for name in COLORS if name.endswith("hue")]
        worn = {}
        for side in ("home", "away"):
            uid = whole(team.get(f"{side}_uniform_id", CREATED))
            # A club's number alone is that club's own kit; else 16 bits each: club, jersey, pants, cap.
            parts = [uid >> shift & 0xffff for shift in (0, 16, 32, 48)]
            worn[side] = dict(created=uid in (CREATED, self.dd.TEAM_ID) or uid < 0, club=parts[0], uniform=parts[1],
                              mixed=len(set(parts[1:])) > 1)
        gear = {row.get("slot_type_id"): row.get("id") for row in self.team.state.get("team_equipment", [])}
        return dict(texts={name: str(team.get(name, "")) for name in TEXTS}, colors=[whole(team.get(name)) for name in COLORS],
                    voices={name: whole(team.get(name)) for name in VOICES}, uniforms=worn, wide=any(hue > 255 for hue in hues),
                    gear={slot: whole(gear.get(slot)) for slot in GEAR})

    def cosmetics(self, kind, tab):
        """What the game's own page would list, by its number: with "Unlock all equipment" everything, or what is owned."""
        import dd_cosmetics
        rows = {row["id"]: row for row in dd_cosmetics.listing(self.romfs, kind, tab)}
        if not self.bridge.SETTINGS.get("unlock_all_cosmetics", True) and hasattr(dd_cosmetics, "owned"):
            have = dd_cosmetics.owned(self.team)
            rows = {item: row for item, row in rows.items() if item in have}
        return rows

    def lists(self):
        import dd_cosmetics
        site = {name: path.name.removesuffix("_img.webp") for name, _, path in dd_cosmetics.site_data()[2]}
        live = self.romfs / "CROSS" / "LIVE"
        pictures = {name[:-5].upper() for name in os.listdir(live) if name.upper().endswith(".WEBP")} if live.is_dir() else set()

        def picture(*names):
            for name in names:
                if name in site:
                    return f"site/{site[name]}"
                if name and str(name).upper() in pictures:
                    return f"game/{str(name).upper()}"
            return ""
        # The name that a picture of the uniform has or, where the game has none, would have.
        usual = {uni["id"]: f"UNI_{uni['teamabb']}-{uni['assetname']}".upper().replace("/", "-")
                 for uni in (dd_cosmetics.uniforms(self.romfs) if hasattr(dd_cosmetics, "uniforms") else ())}
        uniforms = [dict(id=row["unlock_id2"], club=row["unlock_id"], name=row["name"],
                         file=str(row.get("sub_texture_name") or usual.get(row["unlock_id2"], "")).upper(),
                         art=picture(row.get("sub_texture_name"), row.get("texture_name")))
                    for row in self.cosmetics("Unlockable", "Uniforms").values()]
        gear = {slot: sorted((dict(id=item, name=row["name"], art=picture(row.get("texture_name")))
                              for item, row in self.cosmetics("Equipment", tab).items()), key=lambda row: row["name"].casefold())
                for slot, tab in GEAR.items()}
        voices = ET.fromstring(self.bridge.audio_lists()) if hasattr(self.bridge, "audio_lists") else ET.Element("response")
        spoken = {name: sorted(([whole(row.get("index")), row.get("name")] for row in voices.iter(tag) if row.get("name")),
                               key=lambda row: row[1].casefold())
                  for name, tag in zip(VOICES, ("location", "team"))}
        return dict(uniforms=sorted(uniforms, key=lambda row: row["name"].casefold()), gear=gear, voices=spoken)

    def edit_team(self, values):
        team, sent = self.team.state["team"], {}
        for name, most in TEXTS.items():
            if name in values:
                text = str(values[name]).strip()
                if not text or len(text) > most or any(ord(letter) < 32 for letter in text):
                    raise Refused(f"The {name} needs 1 to {most} letters.")
                sent[name] = text
        for name in COLORS:
            if name in values:
                number = int(values[name])
                if not 0 <= number <= (360 if name.endswith("hue") else 255):
                    raise Refused("That color can't be saved.")
                sent[name] = number
        sent.update({name: max(0, int(values[name])) for name in VOICES if name in values})
        sent = {name: value for name, value in sent.items() if team.get(name) != value}
        if sent:
            self.change("team details", lambda: self.team.edit_team(ET.Element("response"), sent))

    def wear(self, side, uniform):
        if side not in ("home", "away"):
            raise Refused("There is no such uniform.")
        uid = CREATED
        if uniform:
            row = next((row for row in self.cosmetics("Unlockable", "Uniforms").values() if row["unlock_id2"] == uniform), None)
            if row is None:
                raise Refused("You don't have that uniform.")
            uid = row["unlock_id"] | uniform << 16 | uniform << 32 | uniform << 48      # as the game packs its pick
        self.change("uniform", lambda: self.team.update_uniform(ET.Element("response"), {f"{side}_uniform_id": uid}))

    def equip(self, slot, item):
        """The same as arena_team.equip and unequip. `item` 0 takes off what is there."""
        if slot not in GEAR:
            raise Refused("There is no such equipment.")
        rows = {row["slot_type_id"]: row for row in self.team.state.get("team_equipment", [])}
        if item:
            row = self.cosmetics("Equipment", GEAR[slot]).get(item)
            if row is None:
                raise Refused("You don't have that item.")
            rows[slot] = row
        else:
            rows.pop(slot, None)
        self.change(GEAR[slot].lower(), lambda: self.team.save(dict(
            self.team.state, team_equipment=[rows[number] for number in sorted(rows)])))

    # ---- the changes -----------------------------------------------------------------------------------------------

    def builds(self, route, **params):
        answer = ET.fromstring(self.bridge.builds_reply(route, params))
        if answer.findtext("status/id") != "0":
            raise Refused(answer.findtext("status/message") or "The server's code refused that.")

    def row(self, group, index):
        squad = self.team.active_squad()
        if group not in GROUPS or not 0 <= index < len(squad[group]):
            raise Refused("There is no such spot in the squad.")
        row = squad[group][index]
        return row[0] if group == "lineup" else row

    def assign(self, item, group, index):
        old = self.row(group, index)
        card = self.team.cards.get(item)
        if card is None or item not in self.team.playable(self.team.state):
            raise Refused("You don't have that card.")
        if (card.position == 0) != (group in ("starters", "relief")) or (
                card.position == 0 and card.starter != (group == "starters")):
            raise Refused(f"{card.first} {card.last} can't play in that spot.")
        for other in self.dd.ids(self.team.active_squad()):
            if other not in (item, old) and self.team.cards[other].player_id == card.player_id:
                raise Refused(f"Another {card.first} {card.last} card is in the squad already.")
        self.change(f"add {card.first} {card.last}", lambda: self.team.edit(
            "arena_squad.assign_player", dict(item_mlb_player_id=item, type=group, slot=index)))

    def move(self, first, second, order):
        """Two spots change places. On the field the players change positions and keep their turns at bat; `order` is a
        swap in the batting order, where they keep their positions."""
        a, b = (self.team.cards[self.row(*spot)] for spot in (first, second))

        def action():
            if first[0] == second[0] == "lineup" and not order:
                # Fastball 0.2.2's server has no such move. These two edits come to the same in every version: b into
                # a's spot (which puts a into b's), then the two whole rows of the batting order.
                self.team.edit("arena_squad.assign_player", dict(item_mlb_player_id=b.item, type="lineup", slot=first[1]))
            self.team.edit("arena_squad.swap_player", dict(type1=first[0], type2=second[0], slot_from=first[1],
                                                           slot_to=second[1]))
        try:
            self.change(f"move {a.first} {a.last}", action)
        except Refused:
            raise Refused(f"{a.first} {a.last} and {b.first} {b.last} can't change places.") from None

    def take_back(self):
        if not self.undo:
            raise Refused("There is nothing to undo.")
        label, before, held = self.undo.pop()
        self.keep()
        self.put(before, held)
        self.seen = self.stamp(self.path)

    def best(self):
        def action():
            if not self.team.generate_best():
                raise Refused("There aren't enough cards for a full squad.")
        self.change("best squad", action)

    def do(self, op, ask):
        if op == "load":
            self.fresh()
            return dict(cards=self.cards(), **self.state())
        if self.fresh():
            return dict(cards=self.cards(), stale=True, **self.state())
        if op == "lists":
            return self.lists()
        if op == "team":
            self.edit_team(dict(ask["values"]))
        elif op == "uniform":
            self.wear(ask["side"], int(ask.get("item") or 0))
        elif op == "gear":
            self.equip(int(ask["slot"]), int(ask.get("item") or 0))
        elif op == "assign":
            self.assign(int(ask["item"]), ask["group"], int(ask["index"]))
        elif op == "move":
            self.move((ask["from"][0], int(ask["from"][1])), (ask["to"][0], int(ask["to"][1])), bool(ask.get("order")))
        elif op == "best":
            self.best()
        elif op == "undo":
            self.take_back()
        elif op == "use":
            self.change("switch squad", lambda: self.builds("arena_squad.change", index=int(ask["index"])))
        elif op in ("new", "copy"):
            name = str(ask.get("name") or "").strip()

            def make():
                self.builds("arena_squad.dupe", duplicate=int(op == "copy"))
                if name:
                    self.builds("arena_squad.rename", name=name)
            self.change("new squad", make)
        elif op == "rename":
            self.change("rename", lambda: self.builds("arena_squad.rename", name=str(ask.get("name") or "")))
        elif op == "delete":
            if len(self.bridge.builds_state(self.team.state)["list"]) < 2:
                raise Refused("This is your only squad, so it can't be deleted.")
            self.change("delete squad", lambda: self.builds("arena_squad.delete", index=int(ask["index"])))
        elif op != "state":
            raise Refused(f"Unknown request: {op}")
        return self.state()


def main():
    out = sys.stdout
    sys.stdout = sys.stderr             # the server's code may print: that isn't an answer
    out.reconfigure(encoding="utf-8", newline="\n")
    sys.stdin.reconfigure(encoding="utf-8")
    squads = None
    for line in sys.stdin:
        try:
            ask = json.loads(line)
            if squads is None:
                squads = Squads(*sys.argv[1:5])
            answer = squads.do(ask.pop("op"), ask)
        except Refused as error:
            answer = dict(error=str(error))
        except Exception as error:      # noqa: BLE001  (the page has to hear of it, whatever it is)
            traceback.print_exc()
            answer = dict(error=f"{type(error).__name__}: {error}", unexpected=True)
        out.write(json.dumps(answer, ensure_ascii=False, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
