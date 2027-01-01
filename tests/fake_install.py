"""A made-up install for the tests and for trying the page: invented players, cards and pictures, no game files.

    python tests/fake_install.py <Fastball's tools/packages folder> <new folder> [--ps5] [--pictures]

Needs the Diamond Dynasty server's code, which is part of Fastball (github.com/sam110411/fastball, tools/packages).
"""
import argparse
import hashlib
import io
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

POSITIONS = ("P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH")
FIRST = """Abel Bram Cyrus Dario Ellis Fenn Gideon Hollis Ivo Jonah Knox Lionel Magnus Nico Orson Percy Quill Rufus Silas
    Tobias Ulric Vance Wendell Xander Yancy Zeke Ambrose Barnaby Caspian Desmond Emmett Floyd Grady Harlan""".split()
LAST = """Alderwick Brambleton Castellane Dunmarrow Eastlake Fairweather Gallowglass Hawksmoor Ironmonger Jessamine
    Kestrel Larkspur Merriwether Northcott Oakhollow Pemberwick Quarrington Ravenscar Saltmarsh Thistledown Underhill
    Vandermeer Westerling Yarborough Zellwood Applegarth Birchfield Coppergate Driftwood Emberly""".split()
RARITY = ((95, "Red Diamond"), (85, "Diamond"), (80, "Gold"), (75, "Silver"), (65, "Bronze"), (0, "Common"))
SERIES = ("Live", "Flashback", "Jolt", "All-Star", "Finest", "Milestone")
PITCHES = ("4-Seam Fastball", "Slider", "Changeup", "Curveball", "Cutter")


def rarity(ovr):
    return next(name for least, name in RARITY if ovr >= least)


def people(rng):
    """30 clubs of 40: number, club, name, position, overall, starter, second positions, hands."""
    names = [(first, last) for last in LAST for first in FIRST] + [(f + "son", l) for l in LAST for f in FIRST]
    rng.shuffle(names)
    out, number = [], 1001
    jobs = [0] * 18 + [1, 1, 1, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5, 6, 6, 7, 7, 7, 8, 8, 8, 9]
    for club in range(30):
        for at, job in enumerate(jobs):
            first, last = names.pop()
            job = {5: 4, 4: 5}.get(job, job)
            if club == 0 and at == 30:                    # the card that the server's starter squad always has
                out.append(dict(number=16302, club=0, first=first, last=last, spot=6, ovr=75, starter=False, second=[],
                                bats="R", throws="R"))
                continue
            second = rng.sample([p for p in range(1, 9) if p != job], rng.choice((0, 0, 1, 2))) if job else []
            out.append(dict(number=number, club=club, first=first, last=last, spot=job, ovr=rng.randint(59, 88),
                            starter=at < 7, second=second, bats=rng.choice("RRLS"), throws=rng.choice("RRRL")))
            number += 1
    return out


def rows(man, rng):
    """His rows of the three roster tables."""
    profile = bytearray(261)
    hands = {"R": 0, "L": 1, "S": 2}
    struct.pack_into("<QQQII", profile, 0, 205 | 73 << 9 | 27 << 16 | hands[man["bats"]] << 23, 0,
                     rng.randint(1, 99) | sum(1 << 20 + p for p in man["second"]), 0,
                     man["club"] | hands[man["throws"]] << 30)
    struct.pack_into("<H", profile, 32, man["number"])
    profile[38:54] = man["first"].encode()[:15].ljust(16, b"\0")
    profile[54:70] = man["last"].encode()[:15].ljust(16, b"\0")
    profile[88] = man["spot"]
    ratings = bytearray(rng.randint(max(20, man["ovr"] - 25), min(99, man["ovr"] + 15)) for _ in range(78))
    ratings[3] = man["ovr"]
    ratings[40] = rng.randint(70, 95) if man["starter"] else rng.randint(15, 45)
    ratings[72:78] = bytes((0, 3, 6, 255, 255, 255))
    return bytes(profile), bytes(ratings)


def table(name, rows_):
    return struct.pack("<16sI", name, len(rows_)) + b"".join(rows_)


