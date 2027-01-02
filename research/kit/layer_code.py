"""Explicit two-sheet layer-code realization.

Implementation of SI.1 "The explicit two-sheet realization" of
arXiv:2612.11822 (Katoch 2026), which itself realizes the layer-code
construction of Williamson & Baspin, arXiv:2309.16503 / Nat Commun 15, 9528
(2024): a CSS input code is turned into a 3D-local CSS code whose checks are
surface-code stars and faces on sheets of a cubic lattice, joined by junction
and wall rules determined by the input Tanner graph. Developed and calibrated
against the papers' own instances in campaign layer-codes-2612-11822 (its
REPORT.md records the negative result that drove the campaign); this module
is the reusable constructor that campaign left behind.

Conventions (SI.1, eqs. explicit-coords):
  Y_q = s*q (q = 1..n_in), X_j = s*(j+1) (j = 0..m_Z-1), Z_i = s*(i+1)
  (i = 0..m_X-1), L_x = s*(m_Z+1), L_z = s*(m_X+1).

The spacing s is a locality parameter: s >= 2 keeps every output check inside
a unit L-infinity ball (what the 3D-local tracks would price), while s = 1 is
the admissible compressed spacing for the unrestricted cell, where no layout
is required and every output property but locality survives unchanged.

Sheets (each an edge surface code; one qubit per unit edge; stars on vertices,
faces on unit squares):
  D_q  data sheet, plane y=Y_q, 0<=x<=L_x, 0<=z<=L_z; rows z=0, L_z carry no
       x-edges and no stars.
  C_j  Z-check sheet, plane x=X_j, Y_{q1}<=y<=Y_{qk}; rows z=0, L_z carry no
       y-edges and no stars; first and last z-edge columns are the shared
       z-lines of D_{q1}, D_{qk}.
  A_i  X-check sheet, plane z=Z_i, Y_{q1}<=y<=Y_{qk}, 0<=x<=L_x; every vertex
       carries a star.

Junction rules (each XORs one qubit into one check, GF(2) semantics):
  (Z) q=q_t^{(Z_j)}, vertices u=(X_j,Y_q,z) of the z-line:
      D_q star at u gains c_y(u) if t<k, c_y(u-y) if t=k;
      middle incidences: C_j face [Y_q,Y_q+1]x[z,z+1] gains d_z(u).
  (X) q in supp X_i, vertices u=(x,Y_q,Z_i) of the x-line:
      A_i star at u gains d_z(u); D_q face [x,x+1]x[Z_i,Z_i+1] gains a_x(u).

Wall rules on the crossing line l_ij of C_j and A_i (overlap [l,h] of their
y-ranges): the A_i star at (X_j,y,Z_i) gains sigma_y * c_z(X_j,y,Z_i) and the
C_j face [y,y+1]x[Z_i,Z_i+1] gains tau_y * a_y(X_j,y,Z_i); (sigma,tau) solve
the commutation conditions (Lemma "Commuting checks and point defects"),
solvable iff |supp X_i ∩ supp Z_j| is even -- always true for a CSS input.

At C_j's shared columns (y = Y_{q1}, Y_{qk}) there is no own z-edge; the wall
qubit there is the shared data z-edge of D_{q1}/D_{qk}.

Guarantees (proved in SI.1): all checks commute; max check weight <= 6; every
qubit in at most three checks of each type; k_out = K_in exactly; distance
d_X >= (L_x+1) * mu_X and d_Z >= L_z * mu_Z, where mu is the piece number
(min number of unit vectors e_q and check prefixes summing to a nontrivial
logical of the input).
"""

from __future__ import annotations

import numpy as np

# ---------------------------------------------------------------------------
# small GF(2) helpers


def gf2_rank(mat: np.ndarray) -> int:
    """Rank of a 0/1 matrix over GF(2) (row reduction)."""
    m = mat.copy() % 2
    rows, cols = m.shape
    r = 0
    for c in range(cols):
        piv = None
        for i in range(r, rows):
            if m[i, c]:
                piv = i
                break
        if piv is None:
            continue
        m[[r, piv]] = m[[piv, r]]
        for i in range(rows):
            if i != r and m[i, c]:
                m[i] ^= m[r]
        r += 1
        if r == rows:
            break
    return r


