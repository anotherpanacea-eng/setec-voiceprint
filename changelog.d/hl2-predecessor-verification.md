### Changed

**`gmail_author_pipeline` re-runs an earlier stage's verifier only where it adds something.**
Each stage used to re-run the domain verifier of every stage before it. It now
does so only where it relies on input that no receipt hash covers: the smoke
tree before source approval, the approved mailbox and filters before
acquisition, and the acquired texts and sidecars before manifest validation,
deduplication and both package stages.
Every other earlier stage is still authenticated by its receipt hash, receipt
shape, recomputed output hashes and lineage. A forward run of the seven stages
starts 13 domain processes, down from 28. The configuration rule that the
deduplicated manifest sits in the source manifest's directory is now enforced
before any process starts.