def le90(*tables):
    return b"LE90" + struct.pack("<I", 6) + b"[DESC]" + b"[DATA]" + b"".join(tables)


def record(man, series, ovr, clubs, rng):
    """A card as theshow.com's list has it."""
    uuid = hashlib.md5(f'{man["number"]} {series} {ovr}'.encode()).hexdigest()
    hitter = man["spot"] > 0
    names = ("contact_left contact_right power_left power_right plate_vision plate_discipline batting_clutch speed "
             "base_stealing baserunning_ability baserunning_aggression fielding_ability arm_strength arm_accuracy blocking "
             "bunting_ability drag_bunting_ability hitting_durability fielding_durability reaction_left reaction_right "
             "reaction_forward reaction_back stamina hits_per_bf_left hits_per_bf_right k_per_bf_left k_per_bf_right "
             "bb_per_bf hr_per_bf pitching_clutch pitch_control pitch_velocity pitch_movement").split()
    out = {name: rng.randint(max(20, ovr - 25), min(99, ovr + 12)) for name in names}
    club = clubs[man["club"]]
    out.update(
        uuid=uuid, type="mlb_card", name=f'{man["first"]} {man["last"]}', ovr=ovr, rarity=rarity(ovr), series=series,
        series_id=1 + SERIES.index(series), series_year=2026, series_texture_name="", set_name="", ui_anim_index=0,
        is_live_set=series == "Live", team=club[1], team_short_name=club[0], is_hitter=hitter, two_way=False,
        display_position=POSITIONS[man["spot"]] if hitter else "SP" if man["starter"] else rng.choice(("RP", "RP", "CP")),
        secondary_positions=[POSITIONS[p] for p in man["second"]], bat_hand=man["bats"], throw_hand=man["throws"], age=27,
        weight="205 lbs", height="6'1\"", born="Oregon", jersey_number="7", pop_time=0, locations=[], quirks=[],
        pitches=None if hitter else dict(pitches=[
            dict(name=name, control=rng.randint(50, 99), velocity=rng.randint(50, 99), movement=rng.randint(50, 99),
                 usage=usage, speed=speed) for name, usage, speed in (
                (PITCHES[0], 45, rng.randint(92, 100)), (PITCHES[1], 30, rng.randint(83, 90)), (PITCHES[2], 25, 85))]))
    return out


