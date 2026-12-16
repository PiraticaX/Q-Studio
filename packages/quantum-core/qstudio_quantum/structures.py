"""Bounded, inert molecular structure snapshots for run provenance."""
from __future__ import annotations

import hashlib
import math
import re

MAX_STRUCTURE_BYTES = 64_000
MAX_ATOMS = 256
ELEMENTS = set(("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn "
                "Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce "
                "Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn "
                "Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og").split())


def parse_structure(path: str, raw: bytes) -> dict:
    if len(raw) > MAX_STRUCTURE_BYTES:
        raise ValueError("A molecular structure must be at most 64 KB")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise ValueError("Molecular structures must use UTF-8") from exc
    digest = hashlib.sha256(raw).hexdigest()
    result = {"id": f"sha256:{digest}", "parser": "qstudio.structure/1", "schema": "qstudio.molecule/1", "path": path, "label": path.rsplit("/", 1)[-1],
              "sha256": digest}
    if path.lower().endswith(".xyz"):
        if len(lines) < 3 or not re.fullmatch(r"[0-9]{1,3}", lines[0].strip()):
            raise ValueError("XYZ must begin with an atom count and a comment line")
        count = int(lines[0])
        rows = [line.split() for line in lines[2:] if line.strip()]
        if not 1 <= count <= MAX_ATOMS or len(rows) != count:
            raise ValueError("XYZ atom count must match its records and be between 1 and 256")
        atoms = []
        for row in rows:
            if len(row) != 4 or row[0] not in ELEMENTS:
                raise ValueError("Each XYZ record needs a valid element and three coordinates")
            try:
                coords = [float(x) for x in row[1:]]
            except ValueError as exc:
                raise ValueError("XYZ coordinates must be numbers") from exc
            if not all(math.isfinite(x) and abs(x) <= 1e6 for x in coords):
                raise ValueError("XYZ coordinates must be finite and within ±1,000,000 Å")
            atoms.append({"element": row[0], "xyz": coords})
        return {**result, "format": "xyz", "unit": "angstrom", "atoms": atoms}
    if path.lower().endswith((".smi", ".smiles")):
        entries = [line.strip() for line in lines if line.strip()]
        if len(entries) != 1:
            raise ValueError("Provide one SMILES string per structure file")
        smiles = entries[0]
        if not 1 <= len(smiles) <= 512 or not re.fullmatch(r"[\w@+\-\[\]()=:#.$%/\\]+", smiles, re.ASCII):
            raise ValueError("SMILES contains unsupported characters or exceeds 512 characters")
        # The renderer also parses the molecular graph before making the tab visible.
        return {**result, "format": "smiles", "smiles": smiles}
    raise ValueError("Molecular structures must be XYZ or SMILES files")
