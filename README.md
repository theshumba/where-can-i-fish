# Where Can I Fish

A free public register of UK fishing waters. It answers one question at the bank:
can I fish here, today, and how do I get on?

No account, no catch map, no spot burning. Search a town or a postcode, get the
waters near you sorted by distance, tap one, and see who controls it, what
access it allows, whether the close season is running today, and what the
nearest river gauge is reading right now.

## What is real

Every fact on the page traces to a source. Nothing is invented, and anything
nobody has recorded says "Not recorded" rather than guessing.

- **The waters** come from OpenStreetMap, harvested through Overpass.
- **The river levels** are fetched live in the browser from the Environment
  Agency real-time data API, so a reading is usually minutes old.
- **Places and postcodes** resolve through postcodes.io, which is ONS data.
- **The close season**, 15 March to 15 June inclusive, is the statutory English
  coarse close season on rivers, streams and drains.

## The shape of it

    index.html          the whole site, one file, no build step
    build.py            the harvest, plain python3 and urllib, no pip installs
    data/waters.json    the register itself, committed so Pages serves it
    data/meta.json      counts, harvest timestamp, licence strings

## Rebuilding the register

    python3 build.py

That queries Overpass, maps OSM tags into the record shape, drops duplicates,
fills in place names from ONS data, and writes `data/`. It prints the count and
the breakdown by access state when it finishes. Add `--cached` to reuse the last
Overpass answer instead of hitting the API again.

The three canonical Overpass mirrors were all down on 27 August 2026, so the
script loops over a wider list and takes the first one that answers with a
non-empty result.

## Running it locally

    python3 -m http.server 8080

Then open http://localhost:8080. It needs to be served over http, not opened as
a file, because it fetches `data/waters.json`.

## Licences

Attribution is a condition of every source here, and it is carried in the site
footer.

- Water data © OpenStreetMap contributors, ODbL.
- River levels from the Environment Agency real-time data API (Beta), Open
  Government Licence v3.
- Place and postcode lookup from postcodes.io, ONS data, Open Government
  Licence v3.

## This is guidance, not law

A wrong answer here means a prosecution, not a blank session. Check the byelaws
and the fishery's own rules before you fish.
