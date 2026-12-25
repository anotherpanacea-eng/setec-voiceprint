# How is variation in token surprise distributed across frequencies?

Check the token count and the flatness before reading a peak. A flat spectrum has no meaningful peak. A peak can reflect a repeated form or refrain. The report does not include the token-by-token series. To list every value in order, run [surprisal](surprisal_audit.html) on the same text and model with a window of one token, then read the `mean` of each entry in `results.sliding_window.trajectory`:

```bash
python3 "$scripts/surprisal_audit.py" passage.txt --model tinyllama --surprisal-dtype fp32 --sliding-window --window-size 1 --stride 1 --json
```
