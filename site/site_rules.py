"""The board's rules as the site applies them: certificate tiers, track cells and Pareto frontiers.

Also the geometric score, records, family labels, and the verified-gate kinds.
"""

import collections
import html
import math
import re

import attribution
import circuit_tools as ctools
import family_rules
import ler_tools as lt
import search_reach
import stim
from check_certs import checks_sha256
from ler_verify import gate_point, points_of
from qldpc_verify import generator_supports, is_stabilizer


def cert_consistent(cert, doc):
    """Return whether an exact certificate agrees with the code's current distance.

    An exact certificate may only be honored if it agrees with the code's
    current distance (overall and per side). Guards against a stale cert left
    behind when a code's distance is edited without re-certifying.
    """
    dist = doc["distance"]
    if cert.get("d") is not None and cert["d"] != dist["d"]:
        return False
    sides = cert.get("sides") or {}
    for side in ("X", "Z", "P"):
        cv = (sides.get(side) or {}).get("value")
        dv = (dist.get(side) or {}).get("value")
        if cv is not None and dv is not None and cv != dv:
            return False
    return True


# One sentence for the legend and the code page: what the unreached label says.
REACH_SENTENCE = (
    "unreached: CI&rsquo;s own distance searches (the weekly sweep&rsquo;s RIS and "
    "Sisyphus runs) never found a logical as light as the claimed d on this code, "
    "so &ldquo;nothing lighter found&rdquo; has not been tested there; a label, "
    "never a rank, and certified distances carry none"
)


def reach_fields(row, doc, tier):
    """Return the entry's search-reach fields for the board (verify/search_reach.py).

    ``reach`` is ``reached`` (a CI search found a logical of weight exactly
    d), ``unreached`` (CI searched and its lightest find was above d),
    ``refuted`` (it found a lighter one; the sweep's tracking issue has it),
    or None: no record for this code at this d, or a certified distance,
    which is not labelled. ``reach_row`` is the record row, for the page.
    """
    if tier == "exact":
        return {"reach": None, "reach_row": None}
    st = search_reach.status(row, int(doc["distance"]["d"]), search_reach.code_digest(doc))
    return {"reach": st, "reach_row": row if st else None}


def reach_detail(e):
    """Return the one-line description of the entry's search reach, or None without a record."""
    st, row = e.get("reach"), e.get("reach_row")
    if not st:
        return None
    d, w, runs = row[0], row[1], row[2]
    ran = f"{runs} sweep run{'s' if runs != 1 else ''}"
    if st == "reached":
        return f"reached: CI&rsquo;s own searches found a logical of weight {d} in {ran}"
    if st == "refuted":
        return f"refuted: CI&rsquo;s own searches found a logical of weight {w} &lt; {d} in {ran}"
    lightest = f"their lightest find was weight {w}" if w is not None else f"they found nothing at or below weight {d}"
    return f"unreached: in {ran} of CI&rsquo;s own searches {lightest}, so none came down to the claimed d = {d}"


def side_tiers(cert, doc):
    """Return the per-side distance tiers, earned the same way the overall one is.

    A side shows d_S= only when an honored certificate proves that side
    exact, otherwise d_S<= (the witness the verifier confirmed). A claimed
    'exact' confidence never upgrades a side on its own. A stabilizer code
    has the single Pauli-weight side P.
    """
    names = ("P",) if is_stabilizer(doc) else ("X", "Z")
    tiers = {s: "ub" for s in names}
    if cert and cert.get("d_exact") and cert_consistent(cert, doc):
        for side in names:
            if (cert.get("sides") or {}).get(side, {}).get("exact"):
                tiers[side] = "exact"
    return tiers


