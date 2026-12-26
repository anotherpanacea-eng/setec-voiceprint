### Changed

**`gmail_author_pipeline` re-runs an earlier stage's verifier only where it adds something.**
Each stage used to re-run the domain verifier of every stage before it. It now
does so only where a receipt hash cannot vouch for what the stage relies on: the
smoke tree before source approval, the approved mailbox and filters before and
after acquisition, the acquired texts and sidecars before every later stage,
sync conflict copies from deduplication onward, and the deduplicated manifest
before the package approval.
Every other earlier stage is still authenticated by its receipt hash, receipt
shape, recomputed output hashes and lineage. A forward run of the seven stages
starts 18 domain processes, down from 28. One refusal is gone: changing a smoke
text or sidecar, or deleting the smoke run's recipient map, after the owner
approved the smoke run no longer stops later stages, because none of them reads
those files. The configuration
rule that the deduplicated manifest sits in the source manifest's directory is
now enforced before any process starts.
