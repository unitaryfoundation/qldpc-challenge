"""Exact distance-two CSS bundle-cycle constructions.

For ``a`` checks per sector and even check weight ``w``, qubits are arranged
in bundles ``A_i`` of size two and ``B_i`` of size ``w - 2``.  ``A_i`` joins
``X_i`` to ``Z_i`` and ``B_i`` joins ``X_i`` to ``Z_{i+1}`` (indices modulo
``a``).  Thus ``X_i`` checks ``A_i + B_i`` and ``Z_i`` checks
``A_i + B_{i-1}``.  The parameters are ``[[a*w, a*(w-2), 2]]``.
"""

import numpy as np


def build_bundle_cycle(a, w):
    """Return ``(H_X, H_Z)`` for the ``a``-cycle of even-weight bundles."""
    if not isinstance(a, int) or not isinstance(w, int) or a < 1 or w < 4 or w % 2:
        raise ValueError("bundle cycle requires integer a >= 1 and even integer w >= 4")
    n = a * w
    HX = np.zeros((a, n), dtype=np.int8)
    HZ = np.zeros((a, n), dtype=np.int8)
    for i in range(a):
        previous = (i - 1) % a
        A_i = np.arange(i * w, i * w + 2)
        B_i = np.arange(i * w + 2, (i + 1) * w)
        B_previous = np.arange(previous * w + 2, (previous + 1) * w)
        HX[i, np.concatenate([A_i, B_i])] = 1
        HZ[i, np.concatenate([A_i, B_previous])] = 1
    return HX, HZ
