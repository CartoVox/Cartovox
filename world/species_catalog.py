"""Additional broad habitat envelopes for the Species & varieties browser.

These are worldbuilding analogues, not occurrence records, agricultural
advice or medical claims. Marine animals describe feeding water, not breeding
colonies, spawning rivers or migrations. Host availability is not simulated
for pests. Keep existing species IDs and defaults in species_ranges intact.
"""


def _land(key, name, group, temperature, rain, note, uses=("wildlife",), **extra):
    return dict(id=key, name=name, group=group, temp_annual=temperature,
                precip=rain, note=note, uses=uses, **extra)


def _sea(key, name, temperature, depth, note, uses=("fish",), **extra):
    return dict(id=key, name=name, group="sea", sst=temperature, depth=depth,
                note=note, uses=uses, **extra)


ADDITIONAL_SPECIES = (
    _land("berries", "Berries", "wild_plants", (-8, 20), (350, 2200),
          "Broad temperate and boreal berry habitat; individual species differ.", ("fruit",)),
    _land("poppy", "Poppies", "crops", (5, 24), (250, 1200),
          "Sunny, drained ground for cultivated poppy analogues; cultivation and use are authored.",
          ("seed", "oil", "intoxicants"), drainage=True),
    _land("rabbit", "Rabbits", "wild_animals", (-5, 24), (200, 1800),
          "Open scrub and woodland edges; predators and burrowing soils are not modelled.", ("game",), canopy=(None, 0.65)),
    _land("elk", "Elk", "wild_animals", (-8, 16), (300, 2000),
          "Cool forest edges and upland meadows.", ("game",), canopy=(0.15, 0.85)),
    _land("caribou", "Wild caribou", "wild_animals", (-18, 4), (100, 1200),
          "Wild tundra and boreal herds, separate from herded reindeer; routes are not simulated.", ("game",), canopy=(None, 0.55)),
    _land("monkey", "Monkeys", "wild_animals", (17, 32), (700, 4500),
          "Warm woodland and forest habitat for a broad monkey analogue.", canopy=(0.35, None)),
    _land("great_ape", "Great apes", "wild_animals", (21, 30), (1400, 4500),
          "Frost-free humid forest for a tropical great-ape analogue.", canopy=(0.65, None)),
    _land("ostrich", "Ostriches", "wild_animals", (15, 32), (100, 800),
          "Warm open savanna and dry plains.", ("eggs", "feathers"), canopy=(None, 0.25)),
    _sea("squid", "Squid", (2, 28), (20, 1500), "Broad ocean feeding habitat; squid species span many depths.", ("fish", "ink")),
    _sea("cephalopod", "Cephalopods", (0, 29), (0, 2000), "Broad squid and octopus analogue; bottom depth is a habitat proxy.", ("fish", "ink")),
    _sea("mollusk", "Mollusks", (-1, 29), (0, 250), "Shelf shellfish habitat; substrate and water chemistry are not saved.", ("shellfish", "shell")),
    _sea("crab", "Crabs", (0, 27), (0, 500), "Shelf and coastal crab habitat.", ("shellfish",)),
    _sea("salmon", "Salmon", (-1, 15), (0, 600), "Marine feeding grounds only; freshwater spawning runs are not simulated.", productivity=(0.2, None)),
    _sea("seal", "Seals", (-2, 16), (0, 800), "Cool feeding water near the shelf; haul-outs and rookeries are not modelled.", ("marine fauna",)),
    _sea("shark", "Sharks", (8, 30), (0, 2500), "Broad temperate and tropical shark feeding habitat.", ("marine fauna",)),
    _sea("porpoise", "Porpoises", (-1, 20), (0, 600), "Cool productive coastal feeding water.", ("marine fauna",), productivity=(0.15, None)),
    _sea("ray", "Rays", (10, 30), (0, 500), "Temperate and warm shelf feeding habitat.", ("marine fauna",)),
    _sea("eel", "Eels", (8, 29), (0, 700), "Marine eel habitat; freshwater phases and spawning migrations are not simulated."),
    _sea("warm_water_fish", "Warm-water fish", (19, 32), (0, 700), "Warm shelf and upper-ocean fishing potential.", ice_max=0.0),
    _sea("penguin", "Penguins", (-2, 14), (0, 700), "Cold productive feeding seas; nesting islands are not inferred.", ("marine fauna",), productivity=(0.2, None)),
    _land("rat", "Rats", "pests", (-5, 30), (150, 4000), "Broad climate envelope; settlement hosts and infestations are not simulated."),
    _land("mosquito", "Mosquitoes", "pests", (8, 32), (500, 5000), "Warm wet habitat; breeding pools and disease transmission are not simulated.", water="likes"),
    _land("flea", "Fleas", "pests", (5, 30), (250, 3000), "Climate envelope only; animal hosts are not simulated."),
    _land("tick", "Ticks", "pests", (2, 28), (450, 3500), "Humid grass and woodland envelope; hosts and disease are not simulated."),
    _land("leech", "Leeches", "pests", (5, 30), (700, 5000), "Wetland and freshwater habitat; not a census of aquatic leeches.", water="needs"),
    _land("wasp", "Wasps", "pests", (2, 31), (200, 3500), "Broad warm-season habitat; nests and prey are not simulated."),
    _land("aloe", "Aloe", "medicinal", (16, 32), (100, 700), "Warm drained drylands; traditional-use analogue.", ("simples",), drainage=True),
    _land("witch_hazel", "Witch hazel", "medicinal", (5, 18), (650, 2200), "Temperate moist woodland; traditional-use analogue.", ("simples",), canopy=(0.3, None)),
    _land("chamomile", "Chamomile", "medicinal", (5, 22), (300, 1400), "Sunny temperate fields; traditional-use analogue.", ("simples",)),
    _land("ginger", "Ginger", "medicinal", (20, 30), (1200, 4000), "Warm humid cultivated ground; traditional-use analogue.", ("spice", "simples")),
    _land("lavender", "Lavender", "medicinal", (9, 24), (250, 1000), "Sunny dry slopes with free drainage; traditional-use analogue.", ("scent", "simples"), drainage=True),
    _land("marshmallow", "Marshmallow root", "medicinal", (5, 23), (500, 2000), "Damp temperate riversides; traditional-use analogue.", ("simples",), water="likes"),
    _land("garlic", "Garlic", "medicinal", (4, 24), (250, 1400), "Temperate cultivated fields; food and traditional-use analogue.", ("food", "simples")),
    _land("mint", "Mint", "medicinal", (4, 26), (500, 2400), "Moist mild ground and river margins; traditional-use analogue.", ("flavour", "simples"), water="likes"),
    _land("oregano", "Oregano", "medicinal", (8, 25), (250, 1500), "Sunny drained mild ground; food and traditional-use analogue.", ("flavour", "simples")),
    _land("basil", "Basil", "medicinal", (17, 31), (500, 2200), "Warm frost-free cultivated ground; food and traditional-use analogue.", ("flavour", "simples")),
    _land("turmeric", "Turmeric", "medicinal", (20, 31), (1200, 4000), "Humid tropical cultivated ground; food and traditional-use analogue.", ("spice", "dye", "simples")),
    _land("belladonna", "Deadly nightshade", "toxic", (7, 22), (500, 1800), "Toxic plant analogue of temperate woodland edges.", ("poison",), canopy=(0.2, 0.8)),
    _land("hemlock", "Poison hemlock", "toxic", (5, 24), (450, 2000), "Toxic plant analogue of damp disturbed ground.", ("poison",), water="likes"),
)