def cert_lower_bounds(cert, doc, slug=None):
    """Return the proven lower bounds a certificate earns: {"d": lb, "X": lb_X, "Z": lb_Z, "P": lb_P}.

    An honored exact certificate proves d on every side, except that a bound
    of 1 is not shown for a side it marks ``"exact": false``. A partial
    certificate (issue #4230) proves ``d_lower`` overall and ``proved_min``
    per side, and is honored by its binding hash rather than by the claim
    it was made against: ``verification.checks_sha256`` must be this entry's
    canonical (H_X, H_Z), so a correction of the entry's distance keeps the
    bound. A bound above the entry's verified witness is a contradiction
    (the witness verifier or the certificate is wrong); it is reported and
    not shown, and verify/check_certs.py fails CI on it. Every value is None
    when nothing is proved, and a bound of 1 is the trivial one and also
    None. A stabilizer entry has the single Pauli-weight side P, bounded by
    the certification sweep's tropidist backend (issue #4718).
    """
    out = {"d": None, "X": None, "Z": None, "P": None}
    if not cert:
        return out
    names = ("P",) if is_stabilizer(doc) else ("X", "Z")
    d = doc["distance"]["d"]
    if cert.get("d_exact") and cert_consistent(cert, doc):
        sides = cert.get("sides") or {}
        unproved = {side for side in names if d < 2 and (sides.get(side) or {}).get("exact") is False}
        return dict(out, d=d, **{side: d for side in names if side not in unproved})
    lb = cert.get("d_lower")
    if not isinstance(lb, int) or lb < 2 or cert.get("d_exact"):
        return out
    if set(cert.get("sides") or {}) != set(names):
        print(
            f"  warning: {slug or doc.get('name')}: partial certificate has sides "
            f"{sorted(cert.get('sides') or {})}, the entry has {list(names)}; not showing its lower bound"
        )
        return out
    want = (cert.get("verification") or {}).get("checks_sha256")
    if want != checks_sha256(doc):
        print(
            f"  warning: {slug or doc.get('name')}: partial certificate is bound to other "
            f"matrices; not showing its lower bound"
        )
        return out
    if lb > d:
        print(
            f"  warning: {slug or doc.get('name')}: partial certificate proves d >= {lb} "
            f"but the verified witness gives d <= {d}; not showing it (issue #4230)"
        )
        return out
    out["d"] = lb
    for side in names:
        pm = ((cert.get("sides") or {}).get(side) or {}).get("proved_min")
        sv = (doc["distance"].get(side) or {}).get("value")
        if isinstance(pm, int) and pm >= 2 and isinstance(sv, int) and pm <= sv:
            out[side] = pm
    return out


def pauli_string(gen, n):
    """Render one {"X": [...], "Z": [...]} generator (or witness) as a Pauli string.

    n letters; a qubit in both lists is Y.
    """
    xs, zs = set(gen["X"]), set(gen["Z"])
    return "".join("Y" if q in xs and q in zs else "X" if q in xs else "Z" if q in zs else "I" for q in range(n))


def asym_ratio(d_x, d_z):
    """Return the X/Z distance asymmetry max(d_X, d_Z) / min(d_X, d_Z).

    1 means the two sides are equally protected; larger means one Pauli type
    is protected further than the other, which biased-noise hardware and
    erasure decoding can exploit but the min-distance d hides (issue #1845).
    """
    r = round(max(d_x, d_z) / min(d_x, d_z), 4)
    return int(r) if r == int(r) else r


def asym_detail(e):
    """Render the per-side facts behind the asymmetry ratio as HTML.

    Each side's distance with its earned tier mark (= exact, &le; upper
    bound) and each side's max check weight. Shared by the board-table
    tooltip and the code page so the two never drift.
    """

    def dside(side):
        if e["tier_" + side] == "exact":
            return f"d_{side} = {e['d_' + side]}"
        lb = e.get("lb_" + side)
        if lb and lb < e["d_" + side]:
            return f"{lb} &le; d_{side} &le; {e['d_' + side]}"
        return f"d_{side} &le; {e['d_' + side]}"

    return f"{dside('X')}, {dside('Z')} &middot; w_X = {e['w_X']}, w_Z = {e['w_Z']}"


# Geometric efficiency (issue #276): f = 4 k d^2 / (n rho^2 r^4), the BPT
# ratio priced by the layout it comes with -- r is the measured interaction
# radius (max check diameter, Euclidean, in units of the unit qubit spacing)
# and rho the layer count (the capacity charge rho^2 is the unique exponent
# that makes re-packaging a layout into layers score-neutral). The constant 4
# = (sqrt(2))^4 normalizes the planar surface code (r = sqrt(2), rho = 1) to
# exactly 1. Defined for any honest layout accepted by the verifier; the
# locality caps decide the leaderboard cell, not score eligibility. A code
# without a layout has no f -- that is a certification status, not a claim
# that the code is an expander.
# D = 3 (issue #1849): the BPT bound in D dimensions is k d^(2/(D-1)) = O(n),
# so the ratio is kd/n, and the same coarse-graining that gives r^4 and rho^2
# in the plane (a cell of side r holds rho r^D qubits, charged to the power
# 2/(D-1)) gives r^3 and rho^1: g = 2 sqrt(2) k d / (n rho r^3). The constant
# (sqrt 2)^3 fixes the reference at the same nearest-neighbor cubic-lattice
# radius r = sqrt 2 as the surface code: a code saturating kd = n there scores
# 1, the [[4,2,2]] code on one plaquette being the smallest (TRACKS.md). The
# declared dimension is the priced dimension, and D = 2 scores are unchanged.
GEO_CONST = {2: 4.0, 3: 2.0 * math.sqrt(2.0)}
GEO_MIN_D = 3  # headline eligibility: d = 2 tilings (a [[4,2,2]] block on
# one plaquette scores g = 2) beat the surface code trivially,
# so the headline requires d >= GEO_MIN_D. All KNOWN d = 3..4
# codes with honest layouts sit far below 1 (Steane 0.32), but
# no theorem caps that band; raise this (or implement the
# d_min(w, rho) rule) if a small-d packing exploit shows up.


