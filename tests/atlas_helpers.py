"""Record test artwork as a freshly drawn atlas, with the fixture's inputs."""
def stamp_atlas(world_dir):
    import os
    from world.atlas_freshness import stamp_plates
    from world.pdf_atlas import plate_sequence
    rows = [*plate_sequence(str(world_dir)), *plate_sequence(str(world_dir), labelled=False)]
    stamp_plates(str(world_dir), [dict(row, path=os.path.relpath(row['path'], world_dir)) for row in rows])
