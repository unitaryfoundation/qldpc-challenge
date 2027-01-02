# Submission format (v0.1 to v0.8)

A submission is one JSON file describing one qLDPC code, placed under
`codes/`: a CSS code given by its X and Z checks, or (since 0.4) a general
stabilizer code given by one list of Pauli generators (see "Stabilizer codes"
below). The formal contract is `schema/code.schema.json`; this page explains
the fields and, more importantly, what the verifier actually checks.

## Why this shape

Two principles drive the format:

1. Everything cheap and trustless is mandatory and machine-checked. n, k,
   CSS commutation, check weight, and the distance upper bound are all hard
   arithmetic facts that the verifier confirms in milliseconds. You cannot
   submit a code whose claimed k is wrong, or whose checks do not commute.

2. Distance is split into a self-certifying upper bound and a separately
   earned exact tier. Computing a code's distance is NP-hard, so we do not
   ask the submitter to prove it from scratch. Instead you attach a witness:
   an explicit logical operator of the claimed weight. The verifier checks
   the witness is a real nontrivial logical, which certifies `d <= value`
   with no trust required. Claiming `d = value` exactly additionally requires
   server certification (a bounded exact solver or a verifiable certificate);
   until that lands, an exact claim is shown as an upper bound.

## Fields

- `schema_version`: `"0.1"` through `"0.8"` (0.2 added the optional
  `witness_provenance` block, 0.3 the optional `provenance.search_budget`
  and `locality.modules` blocks, 0.4 the `stabilizer` code type, 0.5 the
  list-of-points form of `circuit.ler`, 0.6 the optional `benchmark` block,
  0.7 the optional `architecture` block, 0.8 the top-level
  `transversal_gates` block; older files remain valid unchanged).
- `name`: human-readable, e.g. `"[[72,6,6]] generalized weight-6 planar BB code"`.
- `code_type`: `"CSS"` or `"stabilizer"` (0.4). The fields below describe a
  CSS entry; a stabilizer entry replaces `checks.X`/`checks.Z` with
  `checks.S` and `distance.X`/`distance.Z` with `distance.P`, and may not
  carry `circuit`. The schema enforces the split by `code_type`.
- `n`: physical qubit count. Must match the qubit indices used in `checks`.
- `k`: claimed logical qubit count. The verifier recomputes
  `k = n - rank(H_X) - rank(H_Z)` over GF(2) and requires an exact match.
- `checks.X`, `checks.Z`: the parity checks as sparse supports. Each is a list
  of checks; each check is the sorted list of distinct qubit indices (0-based,
  `< n`) it acts on. So `H_X` has `len(checks.X)` rows.
- `distance.d`: claimed code distance, must equal the minimum over the
  earned X and Z side distances.