def geo_reference(e):
    """Return True for the seeded surface/toric/Steane tilings: the codes g is normalized against.

    They are shown as the g = 1 ceiling rather than raced, since a race that
    includes them freezes at their 1997 publication date. Origin matters as
    much as family here: a topological code SUBMITTED to the challenge is a
    contender, not the reference (issue #376).
    """
    return e["family"] == "topological" and e["origin"] == "baseline"


def layout_dimension(doc):
    """2 or 3 for a layout whose points all share that dimension, else None."""
    loc = doc.get("locality")
    if not loc or not loc.get("coordinates"):
        return None
    dims = {len(c) for c in loc["coordinates"]}
    dim = next(iter(dims)) if len(dims) == 1 else None
    return dim if dim in GEO_CONST else None


def geo_score(doc, n, k, d, locality_class):
    """Return (f, r, rho) for a verifier-accepted layout, else (None, None, None).

    (f, r, rho) for a verifier-accepted layout, else (None, None, None). r
    is recomputed exactly from the stored coordinates (the report's value
    is rounded for display). The formula follows the layout's dimension:
    4kd^2/(n rho^2 r^4) in the plane, 2 sqrt(2) kd/(n rho r^3) in 3D.
    """
    dim = layout_dimension(doc)
    if dim is None:
        return None, None, None
    loc = doc["locality"]
    coords = [tuple(c) for c in loc["coordinates"]]
    r = max(
        (max(math.dist(coords[a], coords[b]) for a in sup for b in sup) for sup in generator_supports(doc) if sup),
        default=0.0,
    )
    if r <= 0:
        return None, None, None
    rho = loc.get("layers", 1)
    if dim == 2:
        return GEO_CONST[2] * k * d * d / (n * rho * rho * r**4), r, rho
    return GEO_CONST[3] * k * d / (n * rho * r**3), r, rho


def route_tip(e):
    """Hover text for the heuristic routing cost (issue #1847).

    Says what the number is, that it is a lower bound rather than a schedule,
    and what counts as a nearest neighbor (one lattice step, the layout's
    minimum qubit spacing).
    """
    return (
        f"heuristic routing cost: {e['route_total']} nearest-neighbor "
        f"SWAPs per syndrome-extraction round to make every check's "
        f"support connected on the verified layout, at most "
        f"{e['route_max']} for one check. MST lower bound, not an optimal "
        f"schedule: per check, the minimum-spanning-tree length of its "
        f"support in lattice steps minus (|support| - 1). One lattice "
        f"step is the layout's minimum qubit spacing "
        f"({e['route_step']:g}); qubits at most one step apart are "
        f"nearest neighbors. A diagnostic, not a rank"
    )


def _model_str(m):
    """Return provenance.model, a name or a list of models, as one display string.

    provenance.model may be a single name or a list (an ensemble of models);
    the rest of the site treats it as one display string.  The canonical
    spelling is used for display and the by-model chart so aliases and case
    variants of one model do not split the board or its chart.
    """
    if isinstance(m, (list, tuple)):
        canonical = attribution.canonical_model([str(x) for x in m])
        return ", ".join(canonical) if isinstance(canonical, list) else canonical
    canonical = attribution.canonical_model(m or "")
    return canonical if isinstance(canonical, str) else ", ".join(canonical)


def _erasure_fail(row):
    if not row:
        return None
    v = row.get("both_p0.1")
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def ranked_entries(entries):
    """Return the subset of loaded entries the board ranks (issue #8230): d >= 2.

    The board-policy decision: a d = 1 code has a weight-1 logical, so it is
    the trivial corner of any cell it occupies, and the leaderboard, the
    track grids, the cell frontiers, and the stats that describe the board
    rank only d >= 2. The d = 1 files stay in codes/ and on their own pages
    (56 d >= 2 entries name one as a provenance parent; derived.json keeps
    their rows), and the CLI's board view keeps them (not ranked, still a
    duplicate). Everything that ranks must go through this cut, so the site
    build calls it once per board right after load_entries() and hands the
    result to every ranking panel.

    """
    return [e for e in entries if e["d"] >= 2]


