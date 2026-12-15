"""TEMPORARY probe — proves the SonarQube quality gate can fail.

This file exists for one reason: on a first analysis there is no previous version for the
gate to compare against, so `new_violations` is undefined and the gate reports OK with an
empty condition list. A gate with no conditions is indistinguishable from a gate that passed.

Adding a single new violation and letting the gate evaluate the delta is the only honest way
to see it bite. This file is removed in the very next commit — the gate goes red, then green.
"""
import re

# SonarQube rule python:S8786 — super-linear regex backtracking. Deliberate.
CATASTROPHIC = re.compile(r"^(a+)+$")