- `distance.X`, `distance.Z` (both required):
  - `value`: claimed minimum weight of a nontrivial logical of that type.
  - `confidence`: `"upper_bound"` or `"exact"`.
  - `witness`: support of a logical operator of that Pauli type and weight
    `value`. An X-witness must lie in `ker(H_Z)` and outside `rowspace(H_X)`;
    the Z-witness mirrors it. This is what makes the upper bound trustless.
  - `witness_provenance` (optional; requires `schema_version: "0.2"`, and the
    schema enforces that; issue #611): who found this witness, when, and at
    what budget — `found_by` (list of `@handles`), `date`, `found_at_samples`,
    optional `survived_samples`, `tool`, and `seeds`. Refutation credit lives
    here, attached to the operator contributed, rather than in
    `provenance.authors`, which stays reserved for the code's constructors.
    The two budgets are deliberately separate because they are opposite kinds
    of evidence: `found_at_samples` is the budget the witness turned up at and
    says nothing about whether something lighter exists, while
    `survived_samples` is the largest budget a deep search has spent on this
    side without finding anything lighter — only a null result may write it.
    `survived_samples` is what actually constrains the distance and tells the
    next refuter the budget they need to beat; a deep sweep that finds nothing
    records its null result by raising it.
- `circuit` (optional; requires `schema_version: "0.2"`; RFC 0001, issue #505):
  the circuit tier. The entry additionally ships syndrome-extraction memory
  circuits under `circuits/<slug>/` — `memory_x.stim`, `memory_z.stim`; the
  `.dem` files are derived from the `.stim` by the verifier and are no longer
  committed — and claims a witness-backed circuit-level distance per basis.
  The tier is penalty-only: each basis's claim is
  clamped to the distance of the logical that memory protects, `d_Z` for the
  X memory and `d_X` for the Z memory (issue #4715), so the effective
  `d_circ`, the minimum over the bases, is `<= d`.
  - `d_circ.X`, `d_circ.Z`: per-basis claims, mirroring `distance.X/Z`:
    - `value`: claimed circuit-level distance of that basis's memory
      experiment; must equal `|witness|` and be at most `distance.Z.value`
      for `X` and `distance.X.value` for `Z`.
    - `confidence`: `"upper_bound"` (the only tier so far; an exact tier via
      MILP over `H_dem` is deferred future work).
    - `witness`: sorted 0-based indices of `error(...)` instructions in that
      basis's DEM derived from the committed `.stim`, counted in file order.
      The XOR of
      their detector sets must vanish (the fault set is undetected) and the
      XOR of their observable sets must not (it flips a logical) — the
      circuit-tier analogue of the low-weight logical the code tier stores.
  - `rounds`: noisy extraction rounds per memory circuit; must be `>= d`.
  - `stim_version`: the stim that derived the memory circuits; must equal the
    version pinned in `uv.lock` (the verifier re-derives the DEM from the
    committed `.stim` and requires an exact mechanism-for-mechanism match --
    probabilities only to float tolerance, since their last ulps are
    architecture-sensitive and the distance tier never reads them).
  - `ancilla_coordinates` (optional): one `[x, y]` per non-data qubit in
    circuit index order; required only for the geometric circuit tier
    (Phase B, not yet checked).
  - `contributed_by` (optional): `{by, date, method?}` crediting who
    contributed these circuits. Schedule credit lives here, beside the
    artifact, not in `provenance.authors` — the same separation
    `witness_provenance` and `locality.contributed_by` use — so adding a
    circuit tier to an existing entry never changes its author list. It is
    what binds a contributor who is not a listed author of the code:
    `verify/check_authorship.py` admits such a PR only when it adds a FIRST
    circuit block and credits the PR author here. Replacing an existing one
    stays with the code's listed authors, which matters more here than for a
    layout because the tier is penalty-only — a donated schedule can lower
    the entry's recorded `d_circ`, so leaving replacement to the authors
    leaves a mediocre donated schedule theirs to beat. The committed files
    under `circuits/<slug>/` are part of the same claim, so editing them is
    an edit to the entry whether or not the JSON moves.
  - Circuits must be memory experiments with the canonical noise recipe
    (`verify/circuit_verify.py` documents and enforces it mechanically);
    noise placement is not a submitter degree of freedom, the schedule is.
    Every TICK layer must be genuinely parallel (no qubit operated on twice
    in a layer): layer count controls idle-data noise, so this is what makes
    a schedule's claimed parallelism -- and the resulting d_circ -- honest.
  - `logicals` and `gates` (optional; issue #1850, stage 1): the legacy
    in-circuit form of the verified transversal-gate claims, also available
    without a circuit tier as the top-level `transversal_gates` block (schema
    0.8; see below). Checked over GF(2) by `verify/transversal_gates.py` and
    listed on the code page. Witness-backed and penalty-only: a verified gate
    is a listed property and never ranks; a wrong claim fails verification.
    A claim with a `logical_action` requires `logicals`; a block whose
    claims are all basis-free (below) may omit it.
    - `logicals`: `{X: [...], Z: [...]}`, k X-type and k Z-type logical
      representatives as sparse supports, the basis every gate claim is
      written in. `X_i` must lie in `ker(H_Z)`, `Z_i` in `ker(H_X)`, and
      `X_i` and `Z_j` must anticommute exactly when `i = j` (identity
      pairing, which also makes the basis independent modulo stabilizers).
      The claims name them `X0..X{k-1}` and `Z0..Z{k-1}`.
    - `gates`: a list of claims, each `{gate, permutation?, logical_action,
      name?, notes?}`. `gate` is `"permutation"` (a bare qubit permutation,
      then required), `"H"` or `"S"` (that Clifford on every qubit, composed
      with the optional permutation), `"CX"` (a CX from qubit `i` of one
      block, the control, to qubit `permutation[i]` of a second block, the
      target; identity pairing when omitted), `"match"` (issue #2894: a
      W <= 2 diagonal layer, `clifford` S on `support` with CZ on the
      matching `pairs`, or its SHS / CZ# mirror, then an optional
      `pauli_correction`; no permutation), `"diagonal"` (issue #19939,
      described below), or
      `"signed_s"` (issue #11702: XS on every qubit of `support_a` and
      XS^dagger on every qubit of `support_b`, two disjoint lists of
      distinct qubits, not both empty, identity elsewhere; no permutation).
      `permutation` lists the image of each qubit. `logical_action` maps
      each logical generator label to the list of generator labels whose
      product it is sent to; a generator
      not listed is claimed fixed, and a CX names the target block's
      generators with a prime (`X0'`, `Z0'`).
    - Verification: the gate must map every stabilizer generator into the
      stabilizer group (per block), and the image of every logical generator,
      reduced modulo stabilizers, must equal the claimed product. For `S`
      every X-check must have weight `0 mod 4`: `S` on every qubit sends `X`
      on a weight-`w` support to `i^w XZ` on it, a phase the GF(2) image
      cannot see, and for `w = 2 mod 4` the image is minus a stabilizer.
      For `signed_s` the GF(2) image is that of `S` on
      `support_a | support_b`, and the phases are checked per sublattice:
      `XS` sends `X` to `-i XZ` and `XS^dagger` sends it to `+i XZ`, so every
      X check `a` must satisfy `|a & support_b| - |a & support_a| = 0 mod 4`
      (a weight-6 check split 3/3 passes where uniform `S` fails); both send
      `Z` to `-Z`, so every Z check must overlap `support_a | support_b` on
      an even number of qubits. The
      action is checked up to stabilizers only: a logical factor the gate
      introduces belongs in the claim's product list. Phases are invisible
      to the GF(2) image, so `S` and `S^dagger` share a claim. A claim whose
      induced action fixes every logical operator is rejected as a code
      automorphism rather than a logical gate. Surgery gadgets (stage 2 of
      the issue) are not part of this field.
    - `pauli_correction` (optional, `match` only; issue #17705):
      `{X: [...], Z: [...]}`, a fixed Pauli layer applied after the match
      layer: X on the qubits of `X`, Z on the qubits of `Z`, and Y (up to a
      global phase) on a qubit in both. Both keys are required and each lists
      distinct qubits below `n`; one list may be empty, and a correction with
      both empty is refused (omit the field). Without it every check must
      keep phase `+1` under the layer itself. With it, each check picks up a
      further `-1` per anticommutation between the correction and the check's
      image under the layer, and the total must be `+1`, on the X checks and
      on the Z checks. So for `clifford` S an X check `a` needs
      `|a & support| + 2 (pairs inside a) + 2 (anticommutations) = 0 mod 4`,
      and a Z check, which the layer fixes, must overlap the `X` list evenly;
      SHS is the mirror. A correction changes signs only: it cannot repair a
      check sent to `+-i` times a stabilizer, and it changes no recorded
      action, because actions are modulo Paulis. A layer may be claimed once
      per block, so a second `match` claim that differs from an earlier one
      only by its correction is refused.
    - `diagonal` (issue #19939): `{gate: "diagonal", layer, level, width,
      name?, notes?}`, a layer of diagonal gates that may be non-Clifford.
      `layer` lists `{gate, qubits}` objects with gates `T`, `TDG`, `S`,
      `SDG`, `Z` (one qubit), `CS`, `CSDG`, `CZ` (two) and `CCZ` (three); a
      qubit may be in several gates, each gate is listed once per qubit set,
      and the gates on one set may not cancel. For example, the T layer of
      the [[8,3,2]] cube code, whose logical action is a CCZ:
      `{"gate": "diagonal", "level": 3, "width": 1, "layer": [{"gate": "T",
      "qubits": [0]}, {"gate": "TDG", "qubits": [1]}, ...]}`.
      - The layer multiplies the basis state `v` by `exp(2 pi i f(v) / 8)`.
        The verifier expands `f` over a basis of `ker(H_Z)` (independent X
        checks, then k logical X operators) and requires every coefficient
        mod 8 that involves an X check to be 0, which holds exactly when the
        layer preserves the code space. This is an exact check with phases.
      - `level` is the level of the logical action in the Clifford
        hierarchy: 3 when it is not Clifford, 2 when it is Clifford and not a
        Pauli. It must be the computed one. A layer that acts as a logical
        Pauli or the identity is refused.
      - `width` is the size of the largest block of qubits connected through
        shared gates, and must be the computed one. The layer is one step of
        depth 1 only if a gate on that many qubits is native. The report also
        says whether the listed gates are on disjoint qubits. The width is
        recorded, not limited, and no fault tolerance is claimed.
      - The logical action is recomputed, not stored, so `logical_action` and
        `permutation` are refused. The report gives the number of logical T,
        S, Z, CS, CZ and CCZ type coefficients, which depend on the logical
        basis (`logicals` when declared, otherwise one the verifier picks).
      - Limits: 4,000 gates per layer, 4 diagonal claims per entry, and at
        most 512 generators of `ker(H_Z)` (rank of `H_X` plus k). Two
        diagonal claims whose layers differ only by `Z` gates are refused as
        one gate claimed twice.
    - Basis-free claims: `logical_action` may be omitted. The claim then
      states only that the gate is a logical gate of the code, which is what
      the board shows and filters on. Preservation and the phase conditions
      are checked as above, and in place of the action check the verifier
      confirms, from the check matrices alone, that the gate moves some
      logical operator (an element of `ker(H_Z)` or `ker(H_X)`, on either
      block of a CX) outside its coset of the stabilizer group. No action is
      recorded. Prefer this form on a high-rate code: an explicit action is
      basis-dependent, and in an arbitrary basis it is a dense `k x k` table
      (about 2 MB for H and S on a `k = 438` entry, plus the basis itself).
  - `ler` (optional): the measured logical-error-rate tier, on
    the same committed circuits. `d_circ` is a floor; this is the rate a
    simulation actually sees, prefactors included. Since 0.5 each basis
    (`ler.X`, `ler.Z`) is a list of points, one per physical rate, so an
    entry carries a curve rather than one number (issue #1278); a 0.4 or
    earlier entry may still carry the single object at `p = 0.001`. Each
    point:
    - `p`: the physical rate of the canonical noise recipe, one of
      `0.01`, `0.005`, `0.002`, `0.001`. The committed circuit is at
      `0.001`; the circuit at another rate is the same recipe re-applied
      to the noiseless skeleton (`verify/ler_measure.py` does this). Rates
      are a fixed grid so entries are compared at equal `p`; the site never
      compares rates measured at different `p`. Rates must be distinct
      within a basis. A point whose per-shot failure fraction exceeds 1/2
      is saturated (the per-round conversion clamps at 1/2 whatever the
      circuit does) and is rejected: measure at a lower `p` instead. Which
      rates are informative depends on the code; the small early entries
      saturate at `0.01`, and the board's best codes return no failures at
      `0.001` in any affordable sample, which is what the grid is for.
    - `shots`, `failures`, `seed`: the measurement. The stim sampler is
      seeded, so (shots, seed, stim version) determine the sample; a shot
      fails when the point's decoder's predicted observable flips disagree
      with the sampled ones on any of the memory circuit's logical
      observables (a block failure per shot, over the k logicals of the
      protected basis). `failures >= 100` is the floor that matters:
      the tier exists to compare prefactors between schedules with equal
      d_circ, which differ by 1.2-2x, and 100 failures puts ~10% error on
      the claim so a factor-1.5 difference is resolvable. Better circuits
      pay more shots for the same floor; that is the price of claiming a
      smaller rate. Values at the minimum `rounds = d` also carry a
      10-30% time-boundary bias relative to the long-round limit; it is
      the same convention for every entry, so comparisons stand, but treat
      the absolute number accordingly.
    - `decoder`: which registry decoder measured the point, one of
      `verify/ler_tools.py`'s `DECODERS` (issue #5804): `"bposd-cs-10"`,
      the reference decoder (BP+OSD exactly as `decode/distance.py` pins
      it, with the DEM's own probabilities as the channel prior), which is
      the decoder the board's headline rate and the LER record read;
      `"bplsd-cs-10"` (BP+LSD, the same BP with localized statistics
      decoding at order 10); `"bp-ms-30"` (minimum-sum BP alone, 30
      iterations); and `"mwpm"` (pymatching on stim's decomposed model,
      admitted only on a circuit whose every mechanism decomposes into at
      most two detectors, which the verifier checks before replicating).
      A basis may carry one curve per decoder, at most one point per (rate,
      decoder); curves under different decoders are shown side by side and
      never compared with each other, on the entry page or in the frontier.
      Each id pins one implementation and parameter set, the versions being
      the dependency pins in `uv.lock`; adding or changing an id is a
      `verify/` change with its own review. Matching is pinned to the
      decomposed model for a reason: pymatching accepts an undecomposed DEM
      silently, dropping every mechanism above two detectors before
      decoding, so an MWPM number on the committed model answers an easier
      problem. Expect the reference decoder's values to read ~1.5x better
      than the decomposed-MWPM numbers familiar from the surface-code
      literature; that offset is BP+OSD seeing hyperedges whole, not an
      error, and it is why the two curves are kept apart.
    - `ler_per_round`, `ci95`: the per-round rate via the parity-aware
      conversion, `p_shot = (1 - (1 - 2 p_round)^rounds) / 2` inverted for
      `p_round` and clamped at `p_shot = 1/2`, and its Wilson 95% interval
      mapped through the same inversion; both must recompute exactly from
      `failures`/`shots`/`rounds`.
    - `convention` (optional): the name of the failure event and the
      per-round conversion above, `"v1"`, which is `CONVENTION` in
      `verify/ler_tools.py` (issue #7904). Rates measured under different
      definitions of either are not comparable, so the definition travels
      with the point, with the verifier's report, and with the weekly
      receipt. The measurement tools write it; a point without the field
      predates it, was measured under the same `v1`, and is read as such;
      the verifier refuses any other value. A change to either definition
      is a new name here, not an edit of the arithmetic.
    - Verification (`verify/ler_verify.py`) re-measures with an independent
      seed and rejects a point outside sampling error. The replica is sized
      to discriminate (a target expected-failure count, not a fixed shot
      count): when it cannot catch a factor-2 under-report with power, the
      point is unverifiable at that budget. At PR time the gate tries the
      points from the highest rate down inside 120 s per basis; the first
      point is the cheapest, since failures are most common there; an entry
      carrying curves under several decoders pays that budget once per
      decoder, and each decoder must verify one point. A point
      the budget cannot check is deferred, with every lower point, to the
      weekly post-merge replication (`verify/ler_replicate.py`, 30 minutes
      per point across three seeds), whose verdict per point lands as a
      receipt under `receipts/ler/<slug>.json` and shows on the entry page
      as verified, failed, or unverifiable, with `pending` until it lands;
      a failed or unverifiable point does not count, and the frontier is
      computed per `p` over verified points only. At least one point must
      verify at PR time or the claim fails as unverifiable within budget,
      so the tier's statistical meaning still wins over gate cost, and the
      cost of claiming a low-rate point moves off the PR and onto the
      weekly run. Two honest limits: the printed detection factor is the
      50%-power point of the difference statistic, so under-reports
      between it and the factor-2 admissibility bound sit in a gray zone
      where a lucky draw can survive (admissibility itself demands ~98%
      power at factor 2, so the zone is bounded); and the tier is
      decode-bound, so what the budgets admit is set by the point's
      decoder's speed on the entry's DEM, measured per entry rather than
      read off d. Statistical rather than bit-exact because BP is float
      arithmetic and cross-platform exactness is not a promise the board
      can keep; the gaming direction -- claiming a lower rate than the
      circuit earns -- is exactly what re-measurement detects.
- `transversal_gates` (optional; requires `schema_version: "0.8"`; issue #1850):
  verified transversal logical gates carrying the same `logicals` and `gates`
  fields, GF(2) verification, non-ranking status, and non-author credit rule
  as the in-circuit form above, but independent of the circuit tier so a CSS
  entry without committed memory circuits can still declare them. An entry
  carries either this top-level block or the legacy `circuit.logicals` /
  `circuit.gates` fields, not both; the block is CSS-only.
  - `logicals`: `{X: [...], Z: [...]}`, the symplectic logical basis the gate
    claims are written in, with the same pairing and feasibility checks as
    `circuit.logicals`.
  - `logicals` may be omitted when every claim is basis-free.
  - `gates`: the claimed transversal gates, each `{gate, permutation?,
    logical_action?, name?, notes?}`, with the same types and checks as
    `circuit.gates`. Gate claims are non-ranking facts about the code;
    non-author additions are bound through appended `provenance.notes` naming
    the PR author, while existing claims and the logical basis stay intact
    (`verify/check_authorship.py`).
- `locality` (optional): provide a layout and the verifier derives the locality
  class (`local-2d-single`, `local-2d-bilayer`, or `unrestricted`); omit it and
  the code is `unrestricted`.
  - `coordinates`: one `[x, y]` per qubit, indexed `0..n-1`, or one
    `[x, y, z]` per qubit for a 3D layout; every point in a layout has the
    same dimension (`coordinates_uniform_dimension`). The 2D-local classes
    need planar coordinates; a 3D layout gets the same cramming and spacing
    checks, lands in `unrestricted`, and is priced by the D = 3 geometric
    efficiency `g = 2 sqrt(2) kd/(n rho r^3)` (see TRACKS.md).
  - `layers`: physical layers (2 for a flip-chip bilayer, for example).
  - `modules` (optional, schema 0.3): one module id per qubit, indexed
    `0..n-1`, a non-negative integer naming the hardware module (chip,
    interconnected flip-chip module, photonically linked or shuttling zone)
    the qubit sits in. Ids need not be contiguous. When present, every qubit
    must carry one (`modules_cover_all_qubits`); the verifier then reports
    the checks whose support spans more than one module, the ports per
    module (the distinct other modules it shares a check with), and the
    qubits per module, and the code earns the Layer-3 flag `modular`. The
    field is independent of the coordinates, so it applies to a layout of
    any dimension, and neither the locality class nor any score reads it.
  - `interaction_radius`: claimed max check diameter in the layout; the
    verifier recomputes the true max check diameter and requires
    `measured <= claim`.
  - `contributed_by` (optional, schema 0.2): `{by, date, method?}` crediting
    who contributed this layout. Layout credit lives here, beside the
    artifact, not in `provenance.authors` — the same separation
    `witness_provenance` uses for refutation credit — so adding a layout to
    an existing entry never changes its author list, and it is what binds a
    first-layout contribution by someone who is not a listed author (see
    `circuit.contributed_by` for the same rule on circuits).
- `benchmark` (optional; requires `schema_version: "0.6"`; issues #4601 and
  #4603): one documented comparison of the entry against a surface-code
  baseline at matched logical count, for the Beat the Surface Code
  campaign's Tier B. Non-scoring: no track or ranking reads it, the board
  does not display it yet, and a wrong block fails the document, never the
  code.
  - `hardware_track`: one of `2d-nearest-neighbor`, `bounded-degree`,
    `long-range`, `biased-noise`, `bosonic-hybrid` (the tracks of issue
    #4601, each with its own surface-code baseline).
  - `noise_model`: `kind` (`circuit-level-depolarizing` is the campaign's
    common benchmark; `phenomenological`, `code-capacity`,
    `biased-circuit-level`, and `other` are recorded as such and do not
    support an operational claim), `p` in (0, 0.5], optional `bias` (eta,
    at least 1) and a one-line `description` of the recipe.
  - `surface_baseline`: exactly one of `slug` (a committed entry,
    `codes/<slug>.json`; the verifier checks that it exists and that its `k`
    is at least this entry's: `benchmark_baseline_on_board`,
    `benchmark_baseline_k`) or `patches: {"d": ...}` (k independent rotated
    patches of distance d, k d^2 data qubits in all, the baseline for a k
    with no single-code entry).
  - `decoder`: `name`, optional `implementation` (package and version, or
    repository @ commit) and `parameters`. Free-form: a benchmark names
    whatever decoder its operational claim was made with; when that is one
    of the `circuit.ler` registry decoders, give its registry id as `name`
    so the two blocks can be read together, but nothing couples them.
  - `resources.candidate`, `resources.baseline`: `data_qubits`,
    `ancilla_qubits`, optional `total_qubits`, `rounds`,
    `spacetime_volume`, `decoder_latency_us`. The verifier requires
    `candidate.data_qubits = n` (`benchmark_candidate_data_qubits`),
    `baseline.data_qubits` equal to the baseline entry's `n` or to k d^2
    (`benchmark_baseline_data_qubits`), and every `total_qubits` equal to
    its data plus ancilla counts (`benchmark_qubit_totals`).
  - `logical_error_rate`: `target` (the pL both experiments are sized to
    reach), `candidate`, optional `baseline`, all in (0, 0.5], `per`
    (`round` or `shot`), optional `shots`.
  - `status`: `documented`, the only value for now: the numbers are the
    submitter's, produced as `method` states. A `verified` status,
    reproduced by the repository's own tooling, waits for that tooling
    (issue #4601, Level 2).
  - `method` (up to 1000 characters): simulator, schedule source, where the
    baseline's numbers come from, and where the write-up lives.
  - `date` (optional) and `contributed_by` (optional; required when the
    contributor is not a listed author: `verify/check_authorship.py` binds a
    PR that adds a first `benchmark` block through it, as for a layout or a
    circuit tier).
  The verifier records the reading in `computed.benchmark`: the baseline's
  `n` and `k`, both qubit totals, their ratio, and whether the candidate
  meets the target with fewer physical qubits (`beats_baseline`). Recorded,
  not ranked.
- `architecture` (optional; requires `schema_version: "0.7"` and a
  `benchmark` block; issues #4601 and #4674): what fault-tolerant
  computation on the code costs beyond the transversal gates of
  `transversal_gates` or legacy `circuit.gates`, for the Beat the Surface
  Code campaign's Tier C. It
  inherits the benchmark block's hardware track, noise model, decoder, and
  surface-code baseline. Non-scoring, not displayed, and a wrong block fails
  the document, never the code. At least one of the three parts is present.
  - `gadgets`: up to 32 operations on blocks of this code, each with `kind`
    (`lattice-surgery`, `code-switching`, `teleportation`, `gauge-fixing`,
    `other`), `operation` (what it implements), `blocks` (blocks of this
    code it acts on), optional `partner` (the board entry switched to or
    merged with; `architecture_partner_on_board`), `fault_distance` (at most
    `d`: `architecture_gadget_fault_distance`), `resources` (a resource
    count whose `data_qubits` is at least `blocks` times `n`:
    `architecture_gadget_data_qubits`, with totals adding up:
    `architecture_qubit_totals`), optional `logical_error_rate`,
    `reference`, and `notes`.
  - `magic_states`: the non-Clifford supply, per factory: `protocol`
    (`injection`, `distillation`, `cultivation`, `code-switching`, `other`),
    `state` (`T`, `CCZ`, `Y`, `other`), optional `qubits_per_factory`,
    `rounds_per_state`, `input_error_rate`, and `output_error_rate`, which
    a distillation or cultivation protocol must lower
    (`architecture_magic_state_gain`).
  - `algorithm_estimate`: one `workload` costed on both sides at the same
    `logical_qubits` and `logical_error_rate_target`, optional
    `non_clifford_count` and `baseline_patch_distance` (when the computation
    needs a larger patch than the memory benchmark used). `candidate` and
    `baseline` each give `code_blocks`, `physical_qubits`, and optionally
    the `logical_qubits` held (the workload's when omitted), `factories`,
    `runtime_rounds`, and `spacetime_volume`. The verifier requires each
    side's blocks to encode the logical qubits they hold
    (`architecture_blocks_cover_logical_qubits`, with this entry's `k` and
    the baseline's `k`), each side's physical count to cover its blocks'
    data qubits (`architecture_physical_qubits_cover_blocks`, with `n` and
    the baseline's `n`), and the candidate's factories to fit
    (`architecture_factory_footprint`, with `qubits_per_factory`).
  - `status` (`documented`, as for `benchmark`), `method` (up to 1000
    characters: the constructions and their sources, the model behind each
    error rate, how the baseline was costed, where the write-up lives),
    optional `date` and `contributed_by` (required for a non-author's first
    `architecture` block; the binding needs the `benchmark` block to exist
    already).
  The verifier records the reading in `computed.architecture`: each
  gadget's kind, blocks, fault distance, and qubit total, the magic-state
  protocol and output rate, and the estimate's physical qubits on both
  sides with their ratio (and the spacetime ratio when both volumes are
  given). Recorded, not ranked.
- `provenance`: `authors`, `construction` (how it was built), optional
  `references`, `date`, `notes`, `model`, `harness`.
  - `authors` names the human account(s) responsible: GitHub `@handles` (the
    PR opener must be listed) and/or plain human names; never a model, harness,
    or tool name.
  - `model` is self-reported: the exact AI model and version that produced the
    code/search (a list for an ensemble), or `"human"` only when a person
    produced it. Required when a new entry is filed (the merge gate refuses an
    empty value); a staged candidate's model is preserved rather than replaced
    by a promoter's. Recognised spelling aliases are canonicalized by
    `verify/attribution.py`. `harness` names the tooling that ran the model
    separately; known suffixes such as `(Claude Code)` move there automatically.
  - `origin`: `"baseline"` for a literature seed or `"submission"` for a code
    contributed through the challenge. This is provenance, not a novelty claim.
  - `novelty`: optional literature status for submissions:
    `"unknown"` (not audited), `"known_parameters"` (the `[[n,k,d]]` parameter
    set exists in the literature, though this entry may improve weight, layout,
    or construction details), or `"new_parameters"` (claimed novel after review;
    not a verifier-proved fact).
  - `search_budget` (optional; requires `schema_version: "0.3"`): what the
    search that produced this code cost, self-reported and unchecked (there
    is nothing trustless to check). All fields optional: `candidates_screened`
    (codes built and screened before this one), `ris_trials_per_side` (the
    deepest RIS budget spent per side on this code during the search),
    `cpu_hours`, `gpu_hours`, `llm_tokens` (an object keyed by model name as
    in `provenance.model`, value the integer token count, input and output
    combined), `wall_clock_hours`, `tool` (the search harness) and `notes`
    (what the numbers cover and leave out). It is about the code search, not
    the witness search: `witness_provenance.found_at_samples` budgets one
    operator, this budgets the discovery. `./qldpc submit` fills it from the
    `--budget-*` flags or `--budget-json`. The site can show it on the detail
    page and the research log can aggregate it, so the cost of a
    frontier-advancing code becomes comparable across entries and over time.
  - `clifford_relabel_of` (optional; issue #2802): the slug of a board entry
    this code is a Clifford image of under a Clifford acting on blocks of
    qubits. Such an image has the same `n`, `k`, and code space as its parent,
    so its distance was bought with check weight and its `kd^2/n` is not a
    construction result. The verifier checks the parent exists with the same
    `n` and `k`, refuses `novelty: "new_parameters"` beside it, and the board
    marks the entry. `clifford_block_size` (optional, integer >= 2) records
    the block size. Only the single-qubit case is detected automatically;
    declaring the block case is the submitter's duty.
  - `derived_from` (optional; issue #19522): `{"entry": "codes/<slug>.json",
    "operation": "<name>"}`, the board entry this code was built from and the
    operation. A new entry whose `construction` names a board entry (a
    `codes/<slug>.json` path other than its own) must carry it, unless it
    carries `clifford_relabel_of`; one that names an entry only to compare
    with it or credit it moves that path to the note or `references`.
    `verify/check_derived.py` checks, on new entries only, that the parent is
    on the board (the base branch, or added by the same PR) and that `n` and
    `k` fit the operation:

    | operation | what it is | checked |
    |---|---|---|
    | `halve` | symplectic halving or mirror fold (X-SYMPLECTIC-HALVE) | n = parent n / 2, k = parent k / 2 |
    | `double` | symplectic doubling (X-SYMPLECTIC-DOUBLE) | n = 2 parent n, k = 2 parent k |
    | `lift` | cover or lift of the parent code itself by a group of order m (A-COVER) | n = m parent n, m >= 2 |
    | `shorten` | qubits removed (shortening, contraction, site projection, E-PEEL, E-GRAFT), checks added to repair or not | n < parent n |
    | `puncture` | qubits removed by puncturing (E-PUNCTURE), checks added to repair or not | n < parent n |
    | `check_deletion` | checks removed, qubits kept (C-DELETE-CHECK) | n = parent n, k >= parent k |
    | `check_addition` | checks added, qubits kept (C-ADD-CHECK) | n = parent n, k <= parent k |
    | `template` | the parent's base matrix, template, pairing or support pattern reused at new parameters (a new lift period, new shifts, a new fold) | the parent only |
    | `other` | anything else (copies glued, a concatenation, a check split, a deformation, several steps) | the parent only |

    Where k is not listed, it is not fixed by the operation and is not
    checked. The check cannot tell a derived code from an independent one, so
    the requirement rests on what the construction text names. The field names
    the parent as it was when the entry was filed; a later rename of the
    parent does not change it. `./qldpc submit --derived-from
    codes/<parent>.json:<operation>` and `research/kit/promote.py`'s
    `evidence.derived_from` fill it.
- `family` (optional): the construction family, a Layer-2 tag from a fixed
  vocabulary (`bivariate-bicycle`, `generalized-bicycle`, `2bga-coset`,
  `hypergraph-product`, `lifted-product`, `balanced-product`, `quantum-tanner`,
  `tile`, `topological`, `other`). It cannot be recovered from `H`, so it is a
  filter only, never a ranking. See `../TRACKS.md`.
- `tracks`: deprecated and ignored for ranking. Track membership (the locality
  and weight classes) is computed by the verifier from `H` and the layout; this
  self-declared field is kept only for backward compatibility. See `../TRACKS.md`.

## Stabilizer codes

A general stabilizer code (`code_type: "stabilizer"`, `schema_version:
"0.4"`) has no X and Z sides. It is given by its binary symplectic matrix
`S = (A | B)`, one row per generator, and one Pauli-weight distance side.

- `checks.S`: the generators, each `{"X": [...], "Z": [...]}`: the sorted
  qubit indices carrying an X factor and those carrying a Z factor, so
  generator `i` is `X^{A_i} Z^{B_i}`. A qubit in both lists carries `Y`. At
  least one list is nonempty; each list is capped at 32 entries and the
  check weight, `|A_i union B_i|` (the qubits the generator acts on, a `Y`
  once), at the same 32 as a CSS check. `checks.X` and `checks.Z` are
  forbidden on a stabilizer entry, and `checks.S` on a CSS one.
- The verifier checks isotropy, `A B^T + B A^T = 0` over GF(2)
  (`stabilizer_commutation`, the general form of CSS commutation), computes
  `k = n - rank S` (`k_matches_claim`), and rejects a submission whose every
  generator is pure X or pure Z (`stabilizer_code_is_not_css`): that is a
  CSS code and must be typed `CSS`, so the CSS entries keep their per-side
  semantics. It likewise rejects a submission whose generators all become
  pure under single-qubit Cliffords on some qubits
  (`stabilizer_code_is_not_locally_css`): the report's `css_equivalent`
  names the qubits, the Clifford on each (the images of X, Y, Z), and the
  CSS image's X/Z checks (and, when every generator is already pure up to
  that Clifford, the generators that become X-type), which is the CSS image
  to submit instead.
- `distance.P` (required; `distance.X` and `distance.Z` forbidden):
  - `value`: the claimed minimum Pauli weight of a nontrivial logical
    operator. `distance.d` must equal it (`d_matches_pauli_side`).
  - `confidence`: `"upper_bound"` or `"exact"`. `verify/` has no Pauli-weight
    certifier, so `exact` is accepted as `upper_bound`
    (`distance_P_exact_flagged`), as CSS claims were before certification
    existed. The certification sweep's tropidist backend
    (`research/certs/tropidist_certify.py`) files the solver-level
    certificate the site honors.
  - `witness`: one Pauli operator `{"X": [...], "Z": [...]}`. It must
    commute with every generator (lie in the normalizer, `ker (B | A)`), lie
    outside the row space of `S`, and have Pauli weight
    `|supp X union supp Z|` equal to `value` (`distance_P_witness`). The
    Hamming weight over the `2n` symplectic bits is not the distance: a `Y`
    counts once, and the report says how many `Y` factors the witness has.
  - `witness_provenance`: as for a CSS side.
- `circuit` is accepted on a stabilizer entry with the same block shape.
  The memories are gadget experiments: ancillas measure a stabilizer basis
  each round (comparison detectors, trailing round after readout), logical
  observables are read by repeated flagged ancilla gadgets, each basis's
  `d_circ` is clamped at the Pauli distance `d`, and transversal-gate
  claims (`gates` / `logicals`, or top-level `transversal_gates`) remain
  CSS-only. The `X_code_binding` /
  `Z_code_binding` checks bind each file to the code by what it physically
  measures, never by gate labels:
  - Gate set. The only two-qubit gates are `CX` and `CZ`. A data qubit
    (index `< n`) appears only as the target of an ancilla-controlled `CX`
    or in a `CZ` with an ancilla: no data-data gate, no `CX` with a data
    control, no single-qubit gate on data, no reset of a data qubit after a
    gate has acted on it (data is reset only in the preparation layer),
    and no measurement of data. The
    diagonal phase gates `I`, `X`, `Y`, `Z`, `S`, `S_DAG` are allowed on
    ancillas only (they correct the phase of `Y` factors). Resets and
    measurements are `R` / `RX` / `M` / `MX`, as for every circuit.
  - Records. The operator a record measures is derived by Heisenberg
    back-propagation: from `Z` (`M`) or `X` (`MX`) on the measured ancilla,
    the Pauli is conjugated backwards through every gate to that ancilla's
    most recent reset. A reset met on the way must stabilize the component
    it removes (`Z` at `R`, `X` at `RX`; the circuit start counts as `R` on
    every qubit), or the record is random and refused. An earlier
    measurement in the same basis fixes its component, and the record then
    reads the rest XOR that earlier record (the prep check of a reused
    gadget ancilla); an anticommuting one is refused. At the ancilla's
    reset the operator must have no support off the data; its data part is
    what the record measures. An ancilla reset in `|0>` that only controls
    `CX` / `CZ` onto the data therefore measures the identity, whatever
    its gate list.
  - Syndrome. A record is a fresh measurement of a stabilizer generator
    when its own data part, before the XOR with the earlier records it
    depends on, equals the record's effective operator (so those records
    read nothing, a prep check), is nonzero, and lies in the row space of
    `S`. The circuit may measure any spanning basis of `S` each round, not
    only the rows of `rref(S)`. A re-measured ancilla with no new coupling
    has a zero fresh part and earns no round. The storage interval ends at
    the earliest data coupling that acts on the back-propagated Pauli of
    any observable record or of any earlier record it depends on: a
    readout gadget reread later, or measured later than its coupling, still
    ends storage at that coupling, because data errors after it never reach
    the output. `rounds` is the largest `t` for which the operators freshly
    measured at least `t` times before that point span `S` (equivalently,
    some basis of `S` is freshly measured `t` times); the declared value
    must equal it, so moving the logical readout early, rereading old
    syndromes, or deferring the readout measurement shortens the credited
    memory rather than passing it.
    Consecutive fresh measurements of the same operator need a comparison
    detector, and the fresh operators measured after the last observable
    record must span `S` (the trailing round).
  - Observables. Exactly `0..k-1`; each observable's operator (the XOR of
    its records' operators) must commute with `S`, lie outside its row
    space, and the `k` of them must be independent modulo `S`. Each needs
    a repeat detector: its records plus two more whose operators XOR to
    the same logical.
  - Both memories (`memories_span_logicals`). The `X` / `Z` label is not a
    readout basis here, so the two files' observables together must span
    every logical class: `rank(S + obs_X + obs_Z) = rank(S) + 2k`.
  A schedule whose gadgets interleave on shared data so that a record's
  walk still touches another ancilla at its reset is refused even if it
  is a valid measurement; gadgets packed onto pairwise-disjoint data
  supports share layers and always bind, as sequential gadgets do (what
  `research/circuit_autogen.py` builds).
- `locality`, `provenance`, `family`, and the slug `n-k-d.json` are
  unchanged. The locality class is computed over the generator supports.
- Identity. The exact-duplicate fingerprint is `rref(S)`; the
  permutation-invariant signature is the Weisfeiler-Leman refinement of the
  qubit/generator graph with every edge labeled X, Z, or Y. If a Hadamard on
  some qubit subset would make every generator pure, the verifier reports
  that subset and the fingerprint and signature of the CSS code it maps to
  (`css_equivalent`, `local_hadamard_css_equivalent`); the dedup gate then
  marks a match with a board entry as a duplicate of it (not a rejection).
- Refutation. The distance gate runs the random-information-set search on
  the normalizer, scored by Pauli weight, and the accelerated pass on the
  symplectic doubling `H'_X = (A | B)`, `H'_Z = (B | A)` (a CSS code on `2n`
  qubits whose Hamming weight bounds the Pauli weight from above), re-scoring
  every find by Pauli weight before it counts.
- Ranking. Stabilizer codes form a separate leaderboard: novelty, dominance,
  and records are computed among stabilizer codes only (`TRACKS.md`).

`./qldpc submit` builds such an entry from an `.npz` holding `s` (an
`m x 2n` array `(A | B)`) or `a` and `b`.

## Distance certificates: an external formal proof

A distance certificate (`certs/<slug>.json`, schema
`schema/cert.schema.json`) earns its `verification.level` only from a check
the challenge runs itself: `solver` or `proof_log`. A machine-checked proof
in Lean, Coq or another proof assistant is attached as an optional,
top-level `formal_reference`, a pinned pointer that readers can follow and
that nothing here ever builds:

```json
"formal_reference": {
  "repo": "github.com/owner/repo",
  "commit": "0123456789abcdef0123456789abcdef01234567",
  "theorem": "Code72.distance_eq_6",
  "checker": "Lean 4 v4.34.0",
  "axioms": ["propext", "Classical.choice", "Quot.sound"],
  "build": "lake build",
  "note": "optional, up to 500 characters"
}
```

- `repo` is a github.com repository (`owner/repo`, `github.com/owner/repo`
  or `https://github.com/owner/repo`), `commit` a full 40-character
  lower-case SHA, and `theorem` and `checker` non-empty strings; `axioms`,
  `build` and `note` are optional, and no other field is accepted.
- It is never evidence. `d_exact`, `d_lower`, the level and the ranking
  ignore it, and an exact certificate that carries one must still close every
  side through its own check (`verify/check_certs.py`).
- CI never clones the repository or runs `build`; `axioms` and `build` are
  the author's report, shown as they are.
- The code page shows it as "Formal proof (external, not checked by the
  challenge)", with the repository, the short commit, the theorem and the
  checker.
- It is attached with an ordinary certs/ pull request (Tier 0). Admission
  of a repository to `verify/formal_repos.py` is no longer the route for a
  new proof.

`verification.level: formal` is deprecated. CI clones the repository such a
certificate records and runs its `build` command, which runs third-party
code on the project's runners. Existing formal certificates stay valid until
they are re-certified in-house; then the level is removed (issue #2996). Do
not file a new one.

## What the verifier reports

`python verify/qldpc_verify.py codes/<your-entry>.json` prints a JSON report:
per-check pass/fail, the computed `n, k, ranks, max_check_weight,
interaction_radius`, and an `earned_distance` block giving the tier each side
actually earned (an `exact` claim shows as `upper_bound` here and is flagged
for server certification). Exit code 0 iff every required check passes.

## Public CI limits

The public submission path has generous resource limits so malformed or hostile
JSON cannot force unbounded dense-matrix allocation in CI. Current automatic
limits are:

- JSON file size: 5 MB.
- `n <= 700`, or `n <= 1000` with max check weight `w <= 8` and claimed `d <= 40` (the verification-budget cap; raise-only; `qldpc_verify.admissible(n, w, d)`).
- At most 10000 X-checks and 10000 Z-checks.
- Max check weight 32 (issue #249: beyond this, validating a claim is not practical, and weight 32 is already beyond near-term hardware).
- At most 200000 total support entries across all checks.
- At most 1000 locality coordinate entries.
- Dense verifier intermediates capped at 50000000 cells.
- Circuit tier: at most 25000 DEM error mechanisms per memory circuit
  (verification-budget rule: the refutation gate must be able to search the
  DEM; raise-only as the search stack improves).

These are far above the current board entries. A larger code should be handled
through a maintainer-run path until the verifier is sparse end-to-end.

## Conventions and gotchas

- A repeated qubit index within a single check is rejected (it would XOR
  away and silently change the code).
- Store `interaction_radius` as the exact measured value, not a rounded one;
  a value rounded down below the true diameter will fail the `<=` check.
- Both distance sides are required for a CSS code. The verifier earns the
  global `d` only when both witnesses validate and `distance.d = min(dX, dZ)`.
  A stabilizer code has the single side `P` and `distance.d = P.value`.