def pareto(te):
    """Return the Pareto frontier over (n, k, d, w).

    Pareto frontier over (n, k, d, w): a code is on it when no other code beats
    it on all four axes (n and w lower-is-better, k and d higher-is-better)
    with at least one strict. Check weight w is a ranking axis now that it is a
    plain code property rather than a track.

    The scan visits the codes in the order (n, -k, -d, w), in which every code
    that dominates another sorts strictly before it, so a code is on the
    frontier exactly when no frontier member found so far dominates it: a
    dominated earlier code has a dominator on the frontier, and dominance is
    transitive. That compares each code with the frontier rather than with the
    whole cell, the same set as the all-pairs scan in a fraction of the time
    (issue #9070: the all-pairs form was a third of the site build). Codes with
    equal (n, k, d, w) do not dominate each other and are all kept, as before.

    """
    order = sorted(range(len(te)), key=lambda i: (te[i]["n"], -te[i]["k"], -te[i]["d"], te[i]["w"]))
    kept = []
    front = set()
    for i in order:
        a = te[i]
        an, ak, ad, aw = a["n"], a["k"], a["d"], a["w"]
        dominated = False
        for bn, bk, bd, bw in kept:
            if bn <= an and bk >= ak and bd >= ad and bw <= aw and (bn < an or bk > ak or bd > ad or bw < aw):
                dominated = True
                break
        if not dominated:
            kept.append((an, ak, ad, aw))
            front.add(i)
    return front


def _gate_points(doc):
    """Return {side: gate point}: the highest-rate point of each basis.

    {side: gate point} -- the highest-rate point of each basis, which is
    the one the PR-time gate verified (ler_verify tries rates from the top
    down, so a merged entry's top point is always gate-verified).
    """
    ler = (doc.get("circuit") or {}).get("ler")
    if not ler:
        return {}
    out = {}
    for s in ("X", "Z"):
        g = gate_point(points_of(ler.get(s)) or [])
        if g is not None:
            out[s] = g
    return out


def ler_worst(doc):
    """Return the entry's measured per-round logical error rate as one number.

    The entry's measured per-round logical error rate as one number: the
    larger of the X and Z rates (a memory fails when either side does) at the
    gate point, the highest rate claimed. None without a measured tier.
    """
    g = _gate_points(doc)
    return max(q["ler_per_round"] for q in g.values()) if g else None


def ler_setting(doc):
    """(p, decoder) of the gate point, so rates are only ever compared within one setting."""
    g = _gate_points(doc)
    if not g:
        return None
    q = next(iter(g.values()))
    return (q["p"], q["decoder"])


def _gate_kind(name):
    """Classify a stim instruction name as 'noise', 'meas', 'reset', 'two', or 'one'.

    'noise', 'meas', 'reset', 'two', or 'one' for a stim instruction name;
    annotations are filtered before this is asked.
    """
    if name in ctools.MEASURES:
        return "meas"
    if name in ctools.RESET_FLIP:
        return "reset"
    gd = stim.gate_data(name)
    if gd.is_noisy_gate and not gd.produces_measurements:
        return "noise"
    return "two" if gd.is_two_qubit_gate else "one"


def schedule_of_circuit(circuit, rounds):
    """Schedule diagnostics of one memory circuit (issue #5807).

    A layer is a TICK segment with at least one operation (noise channels and
    annotations do not count). Returns qubits, layers, the two-qubit layer and
    gate totals, the per-round figures (layers between the data preparation
    layer and the final readout layer, two-qubit layers, and two-qubit gates,
    each divided by `rounds`), the largest and the mean number of two-qubit
    gates in a two-qubit layer, and qubits times layers.
    """
    layers = []
    cur, ops = 0, 0
    kinds = {}
    for inst in circuit.flattened():
        name = inst.name
        if name == "TICK":
            if ops:
                layers.append(cur)
            cur, ops = 0, 0
            continue
        if name in ctools.ANNOTATIONS:
            continue
        kind = kinds.get(name)
        if kind is None:
            kind = kinds[name] = _gate_kind(name)
        if kind == "noise":
            continue
        ops += 1
        if kind == "two":
            cur += len(inst.targets_copy()) // 2
    if ops:
        layers.append(cur)
    two_layers = [c for c in layers if c]
    two_gates = sum(two_layers)
    n_layers = len(layers)

    def per_round(total):
        if not rounds:
            return None
        q, r = divmod(total, rounds)
        return q if r == 0 else round(total / rounds, 1)

    return {
        "qubits": circuit.num_qubits,
        "layers": n_layers,
        "two_qubit_layers": len(two_layers),
        "two_qubit_gates": two_gates,
        "layers_per_round": per_round(max(n_layers - 2, 0)),
        "two_qubit_layers_per_round": per_round(len(two_layers)),
        "two_qubit_gates_per_round": per_round(two_gates),
        "max_parallel": max(two_layers, default=0),
        "mean_parallel": (round(two_gates / len(two_layers), 1) if two_layers else 0),
        "qubit_layers": circuit.num_qubits * n_layers,
    }


