# Changelog

## 0.2.1 (2026-12-29)

- Universities: only one waits in the queue or is built at a time, so the
  early game isn't spent on six or eight of them at once.
- New University pace setting (construction menu). Normal, the default, is
  the rule above. Mild also waits at least 3 months between universities and
  stops at about millions of people times literacy in university levels
  (about 6 for Prussia in 1836).

## 0.2.0 (2026-12-29)

Fixes:

- Auto-build no longer queues buildings you haven't researched. A player saw a
  synthetics plant queued six months into an 1836 game: the game's own
  "can this be built here" check doesn't look at technology, so the mod now
  checks it itself for every building, including government administration,
  construction sectors and universities.
- Production method upgrades and step-backs check each method's technologies
  and the laws that ban it themselves, instead of relying on the game's check.
- No new arms, munitions or artillery factories while you're at war. Existing
  staffed, profitable ones can still grow.
- A new building waits until its own inputs aren't short or more than 40%
  above base, so it doesn't compete for the input that made its good
  expensive.
- A new building goes only to a state with no other building for the same
  good (no maize farm next to a wheat farm, no synthetics plant next to a dye
  plantation).
- If a law bans a method the mod chose and the game moves the building off
  it, the mod manages that building again instead of treating it as changed
  by hand.

New:

- Cheaper government goods (construction menu, off by default). On Mild or
  Strong, the mod keeps growing staffed, profitable producers of the goods
  your government buys (wood, fabric, iron, tools, steel, glass, paper and
  more) until their price is 10% or 25% below base. At most one level a month,
  after real shortages, and only while the queue is under half its limit.
- Construction sector rule: new levels only when the government queue has
  been over its limit two months in a row, the inputs of your construction
  method aren't short, and you're under a cap of about one level per million
  people (none for very large countries such as Qing). Levels the mod queued
  in the last six months count toward the cap.

## 0.1.0 (2026-12-21)

First release: smart upgrades, auto-build, construction sector, universities,
bureaucracy top-up, school funding and the settings window.
