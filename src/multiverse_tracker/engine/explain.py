"""Universal Tracker explain/path algorithms, without UI or markup (see NOTICE).

All entry points run on the logic worker and return lists of JSON-part messages.
"""

from itertools import zip_longest


def text(value):
    return [[{"text": str(value)}]]


def messages(value):
    if not value:
        return []
    return [value] if isinstance(value[0], dict) else value


def _states(engine, slot, items):
    world = engine.world(slot)
    state = engine.collection_state(slot, items)
    glitched = None
    if name := getattr(world, "glitches_item_name", ""):
        glitched = state.copy()
        glitched.collect(world.create_item(name), True)
        glitched.sweep_for_advancements(
            locations=[loc for loc in world.get_locations() if not loc.address]
        )
    return world, state, glitched


def _spot(world, name):
    from Utils import get_intended_text

    mw, player = world.multiworld, world.player
    spots = {
        spot.name: spot
        for spot in [
            *mw.get_locations(player),
            *mw.get_regions(player),
            *mw.get_entrances(player),
        ]
    }
    resolved, usable, response = get_intended_text(name, spots)
    return spots.get(resolved) if usable else None, response


def explain_more(engine, slot, name, items):
    world, state, _ = _states(engine, slot, items)
    hook = getattr(world, "explain_more", None)
    return (
        messages(hook(name, state)) or text("Nothing to explain")
        if hook
        else text("Current world does not support /explain_more")
    )


def explain(engine, slot, name, items):
    from BaseClasses import Region

    world, state, glitched = _states(engine, slot, items)
    hook = getattr(world, "explain_rule", None)
    if hook:
        for candidate in (state, glitched):
            if candidate and (result := messages(hook(name, candidate))):
                return result
    spot, response = _spot(world, name)
    if spot is None:
        return text(response or f"Unknown location or region: {name}")
    result = []
    if not isinstance(spot, Region):
        rule = spot.access_rule
        result += (
            messages(rule.explain_json(state))
            if hasattr(rule, "explain_json")
            else text("This access rule does not support explanation.")
        )
    region = spot if isinstance(spot, Region) else spot.parent_region
    if region:
        result += text(f"Parent region ({region.name})")
        for entrance in region.entrances:
            prefix = [
                {
                    "text": f"{entrance.parent_region.name} "
                    f"({entrance.parent_region.can_reach(state)}): {entrance.name}: "
                }
            ]
            rule = entrance.access_rule
            result.append(
                prefix
                + (
                    rule.explain_json(state)
                    if hasattr(rule, "explain_json")
                    else [{"text": str(rule(state))}]
                )
            )
    return result


def logical_path(engine, slot, name, items):
    from BaseClasses import Location, Region

    world, state, glitched = _states(engine, slot, items)
    hook = getattr(world, "get_logical_path", None)
    if hook:
        for candidate in (state, glitched):
            if candidate and (result := messages(hook(name, candidate))):
                return result
    spot, response = _spot(world, name)
    if spot is None:
        return text(response or f"Unknown location or region: {name}")
    result = []
    if not spot.can_reach(state):
        if glitched is None or not spot.can_reach(glitched):
            return text(f"{spot.name} not in logic")
        state = glitched
        result += text("Using glitches:")
    region = spot if isinstance(spot, Region) else spot.parent_region
    path, node = [], state.path.get(region)
    while node:
        part, node = node
        path.append(str(part))
    iterator = iter(reversed(path))
    for _, exit_name in zip_longest(iterator, iterator):
        if not exit_name:
            continue
        entrance = world.get_entrance(exit_name)
        hook = getattr(world, "explain_path", None)
        if hook:
            value = hook(entrance, state)
            if value is None:
                continue
            if value:
                result += messages(value)
                continue
        parts = [{"text": exit_name, "color": "blue"}]
        if hasattr(entrance.access_rule, "explain_json"):
            parts += [{"text": ": "}] + entrance.access_rule.explain_json(state)
        result.append(parts)
    if not isinstance(spot, Region):
        hook = getattr(
            world,
            "explain_spot" if isinstance(spot, Location) else "explain_path",
            None,
        )
        value = messages(hook(spot, state)) if hook else []
        result += value or [
            [
                {"text": "-> " + spot.name, "color": "green"},
                *(
                    spot.access_rule.explain_json(state)
                    if hasattr(spot.access_rule, "explain_json")
                    else []
                ),
            ]
        ]
    return result or text(region.name)