def schedule_depth_label(sched):
    """Return the layers-per-round figure shown beside d_circ (issue #6834).

    The deeper of the two bases, or None when neither side has a figure. Two
    schedules at the same d_circ can differ by a factor of several in depth,
    and every TICK layer costs every idle data qubit a fault, so the figure
    travels with the chip rather than staying on the code page.
    """
    vals = [row.get("layers_per_round") for row in (sched or {}).values() if row.get("layers_per_round") is not None]
    return max(vals) if vals else None


def ler_frontier(entries):
    """Return the (n, k, LER) Pareto frontier of the codes with a measured rate.

    Indices on the Pareto frontier over (n, k, LER) among the codes with a
    measured logical error rate: n and LER lower-is-better, k
    higher-is-better, at least one strict. Decoupled from the (n, k, d, w)
    frontier that awards the record star: d and w do not enter, so a code can
    be an LER record without being a distance record and vice versa. Computed
    per physical rate p over the entries with a verified point at that p
    (issue #1278): an entry is a record if it is Pareto-best at any p it has
    been verified at, and rates at different p are never compared.
    """
    return ler_frontiers(entries).get(lt.DECODER_ID, set())


def ler_frontiers(entries):
    """Return {decoder: frontier indices}: the (n, k, LER) frontier per rate and decoder.

    {decoder: frontier indices}: the (n, k, LER) Pareto frontier computed per
    (physical rate, decoder) over the entries with a verified point under
    that decoder at that rate (issue #5804). Rates under different decoders
    are never compared; the reference decoder's set is what ler_frontier
    returns and the board marks.
    """
    by_pd = {}
    for i, e in enumerate(entries):
        for dec, curve in (e.get("ler_by_pd") or {}).items():
            for p in curve:
                by_pd.setdefault((p, dec), []).append(i)

    def beats(b, a, p, dec):
        rb, ra = b["ler_by_pd"][dec][p], a["ler_by_pd"][dec][p]
        return b["n"] <= a["n"] and b["k"] >= a["k"] and rb <= ra and (b["n"] < a["n"] or b["k"] > a["k"] or rb < ra)

    fronts = {}
    for (p, dec), idxs in by_pd.items():
        for i in idxs:
            if not any(j != i and beats(entries[j], entries[i], p, dec) for j in idxs):
                fronts.setdefault(dec, set()).add(i)
    return fronts


def circuit_frontier(entries):
    """Return the indices on the circuit tier's Pareto frontier (issue #7829).

    The frontier is over (n, k, d_circ, w) among the codes
    that ship a verified circuit tier: n and w lower-is-better,
    k and d_circ higher-is-better, at least one strict. The same four axes
    as the record star with the code distance replaced by the effective
    circuit-level distance, the minimum over the two bases, which is the
    number the gear chip shows. Decoupled from the (n, k, d, w) frontier and
    from the LER frontier: the tier stays penalty-only (d_circ <= d per
    basis), the entry keeps its cell and its place, and this set only says
    which committed schedules are not beaten by another committed schedule.
    """
    idx = [i for i, e in enumerate(entries) if e.get("d_circ") is not None and e.get("w") is not None]

    def beats(b, a):
        return (
            b["n"] <= a["n"]
            and b["k"] >= a["k"]
            and b["d_circ"] >= a["d_circ"]
            and b["w"] <= a["w"]
            and (b["n"] < a["n"] or b["k"] > a["k"] or b["d_circ"] > a["d_circ"] or b["w"] < a["w"])
        )

    return {i for i in idx if not any(j != i and beats(entries[j], entries[i]) for j in idx)}


CERT_LEVEL_LABELS = {
    "solver": "level solver: a solver verdict, no artifact a third party can check without re-running the encoding",
    "proof_log": "level proof_log: the refutation was re-checked by drat-trim and is replayed by CI",
    "formal": "level formal: a machine-checked proof of the distance statement",
}


def cert_level_label(level):
    """Return the certificate row's statement of what the verdict is worth.

    The certificate row's statement of what the verdict is worth (schema/cert.schema.json, verification.level).

    A solver-level certificate, which is what every tropidist record and the
    MILP and CryptoMiniSat records are, is labeled as a solver verdict rather
    than as a machine-checked proof (issue #4939).

    """
    text = CERT_LEVEL_LABELS.get(level, f"level {level}")
    return f"<span class=claimed>{html.escape(text)}</span>"


