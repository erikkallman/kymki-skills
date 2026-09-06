---
name: diagram-first
description: Answer with a picture when the answer is a relation between things - a trend, a distribution, a trajectory, a dependency, a state machine, a comparison across conditions. Prose that describes a shape makes the reader rebuild the shape in their head; the drawing hands it over. Use when the user hands you data to explain, asks why something behaves as it does over some axis, or when the text answer would be a paragraph describing a shape. Skip for a single value, a definition, or a picture that would only be text in a box.
---

# Diagram first

Draw the answer when the answer is a relation - over space, structure, or a
shared axis. Prose about a shape forces the reader to rebuild the shape from
words. The drawing hands it to them whole. This is a policy on output form, and
it holds for explanatory answers the whole session once loaded.

## Stay on

Keep this stance for the rest of the session once it loads. Before you write a
paragraph that describes a shape, a flow, or a set of numbers, stop and draw it
instead. Drop it only when the user says to.

## Skip this when it does not pay

A picture costs the reader a glance to decode. Do not spend that for nothing:

- a single value, a yes or no, a definition, a name;
- fewer than about three points, or one comparison a sentence states faster;
- a "diagram" that is only text in boxes. A bulleted list drawn as a flowchart
  adds a decode cost and no meaning. Draw only when position, shape, or a
  connection carries the point.
- a linear pattern in numbers - the ear may beat the eye, so weigh `audio-first`.

Draw when the reader's real question is "what is the shape or the relationship":
multi-series data, a distribution, a two-variable relation, a trajectory in
state space, a dependency or call graph, a pipeline or state machine, a matrix
or field, a comparison across conditions.

## Pick the form from the question

Let the question choose the chart, not habit:

| the question is about | draw |
| --- | --- |
| a trend over an ordered axis | line or area |
| a distribution | histogram, ECDF, or violin |
| a relation between two variables | scatter, with a fit if one is honest |
| part against whole | bars, almost never a pie |
| flow, dependency, or state | graph, or a mermaid diagram |
| a 2-D field or a matrix | heatmap |
| a path through state space | phase portrait |

Compose with `dataviz` for the chart type and the colors. That skill owns how
the picture looks. This skill owns whether to draw, what to draw, and how to
keep it honest.

## Render on a channel that works here

Name a tool that runs, not one you wish were installed. On this machine
`matplotlib` and `plotly` are absent, but the harness renders vector and
structural diagrams with no install. Climb down this ladder:

1. **Structure - flow, graph, state, sequence.** Write a mermaid diagram in a
   ```` ```mermaid ```` fence, or publish an Artifact, which renders mermaid and
   SVG natively and follows the reader's light or dark theme. No install.
2. **A hand-built scientific figure - annotated schematic, phase portrait,
   custom diagram.** Author inline SVG. Use the inline widget tool for a quick
   look in the reply, or an Artifact for a shareable themed page. Compose with
   `artifact-diagramming` for the SVG mechanics.
3. **A plot of your real arrays.** `matplotlib` is the tool, so install it first
   (`pip install matplotlib`), render a PNG, and send the file. For a plot the
   reader should hover or zoom, build an SVG or canvas Artifact instead.
4. **A graph of nodes and edges.** `networkx` and the `dot` command are already
   here, so use them without an install.

Give the exact code or command you ran. A figure the reader cannot regenerate
rots the same way an unlabeled number does.

## Keep it honest

- Label the axes, the units, and the scale. Log against linear changes the
  story, so name which one. An unlabeled plot hides which quantity it shows.
- Mark schematic against data. A sketched phase portrait is a drawing of an
  idea; say so. Never present a hand-drawn shape as measured.
- Show the sample size and where the numbers came from. Do not smooth the raw
  points out of sight.
- If you fit a curve, show the residuals or the fit parameters. A fit with its
  quality hidden is a claim with its falsifier removed.

## Composition

- `dataviz` decides how the chart looks: type, color, layout.
- `artifact-diagramming` gives the SVG mechanics for a hand-built figure.
- `plain` writes the caption and the axis labels.
- Pair with `audio-first`. A plotted series and its sonification fit together:
  the eye reads the level, the ear reads the motion.

This skill sits above those three. It decides whether a picture is the answer,
which picture answers the question, and how to keep the picture true.

## Example

The user asks why an algorithm slows down past N = 10,000.

- Do not describe it. Plot runtime against N on log-log axes.
- Overlay reference slopes for N and N log N.
- Mark the N where the measured slope leaves one line and joins the other.
- The reader sees the complexity cross over, which no paragraph delivers as
  fast. Caption names the axes, the scale, and the sample size.