def _solve_gf2(eqs: list[tuple[dict[int, int], int]], nvars: int) -> dict[int, int] | None:
    """Solve a list of (coeff dict over unknown ids, rhs) equations over GF(2).

    Returns a solution dict (free variables set to 0) or None if inconsistent.
    """
    rows = []
    for coeffs, rhs in eqs:
        row = np.zeros(nvars + 1, dtype=np.uint8)
        for v, c in coeffs.items():
            if c:
                row[v] ^= 1
        row[nvars] = rhs & 1
        rows.append(row)
    if not rows:
        return {}
    mat = np.array(rows, dtype=np.uint8)
    piv_of_col: dict[int, int] = {}
    r = 0
    n_rows = mat.shape[0]
    for col in range(nvars):
        piv = None
        for i in range(r, n_rows):
            if mat[i, col]:
                piv = i
                break
        if piv is None:
            continue
        mat[[r, piv]] = mat[[piv, r]]
        for i in range(n_rows):
            if i != r and mat[i, col]:
                mat[i] ^= mat[r]
        piv_of_col[col] = r
        r += 1
    # consistency: rows with no pivot column must have zero rhs
    for i in range(r, n_rows):
        if mat[i, :nvars].sum() == 0 and mat[i, nvars]:
            return None
    sol = {v: 0 for v in range(nvars)}
    for col, rr in piv_of_col.items():
        sol[col] = int(mat[rr, nvars])
    return sol


# ---------------------------------------------------------------------------


class LayerCodeBuildError(RuntimeError):
    pass


def _supports(mat: np.ndarray) -> list[list[int]]:
    return [sorted(np.flatnonzero(row).tolist()) for row in mat]


