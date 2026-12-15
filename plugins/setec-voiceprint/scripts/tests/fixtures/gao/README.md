# GAO GAOREPORTS text-rendition fixtures

Trimmed excerpts of two live GovInfo text renditions. They pin the line
format that `acquire_govinfo_gaoreports.clean_gao_text` has to recognize. GAO
reports are U.S. government works (17 U.S.C. 105).

| File | Source | Format |
|---|---|---|
| `GAOREPORTS-HEHS-97-74.trimmed.txt` | `https://www.govinfo.gov/content/pkg/GAOREPORTS-HEHS-97-74/html/GAOREPORTS-HEHS-97-74.htm` | 1990s: each heading sits above a rule line carrying an outline tag (`==== COVER`, `---- Chapter 0:1`) |
| `GAOREPORTS-GAO-05-248.trimmed.txt` | `https://www.govinfo.gov/content/pkg/GAOREPORTS-GAO-05-248/html/GAOREPORTS-GAO-05-248.htm` | 2000s: no rule tags; `Contents` with `Letter 1`; back-matter headings share a line with their text, separated by a tab |

Captured 2026-12-15 through a markdown fetch of the public HTML rendition (no
API key), so the exact whitespace is approximate. Trailing spaces were removed.

**Privacy.** Every staff name, email address and phone number is replaced
with `[NAME]`, `[EMAIL]` or `[PHONE]`. That includes the GAO distribution
numbers in the 1997 notice box. Members of Congress named as addressees are
kept.

**What was trimmed or reconstructed.**

- Only the lines the recognizers need are kept. Long runs of body text,
  tables and appendixes are cut. Where a cut fell mid-sentence, the line
  ends at the previous sentence end.
- 1997 notice box: the first words of each line and the line count match
  the source; the rest of each line's wording is GAO's standard notice text
  and may differ slightly.
- 2005 letter opening: the first line is verbatim. The next two lines
  carry the same words as the abstract, rewrapped.
- 2005 back matter (`Staff`, the `GAO's Mission` paragraph, ordering and
  contact blocks): each line's start is verbatim, and some line ends are
  completed or shortened.