# Layer-1 primary tracks: two nested, computed axes (locality and check weight).
# Membership is derived from H and the layout, never self-declared. A code in a
# tighter class also belongs to the looser ones (the grid nests).
LOCALITY_ORDER = ["local-2d-single", "local-2d-bilayer", "unrestricted"]
WEIGHT_ORDER = ["weight-4", "weight-6", "weight-8", "weight-any"]  # caps 4,6,8,inf
LOCALITY_LABEL = {
    "local-2d-single": "2D-local single",
    "local-2d-bilayer": "2D-local bilayer",
    "unrestricted": "unrestricted",
}
WEIGHT_LABEL = {
    "weight-4": "weight ≤ 4",
    "weight-6": "weight ≤ 6",
    "weight-8": "weight ≤ 8",
    "weight-any": "any weight",
}


# Layer-2 family tags (filterable, never ranked).
FAMILY_LABEL = dict(family_rules.LABEL)


# A short, distinctive search token per family, used by the filter pills.
FAMILY_TERM = dict(family_rules.TERM)


def family_label(f):
    return FAMILY_LABEL.get(f, f)


NOVELTY_LABEL = {
    "known_parameters": "known parameter set; see provenance notes",
    "new_parameters": "new parameter set claimed by submitter",
    "unknown": "novelty not audited",
}


NOVELTY_BUCKETS = ("unknown", "known_parameters", "new_parameters")


def novelty_label(v):
    return NOVELTY_LABEL.get(v, NOVELTY_LABEL["unknown"])


def locality_members(cls):
    """Return the locality boards a code of this class qualifies for.

    The locality boards a code of this class qualifies for (tighter nests into
    looser): single -> single/bilayer/unrestricted, etc.
    """
    i = LOCALITY_ORDER.index(cls) if cls in LOCALITY_ORDER else len(LOCALITY_ORDER) - 1
    return LOCALITY_ORDER[i:]


def weight_members(wc):
    """Return the weight boards a code qualifies for, from its tightest weight class."""
    start = {"weight-4": 0, "weight-6": 1, "weight-8": 2}.get(wc, 3)
    return WEIGHT_ORDER[start:]


def cells(e):
    """Every (locality, weight) primary-track cell this code belongs to."""
    return [(L, W) for L in locality_members(e["locality_class"]) for W in weight_members(e["weight_class"])]


def cell_key(e, cell):
    """Return the board key of a cell for entry e.

    The code type is a cell dimension: a CSS entry's key is the
    (locality, weight) pair the grid renders; a stabilizer entry's key
    carries its type as a third element, so the two boards never share a
    cell, a frontier, or a record.
    """
    ct = e.get("code_type", "CSS")
    return cell if ct == "CSS" else cell + (ct,)


def cells_by_key(entries):
    """Map each populated cell key (cell_key) to the indices of its members."""
    by_cell = {}
    for i, e in enumerate(entries):
        for cell in cells(e):
            by_cell.setdefault(cell_key(e, cell), []).append(i)
    return by_cell


def cell_frontiers(entries):
    """{cell key (cell_key): indices on that cell's Pareto frontier}.

    The one per-cell frontier computation on the site: compute_records() (the
    star) and the front page's frontier map both read it, so the map can
    never draw a point the star does not mark (verify/board_frontier_audit.py
    exists because hand-rolled copies of this relation drifted once).
    """
    return {key: {idxs[j] for j in pareto([entries[i] for i in idxs])} for key, idxs in cells_by_key(entries).items()}


FAMILY_CAVEAT = (
    "family is the one self-declared label on an entry, filterable and "
    "never ranked, so these shares measure the declared tag, not a "
    "property recovered from H; the derived provenance buckets are the "
    "computed axis wherever they cover an entry"
)


def _family_shares(entries, idxs):
    """Return the declared-family shares of one frontier: top family, top two, and HHI.

    "other" is what an entry without a family tag renders as, not a family,
    so it is reported as untagged: in the denominator of every share, out of
    the top list and the HHI.
    """
    c = collections.Counter(entries[i]["family"] for i in idxs)
    total = sum(c.values())
    untagged = c.pop("other", 0)

    def share(n):
        return round(n / total, 3) if total else 0.0

    top = c.most_common(2)
    return {
        "records": total,
        "families": len(c),
        "untagged": untagged,
        "untagged_share": share(untagged),
        "top": [{"family": f, "records": n, "share": share(n)} for f, n in top],
        "top1_share": share(top[0][1]) if top else 0.0,
        "top2_share": share(sum(n for _, n in top)) if top else 0.0,
        "hhi": round(sum((n / total) ** 2 for n in c.values()), 3) if total else 0.0,
    }


