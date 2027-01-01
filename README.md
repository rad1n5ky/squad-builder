# rad1n5ky's Squad Builder

Manage your Diamond Dynasty squads and team for MLB The Show 26 on PC, outside the game. Works with
[Fastball](https://github.com/sam110411/fastball) (Switch version) and with FastballX (PS5 version) where Diamond
Dynasty is installed.

It uses the Diamond Dynasty server code that is in your install, so squads follow the same rules as in the game. Your
squads, custom cards, Parallels and captains are the ones you have there.

## Start
1. Unzip the folder anywhere and run **Run Squad Builder.bat** (needs [Python](https://www.python.org/downloads/) 3.12 or
   newer), or run **SquadBuilder.exe** from the releases (needs nothing).
2. In **Settings**, pick your install from the list or type its folder.
3. The app has its own window; closing it ends the app. If something goes wrong, `%APPDATA%\SquadBuilder\app.log` says what.
4. Close the game while you make changes. Every change is saved right away, and the game shows it at its next start.

## What you can do
| | |
| --- | --- |
| See a squad | Click its name at the top. That is also the squad the game uses, as on My Squad |
| Move players | Drag one card onto another: they change places. Drag names in the batting order to change it |
| Add a player | Click a spot, then a card in the list, then **Add to squad**. Or double-click the card, or drag it onto a spot |
| Compare | Clicking a card in the list shows its ratings against the player in that spot |
| Find cards | By position, secondary position or out of position, name, series, rarity, team, overall, bats, throws; sort by any rating |
| Squads | New, Duplicate, Rename, Delete and Generate best squad work as in the game, up to 10 squads |
| Team | The **Team** tab: location, name, abbreviation, what the announcers say, team colors, home and road uniforms, team bat and socks |
| Undo | Takes back your changes one by one until you close the app |

A blue position tag means the player's own position, amber a secondary one, red out of position.

## Good to know
- **All cards or only yours:** the list follows the game's *Unlock All Cards* option.
- **The card list and pictures** are the ones `fetch-cards.bat` downloaded for the game. Without them only Live cards show.
- **Uniforms and equipment** follow the game's *Unlock all equipment* option in the same way. Logos and the created
  uniform are designed in the game; here you only choose whether your team wears it.
- **Your own uniform pictures:** put them in `%APPDATA%\SquadBuilder\kits` (Settings, **Open pictures folder**) under
  the game's names, such as `UNI_SEA-CC1H.png` or `.webp`. Pointing at a uniform on the Team tab shows its name. They
  only show in this app; the game's files aren't touched. If both types are there, the .png is used.
- **Game running:** changes are refused, because the game would write its own squads over them.
- **Backups:** the save is copied to `%APPDATA%\SquadBuilder\backups` before the first change each time. The last 20 are
  kept. To go back to one, close the game and copy it over `dd-state.json` in `profile\offline-packages` (FastballX:
  `game\profile\offline-packages`).
- Captains are shown (C) and kept, but picked in the game.

## Tests
    set SQUAD_TEST_PACKAGES=<Fastball>\tools\packages
    python -m unittest discover -s tests

They make up a whole install with invented players. No game files are in this repository.

Not affiliated with San Diego Studio, Sony or MLB. GPL-3.0, see LICENSE. Font: Anton (OFL).
