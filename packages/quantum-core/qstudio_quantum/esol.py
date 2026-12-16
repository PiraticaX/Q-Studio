"""ESOL water-solubility prediction using matched classical and quantum kernels."""

from __future__ import annotations

import csv
import hashlib
import io
import json

import numpy as np
from scipy.linalg import solve

from .qsir import Circuit
from .simulator import final_statevector

ALGORITHM_ID = "esol_solubility"
DATA_FILES = {"benchmark": "data/esol.csv", "molecules": "data/molecules.json"}
DIGESTS = {
    "benchmark": "8c06a76f0c6487d29ab0f903e6a7a7139f189ab3c1178f159c8be8964602f189",
    "molecules": "907bc9a21679d4b044b2810231ee5dc401c86535b3397e8369e8c1a2577c86be",
}
FEATURES = (
    "Molecular Weight", "Polar Surface Area", "Number of H-Bond Donors",
    "Number of Rings", "Number of Rotatable Bonds", "Minimum Degree",
)
TARGET = "measured log solubility in mols per litre"
# Both models use the same RBF preprocessing scale or quantum encoding,
# and the same fixed ridge penalty, without tuning on the test split.
RIDGE = 0.05


def _inputs(params):
    for key, path in DATA_FILES.items():
        value = params.get(key)
        if not isinstance(value, str) or len(value) > 500_000:
            raise ValueError(f"Import the ESOL project with {path}")
        if hashlib.sha256(value.encode("utf-8")).hexdigest() != DIGESTS[key]:
            raise ValueError(f"{path} does not match the ESOL project benchmark")
    rows = list(csv.DictReader(io.StringIO(params["benchmark"])))
    data = json.loads(params["molecules"])
    molecules = data["molecules"]
    features = np.array([[float(row[k]) for k in FEATURES] for row in rows])
    outcomes = np.array([float(row[TARGET]) for row in rows])
    test = np.array([int(hashlib.sha256(m["family"].encode()).hexdigest()[:8], 16) % 5 == 0
                     for m in molecules])
    train_features = features[~test]
    deviation = train_features.std(axis=0)
    scaled = (features - train_features.mean(axis=0)) / np.where(deviation > 0, deviation, 1)
    return rows, molecules, data["rdkit_version"], scaled, outcomes, test


def _feature_map(row):
    c = Circuit(len(FEATURES), len(FEATURES), name="ESOL quantum feature map")
    bounded = np.arctan(row)
    for _ in range(2):
        for q, x in enumerate(bounded):
            c.add("h", [q])
            c.add("rz", [q], [float(2 * x)])
        for q in range(len(bounded) - 1):
            c.add("rzz", [q, q + 1], [float(bounded[q] * bounded[q + 1])])
    return c


def build_esol(params):
    _, _, _, scaled, _, test = _inputs(params)
    c = _feature_map(scaled[np.flatnonzero(test)[0]])
    c.metadata.update({"algorithm": ALGORITHM_ID, "data_sha256": DIGESTS["benchmark"]})
    for q in range(c.num_qubits):
        c.add("measure", [q], clbits=[q])
    return c


def _rbf(a, b):
    sq = (a * a).sum(axis=1)[:, None] + (b * b).sum(axis=1) - 2 * (a @ b.T)
    return np.exp(-np.maximum(sq, 0) / a.shape[1])


def _regress(train_kernel, test_kernel, measured):
    mean = measured.mean()
    train_kernel[np.diag_indices_from(train_kernel)] += RIDGE
    return mean + test_kernel @ solve(train_kernel, measured - mean, assume_a="pos")


def _metrics(actual, predicted):
    diff = actual - predicted
    return {"mae": float(np.abs(diff).mean()), "rmse": float(np.sqrt((diff**2).mean()))}


def analyse_esol(_result, params):
    rows, molecules, rdkit_version, x, y, test = _inputs(params)
    train_x, test_x = x[~test], x[test]
    states = np.array([final_statevector(_feature_map(row)) for row in x])
    train_states, test_states = states[~test], states[test]
    quantum = _regress(np.abs(train_states @ train_states.conj().T)**2,
                       np.abs(test_states @ train_states.conj().T)**2, y[~test])
    classical = _regress(_rbf(train_x, train_x), _rbf(test_x, train_x), y[~test])
    test_y = y[test]
    predictions = []
    for position, row_index in enumerate(np.flatnonzero(test)):
        row, molecule = rows[row_index], molecules[row_index]
        predictions.append({
            "row": int(row_index + 1), "name": row["Compound ID"], "smiles": row["smiles"].strip(),
            "family": molecule["family"], "measured": float(test_y[position]),
            "quantum": float(quantum[position]), "classical": float(classical[position]),
            "png": molecule.get("png"),
        })
    families = np.array([molecule["family"] for molecule in molecules])
    return {
        "schema": "qstudio.esol/1", "units": "log10(mol/L)", "features": FEATURES,
        "data_sha256": DIGESTS["benchmark"], "rdkit_version": rdkit_version,
        "train_count": int((~test).sum()), "test_count": int(test.sum()),
        "test_families": len(set(families[test])), "train_families": len(set(families[~test])),
        "rdkit_metadata_sha256": DIGESTS["molecules"], "ridge": RIDGE,
        "quantum": _metrics(test_y, quantum), "classical": _metrics(test_y, classical),
        "predictions": predictions,
    }