def family_concentration(entries):
    """Measure how much of each CSS frontier one declared family holds (issue #4025).

    For every CSS primary-track cell and for the global CSS frontier, the
    share of the frontier's records held by the top family and the top two,
    and the Herfindahl-Hirschman index over families, read off the same
    cell_frontiers and pareto that award the star. Each cell also says
    whether the search moved it: the leader (largest kd^2/n; ties to the
    earliest date, then the slug) belongs to a family other than the
    incumbent's, where the incumbent is the same leader taken over the cell's
    literature baselines alone (provenance.origin baseline), the best the
    seeded literature had there. Cells nest, so a code counts in every cell
    it qualifies for.

    family is the board's one self-declared label (FAMILY_CAVEAT), so this is
    a diagnostic of the declared tag, displayed and never ranked.
    """
    by_cell = cells_by_key(entries)
    fronts = cell_frontiers(entries)
    css = [i for i, e in enumerate(entries) if e.get("code_type", "CSS") == "CSS"]
    global_front = [css[j] for j in pareto([entries[i] for i in css])]
    out, moved = {}, 0
    for key in sorted(k for k in by_cell if len(k) == 2):
        members = by_cell[key]

        def rank(i):
            return (-entries[i]["eff"], entries[i].get("date") or "~", entries[i]["slug"])

        leader = min(members, key=rank)
        baselines = [i for i in members if entries[i].get("origin") == "baseline"]
        incumbent = min(baselines, key=rank) if baselines else None
        rec = _family_shares(entries, sorted(fronts[key]))
        rec["members"] = len(members)
        rec["leader"] = {
            "slug": entries[leader]["slug"],
            "family": entries[leader]["family"],
            "eff": entries[leader]["eff"],
        }
        rec["incumbent"] = (
            {
                "slug": entries[incumbent]["slug"],
                "family": entries[incumbent]["family"],
                "eff": entries[incumbent]["eff"],
            }
            if incumbent is not None
            else None
        )
        rec["moved"] = rec["incumbent"] is not None and rec["leader"]["family"] != rec["incumbent"]["family"]
        moved += rec["moved"]
        out[f"{key[0]}~{key[1]}"] = rec
    return {
        "global": _family_shares(entries, global_front),
        "cells": out,
        "cells_moved": moved,
        "cells_total": len(out),
        "definitions": {
            "frontier": "the per-cell and global CSS Pareto frontiers over (n, k, d, w), "
            "the same cell_frontiers and pareto that award the star; cells "
            "nest, so a code counts in every cell it qualifies for",
            "leader": "the cell member with the largest kd^2/n (ties: earliest date, then slug)",
            "incumbent": "the same leader over the cell's literature baselines alone "
            "(provenance.origin baseline); null when the cell has none",
            "moved": "the leader's declared family differs from the incumbent's",
            "untagged": "records rendered as family other, the default for an entry "
            "without a family tag; in every denominator, never a family",
            "hhi": "sum of squared shares of the named families over the frontier's "
            "records, from 1/families (even split) to 1 (one family)",
        },
        "caveat": FAMILY_CAVEAT,
    }


def compute_records(entries):
    """Return indices of codes on the frontier of a cell they belong to or of their board.

    Indices of codes on a Pareto frontier (over n, k, d, w) of any primary-track
    cell they belong to, or of the global frontier of their board. These are the
    records (starred, shaded): a record is a within-cell claim, so a code only
    stars where no other code in the SAME computed cell, on the same board (code
    type), beats it.
    """
    records = set()
    for front in cell_frontiers(entries).values():
        records |= front
    for ct in sorted({e.get("code_type", "CSS") for e in entries}):
        idxs = [i for i, e in enumerate(entries) if e.get("code_type", "CSS") == ct]
        for j in pareto([entries[i] for i in idxs]):
            records.add(idxs[j])
    return records


def exact_records(entries):
    """Return indices of the records among the entries of tier "exact".

    The rule of compute_records, run over those entries alone (issue #17480):
    an upper bound can neither be on this frontier nor push a code off it, so
    an entry here need not be a record, and a record of tier "exact" is always
    here. Every certificate level counts, the solver level included, which is
    why the name is the tier's and not "proven".
    """
    exact = [i for i, e in enumerate(entries) if e["tier"] == "exact"]
    return {exact[j] for j in compute_records([entries[i] for i in exact])}


def cell_frontier_ranked(entries, idxs):
    """Return indices of a cell's Pareto frontier, ranked leader-first by kd^2/n.

    Indices of a cell's Pareto frontier, ranked leader-first by kd^2/n; codes
    tied on kd^2/n rank by the lowest (n, k) pair, then the higher d (at equal
    score the smallest code is the one to show). Ties on kd^2/n no longer pick
    an arbitrary single leader; the whole frontier is returned in order so
    co-leaders and the runner-up are visible.
    """
    te = [entries[i] for i in idxs]
    front = pareto(te)
    return sorted(
        (idxs[j] for j in front), key=lambda i: (-entries[i]["eff"], entries[i]["n"], entries[i]["k"], -entries[i]["d"])
    )


