"""Editable, deterministic floor plans. No scene or world writes."""
from .layout import build
from .program import resolve

from .metrics import measure
from .to_scene import to_scene
from .validation import validate

__all__ = ['plan', 'to_scene', 'validate']


def plan(program_or_kind, *, seed, outline=None, storeys=1, cellar=False, culture=None, ruin=0, brief=None):
    """Assemble a proposal from a program, retaining explicit authored geometry."""
    program = resolve(program_or_kind, storeys, cellar)
    levels = program.get('levels') or build(program, seed, outline, brief or {}, ruin)
    return validate(dict(format='cartovox-floorplan', version=1, square_ft=5, seed=seed,
                         kind=program['kind'], culture=culture or program.get('culture', ''),
                         look=program.get('look', 'adventure'), source=program.get('source', {}),
                         levels=levels, metrics=measure(levels)))
