# nbclaims

Checks that the numbers in a notebook's prose were actually produced by its code.

nbclaims reads a Jupyter notebook, finds every number stated in the markdown cells, and looks for it in the saved outputs of the code cells. Each claim comes back as one of:

- **SUPPORTED**: some output contains exactly this value.
- **APPROXIMATE**: an output rounds to it at the claim's precision (0.9403 written as 0.94), or a fraction was written as a percent (0.8 written as 80%).
- **UNSUPPORTED**: no output contains it.

It also notes claims that appear above the cell that printed them, and exits with status 1 if anything is unsupported, so it can run in CI.

## Why

A write-up can quote nine real outputs correctly and slip in a tenth number that no cell ever computed. Reading the prose won't catch that, because the invented number looks just like the real ones. It only stands out when you check each number against what the code actually printed, which is tedious for a person and easy for a script.

## Install and run

Python 3.10 or newer, standard library only. From a clone of this repo:

    pip install .
    nbclaims analysis.ipynb
    nbclaims analysis.ipynb --writeup report.md --writeup report.html
    nbclaims analysis.ipynb --json

`nbclaims.py` is a single file, so `python nbclaims.py analysis.ipynb` works without installing.

`--writeup` checks an exported markdown or HTML write-up against the same notebook outputs. In HTML, code and output blocks (`<pre>`, `<code>`) are skipped so the export can't vouch for itself.

Exit status is 0 when every claim is supported or approximate, 1 when any claim is unsupported, and 2 for bad input. Cells are numbered from 1 in notebook order.

## Example

`examples/knn_scaling.ipynb` is a small experiment in plain Python: does standardizing features help k-NN on a dataset with one informative feature and one large-scale noise feature? The outputs come from running its cells. The last markdown cell adds one sentence that no cell supports.

    $ nbclaims examples/knn_scaling.ipynb
    nbclaims: examples/knn_scaling.ipynb

    UNSUPPORTED  cell 9     97.2%     "tuning k, accuracy improved to 97.2%."
                            no code output contains this number
    APPROXIMATE  cell 1     0.52      "features lifted test accuracy from 0.52 to 0.80, and the"
                            cell 4 output: raw accuracy: 0.5167
                            output 0.5167 rounds to 0.52; stated before cell 4, which printed it
    APPROXIMATE  cell 1     1e-3      "up under a permutation test (p ≈ 1e-3)."
                            cell 8 output: p = 9.99e-04
                            output 9.99e-04 rounds to 1e-3; stated before cell 8, which printed it
    APPROXIMATE  cell 5     0.517     "better than a coin flip at 0.517."
                            cell 4 output: raw accuracy: 0.5167
                            output 0.5167 rounds to 0.517
    APPROXIMATE  cell 7     80%       "deviation brings accuracy to 80%. The error rate"
                            cell 6 output: scaled accuracy: 0.8000
                            output 0.8000 is a fraction, stated as 80%
    APPROXIMATE  cell 7     -0.28     "80%. The error rate changes by -0.28."
                            cell 6 output: error rate change: -0.2833
                            output -0.2833 rounds to -0.28
    SUPPORTED    cell 1     0.80      "test accuracy from 0.52 to 0.80, and the gain holds"
                            cell 6 output: scaled accuracy: 0.8000
                            stated before cell 6, which printed it
    SUPPORTED    cell 3     1,200     "Step 1 above draws 1,200 labelled rows"
                            cell 2 output: rows: 1,200 train: 900 test: 300
    SUPPORTED    cell 3     900       "larger scale, and splits them 900 / 300 for train and"
                            cell 2 output: rows: 1,200 train: 900 test: 300
    SUPPORTED    cell 3     300       "scale, and splits them 900 / 300 for train and test."
                            cell 2 output: rows: 1,200 train: 900 test: 300
    SUPPORTED    cell 9     0.2833    "The mean gain is 0.2833 (95% CI 0.213 to"
                            cell 8 output: mean gain: 0.2833
    SUPPORTED    cell 9     0.213     "The mean gain is 0.2833 (95% CI 0.213 to 0.357), and"
                            cell 8 output: 95% CI for the gain: [0.213, 0.357]
    SUPPORTED    cell 9     0.357     "gain is 0.2833 (95% CI 0.213 to 0.357), and the"
                            cell 8 output: 95% CI for the gain: [0.213, 0.357]
    SUPPORTED    cell 9     9.99e-04  "and the permutation test gives p = 9.99e-04. After tuning k,"
                            cell 8 output: p = 9.99e-04

    14 claims: 8 supported, 5 approximate, 1 unsupported, 3 stated before their output

The three "stated before" notes come from the summary at the top. That is normal for an abstract, and a red flag in a lab log written in the order things happened, which is why it is a note and not a failure. "Step 1", `k=5`, the citation `[1]`, "95% CI" and the year 1967 are not treated as claims.

`--json` prints the same report as JSON: the claims in notebook order, each with its status, note, the matched cell and its id, and the output line it matched, plus a summary of counts.

## What it reads

Outputs: stdout and stderr streams, `text/plain` results, and the text of `text/html` results with tags removed, which covers pandas tables. Error tracebacks and images are ignored.

Claims: any number in markdown, including thousands separators, negatives, scientific notation and percents. It skips numbers in code spans and fenced code, link targets and URLs, citations like `[3]`, dates, times, list and heading numbering, numbers after labels such as Step, Figure, Table or Section, ordinals, compounds like "5-fold" or "ResNet-50", and "95% CI". Integers below 10 and years from 1900 to 2100 are reported only when an output matches them, since they are usually counts and dates.

## Limits

- It checks that a number appears somewhere in the outputs, not that it is the same quantity. A claimed precision of 0.52 is matched by a printed recall of 0.5167. Large outputs make accidental matches more likely, so read the matched line it shows you.
- Only saved outputs count. A cleared or unexecuted notebook makes everything unsupported (it warns when no output contains a number).
- A setting that appears only in code, such as a learning rate that is never printed, comes back unsupported. Print it, or put it in inline code (`lr=0.003`), which is skipped.
- Every skip rule can hide a real claim. "We ran 5 seeds" is never checked, even if you ran 3.
- No units or number words: "50k" is read as 50, "twelve" is not read at all, and LaTeX like `$10^{-3}$` is read as 10 and -3.
- Percent matching only goes one way: 80% matches an output of 0.8, but 0.8 does not match an output of "80%".
- Rounding means within half a unit of the claim's last digit. 0.949 written as 0.94 (truncated) is unsupported, and "about 12,000" is not read as rounded to the nearest thousand.
- "Stated before" uses position in the notebook, not execution order.
- Only nbformat 4 notebooks.

## License

MIT
