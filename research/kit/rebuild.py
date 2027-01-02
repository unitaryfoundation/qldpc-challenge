"""Rebuild a CSS code from a `{constructor, params}` recipe and print its fingerprint.

    python research/kit/rebuild.py --constructor bb.build_bb \
        --params '{"l": 12, "m": 6, "A_terms": [[3,0],[0,2],[0,1]], "B_terms": [[2,0],[1,0],[0,3]]}'
    fingerprint=37b3cbe42450eeba

`constructor` is `<module>.<function>` under research/kit; `params` are its
keyword arguments; it must return (HX, HZ). The fingerprint is
qldpc_verify.css_fingerprint, which `qldpc reproduce --construction`
compares against the entry (#2220, #2955 item 3).
"""

import argparse
import importlib
import json
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
for p in (_HERE, os.path.join(_ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)


def resolve(constructor):
    """Return the callable ``<module>.<function>`` names under research/kit, or raise ValueError saying why not.

    The check promote.py runs before it commits a manifest (issue #7443): a
    constructor that does not resolve here cannot be replayed by
    ``qldpc reproduce --construction`` either.
    """
    if not isinstance(constructor, str) or "." not in constructor:
        raise ValueError("constructor must be '<module>.<function>'")
    mod_name, fn_name = constructor.rsplit(".", 1)
    if not mod_name.replace("_", "").isalnum() or not os.path.exists(os.path.join(_HERE, mod_name + ".py")):
        raise ValueError(f"constructor module {mod_name!r} is not a module under research/kit")
    mod = importlib.import_module(mod_name)
    fn = getattr(mod, fn_name, None)
    if fn is None or not callable(fn):
        raise ValueError(f"{mod_name} has no function {fn_name}")
    return fn


def rebuild(constructor, params):
    """Call ``<module>.<function>(**params)`` from research/kit; return (HX, HZ)."""
    fn = resolve(constructor)
    HX, HZ = fn(**params)
    HX = np.asarray(HX, dtype=np.int8) % 2
    HZ = np.asarray(HZ, dtype=np.int8) % 2
    if HX.ndim != 2 or HZ.ndim != 2 or HX.shape[1] != HZ.shape[1]:
        raise ValueError("constructor did not return two check matrices on the same qubits")
    if ((HX.astype(np.int64) @ HZ.T) % 2).any():
        raise ValueError("constructor returned non-commuting checks")
    return HX, HZ


# What a sampler's spec rebuilds with (issue #7693). A spec names its family
# and the parameters the sampler drew; the constructors take the same facts
# under their own argument names, so the samplers' docstring promise ("pass
# the spec to build_bb") only held positionally. This is the adapter: one
# entry per family ``search.py`` samples, mapping the spec to a
# ``{constructor, params}`` recipe that ``rebuild`` and
# ``qldpc reproduce --construction`` both replay.
FAMILY_RECIPES = {
    "bb": lambda s: ("bb.build_bb", {"l": s["l"], "m": s["m"], "A_terms": s["A"], "B_terms": s["B"]}),
    "cyclic-gb": lambda s: ("gf2poly.cyclic_gb", {"m": s["m"], "a": s["a"], "b": s["b"]}),
    "2bga-dihedral": lambda s: ("group_algebra.build_2bga_dihedral", {"m": s["m"], "a": s["a"], "b": s["b"]}),
    "2bga-metacyclic": lambda s: (
        "group_algebra.build_2bga_metacyclic",
        {"n": s["n"], "k": s["k_m"], "r": s["r"], "a": s["a"], "b": s["b"]},
    ),
    "2bga-affine": lambda s: ("group_algebra.build_2bga_affine", {"q": s["q"], "a": s["a"], "b": s["b"]}),
    "bbga": lambda s: (
        "group_algebra.build_bbga_named",
        {"group": s["group"], "a": s["a"], "b": s["b"], "A": s["A"], "B": s["B"]},
    ),
}


def recipe_of(spec):
    """Return ``{"constructor", "params"}`` for a sampler's spec, or None when no recipe is known for its family.

    A spec that already carries ``constructor`` and ``params`` (a staged
    candidate's) is returned as that recipe.
    """
    if not isinstance(spec, dict):
        return None
    if isinstance(spec.get("constructor"), str) and isinstance(spec.get("params"), dict):
        return {"constructor": spec["constructor"], "params": dict(spec["params"])}
    make = FAMILY_RECIPES.get(spec.get("family"))
    if make is None:
        return None
    try:
        constructor, params = make(spec)
    except KeyError as e:
        raise ValueError(f"spec of family {spec.get('family')!r} lacks {e.args[0]!r}") from None
    return {"constructor": constructor, "params": params}


def from_spec(spec):
    """Rebuild ``(HX, HZ)`` from a sampler's spec; the round trip ``search.py``'s samplers promise."""
    recipe = recipe_of(spec)
    if recipe is None:
        raise ValueError(
            f"no recipe for a spec of family {(spec or {}).get('family')!r}; "
            f"known families: {', '.join(sorted(FAMILY_RECIPES))}, or a spec carrying constructor and params"
        )
    return rebuild(recipe["constructor"], recipe["params"])


def fingerprint_of(HX, HZ):
    from qldpc_verify import css_fingerprint

    return css_fingerprint(HX, HZ)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--constructor", required=True, help="<module>.<function> under research/kit")
    ap.add_argument("--params", default="{}", help="JSON object of keyword arguments")
    ap.add_argument("--recipe", default=None, help="JSON file holding {constructor, params}; overrides the two flags")
    args = ap.parse_args(argv)
    if args.recipe:
        with open(args.recipe, encoding="utf-8") as f:
            rec = json.load(f)
        constructor, params = rec["constructor"], rec.get("params", {})
    else:
        constructor, params = args.constructor, json.loads(args.params)
    HX, HZ = rebuild(constructor, params)
    print(f"n={HX.shape[1]} rows_x={HX.shape[0]} rows_z={HZ.shape[0]}")
    print(f"fingerprint={fingerprint_of(HX, HZ)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
