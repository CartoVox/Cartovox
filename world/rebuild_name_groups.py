"""Build simultaneous name moves from independently confirmed identities."""
from .rebuild_name_review import folded


def decorate(groups, evidence):
    # Connected ownership is one review decision, even when a chain terminates
    # at a settlement without an authored name. Never infer an identity match.
    neighbors = {key: set() for key in groups}
    for key, rows in groups.items():
        target = rows[0].get('target_feature_id')
        if target in groups and target != key:
            neighbors[key].add(target); neighbors[target].add(key)
    seen = set()
    for start in sorted(groups):
        if start in seen: continue
        pending = [start]; component = set()
        while pending:
            key = pending.pop()
            if key in component: continue
            component.add(key); pending.extend(neighbors[key] - component)
        seen.update(component)
        if len(component) < 2: continue
        rows = [row for key in sorted(component) for row in groups[key]]
        moves = [groups[key][0] for key in sorted(component)]
        destinations = [row.get('target_feature_id') for row in moves if row.get('name_resolution') != 'release']
        valid = (all(row.get('status') in ('retarget', 'release_name') for row in rows)
                 and len(set(destinations)) == len(destinations))
        # These two issues are evaluated again using the combined final labels.
        valid = valid and not any(issue['code'] not in {'occupied_destination', 'duplicate_name'}
                                  for row in rows for issue in row['name_review']['issues'])
        occupied = set(evidence.get('choices', {})) | set(evidence.get('renames', {}))
        valid = valid and all(target not in occupied or target in component for target in destinations)
        plan = []
        if valid:
            cities = evidence['cities']; final = dict(cities)
            for key in component: final[key] = evidence['generated'][key]
            for row in moves:
                if row.get('name_resolution') != 'release': final[row['target_feature_id']] = row['author_name']
            affected = component | set(destinations)
            counts = {}
            for label in final.values(): counts[folded(label)] = counts.get(folded(label), 0) + 1
            valid = all(counts[folded(final[key])] == 1 for key in affected)
            plan = [dict(feature_id=key, before=cities[key], after=final[key],
                         role='destination' if key in destinations else 'release_old_id')
                    for key in sorted(affected) if cities[key] != final[key]]
        locations = [row['location'] for row in rows]
        group = dict(source_ids=sorted(component), locations=locations, ready=bool(valid),
                     moves=[dict(source_id=row['feature_id'], destination_id=None if row.get('name_resolution') == 'release' else row.get('target_feature_id'), action=row.get('name_resolution', 'transfer'),
                                 name=row.get('author_name'), locked=bool(evidence.get('choices', {}).get(row['feature_id'], {}).get('locked')))
                            for row in moves])
        for row in rows:
            row['name_review']['group'] = group
            if valid:
                row['name_review']['issues'] = []
                row['name_review']['effects'] = plan
            else:
                row['name_review']['issues'].append(dict(code='incomplete_name_group', message='Review and confirm every related name owner, or explicitly review release of an owner without a destination, and resolve their conflicts before moving this group. No name will be overwritten.'))