def build_layer_code(
    HX: np.ndarray,
    HZ: np.ndarray,
    *,
    order: list[int] | None = None,
    s: int = 2,
    verify: bool = True,
) -> dict:
    """Build the explicit two-sheet layer code for a CSS input (HX, HZ).

    HX (m_X, n_in), HZ (m_Z, n_in): 0/1 arrays with HX @ HZ.T % 2 == 0.
    Weight-0/1 rows are dropped (SI.1 requires every check of weight >= 2).
    ``order`` is the qubit order (a permutation of range(n_in)); the data
    sheets are laid out in this order, which controls both the output size
    (check spans) and the piece number (SI.1, "Piece number and the order of
    the data sheets").

    Returns a dict with keys:
      HX, HZ          output check matrices (np.uint8, stars / faces)
      n, k, K_in      output size, encoded qubits, input K
      w               max output check weight
      L_x, L_z        lattice extents
      coords          per-qubit [x, y, z] lattice position (edge midpoint)
      mu_x, mu_z      piece numbers (None when k_out == 0)
      meta            diagnostics
    """
    if s < 1:
        raise ValueError("s >= 1 required")

    HX = (np.asarray(HX) % 2).astype(np.uint8)
    HZ = (np.asarray(HZ) % 2).astype(np.uint8)
    # drop degenerate rows (weight 0/1): they are trivial or gauge
    HX = HX[HX.sum(axis=1) >= 2]
    HZ = HZ[HZ.sum(axis=1) >= 2]
    m_X, n_in = HX.shape
    m_Z = HZ.shape[0]
    if not (HX.astype(np.int64) @ HZ.astype(np.int64).T % 2).max(initial=0) == 0:
        raise LayerCodeBuildError("input is not CSS: HX @ HZ.T != 0")

    if order is None:
        order = list(range(n_in))
    if sorted(order) != list(range(n_in)):
        raise ValueError("order must be a permutation of range(n_in)")
    HX = HX[:, order]
    HZ = HZ[:, order]

    X_supp = _supports(HX)  # 0-based qubit positions
    Z_supp = _supports(HZ)
    K_in = n_in - gf2_rank(HX.astype(np.int64)) - gf2_rank(HZ.astype(np.int64))

    # ---- coordinates -------------------------------------------------------
    # 1-based qubit index q -> Y_q = s*q.  Position p (0-based) -> Y = s*(p+1).
    Y = [s * (p + 1) for p in range(n_in)]
    Xj = [s * (j + 1) for j in range(m_Z)]
    Zi = [s * (i + 1) for i in range(m_X)]
    L_x = s * (m_Z + 1)
    L_z = s * (m_X + 1)

    # ---- qubits ------------------------------------------------------------
    qubits: list[tuple] = []
    index_of: dict[tuple, int] = {}

    def add_q(key) -> int:
        idx = index_of.get(key)
        if idx is None:
            idx = len(qubits)
            index_of[key] = idx
            qubits.append(key)
        return idx

    # data sheet D_p (p = 0-based position; Y[p] = Y_{p+1} in 1-based)
    for p in range(n_in):
        for x in range(L_x + 1):
            for z in range(L_z):
                add_q(("Dz", p, x, z))
        for x in range(L_x):
            for z in range(1, L_z):
                add_q(("Dx", p, x, z))
    # Z-check sheet C_j
    for j, supp in enumerate(Z_supp):
        a, b = supp[0], supp[-1]  # 0-based first / last incidence positions
        Ya, Yb = Y[a], Y[b]
        for y in range(Ya, Yb):
            for z in range(1, L_z):
                add_q(("Cy", j, y, z))
        for y in range(Ya + 1, Yb):  # own columns (shared excluded)
            for z in range(L_z):
                add_q(("Cz", j, y, z))
    # X-check sheet A_i
    for i, supp in enumerate(X_supp):
        a, b = supp[0], supp[-1]
        Ya, Yb = Y[a], Y[b]
        for x in range(L_x):
            for y in range(Ya, Yb + 1):
                add_q(("Ax", i, x, y))
        for x in range(L_x + 1):
            for y in range(Ya, Yb):
                add_q(("Ay", i, x, y))

    n_out = len(qubits)

    # ---- checks ------------------------------------------------------------
    stars: dict[tuple, set[int]] = {}
    faces: dict[tuple, set[int]] = {}

    def star(key, sup: set[int]):
        stars[key] = sup

    def face(key, sup: set[int]):
        faces[key] = sup

    # data stars: vertices (x, Y_p, z), x in 0..L_x, z in 1..L_z-1
    for p in range(n_in):
        for x in range(L_x + 1):
            for z in range(1, L_z):
                sup = {index_of[("Dz", p, x, z - 1)], index_of[("Dz", p, x, z)]}
                if x >= 1:
                    sup.add(index_of[("Dx", p, x - 1, z)])
                if x <= L_x - 1:
                    sup.add(index_of[("Dx", p, x, z)])
                star(("SD", p, x, z), sup)
    # data faces: [x,x+1] x [z,z+1]
    for p in range(n_in):
        for x in range(L_x):
            for z in range(L_z):
                sup = {index_of[("Dz", p, x, z)], index_of[("Dz", p, x + 1, z)]}
                if z >= 1:
                    sup.add(index_of[("Dx", p, x, z)])
                if z + 1 <= L_z - 1:
                    sup.add(index_of[("Dx", p, x, z + 1)])
                face(("FD", p, x, z), sup)
    # C stars: interior columns only (shared columns' stars are merged into
    # the data stars, which pick up the c_y junction qubits instead)
    for j, supp in enumerate(Z_supp):
        a, b = supp[0], supp[-1]
        Ya, Yb = Y[a], Y[b]
        for y in range(Ya + 1, Yb):
            for z in range(1, L_z):
                sup = {
                    index_of[("Cy", j, y - 1, z)],
                    index_of[("Cy", j, y, z)],
                    index_of[("Cz", j, y, z - 1)],
                    index_of[("Cz", j, y, z)],
                }
                star(("SC", j, y, z), sup)
    # C faces: [y,y+1] x [z,z+1]; z-edges at shared columns are the data qubits
    for j, supp in enumerate(Z_supp):
        a, b = supp[0], supp[-1]
        Ya, Yb = Y[a], Y[b]
        for y in range(Ya, Yb):
            for z in range(L_z):
                sup = set()
                for c in (y, y + 1):
                    if c == Ya:
                        sup.add(index_of[("Dz", a, Xj[j], z)])
                    elif c == Yb:
                        sup.add(index_of[("Dz", b, Xj[j], z)])
                    else:
                        sup.add(index_of[("Cz", j, c, z)])
                if z >= 1:
                    sup.add(index_of[("Cy", j, y, z)])
                if z + 1 <= L_z - 1:
                    sup.add(index_of[("Cy", j, y, z + 1)])
                face(("FC", j, y, z), sup)
    # A stars: every vertex
    for i, supp in enumerate(X_supp):
        a, b = supp[0], supp[-1]
        Ya, Yb = Y[a], Y[b]
        for x in range(L_x + 1):
            for y in range(Ya, Yb + 1):
                sup = set()
                if x >= 1:
                    sup.add(index_of[("Ax", i, x - 1, y)])
                if x <= L_x - 1:
                    sup.add(index_of[("Ax", i, x, y)])
                if y > Ya:
                    sup.add(index_of[("Ay", i, x, y - 1)])
                if y < Yb:
                    sup.add(index_of[("Ay", i, x, y)])
                star(("SA", i, x, y), sup)
    # A faces
    for i, supp in enumerate(X_supp):
        a, b = supp[0], supp[-1]
        Ya, Yb = Y[a], Y[b]
        for x in range(L_x):
            for y in range(Ya, Yb):
                sup = {
                    index_of[("Ax", i, x, y)],
                    index_of[("Ax", i, x, y + 1)],
                    index_of[("Ay", i, x, y)],
                    index_of[("Ay", i, x + 1, y)],
                }
                face(("FA", i, x, y), sup)

    # ---- junction rules (XOR additions) -------------------------------------
    # (Z): incidence (j, t) with qubit position q
    for j, supp in enumerate(Z_supp):
        k = len(supp)
        for t, q in enumerate(supp):  # t is 0-based; 1-based t1 = t+1
            yq = Y[q]
            if t < k - 1:  # gains c_y(u) (1-based t1 < k)
                for z in range(1, L_z):
                    stars[("SD", q, Xj[j], z)].add(index_of[("Cy", j, yq, z)])
            else:  # last incidence: gains c_y(u - y)
                for z in range(1, L_z):
                    stars[("SD", q, Xj[j], z)].add(index_of[("Cy", j, yq - 1, z)])
            if 0 < t < k - 1:  # middle incidence: C face +y side gains d_z(u)
                for z in range(L_z):
                    faces[("FC", j, yq, z)].add(index_of[("Dz", q, Xj[j], z)])
    # (X): incidence (i, q)
    for i, supp in enumerate(X_supp):
        for q in supp:
            yq = Y[q]
            for x in range(L_x + 1):
                stars[("SA", i, x, yq)].add(index_of[("Dz", q, x, Zi[i])])
            for x in range(L_x):
                faces[("FD", q, x, Zi[i])].add(index_of[("Ax", i, x, yq)])

    # ---- walls ---------------------------------------------------------------
    # For each crossing line of C_j and A_i, solve the commutation conditions
    # for (sigma, tau).  Every A star gains at most one wall qubit per line and
    # every C face gains at most one, so each pair equation is linear.
    sigma_all: dict[tuple, int] = {}  # ("SA", i, x=Xj_j, y, Zi_i) -> 0/1, per (i,j,y)
    tau_all: dict[tuple, int] = {}
    wall_report = []
    for i, Xs in enumerate(X_supp):
        for j, Zs in enumerate(Z_supp):
            Xa, Xb = Y[Xs[0]], Y[Xs[-1]]
            Za, Zb = Y[Zs[0]], Y[Zs[-1]]
            lo, hi = max(Xa, Za), min(Xb, Zb)
            if lo > hi:
                continue
            overlap = list(range(lo, hi + 1))
            # unknown ids: sigma_y for y in overlap, tau_y for y in overlap[:-1]
            unknowns = [("sig", y) for y in overlap] + [("tau", y) for y in overlap[:-1]]
            uid = {u: v for v, u in enumerate(unknowns)}
            # wall qubit for sigma at column y: C's own z-edge, or the shared
            # data z-edge at C's shared columns
            if lo <= Za <= hi and not (lo == hi and Za not in overlap):
                pass
            shared_cols = {Za: Zs[0], Zb: Zs[-1]}

            def wall_qubit(y):
                if y in shared_cols:
                    return index_of[("Dz", shared_cols[y], Xj[j], Zi[i])]
                return index_of[("Cz", j, y, Zi[i])]

            def a_star_at(y):
                return stars[("SA", i, Xj[j], y)]

            def c_face_at(y):  # face on [y, y+1]
                return faces[("FC", j, y, Zi[i])]

            eqs: list[tuple[dict[int, int], int]] = []
            touched: dict[tuple, list[int]] = {}

            def add_term(pair_key, var):
                touched.setdefault(pair_key, []).append(var)

            # sigma additions: A star at column y gains wall qubit wq
            for y in overlap:
                wq = wall_qubit(y)
                skey = ("SA", i, Xj[j], y)
                # pairs with every Z check (face) whose base support has wq
                for fkey, fsup in faces.items():
                    if wq in fsup:
                        base = len(a_star_at(y) & fsup) % 2
                        add_term((skey, fkey, base), uid[("sig", y)])
            # tau additions: C face at unit y gains a_y edge q
            for y in overlap[:-1]:
                aq = index_of[("Ay", i, Xj[j], y)]
                fkey = ("FC", j, y, Zi[i])
                for skey, ssup in stars.items():
                    if aq in ssup:
                        base = len(ssup & c_face_at(y)) % 2
                        add_term((skey, fkey, base), uid[("tau", y)])
            # materialize equations
            for (skey, fkey, base), terms in touched.items():
                coeffs = {}
                for v in terms:
                    coeffs[v] = coeffs.get(v, 0) ^ 1
                eqs.append((coeffs, base))
            sol = _solve_gf2(eqs, len(unknowns))
            if sol is None:
                raise LayerCodeBuildError(
                    f"wall system inconsistent on crossing line (A{i}, C{j}); base model or wall rules are wrong"
                )
            for u, val in sol.items():
                kind, y = unknowns[u]
                if not val:
                    continue
                if kind == "sig":
                    wq = wall_qubit(y)
                    skey = ("SA", i, Xj[j], y)
                    stars[skey] ^= {wq}  # GF(2): flip membership
                    sigma_all[(i, j, y)] = 1
                else:
                    aq = index_of[("Ay", i, Xj[j], y)]
                    fkey = ("FC", j, y, Zi[i])
                    faces[fkey] ^= {aq}
                    tau_all[(i, j, y)] = 1
            wall_report.append(
                {
                    "i": i,
                    "j": j,
                    "lo": lo,
                    "hi": hi,
                    "sigma": [y for y in overlap if sol.get(uid[("sig", y)])],
                    "tau": [y for y in overlap[:-1] if sol.get(uid[("tau", y)])],
                }
            )

    # ---- assemble matrices ---------------------------------------------------
    star_list = sorted(stars.keys(), key=str)
    face_list = sorted(faces.keys(), key=str)
    HXout = np.zeros((len(star_list), n_out), dtype=np.uint8)
    for r, key in enumerate(star_list):
        for q in stars[key]:
            HXout[r, q] = 1
    HZout = np.zeros((len(face_list), n_out), dtype=np.uint8)
    for r, key in enumerate(face_list):
        for q in faces[key]:
            HZout[r, q] = 1

    coords = []
    for key in qubits:
        kind = key[0]
        if kind == "Dz":
            _, p, x, z = key
            coords.append([x, Y[p], z + 0.5])
        elif kind == "Dx":
            _, p, x, z = key
            coords.append([x + 0.5, Y[p], z])
        elif kind == "Cy":
            _, j, y, z = key
            coords.append([Xj[j], y + 0.5, z])
        elif kind == "Cz":
            _, j, y, z = key
            coords.append([Xj[j], y, z + 0.5])
        elif kind == "Ax":
            _, i, x, y = key
            coords.append([x + 0.5, y, Zi[i]])
        elif kind == "Ay":
            _, i, x, y = key
            coords.append([x, y + 0.5, Zi[i]])
        else:
            raise AssertionError(key)

    if verify:
        _verify_build(HXout, HZout, K_in, n_out)

    rank_X = gf2_rank(HXout.astype(np.int64))
    rank_Z = gf2_rank(HZout.astype(np.int64))
    k_out = n_out - rank_X - rank_Z
    w_out = int(max(HXout.sum(axis=1).max(initial=0), HZout.sum(axis=1).max(initial=0)))
    mu = _piece_numbers(HX, HZ, K_in) if k_out > 0 else (None, None)

    return {
        "HX": HXout,
        "HZ": HZout,
        "n": n_out,
        "k": k_out,
        "K_in": K_in,
        "w": w_out,
        "L_x": L_x,
        "L_z": L_z,
        "coords": coords,
        "mu_x": mu[0],
        "mu_z": mu[1],
        "meta": {
            "m_X": int(HX.shape[0]),
            "m_Z": int(HZ.shape[0]),
            "n_in": int(n_in),
            "s": s,
            "walls": wall_report,
            "n_walls": len(wall_report),
        },
    }