def picture(man, card):
    """An invented card face, 363 x 512 like the site's, squeezed to 512 x 512 like the packed ones."""
    from PIL import Image, ImageDraw, ImageFont
    font = str(Path(__file__).resolve().parents[1] / "sblib" / "ui" / "fonts" / "Anton-Regular.ttf")
    sized = lambda size: ImageFont.truetype(font, size)
    tint = {"Red Diamond": (190, 40, 60), "Diamond": (40, 140, 200), "Gold": (200, 160, 50), "Silver": (150, 160, 170),
            "Bronze": (160, 105, 60), "Common": (90, 100, 95)}[card["rarity"]]
    seed = int(card["uuid"][:6], 16)
    back = (30 + seed % 60, 45 + seed // 60 % 70, 60 + seed // 4000 % 80)
    image = Image.new("RGB", (363, 512), tint)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, 350, 499), 18, fill=back)
    draw.polygon(((12, 360), (350, 250), (350, 499), (12, 499)), fill=tuple(c // 2 for c in back))
    draw.ellipse((126, 120, 236, 240), fill=(214, 178, 148))
    draw.pieslice((116, 92, 246, 222), 180, 360, fill=tint)
    draw.rounded_rectangle((70, 250, 292, 440), 60, fill=(235, 238, 236))
    draw.rectangle((12, 408, 350, 470), fill=tint)
    draw.text((181, 438), card["name"].split()[-1].upper(), font=sized(34), anchor="mm", fill="white")
    draw.text((40, 20), str(card["ovr"]), font=sized(62), fill="white")
    draw.text((44, 98), card["display_position"], font=sized(26), fill="white")
    draw.text((181, 484), card["series"].upper(), font=sized(16), anchor="mm", fill="white")
    out = io.BytesIO()
    image.resize((512, 512)).save(out, "WEBP", quality=85)
    return out.getvalue()


def cosmetics(romfs, clubs, pictures):
    """Uniforms, announcer names, two bat skins, and pictures for some of them."""
    kits = (("home", 0, 1, "Home"), ("away", 0, 0, "Road"), ("alt1", 1, 1, "Alternate 1"), ("cc1h", 2, 1, "City Connect"))
    uniforms = [dict(id=1 + 4 * club + n, gameid=club, teamabb=short, teamname=name, assetname=asset, unitype=kind,
                     home_away=home, hideInFE=0, dpy_name=title, uniform_path=f"AL/{short}")
                for club, (short, name) in enumerate(clubs) for n, (asset, kind, home, title) in enumerate(kits)]
    live, acc = romfs / "CROSS" / "LIVE", romfs / "PS4" / "CHARACTERS" / "MASTERFILES" / "ACCESSORIES"
    for folder in (romfs / "FRONTEND" / "UNIFORMS", romfs / "FRONTEND" / "COMMON", live, acc):
        folder.mkdir(parents=True, exist_ok=True)
    (romfs / "FRONTEND" / "UNIFORMS" / "MLBUNIS.JSON").write_text(json.dumps(dict(uniforms=uniforms)), encoding="utf-8")
    (romfs / "FRONTEND" / "COMMON" / "CUSTOMTEAMAUDIO.XML").write_text(
        '<?xml version="1.0" encoding="utf-16"?><result><response><teams total="2"><team name="Testers" index="2129"/>'
        '<team name="Otters" index="2297"/></teams><locations total="2"><location name="Seattle" index="1167"/>'
        '<location name="Tacoma" index="1200"/></locations></response></result>', encoding="utf-8")
    (acc / "ACCMODELS_BATSKINS.CSV").write_text(
        "T, SKIN, 0, 0, DG_BAT, TXC_one, TXN_one, TX_NOP, TX_FLAT, style_113\n"
        "T, SKIN, 11, 0, DG_BAT, TXC_two, TXN_two, TX_NOP, TX_FLAT, style_124\n")
    (acc / "ACCPARTS_BATSKINS.CSV").write_text("TXC_one, batskin_madeupone-color\nTXC_two, batskin_madeuptwo-color\n")
    for club, (short, _) in enumerate(clubs):
        for n, (asset, *_) in enumerate(kits):
            data = b"RIFF\4\0\0\0WEBP"
            if pictures:
                from PIL import Image, ImageDraw
                tone = [(club * 47 + n * 60 + part * 90) % 200 + 30 for part in range(3)]
                image = Image.new("RGBA", (256, 256))
                draw, body = ImageDraw.Draw(image), (238, 238, 232) if n == 0 else (150, 152, 155) if n == 1 else tuple(tone)
                draw.polygon(((70, 30), (186, 30), (246, 90), (210, 125), (186, 105), (186, 236), (70, 236), (70, 105), (46, 125), (10, 90)), fill=body)
                draw.polygon(((104, 30), (152, 30), (128, 66)), fill=tuple(tone) if n < 2 else (240, 240, 240))
                draw.rectangle((92, 118, 164, 134), fill=tuple(tone) if n < 2 else (240, 240, 240))
                out = io.BytesIO()
                image.save(out, "WEBP")
                data = out.getvalue()
            (live / f"UNI_{short}-{asset.upper()}.WEBP").write_bytes(data)


def make(packages, folder, ps5=False, pictures=False, seed=26, team=True, unlock=True, kit=False):
    """-> the install folder. `kit`: with ps5, laid out as the first test kits were."""
    rng, folder = random.Random(seed), Path(folder)
    code = folder / ("dd-kit/server/packages" if kit else "engine/server/packages" if ps5 else "packages")
    split = ps5 and not kit                     # the cards beside the game, where DD_CONTENT says
    romfs = folder / "game" / ("app0" if ps5 else "romfs")
    data = (folder / "game" if ps5 else folder) / "profile" / "offline-packages"
    code.mkdir(parents=True)
    for file in Path(packages).glob("*.py"):
        text = file.read_text(encoding="utf-8")
        if split and "DD_CONTENT" not in text and file.name in ("card_import26.py", "dd_cosmetics.py"):
            # the public server doesn't know that variable yet
            text = text.replace("Path(__file__).resolve().parent / 'content'", "Path(__import__('os').environ['DD_CONTENT'])")
        (code / file.name).write_text(text, encoding="utf-8")
    stats = romfs / "FRONTEND" / "STATS"
    stats.mkdir(parents=True)
    (romfs / ("PS5" if ps5 else "NSW")).mkdir()
    (folder / ("FastballX.exe" if ps5 else "mlb.exe")).write_bytes(b"")

    clubs = [(f"C{n:02}", f"Club {n + 1}") for n in range(30)]
    men = people(rng)
    made = [rows(man, rng) for man in men]
    empty = lambda size: [bytes(size)] * len(men)
    (stats / "PLAYERS_LIVE.BIN").write_bytes(le90(
        table(b"PLR_PROFS", [p for p, _ in made]), table(b"D_PLAYER_ACC", empty(86)), table(b"D_PLAYER_APP", empty(241)),
        table(b"PLR_ATT", [a for _, a in made]), table(b"D_COACH_PROF", [])))
    teams = []
    for n, (short, name) in enumerate(clubs):
        row = bytearray(96)
        row[:20], row[20:40], row[40:45] = b"Town".ljust(20, b"\0"), name.encode().ljust(20, b"\0"), short.encode().ljust(5, b"\0")
        row[46] = n // 5
        struct.pack_into("<I", row, 47, n)
        teams.append(bytes(row))
    (stats / "ROSTERS_LIVE.BIN").write_bytes(le90(table(b"D_TEAM_PROF", teams)))

    cards = []
    for man in men:
        cards.append((man, record(man, "Live", man["ovr"], clubs, rng)))
        if rng.random() < .35:
            cards.append((man, record(man, rng.choice(SERIES[1:]), rng.randint(85, 99), clubs, rng)))
    cosmetics(romfs, clubs, pictures)
    content = (folder / "content" if split else code / "content") / "PPSA30630"
    (content / "cards").mkdir(parents=True)
    (content / "cards" / "items-mlb_card.json").write_text(json.dumps([card for _, card in cards]), encoding="utf-8")
    packs = content / "card-art" / "packages"
    packs.mkdir(parents=True)
    for man, card in cards if pictures else ():
        with zipfile.ZipFile(packs / f'{card["uuid"]}.zip', "w") as z:
            z.writestr("as_made_up.webp", picture(man, card))

    data.mkdir(parents=True)
    root = folder / "game" if ps5 else folder
    (root / "mlb.cfg").write_text(              # the public server reads FastballX's settings.ini only with its PS5 changes
        f"MLB_DIAMOND_DYNASTY=1\nMLB_DD_UNLOCK_ALL_CARDS={int(unlock)}\n", encoding="utf-8")
    if team:                                    # the team as the server makes it, by its own code
        script = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import dd, xml.etree.ElementTree as ET; "
                  "s = Path(sys.argv[2]); t = dd.DiamondDynasty(Path(sys.argv[3]), dd.load_catalogue(s), {}); "
                  "t.create(ET.Element('r'), dict(name='Testers', location='Cascadia', abbreviation='CAS', primary_hue=107, "
                  "primary_saturation=255, primary_brightness=154, secondary_hue=143, secondary_saturation=255, "
                  "secondary_brightness=222, tertiary_hue=0, tertiary_saturation=0, tertiary_brightness=255))")
        subprocess.run([sys.executable, "-I", "-B", "-c", script, str(code), str(stats), str(data / "dd-state.json")],
                       check=True, env={**os.environ, "DD_CONTENT": str(folder / "content")})
    return folder


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages")
    ap.add_argument("folder")
    ap.add_argument("--ps5", action="store_true")
    ap.add_argument("--pictures", action="store_true")
    a = ap.parse_args()
    print(make(a.packages, a.folder, a.ps5, a.pictures))
