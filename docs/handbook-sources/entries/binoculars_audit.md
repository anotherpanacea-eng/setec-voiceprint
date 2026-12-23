# How does one model’s surprise compare with a second model’s?

Keep the scorer and observer in the same order. When the two models split text into the same tokens, the tool can compare the scorer’s surprise with the disagreement between the models. The default pair does not share a tokenizer, so by default the ratio only divides one model’s surprise by the other’s. `score_version` says which was computed. Read the ratio only against a matched calibration for that pair.
