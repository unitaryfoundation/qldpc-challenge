"""Label-addressed BBGA constructor: the rebuild recipe for sample_bbga specs.

``search.sample_bbga`` yields specs carrying a group *label* from
``search.bbga_groups()``; the Cayley table itself is a numpy array and cannot
go into a JSON submission spec. This module maps the label back to the same
table the sampler used, so a staged candidate can be rebuilt by
``rebuild.py`` (issue #2955) with

    {"constructor": "bbga_labels.build_bbga_labelled",
     "params": {"label": "D4", "a_seeds": [[0], [1, 2]], ...}}

The label grammar is exactly ``bbga_groups()``'s: "C<m>" for cyclic_product,
"D<m>" for dihedral, "A4"/"S4", and "C<n>x|C<k>" for metacyclic(n, k, 2) --
the same strings, resolved through the same group_algebra constructors, so a
rebuilt table is bit-identical to the sampled one by construction.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from group_algebra import alt, build_2bga, build_bbga, cyclic_product, dihedral, metacyclic, sym  # noqa: E402


def table_for_label(label):
    """Return the Cayley table ``bbga_groups()`` pairs with ``label``."""
    if label.startswith("C") and "x|" in label:
        n, rest = label[1:].split("x|C")
        return metacyclic(int(n), int(rest), 2)[0]
    if label.startswith("C"):
        return cyclic_product(int(label[1:]))[0]
    if label.startswith("D"):
        return dihedral(int(label[1:]))[0]
    if label == "A4":
        return alt(4)[0]
    if label == "S4":
        return sym(4)[0]
    raise ValueError(f"unknown bbga group label {label!r}")


def build_bbga_labelled(label, a_seeds, b_seeds, A_terms, B_terms):
    """``group_algebra.build_bbga`` on the table named by ``label``.

    The recipe form for ``rebuild.py``: every argument is JSON-serializable,
    and the table is re-derived from the label rather than shipped in the
    spec.
    """
    mul = table_for_label(label)
    return build_bbga(mul, a_seeds, b_seeds, A_terms, B_terms)


def build_2bga_metacyclic(n, k, r, a, b):
    """Build ``group_algebra.build_2bga`` on metacyclic(n, k, r).

    The rebuild recipe for ``search.sample_metacyclic`` specs (all arguments
    JSON-serializable).
    """
    mul, _elems = metacyclic(int(n), int(k), int(r))
    return build_2bga(mul, a, b)


def _primitive_root(q):
    """Return the least primitive root mod ``q``, or None.

    Same derivation ``search.sample_kasai_affine`` uses, so a spec's q
    rebuilds to the same acting element without shipping r.
    """
    for r in range(2, q):
        if all(pow(r, k, q) != 1 for k in range(1, q - 1)):
            return r
    return None


def build_2bga_affine(q, a, b):
    """Build ``group_algebra.build_2bga`` on the metacyclic realization of Aff(F_q).

    Aff(F_q) is Z_q x| Z_{q-1} with a primitive root acting; this is the
    rebuild recipe for ``search.sample_kasai_affine`` specs.
    """
    k = q - 1
    r = _primitive_root(q)
    if r is None:
        raise ValueError(f"no primitive root mod {q}")
    mul, _elems = metacyclic(q, k, r)
    return build_2bga(mul, a, b)
