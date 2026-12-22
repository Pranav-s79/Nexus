# Results

Measurement records. Published numbers can be traced to a file here.

- `records/`: one JSON file per model run, simulation, Vivado build or board run. The name
  contains a hash of the content. Browse them with `python -m dashboard`.
- `evidence/`: raw results behind the MAC comparisons, checked by `tests/test_a1_evidence.py`
  and `tests/test_d2_evidence.py`.

Records are never edited. A corrected measurement gets a new file.
