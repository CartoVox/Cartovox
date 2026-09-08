"""Shared seed policy for initial generation and saved-world re-simulation."""
from dataclasses import replace


def story_config(cfg):
    """Resolve the story stream identically for generation and re-simulation."""
    seed = int(cfg.story_seed) if int(cfg.story_seed) >= 0 else int(cfg.seed)
    return cfg if seed == int(cfg.seed) else replace(cfg, seed=seed)
