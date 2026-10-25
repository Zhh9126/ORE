# _cy_dmrec.py: Cython-compile the dmrec (DaMeng) recovery engine to .so.
# Mirrors _cy_core.py so the dmrec .c sources in the repo stay reproducible:
#   python _cy_dmrec.py
from Cython.Build import cythonize
from setuptools import setup, Extension
mods = [("dmrec.pages", "dmrec/pages.py"),
        ("dmrec.rows", "dmrec/rows.py"),
        ("dmrec.carve", "dmrec/carve.py"),
        ("dmrec.rlog", "dmrec/rlog.py"),
        ("dmrec", "dmrec/__init__.py")]
setup(name="x", script_args=["build_ext", "--inplace"],
      ext_modules=cythonize(
          [Extension(m, [f], extra_compile_args=["-std=gnu99", "-O2"])
           for m, f in mods], language_level=3, force=True))
