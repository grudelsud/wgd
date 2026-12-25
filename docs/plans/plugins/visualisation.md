# plan: visualisation

Not planned yet. This collects what the other docs already say, as the starting point.

An Obsidian plugin that shows the vault as a timeline and a connected graph at once: a graph that evolves through time.

## what it should do

From [about](../../about.md) and [implementation](../../implementation.md):

- zoom in and out of time
- switch layers and contexts on and off
- show the results of a query, and how the notes are connected through time
- show what is shared with whom
- show rich text and images in the nodes

## what the schema already gives it

- `start`, `end` and `approx` place items on the timeline
- `layer` switches layers on and off
- `contexts` and `people` become graph edges
- `visibility` and `shared_with` say what is shared with whom

## prior art

[TimelineLayout](https://github.com/pengd0t/TimelineLayout) is the closest so far. The rest of the review is in [implementation](../../implementation.md).

## open decisions

- Whether it lives in this repo or its own. It's an Obsidian plugin, so it's built and installed separately from the Claude Code one.
- What the smallest useful first version is.
