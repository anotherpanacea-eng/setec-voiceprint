# How far does this text’s base-to-aligned log-likelihood shift sit from the base model’s expectation?

Keep the base and aligned checkpoints matched on the same tokenizer. Both RAI and LAPD are model-pair dependent and uncalibrated; a positive LAPD does not necessarily mean the aligned checkpoint assigned higher likelihood to the observed tokens.
