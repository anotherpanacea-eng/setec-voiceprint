### Fixed

- MAGE import now checks local CSV and Parquet files against the fetch
  inventory before attributing its revision, including files beyond the
  row limit. It rejects duplicate input fields that could overwrite text,
  labels or source names. Imports without a receipt and those with an
  older receipt still work, with a warning and an unknown revision.
