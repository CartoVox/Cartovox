"""Deposits: named, pinpointed sites of single minerals and gems.

A tester asked to "precisely pin point amethyst or tin or silver". The
resource provinces (``world/resources.py``) answer a broader question -- which
ground favours a family of deposits -- and paint it over whole regions. This
module places individual sites inside that ground: a tin lode here, an
amethyst geode field there, each with a grade, a size, the geology that put it
there in plain words, the nearest town and whether anyone works it.

It is computed on request from the saved fields, like the species maps, and
cached beside the world keyed by the fingerprint of the files it reads, so a
world built before this module existed gets deposits without a rebuild and
generation itself is untouched (it neither reads nor writes anything here).

How a mineral finds its ground
------------------------------

Every mineral has one or more *settings*, each a 0..1 field over the land
built from the saved geology, and a mineral's score is the strongest of its
settings. The setting that wins at a site is the reason the site gives. The
terms the settings are built from:

* plate boundaries (``boundary_type``): distance to a collision, to a
  subduction zone or volcanic arc, to a continental rift, to a transform fault;
* bedrock (``bedrock_id``): ancient shield, sedimentary basin, continental
  crystalline rock, young orogen, volcanic arc or hotspot rock, rift basalt,
  carbonate platform, flood basalt;
* crust age (``surface_crust_age_myr``), aridity (rain over evaporative demand),
  relief, rivers, salt pans, soil organic carbon and forest cover;
* the prospectivity fields the resource model already saved (copper, precious
  metals, iron, banded iron, coal, evaporites, geothermal, hydrocarbons,
  strategic minerals), used where they already say the right thing;
* placers: a hard-rock setting carried downstream along the channels the
  rivers are drawn on (``channel_receiver``, and into a delta's arms at their
  branches), ending at standing water where the gravel settles, kept only on
  real rivers, for the minerals heavy and hard enough to survive the journey
  (gold, tin, diamond, sapphire, garnet).

The rules, with the places on Earth they are modelled on:

=========  =====================================================================
mineral    setting (real examples)
=========  =====================================================================
tin        S-type granite where continents collided (Cornwall, Erzgebirge);
           granite behind a subduction arc (Bolivian tin belt); pegmatite and
           greisen in old granite country (Malay-Thai belt, Rondonia);
           cassiterite placers downstream (Bangka, Kinta valley)
copper     porphyry in the roots of an arc (Chuquicamata, Bingham); copper
           shale in a rift basin (Central African Copperbelt, Kupferschiefer);
           the saved base-metal belt
silver     epithermal veins in a volcanic arc (Potosi, Guanajuato, Comstock);
           silver-rich galena with lead-zinc in limestone (Laurion)
gold       quartz veins in a folded collision belt (Otago, Victoria);
           greenstone belts of an ancient shield (Kalgoorlie, Abitibi);
           hot-spring veins of an arc (Yanacocha); placers (Klondike, Otago)
iron       banded iron laid down in an early ocean (Hamersley, Mesabi); iron
           shield and lateritic crust (the saved iron province); bog iron in
           peat country (Scandinavia, Russia)
lead       carbonate-hosted ore at the edge of a mountain belt (Mississippi
           Valley, Upper Silesia); lead-silver veins near an arc
zinc       the same carbonate setting; brine-laid ore in rift basin shale
           (Red Dog, Mount Isa, Rammelsberg)
mercury    cinnabar where hot springs rise through young volcanic ground
           (Monte Amiata, Huancavelica); along a transform fault (New Almaden)
amethyst   geodes in flood basalt (Parana basin: Rio Grande do Sul,
           Artigas); cavities in rift lavas; quartz veins near old volcanoes
emerald    hot fluids through black shale in a fold belt (Muzo, Chivor);
           pegmatite cutting dark schist in old crust (Kafubu, Minas Gerais)
ruby       marble metamorphosed where plates collided (Mogok, Hunza,
           Jegdalek); a lesser share from alkali basalt (Chanthaburi)
sapphire   the same collision marble (Kashmir); alkali basalt fields away
           from any arc and their gravels (Anakie, Chanthaburi, Yogo)
diamond    kimberlite in cratons older than about 2.4 billion years
           (Clifford's rule: Kimberley, Jwaneng, Mir); alluvial diamonds
           downstream (Orange River, Minas Gerais)
jade       serpentinite and blueschist raised where an ocean plate sank
           (Hpakant, Motagua valley, Westland NZ)
turquoise  the dry, weathered cap of a copper deposit (Nishapur, Sinai,
           Cerrillos) -- needs the copper *and* the desert
opal       deeply weathered sandstone of a dry, stable basin (Coober Pedy,
           Lightning Ridge); weathered volcanic tuff in a dry land
           (Welo, Queretaro)
garnet     garnet schist of a mountain belt and gneiss of an old shield
           (Adirondacks, Bohemia); garnet sands downstream
obsidian   young rhyolite at an arc or a rift (Anatolia, Ethiopian rift,
           Pachuca); it devitrifies in a few million years, so only young ground
marble     limestone baked in a mountain belt (Carrara, Pentelikon,
           Proconnesus); contact marble where magma met limestone
amber      old forest sediments on a coastal plain (Baltic coast, Dominican
           Republic)
salt       rock salt of a dried inland sea (the saved evaporite basin:
           Zechstein, Wieliczka); crusts on a desert pan; salt pans on a dry
           sunny coast
sulphur    crusts around volcanic vents (Ijen, Solfatara); the caprock of
           buried salt domes (Louisiana, Sicily)
coal       coal seams of old swamp forest (the saved coal basin)
alum       alunite from volcanic rock altered by hot acid springs (Tolfa);
           alum shale of an old sea floor (Yorkshire, Scandinavia)
saltpetre  nitrate crusts of a nearly rainless desert (Atacama caliche);
           saltpetre scraped from limestone caves
oil        the saved hydrocarbon basin (Baku, Kirkuk, Pennsylvania); folds at
           the foot of a young mountain belt (Zagros, the Persian Gulf); oil
           pooled against buried salt domes (Spindletop); and offshore, under
           the shelf sea beside a basin or a rift (North Sea, Campos) and in
           the buried mud of a great river's delta (Niger, Mississippi)
gas        the deep, over-cooked part of an old basin (Hugoton); gas from
           buried coal seams (Groningen); gas sealed under rock salt (the
           Zechstein); and the same shelf and delta settings offshore
uranium    fertile granite (Rossing, Erzgebirge); sandstone fed from granite
           uplands (Colorado Plateau, Chu-Sarysu); the base of a basin laid on
           old shield (Athabasca)
lithium    brine under the salt flats of closed dry basins below volcanoes
           (Atacama, Uyuni); pegmatite in old granite (Greenbushes)
rare       carbonatite of rifts (Bayan Obo, Mountain Pass) and alkaline rock
earths     above plumes (Kola); ion-adsorption clay of weathered tropical
           granite (South China)
bauxite    the deep weathering crust of stable tropical ground (Guinea,
           Weipa); hollows in warm limestone (Provence, Jamaica)
geothermal steam and hot water at young volcanoes (Larderello, The Geysers),
           rifts (Olkaria) and plumes (Iceland)
=========  =====================================================================

Since rules version 10 coal is also found in the basins at the foot of
mountain belts (the Ruhr, Appalachia) and as peat in waterlogged lowlands, oil
in rift basins (Sirte, the Gulf of Suez), phosphate off cold upwelling coasts
(Khouribga) and potash in the brines of closed dry basins (the Dead Sea).

Oil and gas are the only kinds placed at sea as well as on land: on the
continental shelf, shallower than ``SHELF_DEPTH_M`` over continental crust.
They were added after the other minerals, at the end of every list, and each
mineral is drawn from its own seeded stream, so adding them moved no other
site and renamed none (tests/test_deposits_fuels.py holds that to the byte).

Placement
---------

The land cells that clear a mineral's bar (a fixed floor, and a share of the
best ground it has) are candidates. How many sites a mineral gets scales with
the world's land area, how common the mineral is, how much ground it has and
the world's resource abundance setting. Sites are drawn by weighted sampling
without replacement (score cubed, so rich ground is chosen first but not
only), seeded from the world seed and the mineral id, keeping a minimum
spacing between sites of the same mineral, and jittered inside their cell so
a pin is a point rather than a cell centre. The same saved world always
places the same deposits.

A site is *worked* when it lies inside a realm, within reach of a settlement
(further for a capital than a town) or near a road, and not under an ice
sheet or above the line where anyone could live. Worked sites get a name in
the tongue of the realm they lie in; the rest are undiscovered.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import threading
import zlib
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .manifest import load_json

SCHEMA_VERSION = 1
#: Bump when any rule, count or name changes, so cached files are rebuilt.
#: 2: oil and gas fields, on land and on the shelf.
#: 3: phosphate, potash, limestone and mica prospects.
#: 4: new prospects require saved host evidence; discard older inferred caches.
#: 5: native road segments, including unassigned/drawn endpoints.
#: 6: placers follow the drawn channels (channel_receiver), not the split flow.
#: 7: every draw (the sampling key, grade, size, jitter and name) is the
#:    site's own, keyed by its cell, so ground an edit did not touch keeps
#:    its deposits and their names.
#: 8: authored region deposits and the metal-rich mountains brief setting.
#: 9: metal-rich mountains follow convergent boundaries and fold belts, not
#:    height.
#: 10: uranium, lithium, rare earths, bauxite and geothermal fields; coal in
#:     foreland basins and peat country, oil in rift basins, phosphate off
#:     upwelling coasts, potash in closed dry basins.
#: 11: a world built from a Deep Time era keeps its history's ore belts and
#:     old seas: copper of quiet arcs and failed rifts, gold of worn-down
#:     collision belts, jade of old sutures, limestone of ancient warm seas.
#: 12: nickel, cobalt, platinum-group metals, chromite, manganese, tungsten,
#:     molybdenum, titanium, graphite, helium, fluorite, gypsum, kaolin and
#:     silica sand.
RULES_VERSION = 12
CACHE_DIR = ".deposits-cache"
CACHE_FILE = "deposits.json"

GROUPS = (
    ("metals", "Metals"),
    ("gems", "Gems"),
    ("other", "Other minerals"),
    ("fuels", "Oil and gas"),
)
#: Oil and gas fields may lie under the sea where it is no deeper than this
#: and the crust beneath is continental: the shelf, not the ocean floor.
SHELF_DEPTH_M = 350.0
GROUP_LABELS = dict(GROUPS)

#: Sites per million km2 of land at resource abundance 1, by how common the
#: mineral is. An Earth-sized land gets about 36 / 22 / 12.
DENSITY = {"common": 0.25, "uncommon": 0.15, "rare": 0.085}
MAX_SITES = 40
#: A cell is a candidate when its score clears this floor and this share of
#: the mineral's best score on the world.
SCORE_FLOOR = 0.2
SCORE_SHARE = 0.3

GRADES = ("poor", "workable", "rich", "legendary")
SIZES = ("small", "medium", "large", "vast")

#: How far from a settlement a deposit is still worked, by tier (km).
SETTLEMENT_REACH_KM = {
    "Capital": 260.0, "Regional centre": 210.0, "Town": 160.0,
    "Village": 90.0, "Settlement": 110.0,
}
ROAD_REACH_KM = 70.0

# ---------------------------------------------------------------------------
# The minerals
# ---------------------------------------------------------------------------

#: id, name, group, rarity, key colour, a note shown in the key.
#: ``settings`` maps a setting id to the plain-words reason a site gives.
#: ``generics`` are the English words a worked site is called by.
MINERALS: tuple = (
    # ---------------------------------------------------------------- metals
    {"id": "tin", "name": "Tin", "group": "metals", "rarity": "uncommon", "colour": "#8f9aa6",
     "note": "Cassiterite from granite: collision belts, behind arcs, old granite country, and its river gravels.",
     "settings": {
         "collision_granite": "tin-bearing granite where two plates collided",
         "backarc_granite": "tin veins in granite behind a chain of volcanoes",
         "greisen": "tin in pegmatite and greisen of old granite country",
         "placer": "tin gravels washed down a river from granite hills",
     },
     "generics": ("Tin Mines", "Tin Hills", "Tinworks")},
    {"id": "copper", "name": "Copper", "group": "metals", "rarity": "common", "colour": "#c26b3c",
     "note": "Porphyry copper under arc volcanoes, copper shale in rift basins.",
     "settings": {
         "porphyry": "copper porphyry in the roots of a volcanic arc",
         "rift_shale": "copper-bearing shale in a rift basin",
         "belt": "copper ore of a base-metal belt",
         "relict_arc": "copper porphyry in the roots of a volcanic arc long gone quiet",
         "relict_rift": "copper shale in the basin of a rift that failed long ago",
     },
     "generics": ("Copper Mines", "Copper Hills", "Coppergate")},
    {"id": "silver", "name": "Silver", "group": "metals", "rarity": "uncommon", "colour": "#c9ced6",
     "note": "Epithermal veins in volcanic arcs, and silver-rich lead ore in limestone.",
     "settings": {
         "epithermal": "silver veins in the altered rock of a volcanic arc",
         "galena": "silver-bearing lead ore in old limestone",
     },
     "generics": ("Silver Mines", "Silver Mountain", "Silverworks")},
    {"id": "gold", "name": "Gold", "group": "metals", "rarity": "uncommon", "colour": "#e0b43a",
     "note": "Quartz veins in folded belts and old greenstone, arc hot springs, and river placers.",
     "settings": {
         "orogenic": "gold-quartz veins in a folded mountain belt",
         "greenstone": "gold in the greenstone belts of an ancient shield",
         "epithermal": "gold in the hot-spring veins of a volcanic arc",
         "placer": "gold dust in river gravels below the hills",
         "relict_collision": "gold-quartz veins of a mountain belt worn down since an ancient collision",
     },
     "generics": ("Gold Mines", "Gold Diggings", "Goldfields")},
    {"id": "iron", "name": "Iron", "group": "metals", "rarity": "common", "colour": "#9c4a3a",
     "note": "Banded iron of an early ocean, iron shields and laterite, bog iron.",
     "settings": {
         "banded": "banded iron laid down in an ancient ocean",
         "shield": "iron-rich rock of an old shield or deep tropical weathering",
         "bog": "bog iron settling out of peat water",
     },
     "generics": ("Iron Mines", "Iron Hills", "Ironworks")},
    {"id": "lead", "name": "Lead", "group": "metals", "rarity": "uncommon", "colour": "#6f7580",
     "note": "Galena in limestone at the edge of mountain belts, and lead-silver veins.",
     "settings": {
         "carbonate": "lead ore in limestone at the edge of a mountain belt",
         "vein": "lead-silver veins beside a volcanic arc",
     },
     "generics": ("Lead Mines", "Lead Hills", "Leadworks")},
    {"id": "zinc", "name": "Zinc", "group": "metals", "rarity": "uncommon", "colour": "#7f98a8",
     "note": "Sphalerite in limestone near mountain belts, and brine-laid ore in rift shale.",
     "settings": {
         "carbonate": "zinc ore in limestone at the edge of a mountain belt",
         "brine": "zinc ore laid down by hot brines in a rift basin",
     },
     "generics": ("Zinc Mines", "Calamine Pits", "Zincworks")},
    {"id": "mercury", "name": "Mercury", "group": "metals", "rarity": "rare", "colour": "#b0323b",
     "note": "Cinnabar where hot springs rise through young volcanic ground or a great fault.",
     "settings": {
         "hot_spring": "cinnabar where hot springs rise through young volcanic ground",
         "transform": "cinnabar along a great sliding fault",
     },
     "generics": ("Cinnabar Mines", "Quicksilver Mines", "Red Earth Pits")},
    # ------------------------------------------------------------------ gems
    {"id": "amethyst", "name": "Amethyst", "group": "gems", "rarity": "uncommon", "colour": "#8e5bc4",
     "note": "Geodes in flood basalt, cavities in rift lavas, quartz veins near old volcanoes.",
     "settings": {
         "geode": "amethyst geodes in the lava flows of a flood basalt",
         "rift_lava": "amethyst-lined cavities in rift lavas",
         "vein": "amethyst in quartz veins around old volcanoes",
     },
     "generics": ("Amethyst Caves", "Geode Beds", "Violet Diggings")},
    {"id": "emerald", "name": "Emerald", "group": "gems", "rarity": "rare", "colour": "#2f9e6a",
     "note": "Where hot fluids cross black shale in a fold belt, or pegmatite cuts dark schist.",
     "settings": {
         "shale": "emerald where hot fluids crossed black shale in a folded belt",
         "schist": "emerald where pegmatite cut dark schist in old crust",
     },
     "generics": ("Emerald Mines", "Green Stone Workings", "Emerald Hills")},
    {"id": "ruby", "name": "Ruby", "group": "gems", "rarity": "rare", "colour": "#c2254a",
     "note": "Marble baked where plates collided; a few in alkali basalt.",
     "settings": {
         "marble": "ruby in marble baked where two plates collided",
         "basalt": "rubies weathered out of alkali basalt",
     },
     "generics": ("Ruby Mines", "Ruby Valley", "Red Stone Diggings")},
    {"id": "sapphire", "name": "Sapphire", "group": "gems", "rarity": "rare", "colour": "#2f5fbf",
     "note": "Collision marble, and alkali basalt fields away from any arc, with their gravels.",
     "settings": {
         "marble": "sapphire in metamorphosed limestone of a collision belt",
         "basalt": "sapphires weathered out of alkali basalt",
         "placer": "sapphire gravels below old basalt fields",
     },
     "generics": ("Sapphire Fields", "Sapphire Diggings", "Blue Stone Gravels")},
    {"id": "diamond", "name": "Diamond", "group": "gems", "rarity": "rare", "colour": "#bfe6f2",
     "note": "Kimberlite pipes in the oldest cratons, and alluvial diamonds downstream.",
     "settings": {
         "kimberlite": "a kimberlite pipe in the ancient heart of a craton",
         "alluvial": "diamonds in river gravels carried from the old craton",
     },
     "generics": ("Diamond Pipe", "Diamond Diggings", "Diamond Fields")},
    {"id": "jade", "name": "Jade", "group": "gems", "rarity": "rare", "colour": "#4fae7d",
     "note": "Serpentinite and blueschist raised where an ocean plate sank.",
     "settings": {
         "serpentinite": "jade in serpentinite squeezed up where an ocean plate sank",
         "suture": "jade along the old seam where two plates were welded",
         "relict_suture": "jade along the seam where two continents were welded in deep time",
     },
     "generics": ("Jade Mines", "Jade River Workings", "Green Boulder Fields")},
    {"id": "turquoise", "name": "Turquoise", "group": "gems", "rarity": "rare", "colour": "#3cb8b0",
     "note": "The dry, weathered cap of a copper deposit.",
     "settings": {
         "copper_cap": "turquoise in the dry, weathered cap of a copper deposit",
     },
     "generics": ("Turquoise Mines", "Sky Stone Workings", "Turquoise Hills")},
    {"id": "opal", "name": "Opal", "group": "gems", "rarity": "rare", "colour": "#e7c9d9",
     "note": "Deeply weathered sandstone of a dry basin, or weathered volcanic tuff.",
     "settings": {
         "weathered_basin": "opal in deeply weathered sandstone of a dry basin",
         "volcanic": "fire opal in weathered volcanic tuff",
     },
     "generics": ("Opal Fields", "Opal Diggings", "Fire Stone Workings")},
    {"id": "garnet", "name": "Garnet", "group": "gems", "rarity": "common", "colour": "#8a2436",
     "note": "Garnet schist of mountain belts, old gneiss, and garnet sands downstream.",
     "settings": {
         "schist": "garnet schist of a mountain belt",
         "gneiss": "garnet in the old gneiss of a shield",
         "placer": "garnet sands washed from the hills",
     },
     "generics": ("Garnet Diggings", "Garnet Hills", "Carbuncle Pits")},
    # ----------------------------------------------------------------- other
    {"id": "obsidian", "name": "Obsidian", "group": "other", "rarity": "uncommon", "colour": "#2b2730",
     "note": "Volcanic glass of young rhyolite at arcs and rifts.",
     "settings": {
         "rhyolite": "volcanic glass from young rhyolite flows",
         "rift": "volcanic glass in the young lavas of a rift",
     },
     "generics": ("Glass Cliffs", "Obsidian Quarries", "Black Glass Flows")},
    {"id": "marble", "name": "Marble", "group": "other", "rarity": "common", "colour": "#e8e2d6",
     "note": "Limestone baked in mountain belts, or by magma.",
     "settings": {
         "regional": "limestone baked to marble in a mountain belt",
         "contact": "marble where rising magma baked limestone",
     },
     "generics": ("Marble Quarries", "White Stone Quarries", "Marble Cliffs")},
    {"id": "amber", "name": "Amber", "group": "other", "rarity": "rare", "colour": "#e39a2d",
     "note": "Old forest sediments on a coastal plain.",
     "settings": {
         "coastal_forest": "amber washed from old forest sediments on a coastal plain",
     },
     "generics": ("Amber Shore", "Amber Diggings", "Amber Strand")},
    {"id": "salt", "name": "Salt", "group": "other", "rarity": "common", "colour": "#f2eee4",
     "note": "Rock salt of dried inland seas, desert pans and dry sunny coasts.",
     "settings": {
         "evaporite": "rock salt beds of a dried-up inland sea",
         "pan": "salt crusts on a desert pan",
         "coast": "salt pans on a dry, sunny coast",
     },
     "generics": ("Salt Mines", "Saltworks", "Salt Pans")},
    {"id": "sulphur", "name": "Sulphur", "group": "other", "rarity": "uncommon", "colour": "#d7cf3a",
     "note": "Crusts around volcanic vents, and the caprock of buried salt domes.",
     "settings": {
         "fumarole": "sulphur crusts around volcanic vents",
         "salt_dome": "sulphur in the caprock of buried salt domes",
     },
     "generics": ("Sulphur Pits", "Brimstone Vents", "Sulphur Works")},
    {"id": "coal", "name": "Coal", "group": "other", "rarity": "common", "colour": "#3b3632",
     "note": "Seams of old swamp forest in lowland basins and mountain-front basins, and peat.",
     "settings": {
         "seam": "coal seams of old swamp forests",
         "foreland": "coal measures in the basin at the foot of a mountain belt",
         "peat": "peat and young brown coal of a waterlogged lowland",
     },
     "generics": ("Coal Pits", "Collieries", "Coal Measures")},
    {"id": "alum", "name": "Alum", "group": "other", "rarity": "uncommon", "colour": "#c7c1d8",
     "note": "Alunite of acid-altered volcanic rock, and alum shale.",
     "settings": {
         "alunite": "alum stone from volcanic rock altered by hot acid springs",
         "shale": "alum shale of an old sea floor",
     },
     "generics": ("Alum Works", "Alum Quarries", "Alum Pits")},
    {"id": "saltpetre", "name": "Saltpetre", "group": "other", "rarity": "rare", "colour": "#d9d3b8",
     "note": "Nitrate crusts of a nearly rainless desert, and limestone caves.",
     "settings": {
         "caliche": "nitrate crusts of a nearly rainless desert",
         "cave": "saltpetre scraped from limestone caves",
     },
     "generics": ("Nitre Beds", "Saltpetre Works", "Nitre Caves")},
    # ----------------------------------------------------------------- fuels
    # Last, so that adding them moved nothing above (see the module notes).
    # The ids are not "oil" and "gas": the markets read a worked deposit's
    # id as a good, and "oil" there is olive oil.
    {"id": "petroleum", "name": "Oil", "group": "fuels", "rarity": "uncommon", "colour": "#2f2a24",
     "offshore": True,
     "note": "Sedimentary and rift basins, mountain-front folds, salt domes, and the shelf sea.",
     "settings": {
         "basin": "oil trapped in the folded rock of a sedimentary basin",
         "foreland": "oil in the folds at the foot of a young mountain belt",
         "salt_dome": "oil pooled against a buried salt dome",
         "shelf": "oil under the shelf sea, in sediment shed from the land",
         "delta": "oil in the buried mud of a great river's delta",
         "rift": "oil in the sediment of a rift basin",
     },
     "generics": ("Pitch Wells", "Naphtha Springs", "Oil Fields"),
     "offshore_generics": ("Oil Fields", "Oil Shoals", "Pitch Shoals")},
    {"id": "natural_gas", "name": "Natural gas", "group": "fuels", "rarity": "uncommon",
     "colour": "#7fa7c9", "offshore": True,
     "note": "Deep old basins, buried coal, gas sealed under salt, and the shelf sea.",
     "settings": {
         "deep_basin": "gas from deeply buried, long-cooked rock of an old basin",
         "coal_bed": "gas rising from deep coal seams",
         "salt_seal": "gas sealed beneath beds of rock salt",
         "shelf": "gas under the shelf sea",
         "delta": "gas in the buried mud of a great river's delta",
     },
     "generics": ("Burning Springs", "Eternal Fires", "Gas Fields"),
     "offshore_generics": ("Gas Fields", "Fire Shoals", "Bubbling Shoals")},
)
# Append: the existing mineral streams and deposit IDs remain stable.
MINERALS += (
    {"id": "phosphate", "name": "Phosphate rock", "group": "other", "rarity": "uncommon", "colour": "#9baa68",
     "note": "Sedimentary phosphate, richest off cold upwelling coasts; enrichment chemistry is not simulated.",
     "settings": {"sedimentary": "phosphatic beds in a sedimentary basin",
                  "upwelling": "phosphate beds laid off a cold upwelling coast"},
     "generics": ("Phosphate Beds", "Phosphate Quarry")},
    {"id": "potash", "name": "Potash salts", "group": "other", "rarity": "uncommon", "colour": "#d4acb1",
     "note": "Potassium-rich evaporite prospect; brine chemistry is not simulated.",
     "settings": {"evaporite": "potash salts in an evaporite basin",
                  "closed_basin": "potash in the brines of a closed dry basin"},
     "generics": ("Potash Beds", "Saltworks")},
    {"id": "limestone", "name": "Limestone", "group": "other", "rarity": "common", "colour": "#d5ccad",
     "note": "Carbonate building stone and lime feedstock.",
     "settings": {"carbonate": "limestone in a carbonate province",
                  "old_sea": "limestone of an ancient warm sea, full of shells and reef fossils"},
     "generics": ("Limestone Quarry", "Lime Hills")},
    {"id": "mica", "name": "Mica", "group": "other", "rarity": "uncommon", "colour": "#bab3c5",
     "note": "Sheet-mica prospect in felsic and metamorphic country; an insulating material.",
     "settings": {"pegmatite": "mica in felsic pegmatite", "metamorphic": "mica in metamorphic country"},
     "generics": ("Mica Quarry", "Mica Hills")},
)
# The minerals a modern-day map is read for, appended so that every mineral
# above keeps its stream, its sites and its ids. Each reads its saved
# resource family (world/resources.py), and its setting says which host rock
# the site is in. ``mountain`` False: metal-rich mountains do not enrich it,
# as it is not a mountain-belt ore.
MINERALS += (
    {"id": "uranium", "name": "Uranium", "group": "metals", "rarity": "uncommon", "colour": "#b8d634",
     "note": "Fertile granite, sandstone fed from granite uplands, and basins laid on old shield.",
     "settings": {
         "granite": "uranium in fertile granite of old continental crust",
         "sandstone": "uranium where groundwater from granite uplands crossed sandstone",
         "unconformity": "uranium at the base of a basin laid on an old shield",
     },
     "generics": ("Uranium Mine", "Pitchblende Mine", "Uranium Field")},
    {"id": "lithium", "name": "Lithium", "group": "metals", "rarity": "uncommon", "colour": "#6ec4de",
     "mountain": False,
     "note": "Brine under the salt flats of closed dry basins, and pegmatite in old granite.",
     "settings": {
         "salar": "lithium brine under the salt flat of a closed dry basin",
         "pegmatite": "lithium pegmatite in old granite crust",
     },
     "generics": ("Lithium Works", "Lithium Field", "Lithium Mine")},
    {"id": "rare_earths", "name": "Rare earths", "group": "metals", "rarity": "rare", "colour": "#3654b2",
     "mountain": False,
     "note": "Carbonatite of rifts and plumes in thick old crust, and weathered granite clays in the wet tropics.",
     "settings": {
         "carbonatite": "rare earths in a carbonatite where a continent was stretched",
         "alkaline": "rare earths in alkaline rock above a mantle plume",
         "ionic_clay": "rare earths held in the weathered clay of tropical granite",
     },
     "generics": ("Rare Earth Mine", "Rare Earth Works", "Monazite Pits")},
    {"id": "bauxite", "name": "Bauxite", "group": "metals", "rarity": "uncommon", "colour": "#e29678",
     "mountain": False,
     "note": "Aluminium ore of deep tropical weathering on stable ground, and pockets in warm limestone.",
     "settings": {
         "laterite": "bauxite in the deep weathering crust of stable tropical ground",
         "karst": "bauxite filling hollows in warm limestone country",
     },
     "generics": ("Bauxite Mine", "Bauxite Pits", "Bauxite Quarry")},
    {"id": "geothermal", "name": "Geothermal field", "group": "other", "rarity": "uncommon",
     "colour": "#d2469d",
     "note": "Steam and hot water near young volcanoes, rifts and mantle plumes.",
     "settings": {
         "volcanic": "steam and hot water rising beside young volcanoes",
         "rift": "hot water rising along the faults of a rift",
         "plume": "heat from a mantle plume under the ground",
     },
     "generics": ("Hot Springs", "Steam Field", "Geyser Field")},
)
# The rest of a modern economy's minerals (``RULES_VERSION`` 12), appended so
# that every mineral above keeps its stream, its sites and its ids. They read
# the saved bedrock, plate boundaries, crust age and climate, as the older
# rules do; a world that saved no bedrock gets none of the rock-hosted ones.
MINERALS += (
    {"id": "nickel", "name": "Nickel", "group": "metals", "rarity": "uncommon", "colour": "#7f9a7a",
     "mountain": False,
     "note": "Laterite over ultramafic rock in the wet tropics, and sulphide ore in flood basalts and greenstone belts.",
     "settings": {
         "laterite": "nickel laterite weathered from ultramafic rock in the wet tropics",
         "sulphide": "nickel sulphide where flood basalt rose through old crust",
         "komatiite": "nickel sulphide in the komatiite lavas of an ancient greenstone belt",
     },
     "generics": ("Nickel Mine", "Nickel Pits", "Nickel Works")},
    {"id": "cobalt", "name": "Cobalt", "group": "metals", "rarity": "rare", "colour": "#2f5fa8",
     "mountain": False,
     "note": "With copper in rift-basin shale, with nickel in tropical laterite and in magmatic sulphide.",
     "settings": {
         "copperbelt": "cobalt with copper in the shale of a rift basin",
         "laterite": "cobalt in nickel laterite weathered from ultramafic rock",
         "sulphide": "cobalt in nickel sulphide where flood basalt rose through old crust",
     },
     "generics": ("Cobalt Mine", "Cobalt Works", "Cobalt Pits")},
    {"id": "platinum", "name": "Platinum-group metals", "group": "metals", "rarity": "rare",
     "colour": "#c9c9d6", "mountain": False,
     "note": "Layered intrusions in ancient cratons, sulphide ore in flood basalts, and river gravels below them.",
     "settings": {
         "layered": "platinum in a layered intrusion of an ancient craton",
         "sulphide": "platinum with nickel sulphide where flood basalt rose through old crust",
         "placer": "platinum grains washed down a river from ultramafic rock",
     },
     "generics": ("Platinum Mine", "Platinum Reef", "Platinum Diggings")},
    {"id": "chromium", "name": "Chromite", "group": "metals", "rarity": "uncommon", "colour": "#5b7f63",
     "note": "Chromium ore in ophiolites, sea floor thrust onto land, and in layered intrusions of ancient cratons.",
     "settings": {
         "ophiolite": "chromite pods in an ophiolite, old sea floor thrust onto the land",
         "layered": "chromite seams in a layered intrusion of an ancient craton",
     },
     "generics": ("Chrome Mine", "Chromite Pits", "Chrome Hills")},
    {"id": "manganese", "name": "Manganese", "group": "metals", "rarity": "uncommon", "colour": "#6b4f6e",
     "mountain": False,
     "note": "Sedimentary manganese with banded iron and on shallow sea margins, and weathered crusts in the tropics.",
     "settings": {
         "banded": "manganese beds laid down with banded iron in an early ocean",
         "marine": "manganese laid down on the margin of a shallow sea",
         "laterite": "manganese crust weathered on old ground in the wet tropics",
     },
     "generics": ("Manganese Mine", "Manganese Field", "Manganese Pits")},
    {"id": "tungsten", "name": "Tungsten", "group": "metals", "rarity": "uncommon", "colour": "#7d7f8c",
     "note": "Skarn where granite met limestone, and greisen veins with tin in old granite.",
     "settings": {
         "skarn": "tungsten skarn where granite met limestone in a collision belt",
         "greisen": "tungsten in greisen veins with tin in old granite country",
         "granite": "tungsten veins in granite where two plates collided",
     },
     "generics": ("Tungsten Mine", "Wolfram Mine", "Tungsten Works")},
    {"id": "molybdenum", "name": "Molybdenum", "group": "metals", "rarity": "uncommon", "colour": "#8a9bb3",
     "note": "Porphyry ore under arc volcanoes, with copper, and in granite stocks of continental rifts.",
     "settings": {
         "porphyry": "molybdenum with copper in the roots of a volcanic arc",
         "rift_granite": "molybdenum in a granite stock of a continental rift",
     },
     "generics": ("Molybdenum Mine", "Moly Works", "Molybdenum Hill")},
    {"id": "titanium", "name": "Titanium (ilmenite)", "group": "metals", "rarity": "uncommon",
     "colour": "#3f3a3a", "mountain": False,
     "note": "Heavy mineral sands on stable coasts below granite and basalt, and ilmenite in the anorthosite of old shields.",
     "settings": {
         "sands": "ilmenite and rutile in heavy mineral sands on a stable coast",
         "anorthosite": "ilmenite in the anorthosite of an ancient shield",
     },
     "generics": ("Mineral Sands", "Ilmenite Mine", "Black Sands")},
    {"id": "graphite", "name": "Graphite", "group": "other", "rarity": "uncommon", "colour": "#4a4a52",
     "note": "Old organic-rich sediment baked in mountain belts and ancient shields.",
     "settings": {
         "flake": "flake graphite in schist that was once organic mud, folded in a mountain belt",
         "vein": "vein graphite in the gneiss of an ancient shield",
     },
     "generics": ("Graphite Mine", "Plumbago Pits", "Graphite Works")},
    {"id": "helium", "name": "Helium", "group": "other", "rarity": "rare", "colour": "#f2b8d8",
     "mountain": False,
     "note": "Helium gathered with natural gas over old granite basement, and in rifts through old crust.",
     "settings": {
         "gas_field": "helium in natural gas over old granite basement",
         "rift": "helium seeping up the faults of a rift through old crust",
     },
     "generics": ("Helium Field", "Helium Wells", "Gas Wells")},
    {"id": "fluorite", "name": "Fluorite", "group": "other", "rarity": "uncommon", "colour": "#8e6fc4",
     "note": "Veins round granite in collision belts and rifts, limestone-hosted ore, and rift carbonatites.",
     "settings": {
         "vein": "fluorite veins round granite in a collision belt or a rift",
         "carbonate": "fluorspar in limestone at the edge of a mountain belt",
         "carbonatite": "fluorite in a carbonatite where a continent was stretched",
     },
     "generics": ("Fluorspar Mine", "Fluorite Veins", "Spar Mines")},
    {"id": "gypsum", "name": "Gypsum", "group": "other", "rarity": "common", "colour": "#efe6d2",
     "mountain": False,
     "note": "Evaporite beds of dried seas, coastal salt flats and desert pans.",
     "settings": {
         "evaporite": "gypsum beds of a dried inland sea",
         "sabkha": "gypsum crust on a dry coastal salt flat",
         "pan": "gypsum on a desert salt pan",
     },
     "generics": ("Gypsum Quarry", "Plaster Pits", "Alabaster Hills")},
    {"id": "kaolin", "name": "Kaolin (china clay)", "group": "other", "rarity": "common", "colour": "#f4f1ea",
     "mountain": False,
     "note": "Granite weathered or altered to white clay, and clay washed into warm wet basins.",
     "settings": {
         "weathered": "kaolin from granite weathered deep under a warm wet climate",
         "altered": "china clay from granite altered by hot fluids in an old collision belt",
         "sedimentary": "kaolin clay washed into a warm, wet lowland basin",
     },
     "generics": ("Clay Pits", "China Clay Works", "Kaolin Pits")},
    {"id": "silica_sand", "name": "Silica sand", "group": "other", "rarity": "common", "colour": "#e8d9a0",
     "mountain": False,
     "note": "Clean quartz sand of old stable sandstone basins and of coasts below granite country.",
     "settings": {
         "sandstone": "clean quartz sandstone in an old, stable basin",
         "coastal": "quartz sand on a coast below granite country",
     },
     "generics": ("Sand Pits", "Glass Sands", "Sand Quarry")},
)
MINERALS_BY_ID = {row["id"]: row for row in MINERALS}
MINERAL_IDS = tuple(row["id"] for row in MINERALS)

#: Saved fields the rules read. Only ``land`` and ``elevation`` are required;
#: every other field reads as absent ground (zeros) on worlds without it.
FIELDS = (
    "land", "elevation", "boundary_type", "bedrock_id", "surface_crust_age_myr",
    "aridity", "precip_annual", "temp_annual", "drainage_km2", "is_river", "lake",
    "salt_pan", "channel_receiver", "igneous_province_intensity", "soil_organic_carbon",
    "canopy", "ice_fraction", "biome_id", "realm", "continental_crust",
    "resource_copper", "resource_precious", "resource_iron", "resource_banded_iron",
    "resource_coal", "resource_evaporites", "resource_geothermal",
    "resource_hydrocarbons", "resource_strategic", "discharge_mean_m3s",
    "resource_uranium", "resource_lithium", "resource_rare_earths", "resource_bauxite",
    "resource_phosphate",
    # What the kept Deep Time era's crust went through (world/field_schema.py
    # GEOLOGIC_RECORD_FIELDS); absent on every other world.
    "geologic_event_mask", "geologic_warm_shelf_myr",
)
#: Files whose change can move or rename a deposit.
FINGERPRINT_FILES = (
    "world_data.npz", "world_config.json", "world_summary.json",
    "transport_source.json", "atlas_source.json", "world_features.geojson", "world_brief.json", "lexicon.json",
    # Placers follow the delta's distributary arms (build reads them).
    "hydrology_graph.json",
    # The author's own edits, added deposits and kinds (world/deposit_edits.py).
    "deposit_edits.json",
)


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def smoothstep(edge0, edge1, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _unit(lat_deg, lon_deg):
    lat = np.deg2rad(np.asarray(lat_deg, dtype=float))
    lon = np.deg2rad(np.asarray(lon_deg, dtype=float))
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=-1)


def great_circle_km(lat1, lon1, lat2, lon2, radius_km):
    a, b = _unit(lat1, lon1), _unit(lat2, lon2)
    return np.arccos(np.clip(np.sum(a * b, axis=-1), -1.0, 1.0)) * float(radius_km)


def distance_km(mask, radius_km: float, max_width: int = 720) -> np.ndarray:
    """Great-circle km from every cell to the nearest True cell, measured on
    a grid at most ``max_width`` wide: hundreds of kilometres do not need the
    full raster, and a 2880-wide world would otherwise spend a minute here."""
    from .sphere import Grid, jump_flood_distance
    mask = np.asarray(mask, dtype=bool)
    rows, cols = mask.shape
    if not mask.any():
        return np.full(mask.shape, math.pi * float(radius_km))
    factor = 1
    while (cols // (factor * 2) >= max_width
           and rows % (factor * 2) == 0 and cols % (factor * 2) == 0):
        factor *= 2
    if factor == 1:
        return jump_flood_distance(Grid(cols, rows, float(radius_km)), mask)[0]
    small = mask.reshape(rows // factor, factor, cols // factor, factor).any(axis=(1, 3))
    coarse = Grid(cols // factor, rows // factor, float(radius_km))
    dist = jump_flood_distance(coarse, small)[0]
    return np.repeat(np.repeat(dist, factor, axis=0), factor, axis=1)


def _dilate(mask, steps=1):
    out = np.asarray(mask, dtype=bool).copy()
    for _ in range(max(int(steps), 0)):
        grown = out.copy()
        grown[1:] |= out[:-1]
        grown[:-1] |= out[1:]
        grown |= np.roll(out, 1, axis=1) | np.roll(out, -1, axis=1)
        out = grown
    return out


# ---------------------------------------------------------------------------
# The ground: every term the rules are built from
# ---------------------------------------------------------------------------

class Ground:
    """The saved geology of one world read as 0..1 terms."""

    #: Distances are measured on a grid at most this wide; hundreds of
    #: kilometres do not need the full raster, and a 2880-wide world would
    #: otherwise spend a minute on them.
    DISTANCE_WIDTH = 720

    def __init__(self, fields: Mapping[str, Any], *, radius_km: float = 6100.0,
                 abundance: float = 1.0, distributaries: Sequence[Sequence[int]] = ()):
        from .sphere import Grid
        from .surface import BEDROCK_INDEX
        from .tectonics import ARC, COLLIDE, RIFT, SUBDUCT, TRANSFORM

        self.land = np.asarray(fields["land"], dtype=bool)
        self.shape = self.land.shape
        rows, cols = self.shape
        self.radius_km = float(radius_km)
        self.abundance = float(np.clip(abundance, 0.1, 3.0))
        self.grid = Grid(cols, rows, self.radius_km)
        self.cell_km = math.pi * self.radius_km / rows
        L = self.land

        def get(name, default=0.0, dtype=np.float64):
            value = fields.get(name)
            if value is None or np.shape(value) != self.shape:
                return np.full(self.shape, default, dtype=dtype)
            return np.asarray(value, dtype=dtype)

        self.has = {name for name in FIELDS
                    if fields.get(name) is not None and np.shape(fields.get(name)) == self.shape}
        self.elevation = get("elevation")
        bedrock = get("bedrock_id", -1, np.int16)
        btype = get("boundary_type", 0, np.int16)
        self.age = get("surface_crust_age_myr", 1500.0)
        aridity = get("aridity", np.nan)
        precip = get("precip_annual", 800.0)
        if "aridity" not in self.has:
            # Rain over a rough evaporative demand: enough to tell a desert.
            temp = get("temp_annual", 12.0)
            aridity = precip / np.maximum(400.0 + 45.0 * np.maximum(temp, 0.0), 1.0)
        self.aridity = aridity
        self.temp = get("temp_annual", 12.0)
        self.ice = np.clip(get("ice_fraction"), 0.0, 1.0)
        self.realm = get("realm", -1, np.int32)

        def rock(key):
            return L & (bedrock == BEDROCK_INDEX[key])

        if "bedrock_id" in self.has:
            self.shield = rock("ancient_shield")
            self.sedimentary = rock("sedimentary_basin")
            self.continental = rock("continental")
            self.orogen = rock("young_orogen")
            self.volcanic = rock("volcanic_arc")
            self.rift_basalt = rock("rift_basalt")
            self.carbonate = rock("carbonate_platform")
            self.flood_basalt = rock("flood_basalt")
        else:
            # No saved bedrock (hand-built or very old worlds): read continental
            # crystalline rock everywhere, mountains as orogen, and let the
            # boundaries decide the rest below.
            none = np.zeros(self.shape, dtype=bool)
            self.shield = none.copy()
            self.sedimentary = L & (self.elevation < 350.0)
            self.continental = L.copy()
            self.orogen = L & (self.elevation > 1200.0)
            self.volcanic = none.copy()
            self.rift_basalt = none.copy()
            self.carbonate = none.copy()
            self.flood_basalt = none.copy()
        self.felsic = (self.continental | self.shield | self.orogen).astype(np.float64)

        # Distances (km) to the things that make ore.
        self.d_collide = self.distance(btype == COLLIDE)
        self.d_arc = self.distance(np.isin(btype, (SUBDUCT, ARC)))
        self.d_rift = self.distance(btype == RIFT)
        self.d_transform = self.distance(btype == TRANSFORM)
        self.d_sea = self.distance(~L)
        self.d_carbonate = self.distance(self.carbonate | self.sedimentary)
        self.d_volcanic = self.distance(self.volcanic | self.rift_basalt | self.flood_basalt)
        self.d_active = np.minimum(np.minimum(self.d_collide, self.d_arc), self.d_rift)

        near = lambda d, km: smoothstep(km, 0.15 * km, d)  # noqa: E731
        self.near = near
        self.collision = near(self.d_collide, 450.0)
        self.arc = near(self.d_arc, 420.0)
        self.rift = near(self.d_rift, 320.0)
        self.transform = near(self.d_transform, 260.0)
        self.coastal = near(self.d_sea, 260.0)
        self.stable = smoothstep(350.0, 1000.0, self.d_active)
        self.young_volcanic = np.maximum(
            self.volcanic.astype(np.float64), near(self.d_volcanic, 160.0) * 0.6) \
            * np.maximum(np.maximum(self.arc, self.rift), 0.35 * self.volcanic)
        if "bedrock_id" not in self.has:
            self.young_volcanic = np.maximum(self.arc, self.rift) * 0.8
        self.flood = np.clip(get("igneous_province_intensity") / 0.6, 0.0, 1.0) \
            * L
        self.flood = np.maximum(self.flood, self.flood_basalt * 0.8)
        self.ancient = smoothstep(1900.0, 2600.0, self.age)
        self.old = smoothstep(450.0, 1700.0, self.age)
        self.dry = smoothstep(0.55, 0.15, self.aridity)
        self.hyperarid = smoothstep(0.18, 0.05, self.aridity)
        self.lowland = smoothstep(900.0, 120.0, self.elevation)
        self.upland = smoothstep(400.0, 1600.0, self.elevation)
        self.habitable = smoothstep(5200.0, 4200.0, self.elevation) * (1.0 - self.ice)

        self.copper_belt = get("resource_copper")
        self.precious = get("resource_precious")
        self.iron = get("resource_iron")
        self.banded_iron = get("resource_banded_iron")
        self.coal = get("resource_coal")
        self.evaporites = get("resource_evaporites")
        self.geothermal = get("resource_geothermal")
        self.hydrocarbons = get("resource_hydrocarbons")
        self.strategic = get("resource_strategic")
        if "resource_geothermal" not in self.has:
            self.geothermal = self.young_volcanic * 0.8
        # The modern families (world/resources.py); zero where not saved.
        self.uranium = get("resource_uranium")
        self.lithium = get("resource_lithium")
        self.rare_earths = get("resource_rare_earths")
        self.bauxite = get("resource_bauxite")
        self.phosphate = get("resource_phosphate")
        self.organic = np.clip(get("soil_organic_carbon", 0.3), 0.0, 1.0)
        self.canopy = np.clip(get("canopy", 0.3), 0.0, 1.0)
        self.salt_pan = _dilate(get("salt_pan", 0, bool), 1) & L
        biome = get("biome_id", -1, np.int32)
        try:
            from .biomes import BIOME_INDEX
            self.bog = L & np.isin(biome, [BIOME_INDEX[k] for k in ("bog", "marsh", "swamp")
                                           if k in BIOME_INDEX])
        except ImportError:  # pragma: no cover - biomes always ships
            self.bog = np.zeros(self.shape, dtype=bool)

        drainage = get("drainage_km2")
        river = get("is_river", 0, bool) & (drainage >= 2500.0) & L
        self.river = river & (self.elevation < 2200.0)
        # The channel each cell's river runs on. Gravel settles where the river
        # meets standing water, so a lake ends the journey; at a delta's branch
        # it goes down the arm as well as the trunk.
        lake = get("lake", 0, bool).reshape(-1)
        self.receivers = np.where(lake, -1, get("channel_receiver", -1, np.int64).reshape(-1))
        n = self.receivers.size
        self.arms = np.array([(int(cell), int(arm)) for cell, arm in distributaries
                              if 0 <= int(cell) < n and 0 <= int(arm) < n and not lake[int(cell)]],
                             dtype=np.int64).reshape(-1, 2)

        # The shelf, where oil and gas may lie under the sea: shallow water
        # over continental crust (all shallow water on a world that did not
        # save its crust).
        crust = get("continental_crust", 1, bool)
        self.shelf = (~L) & (self.elevation < 0.0) & (self.elevation > -SHELF_DEPTH_M) & crust

        # The ore belts and old seas of the Deep Time era the world was built
        # from (world/geologic_history.py ORE_BELTS, FOSSIL_SHELF_MYR); none
        # on any other world, which adds no setting and moves no site.
        self.relict: Dict[str, np.ndarray] = {}
        self.old_sea_limestone = None
        if "geologic_event_mask" in self.has:
            from .geologic_history import ore_belts
            belts = ore_belts(get("geologic_event_mask", 0, np.uint8), crust & L)
            self.relict = {key: belt.astype(np.float64) for key, belt in belts.items()}
        if "geologic_warm_shelf_myr" in self.has:
            from .geologic_history import FOSSIL_SHELF_MYR
            self.old_sea_limestone = smoothstep(
                FOSSIL_SHELF_MYR, 6.0 * FOSSIL_SHELF_MYR, get("geologic_warm_shelf_myr")) * L
        self.discharge = get("discharge_mean_m3s")
        self.fuel_domain = L | self.shelf

    def distance(self, mask):
        """Great-circle km from every cell to the nearest True cell."""
        return distance_km(mask, self.radius_km, self.DISTANCE_WIDTH)

    def downstream(self, source, km=650.0, keep=0.94):
        """Carry a hard-rock score down the rivers: a placer field, kept only
        on real rivers."""
        if not (self.receivers >= 0).any():
            return np.zeros(self.shape)
        steps = int(np.clip(round(km / max(self.cell_km, 1.0)), 2, 60))
        recv = self.receivers
        valid = (recv >= 0) & (recv < recv.size)
        cur = np.asarray(source, dtype=np.float64).reshape(-1).copy()
        out = np.zeros_like(cur)
        for _ in range(steps):
            nxt = np.zeros_like(cur)
            np.maximum.at(nxt, recv[valid], cur[valid] * keep)
            np.maximum.at(nxt, self.arms[:, 1], cur[self.arms[:, 0]] * keep)
            out = np.maximum(out, nxt)
            cur = nxt
            if not cur.any():
                break
        return out.reshape(self.shape) * self.river


#: A mineral's settings, made when called: its raw or bounded fields by name.
Settings = Callable[[], Dict[str, Any]]


def _settings(g: Ground) -> Dict[str, Settings]:
    """Every mineral's settings as 0..1 fields over the land, each mineral's
    made when its call is made.

    A reader takes one mineral's fields at a time and lets them go before
    the next: all ninety-odd at once (178 MiB at Quick) set the peak of the
    markets' reckoning in a new world.
    """
    settings = _ground_settings(g)
    L = g.land.astype(np.float64)
    domain = g.fuel_domain.astype(np.float64)

    def bounded(mineral: str) -> Settings:
        where = domain if MINERALS_BY_ID[mineral].get("offshore") else L

        def made() -> Dict[str, np.ndarray]:
            return {key: np.clip(np.asarray(value, dtype=np.float64) * where * g.abundance ** 0.25,
                                 0.0, 1.0)
                    for key, value in settings[mineral]().items()}
        return made
    return {mineral: bounded(mineral) for mineral in settings}


def _adding(settings: Dict[str, Settings], mineral: str, more: Settings) -> None:
    """``more``'s settings follow ``mineral``'s own, in that order."""
    first = settings[mineral]

    def made() -> Dict[str, Any]:
        parts = first()
        parts.update(more())
        return parts
    settings[mineral] = made


def _ground_settings(g: Ground) -> Dict[str, Settings]:
    """Every mineral's settings, before each is bounded to where it may lie.

    The grounds two or more minerals share are made here, once; the rest
    when the mineral's call is made.
    """
    felsic, near = g.felsic, g.near
    vol = g.volcanic.astype(np.float64)
    orogen = g.orogen.astype(np.float64)
    shield = g.shield.astype(np.float64)
    sedimentary = g.sedimentary.astype(np.float64)
    carbonate = g.carbonate.astype(np.float64)
    carbonate_near = near(g.d_carbonate, 220.0)
    rift_basalt = g.rift_basalt.astype(np.float64)
    folded = np.maximum(g.collision, 0.8 * orogen)

    porphyry = g.arc * np.maximum(vol, 0.75 * np.maximum(orogen, felsic)) \
        * (0.6 + 0.4 * g.upland)
    epithermal = g.arc * np.maximum(g.young_volcanic, 0.6 * vol)
    # Mississippi Valley type: basin brines driven out of a rising mountain
    # belt into the limestone of its foreland, not into the belt itself.
    carbonate_ore = np.maximum(carbonate, 0.6 * sedimentary) * near(g.d_collide, 900.0) \
        * smoothstep(40.0, 180.0, g.d_collide)
    if not g.carbonate.any() and not g.sedimentary.any():
        carbonate_ore = np.zeros(g.shape)

    intraplate_basalt = np.maximum(rift_basalt, vol * smoothstep(350.0, 800.0, g.d_arc)) \
        * smoothstep(250.0, 600.0, g.d_collide)
    intraplate_basalt = np.maximum(intraplate_basalt, 0.6 * g.flood)
    # A collision belt is mapped as young orogen over whatever it folded, so
    # the limestone that became marble is read from the carbonate and basin
    # ground it rose beside, with a share assumed of every folded margin.
    margin_limestone = 0.5 + 0.5 * near(g.d_carbonate, 500.0)
    collision_marble = g.collision * margin_limestone \
        * np.maximum(orogen, 0.6 * felsic) * (0.5 + 0.5 * g.upland)

    geothermal_young = np.maximum(g.geothermal, 0.6 * g.young_volcanic)

    def tin() -> Dict[str, Any]:
        tin_collision = g.collision * felsic * (0.7 + 0.3 * np.maximum(g.old, orogen)) \
            * (1.0 - 0.5 * vol)
        # Behind the arc, not on it: the Bolivian tin belt sits on the thick
        # crust of the Altiplano, a few hundred kilometres inboard of the trench.
        backarc = near(g.d_arc, 750.0) * smoothstep(90.0, 260.0, g.d_arc)
        tin_backarc = 0.85 * backarc * felsic * (0.55 + 0.45 * g.upland)
        tin_greisen = 0.8 * np.clip(g.strategic / 0.55, 0.0, 1.0) * g.old * felsic
        tin_rock = np.maximum(np.maximum(tin_collision, tin_backarc), tin_greisen)
        return {
            "collision_granite": tin_collision,
            "backarc_granite": tin_backarc,
            "greisen": tin_greisen,
            "placer": 0.8 * g.downstream(tin_rock),
        }

    def gold() -> Dict[str, Any]:
        gold_orogenic = folded * felsic * (0.6 + 0.4 * g.upland)
        greenstone = 0.9 * g.ancient * shield * (0.6 + 0.4 * np.clip(g.precious / 0.6, 0.0, 1.0))
        if "bedrock_id" not in g.has:
            greenstone = np.zeros(g.shape)
        gold_epithermal = 0.8 * epithermal
        gold_rock = np.maximum.reduce([gold_orogenic, greenstone, gold_epithermal,
                                       0.85 * g.precious])
        return {
            "orogenic": gold_orogenic,
            "greenstone": greenstone,
            "epithermal": gold_epithermal,
            "placer": 0.85 * g.downstream(gold_rock),
        }

    def diamond() -> Dict[str, Any]:
        kimberlite = g.ancient * np.maximum(shield, 0.55 * g.continental) * g.stable \
            * (0.4 + 0.6 * smoothstep(2350.0, 2700.0, g.age))
        if "surface_crust_age_myr" not in g.has:
            kimberlite = np.zeros(g.shape)
        return {
            "kimberlite": kimberlite,
            "alluvial": 0.8 * g.downstream(kimberlite, km=900.0, keep=0.96),
        }

    settings: Dict[str, Settings] = {
        "tin": tin,
        "copper": lambda: {
            "porphyry": porphyry,
            "rift_shale": 0.85 * g.rift * np.maximum(sedimentary, 0.6 * carbonate_near),
            "belt": 0.85 * g.copper_belt,
        },
        "silver": lambda: {
            "epithermal": epithermal,
            "galena": 0.8 * carbonate_ore,
        },
        "gold": gold,
        "iron": lambda: {
            "banded": g.banded_iron,
            "shield": g.iron,
            "bog": 0.45 * g.bog,
        },
        "lead": lambda: {
            "carbonate": carbonate_ore,
            "vein": 0.65 * epithermal,
        },
        "zinc": lambda: {
            "carbonate": carbonate_ore,
            "brine": 0.85 * g.rift * np.maximum(sedimentary, carbonate) * (0.6 + 0.4 * g.old),
        },
        "mercury": lambda: {
            "hot_spring": g.young_volcanic * np.clip(geothermal_young / 0.6, 0.0, 1.0),
            "transform": 0.8 * g.transform * np.maximum(sedimentary, 0.6 * felsic),
        },
        "amethyst": lambda: {
            "geode": g.flood,
            "rift_lava": 0.75 * rift_basalt,
            "vein": 0.5 * near(g.d_volcanic, 300.0) * felsic * g.old,
        },
        "emerald": lambda: {
            "shale": folded * margin_limestone
            * np.maximum(sedimentary, 0.7 * orogen) * (0.5 + 0.5 * g.organic),
            "schist": 0.8 * np.clip(g.strategic / 0.5, 0.0, 1.0) * g.old
            * near(g.d_collide, 1100.0) * felsic,
        },
        "ruby": lambda: {
            "marble": collision_marble,
            "basalt": 0.45 * intraplate_basalt,
        },
        "sapphire": lambda: {
            "marble": 0.75 * collision_marble,
            "basalt": intraplate_basalt,
            "placer": 0.75 * g.downstream(intraplate_basalt),
        },
        "diamond": diamond,
        "jade": lambda: {
            "serpentinite": near(g.d_arc, 400.0) * np.maximum(orogen, 0.5 * felsic)
            * (0.55 + 0.45 * g.upland),
            "suture": 0.75 * near(g.d_collide, 200.0) * np.maximum(orogen, 0.4),
        },
        "turquoise": lambda: {
            "copper_cap": np.maximum(g.copper_belt, porphyry) * g.dry,
        },
        "opal": lambda: {
            "weathered_basin": np.maximum(sedimentary, 0.5 * g.old * felsic) * g.dry
            * smoothstep(0.03, 0.12, g.aridity) * g.stable * g.lowland,
            "volcanic": 0.7 * np.maximum(vol, 0.7 * rift_basalt) * g.dry,
        },
        "garnet": lambda: {
            "schist": folded * felsic * 0.85,
            "gneiss": 0.7 * shield * g.old,
            "placer": 0.7 * g.downstream(folded * felsic),
        },
        "obsidian": lambda: {
            "rhyolite": g.young_volcanic * (0.5 + 0.5 * g.arc),
            "rift": 0.85 * g.rift * np.maximum(rift_basalt, g.young_volcanic),
        },
        "marble": lambda: {
            "regional": folded * np.maximum(carbonate_near, 0.5 * sedimentary),
            "contact": 0.75 * carbonate_near * near(g.d_volcanic, 180.0),
        },
        "amber": lambda: {
            "coastal_forest": g.coastal * g.lowland * np.maximum(sedimentary, 0.4)
            * np.clip(0.3 + 0.7 * np.maximum(g.organic, g.canopy), 0.0, 1.0)
            * smoothstep(-2.0, 6.0, g.temp) * (1.0 - g.dry),
        },
        "salt": lambda: {
            "evaporite": np.clip(g.evaporites / 0.6, 0.0, 1.0),
            "pan": 0.85 * g.salt_pan,
            "coast": 0.6 * near(g.d_sea, 60.0) * g.lowland * g.dry,
        },
        "sulphur": lambda: {
            "fumarole": np.clip(geothermal_young, 0.0, 1.0) * np.maximum(vol, 0.6 * g.young_volcanic),
            "salt_dome": np.sqrt(np.clip(g.evaporites * g.hydrocarbons, 0.0, 1.0)),
        },
        "coal": lambda: {
            "seam": g.coal,
        },
        "alum": lambda: {
            "alunite": 0.9 * np.clip(geothermal_young, 0.0, 1.0) * np.maximum(vol, 0.5)
            * (0.5 + 0.5 * g.dry),
            "shale": 0.7 * np.maximum(sedimentary, carbonate) * np.maximum(g.coal, 0.5 * g.hydrocarbons)
            * 1.6,
        },
        "saltpetre": lambda: {
            "caliche": g.hyperarid * g.lowland * np.maximum(sedimentary, np.maximum(g.salt_pan, 0.5)),
            "cave": 0.3 * carbonate * smoothstep(0.3, 1.0, g.aridity) * smoothstep(4.0, 14.0, g.temp),
        },
    }
    # The older minerals retain their legacy fallback above. These new
    # prospects require saved host evidence: elevation alone does not establish
    # sedimentary/felsic rock, and an absent crust age is not an old pegmatite.
    bedrock_saved = "bedrock_id" in g.has
    pegmatite_saved = bedrock_saved and "surface_crust_age_myr" in g.has
    absent = np.zeros(g.shape)
    settings.update({
        "phosphate": lambda: {"sedimentary": 0.65 * np.maximum(sedimentary, carbonate) * g.lowland
                              if bedrock_saved else absent},
        "potash": lambda: {"evaporite": np.clip(g.evaporites / 0.7, 0.0, 1.0)
                           if "resource_evaporites" in g.has else absent},
        "limestone": lambda: {"carbonate": carbonate if bedrock_saved else absent},
        "mica": lambda: {"pegmatite": 0.6 * felsic * g.old if pegmatite_saved else absent,
                         "metamorphic": 0.65 * orogen * folded if bedrock_saved else absent},
    })
    settings.update(_fuel_settings(g))
    _modern_settings(g, settings, bedrock_saved)
    _relict_settings(g, settings)
    return settings


def _relict_settings(g: Ground, settings: Dict[str, Settings]) -> None:
    """The settings a Deep Time history leaves (``RULES_VERSION`` 11): ore
    belts of arcs, rifts, collisions and sutures that are no longer plate
    boundaries, and limestone where a warm sea once stood over the
    continent. Added only on a world that saved them."""
    if g.relict:
        _adding(settings, "copper", lambda: {
            "relict_arc": 0.8 * g.relict["arc"] * (0.6 + 0.4 * g.felsic),
            "relict_rift": 0.7 * g.relict["rift"],
        })
        _adding(settings, "gold", lambda: {
            "relict_collision": 0.8 * g.relict["collision"] * (0.6 + 0.4 * g.felsic)})
        _adding(settings, "jade", lambda: {"relict_suture": 0.8 * g.relict["suture"]})
    if g.old_sea_limestone is not None:
        _adding(settings, "limestone", lambda: {"old_sea": 0.85 * g.old_sea_limestone})


def _modern_settings(g: Ground, settings: Dict[str, Settings], bedrock_saved: bool) -> None:
    """The minerals a modern-day map is read for, and the settings added to
    older minerals with them (``RULES_VERSION`` 10).

    The new minerals read their saved resource family, which already weighs
    the geology (world/resources.py); a site's setting is the host rock
    under it. A world that did not save a family gets none of its sites.
    """
    near = g.near
    sedimentary = g.sedimentary.astype(np.float64)
    carbonate = g.carbonate.astype(np.float64)
    vol = g.volcanic.astype(np.float64)
    absent = np.zeros(g.shape)

    def uranium() -> Dict[str, Any]:
        basin = np.maximum(sedimentary, 0.6 * carbonate)
        shield_near = near(g.distance(g.shield), 260.0) if g.shield.any() else absent
        return {
            "granite": g.uranium * (1.0 - basin),
            "sandstone": g.uranium * basin * (1.0 - 0.6 * shield_near),
            "unconformity": g.uranium * basin * shield_near,
        }

    def lithium() -> Dict[str, Any]:
        salar = np.maximum(g.salt_pan.astype(np.float64), g.dry * g.lowland * (1.0 - g.felsic))
        return {
            "salar": g.lithium * salar,
            "pegmatite": g.lithium * g.felsic * (1.0 - salar),
        }

    def rare_earths() -> Dict[str, Any]:
        # Wet tropics: hot all year with more rain than the air can take back.
        humid_tropics = smoothstep(18.0, 24.0, g.temp) * smoothstep(0.9, 1.6, g.aridity)
        return {
            "carbonatite": g.rare_earths * np.maximum(g.rift, 0.3),
            "alkaline": g.rare_earths * (1.0 - 0.7 * g.rift),
            # South China's ion-adsorption clays: granite weathered in the wet
            # tropics, on gentle ground where the clay stays put.
            "ionic_clay": 0.3 * g.felsic * humid_tropics * (1.0 - g.upland) * g.old
            if bedrock_saved and "resource_rare_earths" in g.has else absent,
        }

    def geothermal() -> Dict[str, Any]:
        heat = np.clip(g.geothermal, 0.0, 1.0)
        return {
            "volcanic": heat * np.maximum(vol, g.young_volcanic),
            "rift": heat * g.rift,
            "plume": heat * np.maximum(g.flood, 0.5 * g.rift_basalt.astype(np.float64)),
        }

    settings["uranium"] = uranium
    settings["lithium"] = lithium
    settings["rare_earths"] = rare_earths
    settings["bauxite"] = lambda: {
        "laterite": g.bauxite,
        # Karst bauxite: weathered clay gathered in warm limestone hollows
        # (Provence, Jamaica, the Urals' North).
        "karst": 0.4 * carbonate * smoothstep(14.0, 22.0, g.temp)
        * smoothstep(0.45, 1.1, g.aridity) * g.lowland
        if bedrock_saved and "resource_bauxite" in g.has else absent,
    }
    settings["geothermal"] = geothermal
    _economy_settings(g, settings, bedrock_saved)

    # Settings added to older minerals.
    _adding(settings, "coal", lambda: {
        "foreland": 0.75 * sedimentary * near(g.d_collide, 700.0) * smoothstep(50.0, 200.0, g.d_collide)
        * (0.5 + 0.5 * g.organic) * g.lowland if bedrock_saved else absent,
        "peat": 0.3 * g.bog * g.lowland,
    })
    _adding(settings, "petroleum", lambda: {
        "rift": 0.8 * g.rift * sedimentary if bedrock_saved else absent})
    _adding(settings, "phosphate", lambda: {"upwelling": np.clip(g.phosphate / 0.45, 0.0, 1.0)})
    _adding(settings, "potash", lambda: {
        "closed_basin": 0.75 * g.salt_pan * g.dry if "resource_evaporites" in g.has else absent})


def _economy_settings(g: Ground, settings: Dict[str, Settings], bedrock_saved: bool) -> None:
    """The rest of a modern economy's minerals (``RULES_VERSION`` 12), each in
    the rock that makes it on Earth:

    nickel     laterite over ultramafic rock in the wet tropics (New Caledonia,
               Sulawesi); sulphide where flood basalt rose through old crust
               (Noril'sk); komatiite of greenstone belts (Kambalda)
    cobalt     with copper in rift-basin shale (the Central African
               Copperbelt); in nickel laterite and nickel sulphide
    platinum   layered intrusions of ancient cratons (Bushveld, Stillwater,
               Great Dyke); flood-basalt sulphide (Noril'sk); gravels below
               ultramafic rock (the Urals, Choco)
    chromium   podiform chromite of ophiolites (Oman, Turkey, the
               Philippines); layered intrusions (Bushveld, Great Dyke)
    manganese  with banded iron (Kalahari field); shallow sea margins
               (Nikopol, Chiatura); tropical weathering crusts (Moanda)
    tungsten   skarn where granite met limestone (Sangdong, Cantung); greisen
               with tin (Panasqueira, the Erzgebirge)
    molybdenum porphyry with copper; granite stocks of rifts (Climax,
               Henderson)
    titanium   heavy mineral sands of stable coasts (Richards Bay, Kerala,
               Western Australia); anorthosite of old shields (Lac Tio, Tellnes)
    graphite   flake graphite of folded organic-rich schist (Mozambique,
               Madagascar); vein graphite of old gneiss (Sri Lanka)
    helium     natural gas over old granite basement (Hugoton-Panhandle); rift
               faults through old crust (Tanzania's Rukwa)
    fluorite   veins round granite (Derbyshire, Jiangxi); limestone-hosted
               ore (Illinois-Kentucky); rift carbonatite (Okorusu)
    gypsum     evaporite beds (the Zechstein); coastal sabkha (Abu Dhabi);
               desert pans (White Sands)
    kaolin     granite weathered under a warm wet climate (the Brazilian
               shield); hydrothermally altered granite (Cornwall); clay washed
               into warm basins (Georgia)
    silica     old stable sandstone (the St Peter and Ottawa sands); quartz
    sand       beach sand below granite country
    """
    near, felsic = g.near, g.felsic
    absent = np.zeros(g.shape)
    sedimentary = g.sedimentary.astype(np.float64)
    carbonate = g.carbonate.astype(np.float64)
    orogen = g.orogen.astype(np.float64)
    shield = g.shield.astype(np.float64)
    folded = np.maximum(g.collision, 0.8 * orogen)
    carbonate_near = near(g.d_carbonate, 220.0)
    aged = "surface_crust_age_myr" in g.has
    # Wet tropics: hot all year with more rain than the air takes back.
    humid_tropics = smoothstep(18.0, 24.0, g.temp) * smoothstep(0.9, 1.6, g.aridity)
    warm_wet = smoothstep(10.0, 20.0, g.temp) * smoothstep(0.7, 1.4, g.aridity)
    # Ultramafic rock at the surface: old sea floor thrust up beside an arc
    # or along a suture, where jade's serpentinite is too.
    ophiolite = np.maximum(near(g.d_arc, 350.0) * np.maximum(orogen, 0.5 * felsic),
                           0.8 * near(g.d_collide, 220.0) * np.maximum(orogen, 0.4)) \
        if bedrock_saved else absent
    # A layered intrusion: an ancient, long-stable craton.
    layered = g.ancient * shield * g.stable \
        * (0.6 + 0.4 * np.clip(g.strategic / 0.5, 0.0, 1.0)) if bedrock_saved and aged else absent
    sulphide = g.flood * (0.5 + 0.5 * g.old) if aged else absent
    komatiite = 0.75 * g.ancient * shield if bedrock_saved and aged else absent
    laterite = ophiolite * humid_tropics * (1.0 - 0.5 * g.upland)
    # A beach is narrower than a coarse world's cell: its coast cells count.
    beach_km = max(60.0, 1.5 * g.cell_km)
    shore = near(g.d_sea, beach_km) * g.lowland

    settings["nickel"] = lambda: {
        "laterite": laterite,
        "sulphide": sulphide,
        "komatiite": komatiite,
    }
    settings["cobalt"] = lambda: {
        "copperbelt": 0.85 * g.rift * np.maximum(sedimentary, 0.6 * carbonate_near)
        if bedrock_saved else absent,
        "laterite": 0.8 * laterite,
        "sulphide": 0.7 * sulphide,
    }
    settings["platinum"] = lambda: {
        "layered": layered,
        "sulphide": 0.8 * sulphide,
        "placer": 0.75 * g.downstream(np.maximum(layered, 0.6 * ophiolite)),
    }
    settings["chromium"] = lambda: {
        "ophiolite": 0.9 * ophiolite,
        "layered": layered,
    }
    settings["manganese"] = lambda: {
        "banded": 0.85 * g.banded_iron,
        "marine": 0.7 * np.maximum(sedimentary, 0.6 * carbonate) * g.coastal * (0.5 + 0.5 * g.lowland)
        if bedrock_saved else absent,
        "laterite": 0.55 * humid_tropics * g.old * felsic * g.stable if bedrock_saved and aged else absent,
    }
    granite_collision = g.collision * felsic * (0.7 + 0.3 * np.maximum(g.old, orogen))
    settings["tungsten"] = lambda: {
        "skarn": granite_collision * carbonate_near if bedrock_saved else absent,
        "greisen": 0.8 * np.clip(g.strategic / 0.55, 0.0, 1.0) * g.old * felsic,
        "granite": 0.7 * granite_collision,
    }
    porphyry = g.arc * np.maximum(g.volcanic.astype(np.float64), 0.75 * np.maximum(orogen, felsic)) \
        * (0.6 + 0.4 * g.upland)
    settings["molybdenum"] = lambda: {
        "porphyry": 0.9 * porphyry,
        "rift_granite": 0.75 * g.rift * felsic * (0.5 + 0.5 * g.upland),
    }
    settings["titanium"] = lambda: {
        "sands": shore * (0.5 + 0.5 * g.stable) * (0.4 + 0.6 * np.maximum(felsic, g.flood))
        if bedrock_saved else absent,
        "anorthosite": 0.6 * g.ancient * shield * g.stable if bedrock_saved and aged else absent,
    }
    settings["graphite"] = lambda: {
        "flake": 0.8 * folded * np.maximum(sedimentary, 0.6 * orogen) * (0.5 + 0.5 * g.old)
        if bedrock_saved else absent,
        "vein": 0.65 * g.ancient * shield if bedrock_saved and aged else absent,
    }
    settings["helium"] = lambda: {
        "gas_field": 0.9 * np.clip(g.hydrocarbons / 0.45, 0.0, 1.0) * (0.3 + 0.7 * g.old)
        if "resource_hydrocarbons" in g.has else absent,
        "rift": 0.6 * g.rift * g.old * felsic if aged else absent,
    }
    carbonate_ore = np.maximum(carbonate, 0.6 * sedimentary) * near(g.d_collide, 900.0) \
        * smoothstep(40.0, 180.0, g.d_collide) if bedrock_saved else absent
    settings["fluorite"] = lambda: {
        "vein": 0.7 * np.maximum(g.collision, 0.6 * g.rift) * felsic,
        "carbonate": 0.75 * carbonate_ore,
        "carbonatite": 0.7 * g.rare_earths * np.maximum(g.rift, 0.3),
    }
    settings["gypsum"] = lambda: {
        "evaporite": np.clip(g.evaporites / 0.6, 0.0, 1.0),
        "sabkha": 0.7 * near(g.d_sea, max(80.0, beach_km)) * g.lowland * g.dry,
        "pan": 0.7 * g.salt_pan,
    }
    settings["kaolin"] = lambda: {
        "weathered": 0.7 * felsic * warm_wet * (1.0 - 0.5 * g.upland) if bedrock_saved else absent,
        "altered": 0.6 * g.collision * felsic * g.old if bedrock_saved and aged else absent,
        "sedimentary": 0.6 * sedimentary * g.lowland * warm_wet,
    }
    settings["silica_sand"] = lambda: {
        "sandstone": 0.6 * sedimentary * g.stable * (0.4 + 0.6 * g.old) if bedrock_saved and aged else absent,
        "coastal": 0.6 * shore * felsic * (1.0 - 0.5 * g.dry) if bedrock_saved else absent,
    }


def _fuel_settings(g: Ground) -> Dict[str, Settings]:
    """Oil and gas: the saved hydrocarbon basins on land, read further, and
    the shelf sea beside them.

    On land the saved ``resource_hydrocarbons`` field already weighs burial,
    the age window, organic source rock, a stable basin and structural traps.
    Older basins lean to gas and younger ones to oil (deeper, longer cooking
    turns oil to gas). Off the coast nothing was saved, so the shelf is read
    from what feeds a real offshore field: sediment shed from a basin on the
    nearby land, a passive margin or a rift beneath it (Campos, the North
    Sea), or the mud of a great river's delta (Niger, Mississippi). The
    grounds oil and gas share are made here; their settings when called.
    """
    L = g.land.astype(np.float64)
    near = g.near
    sedimentary = g.sedimentary.astype(np.float64)
    carbonate = g.carbonate.astype(np.float64)
    basin = np.clip(g.hydrocarbons / 0.45, 0.0, 1.0)
    oil_window = smoothstep(1300.0, 500.0, g.age)
    gas_window = smoothstep(500.0, 1300.0, g.age)
    salt = np.sqrt(np.clip(g.evaporites * g.hydrocarbons, 0.0, 1.0))
    foreland = np.maximum(sedimentary, 0.6 * carbonate) * near(g.d_collide, 700.0) \
        * smoothstep(50.0, 200.0, g.d_collide) * (0.5 + 0.5 * g.lowland)
    if not g.sedimentary.any() and not g.carbonate.any():
        foreland = np.zeros(g.shape)

    # The shelf: what lies on the land beside it, and what lies under it.
    shelf = g.shelf.astype(np.float64)
    source_rock = g.land & (g.sedimentary | g.carbonate | (g.hydrocarbons >= 0.15))
    fed = near(g.distance(source_rock), 320.0) if source_rock.any() else np.zeros(g.shape)
    passive = smoothstep(200.0, 700.0, g.d_active)
    shelf_basin = shelf * np.maximum(fed * (0.55 + 0.45 * passive), 0.8 * g.rift)
    coast_sea = (~g.land) & _dilate(g.land, 1)
    mouths = coast_sea & (g.discharge >= 2500.0)
    great = coast_sea & (g.discharge >= 8000.0)
    delta_reach = np.zeros(g.shape)
    if mouths.any():
        delta_reach = 0.75 * near(g.distance(mouths), 260.0)
    if great.any():
        delta_reach = np.maximum(delta_reach, near(g.distance(great), 380.0))
    # A delta's own low coast holds it too, not only the sea off it.
    delta_ground = delta_reach * np.maximum(shelf, 0.8 * L * g.lowland * g.coastal)

    return {
        "petroleum": lambda: {
            "basin": basin * (0.6 + 0.4 * oil_window),
            "foreland": 0.85 * foreland,
            "salt_dome": 0.9 * salt,
            "shelf": 0.62 * shelf_basin,
            "delta": 0.8 * delta_ground,
        },
        "natural_gas": lambda: {
            "deep_basin": 0.95 * basin * (0.45 + 0.55 * gas_window),
            "coal_bed": 0.7 * g.coal,
            "salt_seal": 0.85 * salt * (0.5 + 0.5 * gas_window),
            "shelf": 0.6 * shelf_basin,
            "delta": 0.75 * delta_ground,
        },
    }


def mineral_scores(fields: Mapping[str, Any], *, radius_km: float = 6100.0,
                   abundance: float = 1.0) -> Dict[str, np.ndarray]:
    """0..1 ground for every mineral: the strongest of its settings."""
    ground = Ground(fields, radius_km=radius_km, abundance=abundance)
    return {mineral: np.max(np.stack(list(made().values())), axis=0)
            for mineral, made in _settings(ground).items()}


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------

def _rng(seed: int, *parts: Any) -> np.random.Generator:
    key = ":".join(str(part) for part in (int(seed), "deposits") + parts)
    return np.random.default_rng(zlib.crc32(key.encode("utf-8")))


def _cell_uniform(seed: int, cells: np.ndarray, *parts: Any) -> np.ndarray:
    """One uniform in (0, 1) per cell, keyed by the cell itself (splitmix64).

    A draw from one stream over a list of cells moves every later draw when
    the list gains or loses a cell anywhere; this one is the cell's own.
    """
    key = ":".join(str(part) for part in (int(seed), "deposits") + parts)
    with np.errstate(over="ignore"):
        x = (np.asarray(cells, dtype=np.uint64)
             + np.uint64(zlib.crc32(key.encode("utf-8")) << 20)) * np.uint64(0x9E3779B97F4A7C15)
        x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
        x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
        x = x ^ (x >> np.uint64(31))
    return ((x >> np.uint64(11)).astype(np.float64) + 0.5) * (1.0 / 9007199254740992.0)


def _grade(quality: float) -> str:
    if quality >= 0.9:
        return "legendary"
    if quality >= 0.66:
        return "rich"
    if quality >= 0.4:
        return "workable"
    return "poor"


def _size(value: float) -> str:
    if value >= 0.86:
        return "vast"
    if value >= 0.6:
        return "large"
    if value >= 0.32:
        return "medium"
    return "small"


def place(fields: Mapping[str, Any], *, seed: int, radius_km: float = 6100.0,
          abundance: float = 1.0, minerals: Optional[Iterable[str]] = None,
          distributaries: Sequence[Sequence[int]] = (), mountain_bias: float = 0.0) -> List[Dict[str, Any]]:
    """The deposits of one world, before settlements and names.

    Pure: the same fields and seed give the same list. Each record carries its
    mineral, cell, lat/lon, score, grade, size and the setting that placed it.
    ``distributaries`` are a delta's (branch cell, arm cell) pairs.
    """
    ground = Ground(fields, radius_km=radius_km, abundance=abundance,
                    distributaries=distributaries)
    settings = _settings(ground)
    rows, cols = ground.shape
    lat_c = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon_c = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
    cell_area = (ground.grid.cell_area_km2 if hasattr(ground.grid, "cell_area_km2")
                 else np.ones(ground.shape))
    land_mkm2 = float(cell_area[ground.land].sum()) / 1e6
    xyz = ground.grid.xyz.reshape(-1, 3)
    wanted = [m for m in MINERAL_IDS if minerals is None or m in set(minerals)]
    if mountain_bias > 0:
        from .resources import orogen_enrichment
        enrichment = orogen_enrichment(mountain_bias, np.minimum(ground.d_collide, ground.d_arc),
                                       ground.orogen)
    records: List[Dict[str, Any]] = []
    for mineral in wanted:
        spec = MINERALS_BY_ID[mineral]
        parts = settings[mineral]()
        names = list(parts)
        stack = np.stack([parts[name] for name in names])
        if spec['group'] == 'metals' and spec.get('mountain', True) and mountain_bias > 0:
            # Enrich existing hosts, never create suitable geology: zero stays zero.
            stack = np.clip(stack * enrichment, 0.0, 1.0)
        score = stack.max(axis=0)
        best = float(score.max()) if score.size else 0.0
        if best < SCORE_FLOOR:
            continue
        # Oil and gas may lie under the shelf sea; everything else on land.
        domain = ground.fuel_domain if spec.get("offshore") else ground.land
        eligible = domain & (score >= max(SCORE_FLOOR, SCORE_SHARE * best))
        if not eligible.any():
            continue
        share = float(cell_area[eligible].sum()) / max(land_mkm2 * 1e6, 1.0)
        count = DENSITY[spec["rarity"]] * land_mkm2 * ground.abundance \
            * float(np.clip(share / 0.08, 0.25, 1.5))
        count = int(np.clip(round(count), 1, MAX_SITES))
        count = min(count, max(1, int(eligible.sum()) // 2))
        eligible_km2 = float(cell_area[eligible].sum())
        spacing = float(np.clip(0.55 * math.sqrt(eligible_km2 / count), 1.5 * ground.cell_km, 900.0))
        spacing = min(spacing, max(900.0, 1.5 * ground.cell_km))

        flat = np.flatnonzero(eligible.reshape(-1))
        weight = score.reshape(-1)[flat] ** 3 * (1.0 - 0.85 * ground.ice.reshape(-1)[flat]) \
            * cell_area.reshape(-1)[flat] / max(float(cell_area.max()), 1e-9)
        weight = np.maximum(weight, 1e-12)
        # Weighted sampling without replacement (Efraimidis-Spirakis keys).
        keys = np.log(_cell_uniform(seed, flat, mineral)) / weight
        order = flat[np.argsort(-keys, kind="stable")][:6000]
        chosen: List[int] = []
        chosen_xyz = np.zeros((0, 3))
        min_dot = math.cos(spacing / ground.radius_km)
        for index in order:
            v = xyz[index]
            if chosen_xyz.shape[0] and float(np.max(chosen_xyz @ v)) > min_dot:
                continue
            chosen.append(int(index))
            chosen_xyz = np.vstack([chosen_xyz, v])
            if len(chosen) >= count:
                break
        cells = np.asarray(chosen, dtype=np.int64)
        draws = np.stack([_cell_uniform(seed, cells, mineral, "quality", part)
                          for part in range(4)], axis=1).reshape(len(chosen), 4)
        mineral_rows = []
        for k, index in enumerate(chosen):
            r, c = divmod(index, cols)
            s = float(score[r, c])
            setting = names[int(np.argmax(stack[:, r, c]))]
            # Grade against the best ground this world has for the mineral:
            # a world's finest emeralds can be rich even where emerald ground
            # is marginal everywhere.
            # A world whose best ground is marginal still grades no higher
            # than rich.
            relative = math.sqrt(min(s / best, 1.0)) * (0.55 + 0.45 * min(best / 0.7, 1.0))
            quality = relative * (0.3 + 0.8 * draws[k, 0] ** 1.3)
            size_value = s * (0.45 + 0.8 * draws[k, 1])
            # Jitter inside the cell, keeping the pin on land.
            dlat = (draws[k, 2] - 0.5) * 0.8 * 180.0 / rows
            dlon = (draws[k, 3] - 0.5) * 0.8 * 360.0 / cols
            lat, lon = float(lat_c[r] + dlat), float(lon_c[c] + dlon)
            jr = int(np.clip((90.0 - lat) / 180.0 * rows, 0, rows - 1))
            jc = int(((lon + 180.0) / 360.0 * cols) % cols)
            if not domain[jr, jc]:
                lat, lon = float(lat_c[r]), float(lon_c[c])
            row = {
                "mineral": mineral, "row": int(r), "col": int(c),
                "lat": round(lat, 4), "lon": round(lon, 4),
                "score": round(s, 3), "quality": quality, "size_value": size_value,
                "setting": setting, "reason": spec["settings"][setting],
            }
            if not ground.land[r, c]:
                row["offshore"] = True
                row["depth_m"] = int(round(-float(ground.elevation[r, c])))
            mineral_rows.append(row)
        # Legendary is one per mineral at most: the best of the rich.
        mineral_rows.sort(key=lambda row: -row["quality"])
        for k, row in enumerate(mineral_rows):
            grade = _grade(row["quality"])
            if grade == "legendary" and (k > 0 or row["score"] < max(0.6, 0.85 * best)):
                grade = "rich"
            row["grade"] = grade
            row["size"] = _size(row.pop("size_value"))
            row["richness"] = round(float(min(row.pop("quality"), 1.0)), 3)
        for k, row in enumerate(mineral_rows, 1):
            row["id"] = f"{mineral}-{k:02d}"
        records.extend(mineral_rows)
    return records


# ---------------------------------------------------------------------------
# Settlements, reach and names
# ---------------------------------------------------------------------------

def _settlements(world_dir: str) -> List[Dict[str, Any]]:
    try:
        from .settlement_context import _records
        _summary, rows = _records(world_dir)
    except (OSError, ValueError, TypeError):
        return []
    out = []
    for row in rows:
        try:
            lat, lon = float(row["lat"]), float(row["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(lat) and math.isfinite(lon):
            out.append({"id": str(row.get("id")), "name": str(row.get("name") or row.get("id")),
                        "tier": str(row.get("tier") or "Settlement"), "lat": lat, "lon": lon})
    return out


def _road_mask(world_dir: str, shape: tuple) -> np.ndarray:
    mask = np.zeros(shape, dtype=bool)
    from .transport_facts import read_transport_source, transport_records
    from .feature_routes import _line_mask
    from types import SimpleNamespace
    source = read_transport_source(world_dir)
    if source is not None:
        grid = source["grid"]
        if tuple(shape) != (grid["height"], grid["width"]):
            raise ValueError("Saved transport grid differs from deposit ground")
        # Validate all records; invalid authoritative evidence cannot become
        # an apparently roadless world or fall back to an older illustrated map.
        transport_records(SimpleNamespace(**source["settlement"]), source["names"],
                          grid=SimpleNamespace(h=shape[0], w=shape[1], radius_km=grid["radius_km"]))
        for path in source["settlement"].get("roads", []):
            mask |= _line_mask(np.asarray(path), shape)
        return mask
    try:
        from .feature_routes import saved_routes
        routes = saved_routes(world_dir, shape)
    except (OSError, ValueError, TypeError, KeyError):
        return mask
    for route in routes:
        if route.get("kind") != "road":
            continue
        mask |= _line_mask(np.asarray(route.get("path")), shape)
    if mask.any():
        return mask
    # Worlds built without an atlas source keep their roads only as vector
    # lines in world_features.geojson.
    features = (_read_json(os.path.join(world_dir, "world_features.geojson")) or {}).get("features")
    rows, cols = shape
    for feature in features or []:
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        if "road" not in str(props.get("type") or "").lower():
            continue
        lines = geometry.get("coordinates") or []
        if geometry.get("type") == "LineString":
            lines = [lines]
        elif geometry.get("type") != "MultiLineString":
            continue
        for line in lines:
            try:
                points = np.asarray(line, dtype=float).reshape(-1, 2)
            except (TypeError, ValueError):
                continue
            for (lon0, lat0), (lon1, lat1) in zip(points[:-1], points[1:]):
                if abs(lon1 - lon0) > 180.0:
                    continue  # a line wrapping the seam: its ends are enough
                steps = int(max(abs(lat1 - lat0) * rows / 180.0,
                                abs(lon1 - lon0) * cols / 360.0) * 2) + 1
                t = np.linspace(0.0, 1.0, steps + 1)
                lat = lat0 + (lat1 - lat0) * t
                lon = lon0 + (lon1 - lon0) * t
                r = np.clip(((90.0 - lat) / 180.0 * rows).astype(int), 0, rows - 1)
                c = (((lon + 180.0) / 360.0 * cols).astype(int)) % cols
                mask[r, c] = True
    return mask


class _Namer:
    """Names for worked deposits: a stem in the realm's own tongue with an
    English generic ("Varkesh Tin Mines"), or the generic after the nearest
    town ("The Tin Hills of Westhaven")."""

    def __init__(self, world_dir: str, seed: int):
        self.seed = int(seed)
        self.languages: Dict[str, Any] = {}
        summary = _read_json(os.path.join(world_dir, "world_summary.json")) or {}
        names = summary.get("names") or {}
        self.realm_families = dict(names.get("languages") or {})
        self.taken = {str(v).casefold() for v in (names.get("cities") or {}).values()}
        try:
            from .tongues import specs_from_world_dir
            self.specs = specs_from_world_dir(world_dir)
        except (OSError, ValueError, TypeError, ImportError):
            self.specs = {}

    def _stem(self, family: str, key: str) -> Optional[Dict[str, Any]]:
        from .names import FAMILIES, Language, installed_tongues
        rng = np.random.default_rng(zlib.crc32(f"{self.seed}:deposit-name:{key}".encode()))
        with installed_tongues(self.specs):
            if family not in FAMILIES and family not in self.specs:
                return None
            language = self.languages.get(family)
            if language is None:
                language = self.languages[family] = Language(
                    family, zlib.crc32(f"{self.seed}:deposits:{family}".encode()))
            for _ in range(8):
                composed = language.compose(rng, "range")
                stem = str(composed.get("stem") or "").strip()
                if stem and stem.casefold() not in self.taken:
                    self.taken.add(stem.casefold())
                    return {"stem": stem, "gloss": composed.get("gloss"),
                            "say": composed.get("say"), "lang": family}
        return None

    def name(self, record: Mapping[str, Any], realm: int,
             spec: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        spec = spec or MINERALS_BY_ID[record["mineral"]]
        # Keyed by the site, not its number among the mineral's deposits,
        # which a deposit found or lost elsewhere moves.
        site = f"{record['mineral']}:{int(record['row'])}:{int(record['col'])}"
        rng = _rng(self.seed, site, "name")
        # A field under the sea is not a well or a spring.
        generics = (spec.get("offshore_generics") or spec["generics"]) if record.get("offshore") \
            else spec["generics"]
        generic = generics[int(rng.integers(len(generics)))]
        if spec.get("authored_name"):
            generic = re.sub(re.escape(spec["original_name"]), lambda _: spec["name"], generic, flags=re.I)
        town = (record.get("nearest_settlement") or {}).get("name")
        family = self.realm_families.get(f"C{int(realm) + 1}") if realm >= 0 else None
        use_tongue = family is not None and (not town or rng.random() < 0.6)
        if use_tongue:
            try:
                stem = self._stem(str(family), site)
            except (KeyError, ValueError, TypeError, ImportError):
                stem = None
            if stem:
                return {"name": f"{stem['stem']} {generic}", "name_meaning": stem.get("gloss"),
                        "name_say": stem.get("say"), "name_language": stem.get("lang")}
        if town:
            return {"name": f"The {generic} of {town}"}
        return {"name": f"The {generic}"}


# ---------------------------------------------------------------------------
# The world's deposits, cached
# ---------------------------------------------------------------------------

def _read_json(path: str) -> Any:
    try:
        return load_json(path)
    except (OSError, ValueError):
        return None


def fingerprint(world_dir: str) -> str:
    """A key that changes whenever a file the deposits read changes.

    Of the author's saved edits only the described regions and the deposit
    edits (``deposit_edits.json``) change deposits, so a renamed story pin
    or a new nudge (until it is rebuilt into the saved fields) leaves the
    deposits cached.

    The files count by their contents (world/kept_answers.py), not by their
    stamps: a world copied, restored from a backup or imported placed every
    deposit again on its first open, 10 s of one core on a Full world.
    """
    import json
    from .kept_answers import files_stamp
    from .override import get_world_overrides
    parts: List[str] = [f"schema={SCHEMA_VERSION}", f"rules={RULES_VERSION}"]
    for name in FINGERPRINT_FILES:
        if name == "world_summary.json":
            parts.append(f"{name}:{_summary_key(world_dir)}")
    parts.append("files:" + files_stamp(world_dir, inputs=tuple(
        name for name in FINGERPRINT_FILES if name != "world_summary.json")))
    regions = get_world_overrides(world_dir).get("region_briefs") or []
    parts.append("region_briefs:" + hashlib.sha256(
        json.dumps(regions, sort_keys=True).encode("utf-8")).hexdigest())
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


#: The parts of a world summary no deposit reads: its lore (rewritten by
#: every lore save and by the markets a build reckons from these deposits),
#: the records of how the world was built, drawn and lettered, and the
#: pictures of its realms and cities.
SUMMARY_UNREAD = frozenset({"lore", "lore_presentation", "build_timings", "atlas_render",
                            "style_render", "acceleration", "arms", "flags", "city_plans",
                            "city_maps_deferred", "data_sheets", "atlas_plates", "lake_display"})
#: The summary's key by path: (file stamp, digest of what deposits read).
_SUMMARY_KEYS: Dict[str, tuple] = {}


def _summary_key(world_dir: str) -> str:
    """The world summary as the deposits read it: its content less
    :data:`SUMMARY_UNREAD`, so a save that rewrote only its lore keeps
    them. Kept by the file's stamp."""
    from .freshness import stat_stamp
    from .manifest import pending_document, read_shared_json
    path = os.path.realpath(os.path.join(world_dir, "world_summary.json"))
    pending = pending_document(path)
    if pending is not None:
        return _summary_digest(pending)
    stamp = stat_stamp(path)
    held = _SUMMARY_KEYS.get(path)
    if held is not None and held[0] == stamp:
        return held[1]
    if stamp[0] in ("missing", "unreadable"):
        return str(stamp)
    summary = read_shared_json(path, None)
    if not isinstance(summary, dict):
        return str(stamp)
    key = _summary_digest(summary)
    with _LOCK:
        _SUMMARY_KEYS.pop(path, None)
        _SUMMARY_KEYS[path] = (stamp, key)
        while len(_SUMMARY_KEYS) > 8:
            _SUMMARY_KEYS.pop(next(iter(_SUMMARY_KEYS)))
    return key


def _summary_digest(summary: dict) -> str:
    import json
    text = json.dumps({key: value for key, value in summary.items() if key not in SUMMARY_UNREAD},
                      sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _shore_realm(realm: np.ndarray, land: np.ndarray, r: int, c: int, steps: int) -> int:
    """The realm of the nearest held land within ``steps`` cells of a sea
    cell, or -1."""
    rows, cols = realm.shape
    r0, r1 = max(0, r - steps), min(rows, r + steps + 1)
    cs = np.arange(c - steps, c + steps + 1) % cols
    window = realm[r0:r1][:, cs]
    held = land[r0:r1][:, cs] & (window >= 0)
    if not held.any():
        return -1
    rr, cc = np.nonzero(held)
    d2 = (rr + r0 - r) ** 2 + (cc - steps) ** 2
    k = int(np.argmin(d2))
    return int(window[rr[k], cc[k]])


def _authored_deposits(world_dir, fields, seed, radius_km):
    from .region_briefs import normalise_region, read_description, region_mask
    from .sphere import Grid

    # The saved Sculpt operations are authoritative; a disabled or removed
    # region immediately stops requesting sites, including on a cache refresh.
    from .override import get_world_overrides
    overrides = get_world_overrides(world_dir)
    regions = overrides.get('region_briefs') or []
    if not regions:
        return [], []
    land = np.asarray(fields['land'], dtype=bool)
    h, w = land.shape
    grid = Grid(w, h, radius_km)
    records, outcomes = [], []
    groups = {'metals': ('iron', 'copper', 'tin', 'silver', 'gold'),
              'gems': ('amethyst', 'emerald', 'ruby', 'sapphire'),
              'minerals': ('iron', 'copper', 'tin', 'silver', 'amethyst', 'salt')}
    for index, raw in enumerate(regions):
        region = normalise_region(raw, index)
        if not region or not region['enabled']:
            continue
        reading = read_description(region['text'])
        explicit = reading['minerals']
        wanted = list(dict.fromkeys(explicit + [m for group in reading['mineral_groups'] for m in groups[group]]))
        if not wanted:
            continue
        lat, lon = region['lat'], ((region['lon'] + 180) % 360) - 180
        if not -90 <= lat <= 90:
            outcomes.extend({'region': region['id'], 'mineral': m, 'status': 'unplaced',
                             'note': 'The requested latitude is outside the world.'} for m in wanted)
            continue
        r = int(np.clip((90 - lat) / 180 * h, 0, h - 1))
        c = int((lon + 180) / 360 * w) % w
        mask = region_mask(grid, region) & land
        cells = np.flatnonzero(mask)
        for mineral in wanted:
            # A specific mineral pins the centre. Rich-country requests spread
            # sites within its drawn land, rather than piling every pin together.
            rr, cc, y, x = r, c, lat, lon
            if mineral not in explicit and cells.size:
                cell = int(_rng(seed, region['id'], mineral, 'authored').choice(cells))
                rr, cc = divmod(cell, w)
                y, x = 90 - (rr + .5) * 180 / h, -180 + (cc + .5) * 360 / w
            if not land[rr, cc] or (region['shape'] == 'polygon' and not mask[rr, cc]):
                outcomes.append({'region': region['id'], 'mineral': mineral, 'status': 'unplaced',
                                 'note': 'The requested position is water or outside the drawn land; move the region or raise its ground.'})
                continue
            spec = MINERALS_BY_ID[mineral]
            name = region['name'] or 'Authored deposit'
            token = hashlib.sha256(f"{region['id']}:{mineral}".encode()).hexdigest()[:16]
            rich = bool(reading['mineral_groups']) or reading['mineral_rich']
            records.append({'id': f'authored-{token}', 'mineral': mineral, 'row': rr, 'col': cc,
                            'lat': round(y, 6), 'lon': round(x, 6), 'origin': 'authored',
                            'authored_region': region['id'], 'name': f"{name} · {spec['name']}",
                            'setting': 'authored', 'reason': 'placed by the author from a described region, rather than inferred from geology',
                            'score': 1.0, 'richness': .8 if rich else .5,
                            'grade': 'rich' if rich else 'workable', 'size': 'medium'})
            outcomes.append({'region': region['id'], 'mineral': mineral, 'status': 'placed'})
    return records, outcomes


def placement_inputs(members, cfg, routing):
    """What :func:`_placed` is asked for a world whose archive holds ``members``."""
    from .manifest import _MadeWhenRead
    arrays = _MadeWhenRead(members)
    return ({name: arrays[name] for name in FIELDS if name in members},
            dict(seed=int(cfg.seed), radius_km=float(cfg.radius_km),
                 abundance=float(cfg.resource_abundance or 1.0),
                 distributaries=[(row["cell"], row["arm"])
                                 for row in (routing or {}).get("distributary_splits") or []],
                 mountain_bias=float(cfg.resource_mountain_bias or 0.0)))


def warm_placement(fields, settings):
    """Prime the in-process placement memo without reading last turn's files."""
    _placed(fields, **settings)


def build(world_dir: str) -> Dict[str, Any]:
    """Place, reach and name every deposit of a saved world (uncached)."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved data to read deposits from.")
    config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
    seed = int(config.get("seed", 0) or 0)
    radius_km = float(config.get("radius_km", 6100.0) or 6100.0)
    abundance = float(config.get("resource_abundance", 1.0) or 1.0)
    with np.load(path, allow_pickle=False) as data:
        if "land" not in data.files or "elevation" not in data.files:
            raise ValueError("This world's saved data has no land or elevation.")
        fields = {name: data[name] for name in FIELDS if name in data.files}
    graph = _read_json(os.path.join(world_dir, "hydrology_graph.json")) or {}
    splits = (graph.get("lake_routing") or {}).get("distributary_splits") or []
    records = _placed(fields, seed=seed, radius_km=radius_km, abundance=abundance,
                      distributaries=[(row["cell"], row["arm"]) for row in splits],
                      mountain_bias=float(config.get('resource_mountain_bias', 0.0) or 0.0))
    authored, requests = _authored_deposits(world_dir, fields, seed, radius_km)
    records.extend(authored)
    shape = fields["land"].shape
    rows, cols = shape
    # The author's own edits (world/deposit_edits.py), laid over the placed
    # deposits; none on a world whose author made none. A file that cannot
    # be read is passed over and said (``edits_unreadable``), so no reader
    # of the deposits fails on it; only a save refuses it.
    from . import deposit_edits
    edits, unreadable = deposit_edits.read_or_note(world_dir)
    if unreadable:
        import logging
        logging.getLogger(__name__).warning("%s: %s (%s)", world_dir, deposit_edits.UNREADABLE_NOTE, unreadable)
    kinds = {row["id"]: row for row in (edits or {}).get("kinds") or []}
    kind_names = (edits or {}).get("kind_names") or {}
    unmatched: List[Dict[str, Any]] = []
    changed: List[Dict[str, Any]] = []
    if edits:
        records, unmatched, changed = deposit_edits.merge(records, edits, fields, radius_km)
    settlements = _settlements(world_dir)
    roads = _road_mask(world_dir, shape)
    road_distance = distance_km(roads, radius_km) if roads.any() else None
    realm = np.asarray(fields.get("realm", np.full(shape, -1)), dtype=np.int32)
    has_realms = "realm" in fields and bool((realm >= 0).any())
    elevation = np.asarray(fields["elevation"], dtype=float)
    land = np.asarray(fields["land"], dtype=bool)
    ice = np.asarray(fields.get("ice_fraction", np.zeros(shape)), dtype=float)
    namer = _Namer(world_dir, seed)
    s_lat = np.array([s["lat"] for s in settlements], dtype=float)
    s_lon = np.array([s["lon"] for s in settlements], dtype=float)
    cell_km = math.pi * radius_km / rows

    def reach(record: Dict[str, Any]) -> None:
        r, c = record["row"], record["col"]
        nearest = None
        distance = math.inf
        if settlements:
            d = great_circle_km(record["lat"], record["lon"], s_lat, s_lon, radius_km)
            k = int(np.argmin(d))
            distance = float(d[k])
            nearest = {"id": settlements[k]["id"], "name": settlements[k]["name"],
                       "tier": settlements[k]["tier"], "distance_km": round(distance, 1)}
        record["nearest_settlement"] = nearest
        road_km = float(road_distance[r, c]) if road_distance is not None else math.inf
        record["road_distance_km"] = round(road_km, 1) if math.isfinite(road_km) else None
        realm_id = int(realm[r, c])
        if record.get("offshore"):
            # A field under the sea belongs to the realm whose shore it is off.
            realm_id = _shore_realm(realm, land, r, c, max(2, int(math.ceil(200.0 / cell_km))))
        record["realm"] = realm_id if realm_id >= 0 else None
        reach_km = SETTLEMENT_REACH_KM.get(nearest["tier"], 110.0) if nearest else 0.0
        reach_km = max(reach_km, 1.2 * cell_km)
        in_reach = distance <= reach_km or (road_km <= max(ROAD_REACH_KM, 0.75 * cell_km)
                                            and distance <= 2.5 * reach_km)
        settled = (realm_id >= 0) if has_realms else True
        livable = elevation[r, c] < 4800.0 and ice[r, c] < 0.6
        worked = bool(in_reach and settled and livable)
        record["worked"] = worked
        record["status"] = "worked" if worked else "undiscovered"

    for record in records:
        author = record.pop("_author", None)
        original = record.pop("_original", None)
        if original:
            # Reached and named first where the rock placed it, so every
            # other deposit keeps the name it has without the edit.
            edited = {key: record.get(key) for key in original}
            record.update(original)
        reach(record)
        spec = spec_of(record["mineral"], kinds, kind_names)
        record["mineral_name"] = spec["name"]
        record["group"] = spec["group"]
        if record.get('origin') == 'authored':
            pass  # The author's name survives reach/status changes and rebuilds.
        elif record["worked"] and record.get("origin") != "author":
            record.update(namer.name(record, -1 if record["realm"] is None else record["realm"], spec))
        else:
            record["name"] = None
        if original:
            for key, value in edited.items():
                if value is None:
                    record.pop(key, None)
                else:
                    record[key] = value
            if any(record.get(key) != original.get(key) for key in ("row", "col")):
                reach(record)
            spec = spec_of(record["mineral"], kinds, kind_names)
            record["mineral_name"] = spec["name"]
            record["group"] = spec["group"]
        if author is not None:
            deposit_edits.choose(record, author, spec, lambda row: namer.name(
                row, -1 if row["realm"] is None else row["realm"], spec))
        kind_name = spec["name"] if spec.get("authored_name") else spec["name"].lower()
        record["label"] = record["name"] or (f"Unworked {kind_name}" if record["status"] == "known"
                                             else f"Undiscovered {kind_name}")
    order = {mineral: index for index, mineral in enumerate(MINERAL_IDS + tuple(kinds))}
    records.sort(key=lambda row: (order.get(row["mineral"], len(order)), row["id"]))
    removed = [row for row in records if row.get("removed")]
    records = [row for row in records if not row.get("removed")]
    counts = {}
    for record in records:
        entry = counts.setdefault(record["mineral"], {"total": 0, "worked": 0})
        entry["total"] += 1
        entry["worked"] += int(record["worked"])
    out = {
        "schema_version": SCHEMA_VERSION,
        "rules_version": RULES_VERSION,
        "seed": seed,
        "shape": [rows, cols],
        "minerals": catalogue(counts, kinds, kind_names),
        "groups": [{"id": key, "label": label} for key, label in GROUPS],
        "deposits": records,
        "authored_requests": requests,
    }
    if edits:
        # What the author's edits did: the deposits they removed (listed to
        # restore them), and the edits whose deposit a rebuild took away.
        out.update(edits_revision=edits["revision"], kinds=list(kinds.values()),
                   removed=removed, unmatched=unmatched, mineral_changed=changed)
    if unreadable:
        out["edits_unreadable"] = unreadable
    return out


#: Colours for the author's own kinds, by their pin shape.
SHAPE_COLOURS = {"round": "#a0745a", "cut": "#8e5fb5", "triangle": "#7a8f5c", "drop": "#4f5a63",
                 "square": "#b0873c", "star": "#c0566f"}


def spec_of(mineral: str, kinds: Optional[Mapping[str, Mapping[str, Any]]] = None,
            kind_names: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """A mineral's row of :data:`MINERALS`, or the row an author's own kind
    (world/deposit_edits.py) reads as."""
    spec = MINERALS_BY_ID.get(mineral)
    if spec is None:
        kind = (kinds or {})[mineral]
        spec = {"id": kind["id"], "name": kind["name"], "group": kind["group"], "rarity": "author",
                "colour": SHAPE_COLOURS.get(kind["shape"], "#999999"), "shape": kind["shape"],
                "note": "A kind of the author's own.", "custom": True,
                "generics": ("Workings", "Diggings", "Mines"), **({"good": kind["good"]} if kind.get("good") else {})}
    name = (kind_names or {}).get(mineral)
    return {**spec, "original_name": spec["name"], "name": name, "authored_name": True} if name else spec


def catalogue(counts: Optional[Mapping[str, Mapping[str, int]]] = None,
              kinds: Optional[Mapping[str, Mapping[str, Any]]] = None,
              kind_names: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
    """The mineral key: id, name, group, colour, note and, given counts, how
    many sites the world has and how many are worked; the author's own kinds
    (with their ``shape``) after the rest."""
    rows = []
    for kind_id in kinds or {}:
        spec = spec_of(kind_id, kinds)
        row = {key: spec[key] for key in ("id", "name", "group", "rarity", "colour", "note", "shape")}
        row["group_label"] = GROUP_LABELS[spec["group"]]
        row["custom"] = True
        if counts is not None:
            entry = counts.get(kind_id) or {}
            row["total"] = int(entry.get("total", 0))
            row["worked"] = int(entry.get("worked", 0))
        rows.append(row)
    custom, rows = rows, []
    for spec in MINERALS:
        row = {key: spec[key] for key in ("id", "name", "group", "rarity", "colour", "note")}
        row["group_label"] = GROUP_LABELS[spec["group"]]
        if spec.get("offshore"):
            row["offshore"] = True
        if counts is not None:
            entry = counts.get(spec["id"]) or {}
            row["total"] = int(entry.get("total", 0))
            row["worked"] = int(entry.get("worked", 0))
        rows.append(row)
    for row in rows + custom:
        name = (kind_names or {}).get(row["id"])
        if name:
            row.update(name=name, authored_name=True)
    return rows + custom


_LOCK = threading.Lock()
_MEMORY: Dict[str, tuple] = {}
_BUILDING: Dict[str, threading.Lock] = {}
#: :func:`place`'s records by the digest of everything it read (``_placed``).
_PLACED: Dict[str, List[Dict[str, Any]]] = {}


def _placed(fields: Mapping[str, Any], **settings: Any) -> List[Dict[str, Any]]:
    """:func:`place`, remembered for the same fields and settings.

    A rename or a lore save rebuilds a world's deposits two or three times,
    because the names and roads they are labelled with are rewritten between
    the builds; the ground they are placed on is not, and placing them is
    most of a build. The key is every array and setting ``place`` reads, by
    content, so a changed field places them again. Each caller gets its own
    copy of the records (their values are numbers and words, so a copy of
    each row is enough), which :func:`build` then labels.
    """
    import json
    digest = hashlib.sha256(json.dumps(settings, sort_keys=True).encode("utf-8"))
    for name in sorted(fields):
        value = np.ascontiguousarray(fields[name])
        digest.update(f"|{name}:{value.dtype.str}:{value.shape}|".encode("utf-8"))
        digest.update(value.tobytes())
    key = digest.hexdigest()
    with _LOCK:
        held = _PLACED.get(key)
    if held is None:
        held = place(fields, **settings)
        with _LOCK:
            _PLACED[key] = held
            if len(_PLACED) > 4:
                _PLACED.pop(next(iter(_PLACED)))
    return [dict(row) for row in held]


def world_deposits(world_dir: str, *, write_cache: bool = True) -> Dict[str, Any]:
    """Every deposit of a saved world, computed once per data fingerprint.

    Kept in memory and in ``<world>/.deposits-cache/deposits.json``; a changed
    world_data.npz, config, summary, roads or tongues rebuilds it. Raises
    FileNotFoundError for a world with no saved data.
    """
    world_dir = os.path.abspath(world_dir)
    with _LOCK:
        building = _BUILDING.setdefault(world_dir, threading.Lock())
    # One placement per world at a time: the layer and the cell inspector
    # often ask together on first open, and the second should wait for the
    # first rather than place everything again beside it.
    with building:
        return _world_deposits(world_dir, write_cache)


def _world_deposits(world_dir: str, write_cache: bool) -> Dict[str, Any]:
    key = fingerprint(world_dir)
    with _LOCK:
        held = _MEMORY.get(world_dir)
        if held and held[0] == key:
            return held[1]
    cache_path = os.path.join(world_dir, CACHE_DIR, CACHE_FILE)
    cached = _read_json(cache_path)
    if isinstance(cached, dict) and cached.get("fingerprint") == key \
            and cached.get("schema_version") == SCHEMA_VERSION:
        result = cached
    else:
        result = build(world_dir)
        result["fingerprint"] = key
        if write_cache:
            try:
                from .manifest import atomic_write_json
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                atomic_write_json(cache_path, result, compact=True)
            except OSError:
                pass  # a read-only world still answers, it just recomputes
    with _LOCK:
        _MEMORY[world_dir] = (key, result)
        if len(_MEMORY) > 8:
            _MEMORY.pop(next(iter(_MEMORY)))
    return result


def keep(world_dir: str) -> bool:
    """Write the deposits this process holds for the world as it now stands
    beside it, for the next session's first reader; nothing is placed here.
    A build calls it last, from the deposits its markets were reckoned
    from. Returns whether it wrote."""
    world_dir = os.path.abspath(world_dir)
    key = fingerprint(world_dir)
    with _LOCK:
        held = _MEMORY.get(world_dir)
    if not held or held[0] != key:
        return False
    cache_path = os.path.join(world_dir, CACHE_DIR, CACHE_FILE)
    cached = _read_json(cache_path)
    if isinstance(cached, dict) and cached.get("fingerprint") == key:
        return False
    from .manifest import atomic_write_json
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    atomic_write_json(cache_path, held[1], compact=True)
    return True


def _matches(record: Mapping[str, Any], text: str) -> bool:
    """Each word of ``text`` begins a word of the deposit ("tin" finds tin and
    Tinworks, not the "continental" in a reason)."""
    import re
    haystack = " ".join(str(record.get(key) or "") for key in (
        "label", "mineral", "mineral_name", "reason", "grade", "status", "setting"))
    if record.get('setting') == 'alluvial':
        haystack += ' placer'
    haystack += " " + str((record.get("nearest_settlement") or {}).get("name") or "")
    words = [word for word in re.split(r"[\W_]+", haystack.casefold()) if word]
    return all(any(word.startswith(part) for word in words)
               for part in text.casefold().split())


def select(result: Mapping[str, Any], *, minerals: Optional[Sequence[str]] = None,
           groups: Optional[Sequence[str]] = None, status: Optional[str] = None,
           query: Optional[str] = None) -> List[Dict[str, Any]]:
    """Filter a world's deposits by mineral ids, group ids, status
    ("worked" / "undiscovered") and free text."""
    wanted = set(minerals or ())
    known = MINERAL_IDS + tuple(row["id"] for row in result.get("kinds") or [])
    unknown = wanted - set(known)
    if unknown:
        raise ValueError("mineral must be one of " + ", ".join(known))
    group_set = set(groups or ())
    if group_set - set(GROUP_LABELS):
        raise ValueError("group must be one of " + ", ".join(GROUP_LABELS))
    if status and status not in ("worked", "undiscovered", "known"):
        raise ValueError("status must be worked, undiscovered or known")
    out = []
    for record in result.get("deposits") or []:
        if wanted and record["mineral"] not in wanted:
            continue
        if group_set and record["group"] not in group_set:
            continue
        if status and record["status"] != status:
            continue
        if query and not _matches(record, query):
            continue
        out.append(record)
    return out


def deposits(world_dir: str, **filters: Any) -> List[Dict[str, Any]]:
    """The world's deposits, filtered as :func:`select` does.

    The API the goods model reads: every record has ``id``, ``mineral`` (one of
    :data:`MINERAL_IDS`), ``group``, ``lat``/``lon``, ``row``/``col``, ``grade``
    (poor / workable / rich / legendary), ``size`` (small / medium / large /
    vast), ``richness`` 0..1, ``worked`` and ``status``, ``nearest_settlement``
    ({id, name, tier, distance_km} or None), ``realm``, ``name`` (worked sites)
    and ``reason``.
    """
    return select(world_deposits(world_dir), **filters)


def deposits_near(world_dir: str, lat: float, lon: float,
                  radius_km: Optional[float] = None, limit: int = 6) -> List[Dict[str, Any]]:
    """The deposits within ``radius_km`` of a point, nearest first, each with
    its ``distance_km``. Without a radius, the reach is a cell and a half of
    the world's own grid (at least 150 km): "in or beside this cell"."""
    result = world_deposits(world_dir)
    records = result.get("deposits") or []
    if not records:
        return []
    config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
    radius = float(config.get("radius_km", 6100.0) or 6100.0)
    if radius_km is None:
        rows = int((result.get("shape") or [180])[0] or 180)
        radius_km = max(150.0, 1.6 * math.pi * radius / rows)
    lats = np.array([r["lat"] for r in records], dtype=float)
    lons = np.array([r["lon"] for r in records], dtype=float)
    d = great_circle_km(float(lat), float(lon), lats, lons, radius)
    order = np.argsort(d, kind="stable")
    out = []
    for k in order[:max(int(limit), 0) * 4]:
        if d[k] > radius_km:
            break
        out.append({**records[int(k)], "distance_km": round(float(d[k]), 1)})
        if len(out) >= limit:
            break
    return out


def deposits_by_settlement(world_dir: str, *, worked_only: bool = True
                           ) -> Dict[str, List[Dict[str, Any]]]:
    """Worked deposits grouped by the id of the settlement nearest them
    (the ids ``settlement_context`` and the markets use: C1, s3, t12 ...)."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for record in world_deposits(world_dir).get("deposits") or []:
        if worked_only and not record.get("worked"):
            continue
        nearest = record.get("nearest_settlement") or {}
        if nearest.get("id"):
            out.setdefault(str(nearest["id"]), []).append(record)
    return out


def route_payload(world_dir: str, *, minerals: Optional[Sequence[str]] = None,
                  groups: Optional[Sequence[str]] = None, status: Optional[str] = None,
                  query: Optional[str] = None) -> Dict[str, Any]:
    """What ``GET /api/worlds/<id>/deposits`` answers."""
    result = world_deposits(world_dir)
    chosen = select(result, minerals=minerals, groups=groups, status=status, query=query)
    return {
        "schema_version": SCHEMA_VERSION,
        "fingerprint": result.get("fingerprint"),
        "minerals": result.get("minerals") or catalogue(),
        "groups": result.get("groups") or [{"id": k, "label": v} for k, v in GROUPS],
        "total": len(result.get("deposits") or []),
        "count": len(chosen),
        "note": "Placed from this world's own rock, plates, rivers and climate; "
                "author-placed sites are marked separately. Worked sites lie within reach of a town or road.",
        "authored_requests": result.get('authored_requests') or [],
        "deposits": chosen,
        # What the editor needs (world/deposit_edits.py): the revision the
        # edits are at, the author's kinds, the deposits they removed and the
        # edits a rebuild left without a deposit.
        "edits": {
            "revision": int(result.get("edits_revision") or 0),
            "kinds": result.get("kinds") or [],
            "removed": result.get("removed") or [],
            "unmatched": result.get("unmatched") or [],
            # The edits that kept to their place, where the rebuilt rock
            # now holds another mineral.
            "mineral_changed": result.get("mineral_changed") or [],
            # Why the edits were passed over, when their file cannot be read.
            **({"unreadable": result["edits_unreadable"]} if result.get("edits_unreadable") else {}),
            "grades": list(GRADES), "sizes": list(SIZES),
            "shapes": list(_edit_shapes()),
            "market_goods": _market_goods(world_dir),
            # The author's own market goods, and what their form offers:
            # the markets' groups and the species a good may come from.
            "goods": _own_goods(world_dir),
            "market_groups": _market_groups(),
            "species": _species_options(world_dir),
        },
    }


def _edit_shapes() -> Sequence[str]:
    from .deposit_edits import SHAPES
    return SHAPES


def _own_goods(world_dir: str) -> List[Dict[str, Any]]:
    from .deposit_edits import own_goods
    return [dict(row) for row in own_goods(world_dir)]


def _market_goods(world_dir: str) -> List[Dict[str, str]]:
    """The goods a kind of the author's own may sell as (world/markets.py),
    the author's own last."""
    from .markets import LISTED_GOODS
    return [{"id": good, "label": row[0], "category": row[1]} for good, row in LISTED_GOODS.items()] + [
        {"id": row["id"], "label": row["name"], "category": row["group"], "own": True}
        for row in _own_goods(world_dir)]


def _market_groups() -> List[Dict[str, str]]:
    from .markets import CATEGORIES
    return [{"id": key, "label": label} for key, label in CATEGORIES]


def _species_options(world_dir: str) -> List[Dict[str, Any]]:
    from .author_species import configuration
    from .species_ranges import MAP_SPECIES, is_sea_species

    authored, _mode = configuration(world_dir)
    return [{"id": row["id"], "name": row["name"], "group": row["group"], "sea": bool(is_sea_species(row))}
            for row in (*MAP_SPECIES, *({**row, "group": "author_species"} for row in authored))]


def geojson_features(world_dir: str) -> List[Dict[str, Any]]:
    """The deposits as GeoJSON points (type "Deposit"), for the map-features
    exports; empty when the world cannot be read."""
    try:
        records = world_deposits(world_dir).get("deposits") or []
    except (OSError, ValueError, KeyError, TypeError):
        return []
    features = []
    for record in records:
        town = record.get("nearest_settlement") or {}
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [record["lon"], record["lat"]]},
            "properties": {
                "type": "Deposit",
                "id": record["id"],
                "name": record["label"],
                "mineral": record["mineral"],
                "group": record["group"],
                "grade": record["grade"],
                "size": record["size"],
                "status": record["status"],
                "reason": record["reason"],
                "origin": record.get('origin', 'geological'),
                **({"edited": True} if record.get("edited") else {}),
                # Hidden from the players: a game master's export says so.
                **({"secret": True} if record.get("secret") else {}),
                **({"notes": record["notes"]} if record.get("notes") else {}),
                "nearest_settlement": town.get("name"),
                "nearest_settlement_km": town.get("distance_km"),
                **({"offshore": True, "depth_m": record.get("depth_m")}
                   if record.get("offshore") else {}),
            },
        })
    return features
