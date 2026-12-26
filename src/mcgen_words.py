# SPDX-License-Identifier: GPL-3.0-or-later
"""The words of the Command Generator: what commands do, what to call their arguments and what
to start with. Used by the window (mcos-command-generator) and the phone app (phone/)."""

STOP = "(stop here)"
MAX_STEPS = 60
CHAT_LIMIT = 256
RECENT_LIMIT = 5000       # longer commands (3D models) are not kept in "Copied"
MODEL = "3d model"        # the 3D editor's place in the list of commands

POPULAR = ["give", "summon", "tp", "effect", "enchant", "gamemode", "time", "weather",
           "setblock", "fill", "clone", "tellraw", "title", "kill", "xp", "gamerule",
           "execute", "particle", "playsound", "scoreboard", "team", "attribute", "item",
           "locate", "spawnpoint", "difficulty", "clear"]

ABOUT = {
    "advancement": "Give or take away advancements.",
    "attribute": "Read or change an entity's attributes (health, speed, size...).",
    "bossbar": "Make and control boss bars.",
    "clear": "Remove items from players' inventories.",
    "clone": "Copy a box of blocks somewhere else.",
    "damage": "Hurt entities.",
    "data": "Read or change the NBT data of blocks, entities and storage.",
    "datapack": "Turn data packs on or off.",
    "defaultgamemode": "Set the game mode new players start in.",
    "difficulty": "Change the difficulty.",
    "effect": "Give or remove status effects.",
    "enchant": "Enchant the item a player holds.",
    "execute": "Run a command as someone else, somewhere else, or only if something is true.",
    "experience": "Give, take or set experience.",
    "xp": "Give, take or set experience.",
    "fill": "Fill a box with blocks.",
    "fillbiome": "Change the biome of a box.",
    "forceload": "Keep chunks loaded.",
    "function": "Run a function from a data pack.",
    "gamemode": "Change game mode.",
    "gamerule": "Change a game rule (keep inventory, mob griefing, daylight cycle...).",
    "give": "Give items to players.",
    "item": "Change the items in inventories and containers.",
    "kill": "Remove entities.",
    "locate": "Find the nearest structure, biome or point of interest.",
    "loot": "Drop or give items from a loot table.",
    "particle": "Show particles.",
    "place": "Place a feature, structure or template.",
    "playsound": "Play a sound.",
    "recipe": "Give or take away recipes.",
    "ride": "Make an entity ride another.",
    "say": "Send a message to everyone.",
    "schedule": "Run a function later.",
    "scoreboard": "Make and change scoreboard objectives and scores.",
    "setblock": "Place one block.",
    "setworldspawn": "Set the world's spawn point.",
    "spawnpoint": "Set a player's spawn point.",
    "spreadplayers": "Teleport players to random places in an area.",
    "stopsound": "Stop sounds.",
    "summon": "Spawn an entity, with a name, gear, effects and more.",
    "tag": "Add or remove tags on entities.",
    "team": "Make and change teams.",
    "teleport": "Teleport entities.",
    "tp": "Teleport entities.",
    "tellraw": "Send coloured, styled text to players.",
    "time": "Change or check the time of day.",
    "title": "Show a big title on players' screens.",
    "trigger": "Change a trigger score.",
    "weather": "Change the weather.",
    "worldborder": "Change the world border.",
}

# what to start with, where a command has several forms
PREFER = {
    "effect": ["give"], "teleport": ["targets", "location"], "time": ["set", "day"],
    "execute": ["as", "at"], "gamemode": ["creative"], "experience": ["add"], "xp": ["add"],
    "weather": ["clear"], "scoreboard": ["players", "add"], "team": ["add"],
    "attribute": ["get"], "item": ["replace", "entity"], "bossbar": ["add"],
    "locate": ["structure"], "worldborder": ["set"], "difficulty": ["normal"],
    "title": ["title"], "clone": [], "data": ["get", "entity"], "tag": ["add"],
}

LABELS = {
    "targets": "Who", "target": "Who", "player": "Player", "players": "Players",
    "pos": "Where", "location": "Where", "destination": "Destination", "entity": "Entity",
    "item": "Item", "count": "How many", "amount": "Amount", "block": "Block",
    "from": "From corner", "to": "To corner", "begin": "From corner", "end": "To corner",
    "nbt": "Extra data", "message": "Message", "effect": "Effect", "seconds": "Seconds",
    "amplifier": "Level (0 = I)", "hideParticles": "Hide particles", "enchantment": "Enchantment",
    "level": "Level", "value": "Value", "time": "Time", "duration": "Duration",
    "rotation": "Facing", "facingLocation": "Look at", "facingEntity": "Look at",
    "title": "Text", "fadeIn": "Fade in", "stay": "Stay", "fadeOut": "Fade out",
    "objective": "Objective", "criteria": "Counts", "displayName": "Display name",
}


def label_for(name):
    return LABELS.get(name) or name.replace("_", " ").replace("-", " ").capitalize()