# Short chip text per transversal-gate kind (computed.transversal_gates "gate").
GATE_CHIP = {
    "H": "H",
    "S": "S",
    "CX": "CX",
    "permutation": "perm",
    "match": "diag",
    "signed_s": "sXS",
    "diagonal": "phase layer",
}
GATE_LABEL = {
    "H": "Hadamard",
    "S": "phase",
    "CX": "CX",
    "permutation": "qubit permutation",
    "match": "diagonal layer",
    "signed_s": "signed-sublattice XS",
    "diagonal": "diagonal phase layer",
}
GATE_SEARCH = {
    "H": "hadamard",
    "S": "phase",
    "CX": "cnot",
    "permutation": "permutation perm",
    "match": "diagonal cz",
    "signed_s": "signed xs sublattice",
    "diagonal": "diagonal phase layer",
}


def derived_cx_action(k):
    """Return the logical action of the identity-paired block-to-block CX, for k logical qubits.

    Control block 0, target block 1: X_i -> X_i X_i' and Z_i' -> Z_i Z_i', with
    the untouched X_i' / Z_i sent to themselves. This is the action
    verify/transversal_gates.py computes for a stored CX claim with the trivial
    block pairing, for the same k.
    """
    action = {}
    for i in range(k):
        action[f"X{i}"] = [f"X{i}", f"X{i}'"]
        action[f"Z{i}'"] = [f"Z{i}", f"Z{i}'"]
        action[f"X{i}'"] = [f"X{i}'"]
        action[f"Z{i}"] = [f"Z{i}"]
    return action


def derived_cx_gate(e, rep):
    """Return a computed CX entry for a CSS code with a verified basis and no stored CX, else None.

    A block-to-block CX is a logical gate of every CSS code with a declared
    logical basis, and with the identity block pairing its action is fixed by k.
    The verifier accepts a stored version of exactly this claim, so the board
    shows it for such a code rather than storing 4k redundant action lines per
    entry (issue #11597). Anything the entry stores itself is left to the
    verifier: this fires only when no verified CX claim is present.
    """
    if e.get("code_type", "CSS") != "CSS":
        return None
    if any(g.get("gate") == "CX" and g.get("verified") for g in e.get("gates") or []):
        return None
    doc = e.get("doc") or {}
    src = (
        doc["transversal_gates"]
        if isinstance(doc.get("transversal_gates"), dict)
        else (doc.get("circuit") if isinstance(doc.get("circuit"), dict) else {})
    )
    logicals = src.get("logicals") if isinstance(src, dict) else None
    k = doc.get("k")
    if not logicals or not k or k < 1:
        return None
    # the basis must be the one the verifier accepted: a basis-free or invalid
    # basis has no action to write a CX claim in.
    basis_ok = any(c.get("check") == "transversal_logicals_valid" and c.get("ok") for c in (rep.get("checks") or []))
    if not basis_ok:
        return None
    return {
        "gate": "CX",
        "blocks": 2,
        "name": "block-to-block logical CX",
        "permutation_trivial": True,
        "verified": True,
        "derived": True,
        "action": derived_cx_action(k),
    }


def verified_gate_kinds(e):
    """Return the kinds of verified transversal gate an entry carries, in GATE_CHIP order."""
    have = {g.get("gate") for g in e.get("gates") or [] if g.get("verified")}
    return [k for k in GATE_CHIP if k in have]


def verified_gate_search_terms(e):
    """Search terms for the board row: filters, kinds, and plain keywords."""
    kinds = verified_gate_kinds(e)
    if not kinds:
        return ""
    terms = ["with-gates"] + [f"gate-{k.lower()}" for k in kinds]
    for k in kinds:
        terms.append(GATE_SEARCH.get(k, ""))
    if any(g.get("verified") and g.get("level") == 3 for g in e.get("gates") or []):
        terms.append("non-clifford")
    return " ".join(t for t in terms if t)


def code_description(e):
    """One-sentence summary of a code page for search results and shares."""
    dist = "certified exact distance" if e["tier"] == "exact" else "verified upper bound on d"
    kind = "CSS" if e["code_type"] == "CSS" else "stabilizer"
    return (
        f"[[{e['n']},{e['k']},{e['d']}]] {family_label(e['family'])} {kind} code on the "
        f"QEC Challenge: check weight {e['w']}, {dist}, kd\u00b2/n = {e['eff']:g}."
    )


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def entry_date(e):
    """Return the entry's provenance date when it is a full YYYY-MM-DD, else None."""
    return e["date"] if _ISO_DATE.fullmatch(e["date"] or "") else None


def latest_date(entries):
    return max((d for d in map(entry_date, entries) if d), default=None)
