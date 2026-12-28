"""Run the dedicated MySQL recovery CLI as a Python module."""
from mysqlrec.standalone import main

if __name__ == "__main__":
    raise SystemExit(main())
