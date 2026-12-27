"""Try every order of a few events on real code, and check a rule after each.  See docs/improving.md, "Choose how to prove it".

A world is what the code sees and changes: anything that `copy.copy` can copy, so keep it in values that are replaced and
never changed in place.  `EVENTS` maps the name of an event to a function that takes the world and lets the event happen.
`broken(world)` names the rules that do not hold now, `over(world)` says that nothing comes after this, and `key(world)`
is all that decides what can still happen: two worlds with the same key are tried once.  Leave nothing out of it, or a
fault stays unseen.
"""
import copy


def every_order(world, events, broken, over, key, most):
    """The shortest orders of up to `most` events that break a rule, as [(rule, order)], and how many worlds were seen."""
    seen, found, now = {key(world)}, [], [((), world)]
    for _ in range(most):
        after = []
        for order, before in now:
            for name, happen in events.items():
                world = copy.copy(before)
                happen(world)
                known = key(world)
                if known in seen:
                    continue
                seen.add(known)
                for rule in broken(world):
                    if not any(rule == other and set(short) <= {*order, name} for other, short in found):
                        found.append((rule, (*order, name)))
                if not over(world):
                    after.append(((*order, name), world))
        now = after
    return found, len(seen)