def build(hx, hz, order=None, s=2):
    """Return ``(HX, HZ)`` for the ordered input, in the rebuild-recipe form.

    ``research/kit/rebuild.py`` calls ``<module>.<function>(**params)`` with
    JSON parameters and expects ``(HX, HZ)`` on the same qubits, so this
    wraps :func:`build_layer_code` (whose dict return carries the mu piece
    numbers, lattice extents and per-qubit coordinates a sweep wants) and
    returns just the two matrices. Parameters are JSON-friendly: ``hx`` and
    ``hz`` are array-likes, ``order`` a list of qubit positions, ``s`` the
    spacing (1 = compressed/unrestricted, 2 = the papers' local spacing).
    """
    built = build_layer_code(np.asarray(hx), np.asarray(hz), order=order, s=int(s))
    return built["HX"].astype(np.int8), built["HZ"].astype(np.int8)


def _verify_build(HXout, HZout, K_in, n_out):
    bad = (HXout.astype(np.int64) @ HZout.astype(np.int64).T) % 2
    if bad.any():
        raise LayerCodeBuildError(f"commutation failed: {int(bad.sum())} star/face pairs anticommute")
    wmax = max(HXout.sum(axis=1).max(initial=0), HZout.sum(axis=1).max(initial=0))
    if wmax > 6:
        raise LayerCodeBuildError(f"max check weight {wmax} > 6")
    k_out = n_out - gf2_rank(HXout.astype(np.int64)) - gf2_rank(HZout.astype(np.int64))
    if k_out != K_in:
        raise LayerCodeBuildError(f"k_out = {k_out} != K_in = {K_in}")


