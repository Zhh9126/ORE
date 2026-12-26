# Strict WAL page boundaries

Reject zero timeline/system identifiers, unaligned or out-of-range page addresses, excess pages and empty segments. These checks are read-only and do not establish transaction consistency or cross-version compatibility. The existing 1–1024 MiB power-of-two segment geometry follows https://www.postgresql.org/docs/18/app-initdb.html (consulted 2026-12-20). Exact source/target versions and real recovery tests remain unverified. Synthetic fault fixtures are not vendor compatibility evidence.
