# How much new information does a revision add under a compressor?

Compare the normalized distance with `reference_bytes` and `target_bytes`. A small distance does not always mean a light edit: cutting text adds nothing new, so deleting half an essay still scores near zero. Replacing semicolons with periods changes bytes while leaving every word in order.