def _rref_rows_ints(mat: np.ndarray, N: int) -> list[tuple[int, int]]:
    """RREF rows of a 0/1 matrix as (pivot_bit, packed_int) with bit i = 1<<i."""
    m = mat.copy() % 2
    rows, cols = m.shape
    ints = []
    for r in range(rows):
        v = 0
        for c in range(cols):
            if m[r, c]:
                v |= 1 << c
        ints.append(v)
    out: list[tuple[int, int]] = []
    r = 0
    for c in range(cols):
        piv = None
        for i in range(r, rows):
            if ints[i] >> c & 1:
                piv = i
                break
        if piv is None:
            continue
        ints[r], ints[piv] = ints[piv], ints[r]
        for i in range(rows):
            if i != r and (ints[i] >> c & 1):
                ints[i] ^= ints[r]
        out.append((c, ints[r]))
        r += 1
        if r == rows:
            break
    return out


def _in_rowspace(v: int, ech: list[tuple[int, int]]) -> bool:
    for pivot, row in ech:
        if (v >> pivot) & 1:
            v ^= row
    return v == 0


def _piece_numbers(HX: np.ndarray, HZ: np.ndarray, K_in: int):
    """Piece numbers (mu_X, mu_Z) of the input under the current qubit order.

    mu_X = min number of pieces (unit vectors e_q and prefixes of the X
    checks) whose GF(2) sum is a nontrivial X logical; likewise mu_Z with the
    roles exchanged.  Returns (None, None) when the input encodes nothing.
    """
    if K_in <= 0:
        return None, None
    HX = HX.astype(np.uint8)
    HZ = HZ.astype(np.uint8)
    N = HX.shape[1]
    out = []
    for H, Hopp in ((HX, HZ), (HZ, HX)):
        ech_self = _rref_rows_ints(H, N)
        pieces: list[int] = []
        for q in range(N):
            pieces.append(1 << q)
        for row in H:
            supp = [int(c) for c in np.flatnonzero(row)]
            for t in range(1, len(supp)):  # prefixes, never the full check
                v = 0
                for c in supp[:t]:
                    v |= 1 << c
                pieces.append(v)
        opp_rows = []
        for r in Hopp:
            v = 0
            for c in np.flatnonzero(r):
                v |= 1 << int(c)
            opp_rows.append(v)

        def in_kernel(v: int) -> bool:
            return all(bin(r & v).count("1") % 2 == 0 for r in opp_rows)

        # BFS over subset sums; target = nontrivial logical of this type:
        # in ker(Hopp) and not in rowspace(H)
        seen = {0}
        frontier = {0}
        mu = None
        depth = 0
        while frontier and mu is None:
            depth += 1
            nxt = set()
            for state in frontier:
                for p in pieces:
                    val = state ^ p
                    if val in seen:
                        continue
                    seen.add(val)
                    if in_kernel(val) and not _in_rowspace(val, ech_self):
                        mu = depth
                        break
                    nxt.add(val)
                if mu is not None:
                    break
            frontier = nxt
        out.append(mu)
    return tuple(out)
