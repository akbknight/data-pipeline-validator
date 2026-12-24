# When 99% healthy is wrong

Checks fifteen files of made-up bank transactions for mistakes. See it at https://akbknight.github.io/data-pipeline-validator/

My first version gave each file a score: errors divided by rows times checks. With seven checks on every row, a row with one mistake still passed six, and a file with 1 row in 13 broken was "99.0% healthy". Add more checks and the same file looks even better.

## What I found

- Counting good rows instead, that file gets 92.2%, and 12 of the 15 files fail.
- One of the seven checks had never caught anything. It looked for dates in the future and compared them with today. By the time I published it, the 237 wrong dates in the test files were in the past. Now it compares with the day the file arrived.
- The check for change since last month rang for ten files. I had changed two. The other eight rang because of rows that were already known to be broken. With those out first, only the two are left.

## Run it

```
pip install -r requirements.txt     # Python 3.10 or newer
python run.py                       # checks the files, writes data/results.json
python run.py --sort                # also puts them into data/clean and data/quarantine
pytest                              # the rules, the grades, and the numbers in the page's text
python -m http.server               # opens the page at localhost:8000
```

## Files

| File | What it does |
| --- | --- |
| `checker/rules.py` | The seven rules, each a line or two |
| `checker/score.py` | The old grade and the new one |
| `checker/drift.py` | How far a file is from last month's |
| `checker/gate.py` | Good files to one folder, bad ones to another with the reason |
| `checker/feeds.py` | Makes the fifteen files, the same ones every time |
| `rules.yaml` | The limits: allowed statuses, the largest amount, what counts as healthy |
| `src/`, `index.html` | The page |
| `assets/` | Styles and charts shared with my other project pages |

## Limits

The bank and its 11,526 rows are made up, and I put the mistakes in myself, one per row. Real files are messier. 99% is my line, and what's good enough depends on what the numbers are for. Seven rules only find the mistakes I thought of.
