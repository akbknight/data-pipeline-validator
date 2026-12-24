"""Good feeds go to data/clean. The others wait in data/quarantine, with the reason beside them."""
import json
from pathlib import Path


def sort_in(name, feed, reasons, folder="data"):
    place = Path(folder) / ("quarantine" if reasons else "clean")
    place.mkdir(parents=True, exist_ok=True)
    file = place / f"{name}.csv"
    if file.exists():
        raise FileExistsError(f"{file} is already there. Move it away first, so nobody loses the old one.")
    feed.to_csv(file, index=False)
    if reasons:
        file.with_suffix(".json").write_text(json.dumps({"feed": name, "rows": len(feed), "why": reasons}, indent=2))
    return file
