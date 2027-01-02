"""side_depth -- decide whether the heavier side of a CSS document may keep the search depth it records.

The accelerator's two-sided pass returns one word, the lightest over X and Z. It
settles every side claimed at or below that word's weight and says nothing about
a side claimed above it. Until #17030 ``./qldpc submit`` raised
``survived_samples`` on both sides after such a pass, so a draft from before it
can hold a heavier side with a shallow witness under a depth that side never
survived (issue #15667). ``submit --no-deep`` and ``research/kit/promote.py``
file a draft's depth without searching, and both ask this module first (issue
#18059).

The suspect shape is the heavier side with ``survived_samples`` above
``found_at_samples``: the depth was added after the witness was found. Equal
values are a search's own record of itself, and equal claims are settled by the
two-sided word. A later pass that did settle the side says so in ``tool``, as
``<tool that found the witness>; settled by <tool that searched the side>``, and
that record is accepted. Nothing here touches ``verify/`` or changes a verdict.
"""

ONE_SIDED_TOOL = "gf2_fast.dem_rand_witness"  # searches one side alone
SETTLED = "; settled by "
TOOL_MAX = 80  # the schema's limit on witness_provenance.tool


def _count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def unsettled(dist):
    """Return ``(heavier, lighter)`` when the heavier side's recorded depth is not backed, else None."""
    sides = {s: (dist or {}).get(s) or {} for s in ("X", "Z")}
    vx, vz = _count(sides["X"].get("value")), _count(sides["Z"].get("value"))
    if not vx or not vz or vx == vz:
        return None
    heavier, lighter = ("X", "Z") if vx > vz else ("Z", "X")
    wp = sides[heavier].get("witness_provenance")
    if not isinstance(wp, dict):
        return None
    tool = str(wp.get("tool") or "")
    if SETTLED in tool or ONE_SIDED_TOOL in tool:
        return None
    return (heavier, lighter) if _count(wp.get("survived_samples")) > _count(wp.get("found_at_samples")) else None


def problem(dist):
    """Say what is wrong with the heavier side's recorded depth and how to fix it, or return None."""
    pair = unsettled(dist)
    if pair is None:
        return None
    heavier, lighter = pair
    wp = dist[heavier]["witness_provenance"]
    return (
        f"the draft's heavier side ({heavier}={dist[heavier]['value']} > {lighter}={dist[lighter]['value']}) records "
        f"survived_samples {wp['survived_samples']:,} for a witness found at {_count(wp.get('found_at_samples')):,} "
        f"(tool={wp.get('tool')!r}). That depth may come from a two-sided pass, which reports only the lightest word "
        f"over both sides and does not settle {heavier} (issue #18059). `./qldpc submit <draft> --reuse-witnesses` "
        f"searches {heavier} on its own and records the depth; if {heavier} was already searched on its own to that "
        f"depth, append '{SETTLED}<tool>' to its witness_provenance.tool"
    )


def mark_settled(wp, tool):
    """Record in ``wp`` that ``tool`` searched this side; a long finder's name is cut to fit the schema."""
    tail = SETTLED + tool
    wp["tool"] = str(wp.get("tool") or "unrecorded").split(SETTLED)[0][: TOOL_MAX - len(tail)] + tail
    return wp
