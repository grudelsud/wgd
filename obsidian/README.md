# wgd timeline

An Obsidian plugin that shows a [wgd](../README.md) vault as a vertical timeline: today at the top, and scrolling down goes back in time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/thread-dark.png">
  <img alt="The timeline with one person selected. A line runs through every note that mentions them, across the life and work columns, and a panel lists the contexts you shared." src="../docs/images/thread-light.png">
</picture>

<sub>One person's thread, in sample data.</sub>

## install

It isn't released yet: [build it and copy three files into your vault](../README.md#the-timeline-in-obsidian). The vault must have been set up with `/wgd:init`, because the timeline takes its columns and types from `.wgd/schema.yaml`. To update, pull, build and copy again, then turn the plugin off and on.

## what you see

- **Columns are layers**: life, work, health, knowledge and world, or whatever your schema lists.
- **Bars are contexts**, from start to end. Lines connect them to their notes in other columns.
- **Notes** sit at their `start`. A dashed outline means the date is approximate.
- **"Met …" markers** show when you met someone, if their note has a `start`.
- **A strip along a column's edge** is a daily feed, such as Oura's sleep score.
- **Busy months are taller**, and quiet ones are folded together, so length on the page isn't exact time.

### your own layers

The columns are the `layer` values in your vault's `.wgd/schema.yaml`, in that order. Change them there, re-run `/wgd:init` to update the templates, and the timeline follows within a few seconds. Colours are given out by position, or you can choose them:

```yaml
common:
  layer:
    values: [family, work, garden]
    colors:
      garden: "#3a8f4d"    # the quotes matter: without them YAML reads a comment
```

If you rename a layer, change the notes and each type's `default_layer` too. Notes left on a layer the schema doesn't list are shown in another column, and Filters says how many.

## how to use it

| to | do this |
|---|---|
| zoom between day, week, month, quarter and year | the buttons, `+` and `-`, or Cmd/Ctrl + scroll |
| see what else was going on | click a note |
| open a note | Cmd/Ctrl-click, or double-click |
| see all your notes with someone | **People**, or click their name on a note |
| hide layers, contexts or types, or search | **Filters** |
| give a layer more room | click its name |
| jump to a year | the strip on the right |

It reads your schema and the properties at the top of each note. It doesn't read the text of your notes, change anything in them, or send anything anywhere.

## develop

Link the folder instead of copying, so a build is picked up in place:

```bash
npm ci
ln -s "$PWD" <vault>/.obsidian/plugins/wgd-timeline
npm run dev      # rebuilds on every change; turn the plugin off and on to load it
npm test
```

The design and its open questions are in [docs/plans/plugins/visualisation.md](../docs/plans/plugins/visualisation.md).
