"""MD↔HTML paired-file content-equivalence lint (P4-C01g).

Mechanical detector for section-body drift between a markdown file and
its co-located HTML pair. Companion to the ADR-RA-013 spec/code drift
detector — that one reads only §4 TOML fenced blocks; this one walks
arbitrary section bodies.
"""
