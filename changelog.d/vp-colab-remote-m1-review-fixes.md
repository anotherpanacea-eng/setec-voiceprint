### Fixed

**VP-COLAB-1 notebook and `tools/setec_remote.py` (reviews of #893 and #903).**
The notebook no longer pins a Voiceprint version, which every release cut had
to edit by hand; a stale pin refused every bundle of the current release. It
fetches the pasted commit and checks the bundle with that commit's own
validator, in a fresh interpreter, before installing anything. The runner
scores the text the command lines read (CRLF and CR become LF), records a
failed input and moves on, even when counting its tokens fails, and stops the
run when a model is found off the GPU, checking the weights after each input
as well as at load. Pack refuses a zero-word input, a
missing `--protected-list` file, a protected list that is not UTF-8 (naming the
list), and a list entry whose outer spaces change which folder it names.
Import leaves no folder when it fails and exits nonzero
when nothing was valid. The Inkling-2-Mini pair, which the shipped loader
cannot load, is no longer offered.
