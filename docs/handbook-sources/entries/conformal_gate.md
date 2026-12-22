# How unusual is one score under an exchangeable reference set?

For 100 synthetic scores from 0.1 through 10.0 in tenths, 59 are at least 4.2. Including the target gives 60/101. By default only high scores count as unusual; a very low one gets a value near 1 unless you set `--direction`. This tail probability depends on exchangeability: the new score and the references must be interchangeable draws from the same source.
