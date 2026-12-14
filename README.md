# Command Generator

Build any Minecraft Java Edition command by picking from lists, then copy it into
chat or a command block. Made for MC OS and available in the MCOS Store.

- **Every command**, for every version from 1.14.4 to the newest release. The
  commands and their options come straight from Mojang's own server for each version,
  so nothing is missing and the syntax always matches the version you pick.
- **give**: name and lore with colours and styles, enchantments, unbreakable,
  damage, shine, custom model data, leather dye, potion type, stack size.
- **summon**: name, baby, no AI, silent, can't be hurt, glowing, no gravity,
  never despawns, health, fire, tags, a passenger, gear in every slot, effects and
  attributes.
- **Who** (selectors): nearest player, all players, a player by name... with
  filters (entity type, distance, limit, tag, team, game mode, XP level, scores).
- **Where**: relative (`~`), exact or where you look (`^`).
- Blocks with their states (facing, half, waterlogged...), coloured text for
  tellraw and titles, every id list (items, entities, effects, enchantments,
  particles, sounds, biomes, structures, loot tables...).
- Warns when a command is too long for chat. Keeps the last 50 copied commands.

Versions change syntax a lot (1.20.5 moved items to components, 1.21.5 changed text
and equipment); the generator writes each command the way the chosen version expects.

## Install

From the MCOS Store, or download the package for your system from the latest
release: `.pkg.tar.zst` (Arch, MC OS), `.rpm` (Fedora) or `.deb` (Debian, Ubuntu).

## Develop

```
MCGEN_LIB=src python3 src/mcos-command-generator   # run from the checkout
python3 -m unittest discover -s tests              # tests
```

Needs Python 3 and PyQt6.

### Minecraft data

`data/minecraft/<version>.json.gz` is made by `tools/gen-data.py`, which downloads
Mojang's server jar and runs its data generator (`--reports`). It needs Java 21
(up to 1.21.x) and Java 25 (26.x):

```
JAVA21=/usr/lib/jvm/java-21-openjdk/bin/java JAVA25=/usr/lib/jvm/java-25-openjdk/bin/java \
    tools/gen-data.py 26.4 1.21.11
```

A weekly workflow adds each new release by itself.

## License

GPL-3.0-or-later.

### Build from source

`mcos-build.json` and `packaging/mcos-build.sh` let the MCOS Store's advanced mode build
the newest code into a package on the player's computer, without waiting for a release.
