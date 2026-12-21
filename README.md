# Blue Ridge Parkway closures

A live map of Blue Ridge Parkway road closures, built from the National Park Service
[road status page](https://www.nps.gov/blri/planyourvisit/roadclosures.htm).

**Site:** https://j-johns.github.io/parkway-closures/

## How it works

- `index.html` is the whole site: a Leaflet map with USGS topo and satellite layers,
  the Parkway drawn from OpenStreetMap geometry, and each section colored by its NPS status.
- `.github/workflows/update.yml` runs every 30 minutes. It runs `scripts/update.py`, which
  reads the NPS page, checks the result looks sane, and commits `data/status.json`
  when the status changes (and every few hours otherwise, so the site can show it's current).
- The page reads `data/status.json` straight from this repository, so updates show up
  within a few minutes without a redeploy.
- If the NPS page can't be read or its layout changes, the job keeps the last good data,
  records the error in `data/status.json`, and fails, so GitHub emails you.

**Check now:** Actions → *Update road status* → *Run workflow*.

## Data

- Road status: U.S. National Park Service (public domain). This site isn't affiliated with NPS;
  always confirm before you travel.
- Road line: © OpenStreetMap contributors, ODbL (`data/route.json`, mileposts scaled to 469.1).
- Map and imagery: USGS The National Map (public domain).
