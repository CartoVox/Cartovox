"""System-neutral story prompts; terrain facts never establish fictional events."""

KINDS = {'encounters': 'Encounters', 'foraging': 'Foraging', 'hazards': 'Hazards'}

TERRAIN = {
    'water': {
        'encounters': ['A boat signals for help beyond the usual crossing.', 'A floating cache bears a mark nobody aboard recognises.', 'Travellers dispute who has the right to this landing.', 'A guide offers a sheltered route in exchange for a favour.'],
        'foraging': ['A local fisher points out a promising sheltered reach.', 'Useful driftwood collects at a quiet landing.', 'An abandoned waterside store may hold supplies.', 'A guide knows where to replenish water ashore.'],
        'hazards': ['A changing current threatens to separate the group.', 'Poor visibility conceals an obstruction.', 'A damaged boat needs repair before the next crossing.', 'A landing becomes difficult as the water changes.'],
    },
    'dry': {
        'encounters': ['A caravan searches for a missing scout.', 'A sheltered camp has fresh tracks but no occupants.', 'Two guides disagree about the next dependable water stop.', 'A traveller trades a route sketch for spare supplies.'],
        'foraging': ['A local guide identifies a protected water cache.', 'Wind has exposed a buried supply container.', 'A sheltered hollow offers useful dry fuel.', 'An old stopping place may contain repair materials.'],
        'hazards': ['Wind-driven dust obscures the route.', 'An expected water stop is unusable.', 'Loose ground slows the loaded travellers.', 'Exposure forces a choice between shelter and progress.'],
    },
    'cold': {
        'encounters': ['A stranded traveller asks for shelter.', 'A trail leads to an abandoned weather shelter.', 'A local guide warns of a difficult passage ahead.', 'Two groups share a small sheltered stopping place.'],
        'foraging': ['A marked emergency cache may hold supplies.', 'A sheltered hollow contains usable fuel.', 'An abandoned camp offers salvage for repairs.', 'A guide knows a protected place to replenish supplies.'],
        'hazards': ['A sudden loss of visibility hides the trail.', 'An icy surface makes a crossing precarious.', 'Wet clothing or equipment needs urgent attention.', 'A damaged shelter forces a longer journey.'],
    },
    'wetland': {
        'encounters': ['A ferryman offers passage with an unusual condition.', 'A raised camp has been recently abandoned.', 'A local guide searches for a lost cargo boat.', 'A disputed crossing brings travellers face to face.'],
        'foraging': ['A local guide points to useful weaving material.', 'A raised store may contain dry supplies.', 'A sheltered bank offers salvage from old boats.', 'A knowledgeable guide suggests a supply route.'],
        'hazards': ['Soft ground swallows a piece of equipment.', 'A water channel interrupts the marked trail.', 'Persistent damp damages carried supplies.', 'A familiar crossing has changed since the last visit.'],
    },
    'woodland': {
        'encounters': ['A woodcutter reports an unfamiliar camp.', 'A traveller follows signs that seem deliberately misleading.', 'A guide offers a shorter route through the trees.', 'A group disputes access to a sheltered clearing.'],
        'foraging': ['A local expert offers to help search for useful plants.', 'A fallen tree offers usable wood for repairs.', 'An abandoned work camp may hold spare tools.', 'A sheltered clearing offers a place to sort provisions.'],
        'hazards': ['A fallen tree blocks the easiest route.', 'Dense growth obscures the trail markers.', 'A damaged crossing needs repair or a detour.', 'Falling branches threaten a camp in poor weather.'],
    },
    'open': {
        'encounters': ['A travelling messenger needs an escort.', 'A distant camp flies an unfamiliar banner.', 'Two groups dispute the use of a crossing.', 'A local guide offers news from the next settlement.'],
        'foraging': ['A local expert offers help finding useful materials.', 'A sheltered camp may contain abandoned supplies.', 'A nearby worksite offers salvage for repairs.', 'A guide knows a reliable place to replenish provisions.'],
        'hazards': ['A damaged trail marker sends travellers off course.', 'An exposed crossing offers little shelter.', 'Loose ground damages a piece of equipment.', 'A blocked route requires a choice of detours.'],
    },
}


#: Days of supplies a good foraging result restocks on each kind of ground
#: (the next result on the list gives one fewer): a story weight for the
#: game master to edit, not a yield the world measures.
FORAGE_DAYS = {'water': 2, 'dry': 1, 'cold': 1, 'wetland': 2, 'woodland': 3, 'open': 2}


def family(biome):
    if biome in ('ocean', 'shelf', 'reef', 'lake'):
        return 'water'
    if biome in ('salt_pan', 'hot_desert', 'cold_desert', 'semi_arid', 'sand_dunes'):
        return 'dry'
    if biome in ('ice_cap', 'polar_desert', 'tundra', 'alpine'):
        return 'cold'
    if biome in ('marsh', 'mangrove', 'swamp', 'bog', 'salt_marsh'):
        return 'wetland'
    if biome in ('taiga', 'temperate_forest', 'temperate_rain', 'mediterranean', 'monsoon_forest', 'tropical_rain'):
        return 'woodland'
    return 'open'


def prompts(kind, scope):
    """Weights follow measured biome area, not purported event probabilities."""
    rows = []
    groups = {}
    for biome in scope['biomes']:
        terrain = family(biome['id'])
        group = groups.setdefault(terrain, {'share': 0, 'names': []})
        group['share'] += biome['share']
        group['names'].append(biome['name'])
    for terrain, group in sorted(groups.items(), key=lambda item: -item[1]['share'])[:4]:
        weight = max(1, round(group['share'] * 10))
        rows.extend({'text': text + ' (' + ', '.join(group['names'][:2]) + '.)', 'weight': weight,
                     **({'days': max(0, FORAGE_DAYS[terrain] - index % 2)} if kind == 'foraging' else {})}
                    for index, text in enumerate(TERRAIN[terrain][kind]))
    if not rows:
        raise ValueError('No saved biome cells are available in that scope')
    for place in scope.get('places', [])[:2]:
        if kind == 'encounters':
            text = f"A visitor from {place} brings a rumour that needs checking."
        elif kind == 'foraging':
            text = f"A contact in {place} may be able to replenish the group's provisions."
        else:
            text = f"The intended approach to {place} is temporarily blocked; choose a detour."
        rows.append({'text': text, 'weight': 1, **({'days': 5} if kind == 'foraging' else {})})
    rows.extend([{'text': 'A quiet stretch gives the group time to rest and reconsider its plans.', 'weight': 2},
                 {'text': 'Choose a complication from the campaign, or replace this suggestion with your own.', 'weight': 1}])
    if kind == 'foraging':
        rows[-2]['days'] = rows[-1]['days'] = 0
    return rows
