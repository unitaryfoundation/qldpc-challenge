"""Stage-only CSS structural census, exact within explicit weight/state budgets."""

from collections import Counter


def bits(s):
    while s:
        b = s & -s
        s ^= b
        yield (b.bit_length() - 1)


def mask(s):
    return sum((1 << i for i in set(s)))


def basis(rows):
    b = {}
    for row in rows:
        r = row
        while r:
            j = r.bit_length() - 1
            if j in b:
                r ^= b[j]
            else:
                b[j] = r
                break
    return b


def rem(s, b):
    for j in sorted(b, reverse=True):
        if s >> j & 1:
            s ^= b[j]
    return s


def apply(s, p):
    return mask((p[i] for i in bits(s)))


def group(n, gens, A, B, cap=1000):
    if cap < 1:
        raise ValueError('group cap')
    for p in gens:
        if sorted(p) != list(range(n)):
            raise ValueError('not a permutation')
        for R in (A, B):
            b = basis(R)
            if any((rem(apply(s, p), b) for s in R)):
                raise ValueError('not a CSS automorphism')
    e = tuple(range(n))
    G = {e}
    todo = [e]
    while todo:
        p = todo.pop()
        for q in gens:
            t = tuple((q[i] for i in p))
            if t not in G:
                if len(G) >= cap:
                    raise ValueError('group cap exceeded')
                G.add(t)
                todo.append(t)
    return sorted(G)


def census(n, A, B, limit, cap=2000000, G=None):
    b = basis(B)
    cols = [mask((j for j, a in enumerate(A) if a >> i & 1)) for i in range(n)]
    roots = set(range(n))
    if G:
        roots = {min((p[i] for p in G)) for i in range(n)}
    layer = {1 << i: cols[i] for i in roots}
    nodes = 0
    for w in range(1, limit + 1):
        nodes += len(layer)
        if nodes > cap:
            return (None, nodes)
        out = {s for s, t in layer.items() if not t and rem(s, b)}
        if out:
            expanded = set()
            for s in out:
                for p in G or [tuple(range(n))]:
                    expanded.add(apply(s, p))
                    if len(expanded) > cap:
                        return (None, nodes)
            return ((w, expanded), nodes)
        if w == limit:
            break
        nex = {}
        for s, t in layer.items():
            if not t:
                continue
            neighborhoods = sorted((A[j] & ~s for j in bits(t)), key=int.bit_count)
            a = neighborhoods[0]
            if not a:
                continue
            used = 0
            lower = 0
            for q in neighborhoods:
                if not q & used:
                    used |= q
                    lower += 1
            if lower > limit - w:
                continue
            for i in bits(a):
                nex[s | 1 << i] = t ^ cols[i]
                if len(nex) + nodes > cap:
                    return (None, nodes + len(nex))
        layer = nex
    return (None, nodes)


def sector(S, B, G):
    b = basis(B)
    left = set(S)
    C = Counter((rem(s, b) for s in S))
    lo = set()
    orbits = []
    while left:
        s = min(left)
        support_orbit = {apply(s, p) for p in G}
        assert support_orbit <= S
        left -= support_orbit
        logical_orbit = frozenset((rem(t, b) for t in support_orbit))
        lo.add(logical_orbit)
        h = sum((apply(s, p) == s for p in G))
        k = sum((rem(apply(s, p) ^ s, b) == 0 for p in G))
        assert len(support_orbit) * h == len(logical_orbit) * k == len(G) and k % h == 0
        assert set(C) >= logical_orbit
        orbits.append((len(support_orbit), len(logical_orbit), k // h))
    assert sum(map(len, lo)) == len(C)
    assert sum(C.values()) == len(S)
    return (
        dict(
            supports=len(S),
            geometric_orbits=len(orbits),
            logical_orbits=len(lo),
            classes=len(C),
            multiplicity=dict(Counter(C.values())),
            span=len(basis(B + list(S))) - len(b),
            orbits=orbits,
        ),
        C,
    )


def analyze(n, X, Z, gens=(), limit=6, cap=2000000):
    if (
        n < 1
        or limit < 1
        or any(s < 0 or s >> n for s in X + Z)
        or any((x & z).bit_count() % 2 for x in X for z in Z)
    ):
        raise ValueError('invalid CSS')
    k = n - len(basis(X)) - len(basis(Z))
    G = group(n, gens, X, Z)
    out = {'k': k, 'group': len(G)}
    if not k:
        return dict(out, status='no logical qubits')
    Cs = []
    for label, A, B in [('X', Z, X), ('Z', X, Z)]:
        r, nn = census(n, A, B, limit, cap, G)
        if r is None:
            return dict(out, status='incomplete', sector=label, nodes=nn)
        w, S = r
        v, C = sector(S, B, G)
        out[label] = dict(v, distance=w, nodes=nn)
        Cs.append(C)
    P = [mask((i for i, z in enumerate(Cs[1]) if (x & z).bit_count() % 2)) for x in Cs[0]]
    out['pairing_rank'] = len(basis(P))
    out['pairing_distinct_X'] = len(set(P))
    return dict(out, status='complete within minimum-weight objective')
