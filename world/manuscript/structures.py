"""Story structures a book can start from: outline chapters with a synopsis.

Plottr and World Anvil offer beat sheets as a way into a plan; here each
structure becomes ordinary chapters in the Outline status, their synopsis
saying what the beat asks of the story. The names are the common ones for
each structure; the synopses are CartoVox's own words. Nothing is written
into the prose: the chapters start empty.
"""

from __future__ import annotations

from typing import Any

from .base import ManuscriptError

STRUCTURES: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "three-acts": ("Three acts", (
        ("Setup", "Who the story follows, what they want, and the world they want it in."),
        ("Inciting incident", "Something happens that the hero cannot ignore."),
        ("First turning point", "The hero commits; there is no easy way back."),
        ("Rising action", "Attempts, allies and setbacks; the cost of the goal grows."),
        ("Midpoint", "A reversal or revelation changes what the struggle is about."),
        ("Crisis", "Everything the hero relied on fails; the worst choice is forced."),
        ("Climax", "The final confrontation, decided by who the hero has become."),
        ("Resolution", "The new balance, and what it cost."),
    )),
    "heros-journey": ("Hero's journey", (
        ("The ordinary world", "Home as it is, and what is missing from it."),
        ("The call to adventure", "A summons, a threat or a chance from beyond the familiar."),
        ("Refusal of the call", "Fear or duty holds the hero back."),
        ("Meeting the mentor", "Someone gives counsel, a gift or a push."),
        ("Crossing the threshold", "The hero leaves the known world behind."),
        ("Tests, allies and enemies", "The rules of the new world, learned the hard way."),
        ("Approach to the inmost cave", "Preparing for the greatest danger."),
        ("The ordeal", "A brush with death, real or symbolic."),
        ("The reward", "What was won, and what it means."),
        ("The road back", "Turning for home, pursued by consequences."),
        ("The resurrection", "One last test, where the change in the hero is proved."),
        ("Return with the elixir", "Home again, carrying something that changes it."),
    )),
    "beat-sheet": ("Fifteen beats", (
        ("Opening image", "A snapshot of the hero's life before the story changes it."),
        ("Theme stated", "Someone says, in passing, what the story is about."),
        ("Set-up", "The hero's world, flaws and the people around them."),
        ("Catalyst", "The event that sets the story moving."),
        ("Debate", "Should the hero go? Doubt before the leap."),
        ("Break into two", "The hero chooses and enters a new situation."),
        ("B story", "A second thread, often a relationship, that carries the theme."),
        ("Fun and games", "The promise of the premise: the story readers came for."),
        ("Midpoint", "A false victory or false defeat raises the stakes."),
        ("Bad guys close in", "Pressure from outside and doubt from inside."),
        ("All is lost", "The lowest point; something or someone is lost."),
        ("Dark night of the soul", "The hero faces what they have avoided."),
        ("Break into three", "A new idea, often from the B story, shows the way."),
        ("Finale", "The hero puts the lesson to work and wins or loses for good."),
        ("Final image", "The opening image again, changed."),
    )),
    "four-parts": ("Four parts (kishōtenketsu)", (
        ("Introduction", "The characters and their world, without conflict needed."),
        ("Development", "The situation deepens; we come to know it."),
        ("Twist", "An unexpected turn that casts the rest in a new light."),
        ("Reconciliation", "The parts come together in a new understanding."),
    )),
}


def structure_chapters(structure: Any, taken: set[str]) -> list[dict[str, Any]]:
    """The structure's beats as new outline chapters, their titles made
    unique against `taken` (casefolded names already in the book)."""
    found = STRUCTURES.get(str(structure or ""))
    if not found:
        raise ManuscriptError("Choose one of the story structures")
    rows = []
    for title, synopsis in found[1]:
        name, number = title, 2
        while name.casefold() in taken:
            name, number = f"{title} {number}", number + 1
        taken.add(name.casefold())
        rows.append({"title": name, "synopsis": synopsis, "status": "outline", "markdown": ""})
    return rows
