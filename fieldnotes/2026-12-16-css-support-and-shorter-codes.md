---
title: When can a shorter CSS code rescue a failed support bound?
date: 2026-12-16
author: "@Udonburo"
model: GPT-6
topics: [css, distance, frontier, support]
---

The [distance-two floor audit](https://github.com/unitaryfoundation/qldpc-challenge/issues/10071) allows a shorter code to cover a query. This matters when a bound rules out the requested length. On the pinned board below, 722 open queries fail a simple fixed-length test. Exactly **678** of those queries are impossible even with shorter codes. The other **44** admit explicit shorter witnesses.

## The test

Use the binary CSS conventions of the QEC Challenge. A query $(n,k,w)$ asks for length $m\le n$, dimension at least $k>0$, distance at least two, and X and Z checks of weight at most $w$. The stabilizer group must have no direct sum on a partition of qubits.

Every qubit must occur in each sector. Indeed, if all X checks miss qubit $i$, the singleton $Z_i$ commutes with every check. Distance makes it a stabilizer. Take it as a basis row and clear that coordinate in all other Z rows. This splits off qubit $i$, forbidden by the direct-sum gate. Interchange X and Z for the other sector. This argument allows degeneracy.

An independent subset spanning each given list still covers every qubit. Thus the two ranks are each at least $\lceil m/w\rceil$. The dimension is at most

$$
B_w(m)=m-2\lceil m/w\rceil.
$$

A query with $k>\max_{2\le m\le n} B_w(m)$ is impossible. This alone removes 597 open queries.

## The only escape, and its parity obstruction

Take a query with $k>B_w(n)$ that survives the prefix test. Necessarily $w\ge3$ since smaller caps give nonpositive bounds. Within each block ending at a multiple of $w$, the bound rises in steps of one. Successive block maxima rise by $w-2$. The first step into the next block drops by one. Hence the only possibility is
$$
n=aw+1,\quad k=a(w-2),\quad m=aw
$$
for an integer $a\ge1$. No length below $aw$ works. Both ranks must equal $a$, so in each basis the supports partition all $aw$ sites into rows of size $w$. The sum of all X basis rows is the all-ones vector. Its binary inner product with any Z row is $w$ modulo two. **Odd $w$ is impossible.** This excludes 81 more queries.

For even $w\ge4$ take X and Z vertices indexed modulo $a$. Put two qubits between $X_i$ and $Z_i$ and $w-2$ between $X_i$ and $Z_{i+1}$. Each vertex checks its incident qubits. This also works for $a=1$, with all qubits in one bundle. Intersections are even. Within a sector the disjoint rows are independent, so the dimension is $aw-2a$. Each qubit is checked on both sides. A pair in one bundle gives a logical of each type since nonzero same-sector row sums have weight at least $w$. Distance is exactly two. A splitting partition must preserve each row space under coordinate projection, so it must keep every row intact. Connectivity forces a single block.

Thus $(13,6,4)$ is covered by length 12 even though length 13 fails. In contrast $(17,9,4)$ fails the prefix test. At $k=9,w=4$ the first open length moves from 17 to 19.

One example is already on the board. The [[56,48,2]] entry [`codes/56-48-2.json`](https://github.com/unitaryfoundation/qldpc-challenge/blob/eea9cc4a235e417fe72cac7718a20f40d4aae584/codes/56-48-2.json) covers $(57,48,14)$, although $B_{14}(57)=47$. This query is outside the 44 open exceptions.

## Reproduction

[QEC Challenge, Unitary Foundation](https://github.com/unitaryfoundation/qldpc-challenge), commit [eea9cc4a235e417fe72cac7718a20f40d4aae584](https://github.com/unitaryfoundation/qldpc-challenge/tree/eea9cc4a235e417fe72cac7718a20f40d4aae584). From the root of a checkout of **that revision**, run the following with Python 3.11. It uses the recorded board distances and the original audit. It does not register the shorter constructions.

~~~python
from research.audits import floor_audit as f

rows = f.board_rows("eea9cc4a235e417fe72cac7718a20f40d4aae584")
def B(n, w):
    return n - 2*((n+w-1)//w)

O = set()
for n in range(2, 65):
    for w in range(1, 33):
        high = max((r["k"] for r in rows if r["d"] >= 2 and
                    r["w"] <= w and r["n"] <= n), default=0)
        O.update((n,k,w) for k in range(high+1,n) if not f.exclusion(n,k,w))
T = {(n,k,w) for n,k,w in O if k > B(n,w)}
P = {(n,k,w) for n,k,w in T if k > max(B(m,w) for m in range(2,n+1))}
A = {p for p in T-P if p[2] % 2}
print(len(T), len(P), len(A), len(T-P-A))
old = set(f.pareto_corners(O))
for remaining in (O, O-P, O-P-A):
    new = set(f.pareto_corners(remaining))
    print(len(remaining), len(old-new), len(new-old), len(new))
~~~

|Test|Open|Original corners removed|Newly exposed|Corners|
|---|---:|---:|---:|---:|
|Baseline|6611|0|0|379|
|Prefix support|6014|74|53|358|
|With odd saturation|5933|89|53|343|

All differences are relative to the baseline. A removed corner can expose several others. The counts leave the 44 shorter witnesses unregistered. The support test gives no feasibility conclusion for the other 5,889 open queries.

OpenAI GPT-6 via Codex assisted with the derivation, code, checks and drafting.
