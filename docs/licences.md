# Licence check

`tools/licences.py` checks that a repository borrows no code under a licence that is not permissive. It reads only the files that git tracks, and leaves submodules out: each is checked in its own repository.

```sh
cp examples/licences.toml .github/licences.toml     # then name your packages in it
python3 tools/licences.py                           # in the repository; exit 1 when something breaks the rule
python3 tools/licences.py path/to/repo --table other/licences.toml
```

## What it checks

1. **Dependencies.** Every package, also one given by its address (`name @ https://...`), that a `pyproject.toml` (dependencies, optional dependencies, build requirements) or a `requirements*.txt` names has a line in the table, and that line's licence is one of `permissive`. A line may also say `versions`, the versions its licence was read for. A requirement that allows a version outside them fails, and so does an installed version outside them, so an upgrade starts with reading the new version's licence and widening the line.
2. **Imports.** Every module that a Python file imports is the standard library's, a file or folder of the repository, one of your own (`[own]`), or a module of a package with a permissive line. A package whose modules have other names lists them in `modules`.
3. **Notices.** No code file (by its extension: `.py`, `.pyi`, `.pyx`, `.js`, `.mjs`, `.ts`, `.c`, `.h`, `.cc`, `.cpp`, `.hpp`, `.rs`, `.go`, `.java`, `.sh`, `.r`, `.jl`) carries the notice of a licence that is not permissive: the GNU licences, the Mozilla, Eclipse and CDDL licences, the SSPL, the Business Source License, the Commons Clause, the Elastic License or a non-commercial Creative Commons licence.

## The table

See [`examples/licences.toml`](../examples/licences.toml). Keep it where your settings live. If the names of your own packages are private, keep the table in a private repository and give its path with `--table`. A relative path is taken from the repository's top folder (ROOT), not from the folder you run it in.

Python 3.11 or later and git; the standard library only.
