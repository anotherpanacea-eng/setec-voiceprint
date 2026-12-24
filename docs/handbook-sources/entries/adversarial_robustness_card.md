# Which signals would survive a deliberate perturbation?

The card compares one audit of a text with audits of altered copies of it. It covers only the alterations you supply, and it trusts the names you give them. A missing measurement cannot establish robustness, and a signal that is zero in the base is labeled `small_base` for each copy that stays below the stability threshold. If no copy gives a usable comparison, its overall label is `unknown`, not `stable`.

Only variance reports are read. Another tool's report gives `unknown` for every signal, with no error.

In the example, changing semicolons to periods moved nothing, and splitting the sentences moved two of the nine signals by about a fifth. That is a result about these two edits to one essay. It does not show how the signals behave under a paraphrase or a humanizer.
