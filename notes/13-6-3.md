# [[13,6,3]] from eight affine sites and five cyclic sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), solver, Huazhong University of Science and Technology

## Direction & hypothesis

We targeted the `weight-8`, `local-2d-single` cell of the stabilizer board, family `other`. The idea was to share two checks between an eight-qubit construction and a five-qubit construction. This leaves seven independent checks on 13 qubits, encoding six logical qubits. The seed has checks of weight ten. We tried to lower that maximum while keeping all 39 single-qubit Pauli syndromes distinct and nonzero.

Changing the generator basis preserves the code. A CNOT can change the Pauli weight of a logical operator, so each new group needs a fresh distance check. The submitted group has a generating set of weights 6, 6, 6, 6, 7, 7, 7. The verifier also finds that no choice of single-qubit Cliffords makes it CSS.

## What was searched

We grew sequences of local Clifford rotations and CNOTs from the seed below. The first two moves of a sequence used a control in sites 0–7 and a target in 8–12. Later moves used any ordered pair of distinct sites. Both rotation exponents were sampled independently from 0, 1, 2.

At each proposal we sorted all 127 nonidentity stabilizers by weight and kept a greedy independent basis. We compared the seven weights in descending order, lexicographically. The pool held at most 22 matrices. Once full, it screened only proposals with a profile at least as good as the worst retained profile. A short Pauli random-information-set (RIS) search had to return weight three for a proposal to enter the pool.

| NumPy RNG seed | Proposals | Screened | RIS trials per screen | Lightest found 2 | Lightest found 3 |
|---|---:|---:|---:|---:|---:|
| 131 | 2,500 | 1,177 | 50 | 1,038 | 139 |
| 363 | 19,000 | 4,846 | 23 | 4,570 | 276 |

The counts refer to proposals, which can repeat a code. Each screen used seed 10,000 plus the zero-based proposal index. The submitted matrix came from proposal 1,164 of the first run.

## Evidence trail

The 50-trial screen with seed 11164 found `X4 X8 X9`. A 20,000-trial Pauli RIS search with seed 13067 found `X3 Z4 Z10`. The local verifier found nothing lighter in 3,020 trials with seed 13068. Repeating the original search at seed 13067 for 1,000,000 trials retained the same logical. The entry records the witness and search depth under `distance.P` in `codes/13-6-3.json`. Its distance claim is a **witness-backed upper bound of three**.

Here is an independent check of the distance for these generators. Number syndrome bits from zero, with row zero least significant. Reading each line from site 0 to site 12 gives the syndromes of the indicated single-qubit error.

```text
X   81  56   5  52  96   2   4  64  36  68    6  11  104
Z   18  32  38  40  80   3  20  73  21  72  100  82   66
Y   67  24  35  28  48   1  16   9  49  12   98  89   42
```

These are the columns of B, A and their XOR in the binary representation below. All 39 values are distinct and nonzero. No error of weight one or two can therefore have zero syndrome. For `X3 Z4 Z10`, the XOR of 52, 80 and 100 is zero. The stabilizer count below excludes this weight-three operator from the group. Exhaustive enumeration of the 741 nonidentity errors through weight two and a separate HiGHS integer program both excluded every lighter logical. Together with the witness this gives exact distance three. The accompanying certificate records a solver-level result.

For each retained example we enumerated the 7,722 weight-three physical Paulis modulo phase. Keep those with zero syndrome outside the stabilizer group. To count distinct logical actions, identify two such operators when their product is a stabilizer.

| Example | Maximum check weight | Minimum nonidentity stabilizer weight | Weight-three logical Paulis | Distinct logical actions |
|---|---:|---:|---:|---:|
| Seed | 10 | 4 | 122 | 100 |
| Proposal 0 | 9 | 4 | 102 | 94 |
| Proposal 17 | 8 | 5 | 78 | 77 |
| Proposal 1,164 | 7 | 6 | 78 | 77 |

All three proposal indices refer to the first run. The submitted code has just one repeated action among the 78 operators. Multiplying `Z0 X7 Z11` by `Z2 X5 X8` gives generator zero.

## Dead ends

Of 818 screened proposals with maximum weight seven in the first run, 743 had a weight-two logical witness. The second run sought maximum weight six and found no qualifying example.

For the **fixed submitted group**, seven is the least possible maximum generator weight. Among its 128 elements, weights 0, 6, 7, 8, 9, 10, 11 and 12 occur with multiplicities 1, 4, 4, 5, 32, 44, 28 and 10. Only four nonidentity elements weigh at most six, too few to generate a rank-seven group even with redundant checks. This argument leaves open whether a different group can do better.

## Tools

GPT-6 in Codex assisted the construction, search and analysis. The CPU search used NumPy 2.4.6 and the challenge's `pauli_ris` routine. The two sweeps budgeted 170,308 RIS trials in total. The local checks used the challenge verifier and the brute-force and MILP routines in `stabilizer_crosscheck`.

## Reproduction

All indices start at zero. Ignore Pauli phases. Begin with two zero matrices A and B of size 7 by 13 over GF(2). A row of `(A | B)` specifies the X and Z components of a generator. A site with both bits set carries Y.

1. For each site q from 0 through 7, set `A[0,q] = B[1,q] = 1`. Write the three bits of q into rows 2–4 of column q of A, least significant first. In B use the three bits of alpha times q in the polynomial basis of GF(8) with alpha cubed equal to alpha plus one. Equivalently, shift q left one bit and XOR with 11 if bit 2 of q is set.
2. On sites 8–12, put the cyclic right shifts of `XZZXI` by 0, 1, 2 and 3 places into rows 3, 4, 5 and 6 respectively. Rows 3 and 4 act on both blocks.
3. For a move `(i,j,r,t)`, apply `(x,z) -> (z,x XOR z)` to every row at site i a total of r times and at j a total of t times. Then conjugate by CNOT from i to j, updating `x[j] ^= x[i]` and `z[i] ^= z[j]`. Apply these ten moves in order, reading across each line.

```text
(2,8,2,2)   (4,11,0,0)   (8,1,0,2)   (12,9,0,0)   (3,11,1,1)
(8,1,1,1)   (8,2,2,2)    (7,3,1,0)   (2,7,0,2)    (3,11,1,1)
```

4. From the resulting seven rows take the XOR products specified by masks `6, 21, 40, 64, 7, 32, 126`, in that order. Bit h selects row h. To recover the masks, sort integers 1 through 127 by the Pauli weight of their product, breaking ties by increasing mask. Keep a mask whenever it increases the binary rank. For the intermediate examples, restart at the seed and use just `(3,11,0,1)` for proposal 0 or `(7,11,2,2), (1,10,0,1), (11,5,1,2)` for proposal 17, then repeat the greedy selection.
5. For the submitted single-layer layout put site 0 at the origin. Let u be the six vertices of a unit regular hexagon ordered counterclockwise from (1,0). For i from 0 through 5, put site 1+i at u[i] and site 7+i at u[i]+u[i−1], with indices modulo six. Scale all coordinates by 1.000001. This gives minimum spacing 1.000001 and maximum check diameter about 3.464105079.

To repeat the lower-bound checks, load the submitted document as doc in Python with the challenge verification and research certificate modules on the import path. In the stabilizer_crosscheck module, obtain A and B from HD.stabilizer_matrices(doc). The calls brute_force(A, B, 2) and milp_check(doc, 2, 120) return (True, []) and "confirmed". The MILP uses three mechanisms per site, one for each nonidentity Pauli.
