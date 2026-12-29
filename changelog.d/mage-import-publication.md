### Fixed

- MAGE imports preserve earlier manifests and text. Use one export per
  split. Set both output paths to fresh locations for a new run or leave
  both unset to import under the selected source directory. Publication
  requires hard links and occurs after the text is complete.
  Text retains original line endings. Manifest records use LF on all platforms.
