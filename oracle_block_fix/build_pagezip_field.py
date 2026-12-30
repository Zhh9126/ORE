"""Build a standalone Python zipapp without the ORE console or database drivers."""
import argparse
import zipfile
from pathlib import Path


def build(output):
    root = Path(__file__).resolve().parent
    with zipfile.ZipFile(output, "x") as archive:
        archive.writestr("__main__.py", "from mysqlrec.pagezip_field import main\nmain()\n")
        archive.writestr("mysqlrec/__init__.py", "")
        for name in ("lob", "pagezip", "zlob_replicas", "pagezip_field"):
            path = "mysqlrec/" + name + ".py"
            archive.write(root / path, path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    build(parser.parse_args().output)
