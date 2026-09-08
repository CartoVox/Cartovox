"""Build the atlas_alloc extension against the installed NumPy headers."""

import numpy
from setuptools import Extension, setup

setup(
    ext_modules=[
        Extension(
            "atlas_alloc",
            sources=["atlas_alloc.c"],
            include_dirs=[numpy.get_include()],
        ),
    ],
)
