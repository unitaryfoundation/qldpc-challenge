"""Build the OPTIONAL gf2_fast C++ accelerator (see gf2_fast.cpp).

The pure-Python engine remains the reference and fallback. CI builds this
trusted source best-effort (continue-on-error) so the gate's deep pass can use
it; a failed build restores the full Python search battery. Build locally with:

    make fast
"""

import os
import platform

from pybind11.setup_helpers import Pybind11Extension, build_ext
from setuptools import setup

_HERE = os.path.dirname(os.path.abspath(__file__))


def _compile_args():
    args = ["-O3"]
    march = os.environ.get("QLDPC_GF2_MARCH", "").strip().lower()
    machine = platform.machine().lower()
    if march == "baseline":
        return args
    if march == "native":
        if machine in ("arm64", "aarch64") and platform.system() == "Darwin":
            args.append("-mcpu=native")
        else:
            args.append("-march=native")
        return args
    if march:
        args.append(f"-march={march}")
        return args
    # Default on x86_64: x86-64-v3 enables hardware POPCNT, BMI1/2, and AVX2
    # (supported by GitHub ubuntu-24.04 runners and modern x86_64 CPUs).
    if machine in ("x86_64", "amd64"):
        args.append("-march=x86-64-v3")
    return args


setup(
    name="gf2_fast",
    version="0.1",
    description="Bit-packed GF(2) linear algebra for quantum code search",
    packages=[],  # extension only; keep setuptools away from the
    py_modules=[],  # repo's flat directory layout
    ext_modules=[
        Pybind11Extension(
            "gf2_fast",
            [os.path.join(_HERE, "gf2_fast.cpp")],
            cxx_std=17,
            extra_compile_args=_compile_args(),
        ),
    ],
    cmdclass={"build_ext": build_ext},
)
