# _cy_core.py: Cython-compile the tamper-protection core to .so machine code.
from Cython.Build import cythonize
from setuptools import setup, Extension
mods = [("licensing.rsa_min","licensing/rsa_min.py"),
        ("licensing.machine","licensing/machine.py"),
        ("licensing.license","licensing/license.py"),
        ("licensing.keys","licensing/keys.py"),
        ("licensing.guard","licensing/guard.py"),
        ("licensing","licensing/__init__.py"),
        ("core.audit","core/audit.py"),
        ("core.recovery_store","core/recovery_store.py")]
setup(name="x", script_args=["build_ext","--inplace"],
      ext_modules=cythonize(
          [Extension(m,[f], extra_compile_args=["-std=gnu99","-O2"])
           for m,f in mods], language_level=3))
