# Building CAM: From an Itchy Walk to a Living Campus Model

On a spring morning, the walk across a school campus can change in less than a
minute. One path feels ordinary. Turn a corner, pass a row of oaks, and suddenly
your eyes sting and your nose begins to run. A weather app may report a single
“high pollen” number for the entire city, but that number cannot explain why
the air beside the gym feels different from the air in the quad.

That gap—between a regional number and a student's actual walk—became the
starting point for **Campus AeroAllergen Mapping (CAM)**. I wanted to build a
map that worked at the scale of everyday experience: individual trees,
individual buildings, and the few hundred meters between one classroom and the
next.

CAM did not emerge as a finished system. It grew through a long chain of
questions. Where are the trees? What species are they? When do they release
pollen? How does wind bend around a building? What happens when the automatic
detector is wrong? With each question, the app became less like a colorful
demonstration and more like a model of a real place.

## Step 1: Put pollen on a map

The first goal was simple: make something visible.

I built a Python Flask backend for the calculations and a React, Vite, and
Leaflet frontend for the interactive map. Every tree became a point source in a
**Gaussian plume model**. Wind carried pollen downwind, turbulence widened the
plume, and the program added the contribution of every tree to create a campus
concentration field.

When the first heatmap appeared over Gunn High School, it was only a rough
prototype—but it transformed an equation into a place I recognized. The
colored plume was no longer an abstract curve in a textbook. It crossed paths,
passed classrooms, and formed hotspots in areas where students actually walk.

Time mattered too. An oak should not release peak pollen every day of the year.
I added species-specific **phenology**, giving each tree a flowering window, a
peak day, and a smooth seasonal emission curve. Advancing the date slider
changed the campus: spring oaks brightened, summer sources faded, and
fall-blooming Chinese elm and cedar appeared later in the year. The map began
to breathe with the seasons.

Even getting this prototype to run taught me a lesson. The development server
repeatedly froze because the project lived in a cloud-synchronized directory
whose placeholder files confused the file watcher. Moving the code to a normal
local directory solved the problem immediately. My first major software lesson
was surprisingly physical: sometimes the obstacle is not the algorithm but the
ground beneath it.

## Step 2: Move beyond my laptop

A map that existed only on my computer could not help another student, so I
deployed the backend to Render and the frontend to Vercel.

Then an unnerving bug appeared. The public app worked—except when it did not.
About one request in four returned a 404 error. Refreshing sometimes fixed it;
refreshing again sometimes broke it. There was no simple broken link to repair.

The pattern eventually pointed to the server workers. Two processes were
starting with different application states, and one had not fully loaded the
routes. I changed the deployment so the master process loaded the application
first and then created identical workers. After the fix, sixty consecutive test
requests succeeded.

That episode changed how I debugged. A failure that appears randomly is often
not random at all. It may be exposing timing, process state, or initialization
order—details that a perfectly repeatable local test can hide.

## Step 3: Turn a dashboard into an experiment

The first public version showed current conditions, but I wanted users to ask
their own questions.

I added **Test Mode**. A user could choose a day of the year, wind speed, wind
direction, and atmospheric stability. What would happen during peak oak season
with a strong west wind? How different would the map look on a calm morning?
Would changing the wind by 45 degrees move a hotspot from one walkway to
another?

At first, the controls looked finished but were not truly connected to the
model. I had to trace each value from the button, through the frontend request,
into the backend, and finally into the physics calculation. Only then did
moving a slider actually reshape the heatmap. I learned that a feature is not
real because its button exists; it is real when the entire chain responds.

## Step 4: Make the map resemble the campus

The word *hyperlocal* means little if the satellite image is blurry. I replaced
the early Gunn image with a much higher-resolution version. Roof edges became
distinct, tree crowns separated, and the map finally looked like a campus
rather than a patch of green and gray pixels.

Next I expanded CAM to Stanford. That immediately exposed a new scale of
problem. Stanford's imagery had to be assembled from many tiles, and in the
first stitched image, roads jumped sideways at tile boundaries. The campus
looked as if it had been cut into strips and reassembled incorrectly.

The problem was a map-projection mismatch. I rebuilt the mosaic in Web Mercator
so the tiles met cleanly, then switched to USGS NAIP imagery for a more
faithful true-color view of Stanford's red roofs. At the same time, I replaced
Gunn-specific assumptions with a campus registry. Bounds, center coordinates,
imagery, trees, and buildings became campus data rather than hardcoded logic.
Adding Stanford stopped being a copy of Gunn and became proof that CAM could
generalize.

## Step 5: Teach the application to see

A pollen model needs sources, but manually placing every tree would be
impractical. I began with classical computer vision. Green-excess thresholds
separated likely vegetation from pavement, and watershed segmentation split
touching canopy blobs into individual trees.

Buildings were harder. A pale roof can resemble concrete; a red-tile roof can
resemble dry soil; tree shadows can cut across both. I introduced the
**Segment Anything Model (SAM)** to propose rooftop masks, then filtered those
masks by color, scale, and compactness. Because large images caused small
buildings to disappear during internal downsampling, I divided the imagery into
overlapping tiles, ran SAM on each tile, and merged the results.

The Stanford map suddenly filled with thousands of candidate roofs and
canopies. It was an exciting result—and also an immediate warning. Some “trees”
sat squarely on rooftops.

Instead of pretending the detector was perfect, I made correction part of the
system. The map became a **human-in-the-loop editor**. I could delete a false
tree, drag a canopy to the correct location, change its radius, reclassify its
species, rename a building, or pull its corners into a trapezoid. Each edit was
saved back to the data used by the physics.

The distinction mattered. An edited canopy was not merely prettier on the
screen: changing its radius changed its emission strength. Moving a wall
changed the wind obstacle. Renaming a building gave the advisory a place
students could recognize.

## Step 6: Replace imaginary inventories with real ones

The early species labels were plausible, but plausibility was no longer enough.
I searched for actual campus records.

For Gunn, the 2009 PAUSD arborist survey listed 455 numbered trees and showed a
campus strongly dominated by oaks and redwoods. I used those proportions to
anchor the satellite-derived inventory. The survey also revealed that cedar
deserved its own modeled category; adding it introduced a meaningful autumn
pollen period.

For Stanford, an inventory of more than 43,000 trees identified coast live oak
as the dominant species, followed by prominent groups including palms,
eucalyptus, redwood, valley oak, and olive. I used those common groups as named
categories and treated the long tail more cautiously.

The category **Other** became an important statement of uncertainty. Rather
than assigning every unknown canopy one fictional biology, I represented Other
as a campus-specific, prevalence-weighted mixture of less-common genera. The
sources still contributed to the seasonal field, but the interface did not
claim more certainty than the imagery supported.

I also wrote a geometric rooftop filter: if most of a detected canopy disk
overlapped a building footprint, the candidate was removed. On Stanford, this
eliminated about 43 percent of the raw canopy detections. On Gunn, repeated
visual review reduced an earlier set of 889 candidates to 791 reviewed sources.
Each deletion was small, but together they replaced algorithmic confidence with
evidence.

## Step 7: Let buildings reshape the wind

The largest scientific change began with an obvious observation: wind does not
pass through a school as if the buildings were transparent.

The first model used one uniform wind vector for the whole campus. Every plume
pointed in the same direction. In reality, air slows against the face of a gym,
splits around its corners, accelerates through a narrow passage, and curls into
the sheltered space behind it.

I first implemented **2D potential flow**. Building polygons were rasterized
onto a grid as solid obstacles, and Laplace's equation was solved with
no-penetration wall conditions. For the first time, simulated wind bent around
the real footprints.

The first output looked dramatic—but for the wrong reason. Speeds exploded at
building corners while the far field nearly stopped. The error was numerical:
I had combined over-relaxation with a Jacobi update, an unstable pairing. I
replaced it with red-black Gauss-Seidel successive over-relaxation. The
background wind returned to its prescribed speed, stagnation appeared on
windward faces, and acceleration emerged naturally in narrow gaps.

Potential flow still had a fundamental limitation. Because it was inviscid and
irrotational, streamlines reunited smoothly behind each obstacle. Real
buildings leave wakes.

That led to a **2D incompressible Navier–Stokes solver**. The solver advances
advection and effective viscosity, then solves a pressure Poisson equation so
the velocity remains mass-conserving:

\[
\nabla\cdot\mathbf{u}=0.
\]

With no-slip building walls, the flow can now stagnate, accelerate through
constrictions, and develop rotational motion behind obstacles. A user can
press **Show Wind Flow** to reveal the field: streamlines curve across the
campus, arrows point in the local direction, and a blue-to-red color bar shows
slow and fast regions.

This visualization was more than decoration. It made the physics inspectable.
If the arrows crossed a building or the far-field speed collapsed, the error
was visible immediately.

The model also has clear limits. A five-meter, two-dimensional grid cannot
resolve the true atmospheric Reynolds number, wind passing over rooftops, or
the full three-dimensional turbulence of a campus. CAM therefore uses a
moderate effective Reynolds number to produce stable, qualitative wakes. It is
a building-aware microenvironment model, not a substitute for validated 3D
computational fluid dynamics.

## Step 8: Make pollen follow the new wind

Improving the wind solver exposed another weakness. Each tree sampled the local
wind at its trunk, but its Gaussian plume then continued forever along one
straight axis. The wind curved; the pollen did not.

I replaced that connection with a **segmented Gaussian plume**. Starting at
each active tree, the app traces a streamline through the Navier–Stokes field.
That curved path becomes the plume centerline. Distance traveled along the path
controls plume spreading, perpendicular distance controls the Gaussian
crosswind concentration, and local velocity controls dilution.

Now a plume can turn through a corridor instead of cutting across a building.
It can enter a slower wake and become more concentrated there. When the wind
field is uniform, the method reduces almost exactly to the original straight
Gaussian plume—a useful consistency check.

This richer coupling created a performance challenge. A new wind direction may
take several seconds to solve, so CAM caches wind fields in direction bins.
Spatial indexing accelerates centerline lookup, and distant receptors are
ignored once their contribution is negligible. The first calculation may
pause; repeated views become fast enough to explore.

## Step 9: Fix the interface by using it

Many of CAM's most practical improvements began as moments of irritation.

Two white information boxes covered too much of the map, so I made them
collapsible. Controls floated over the imagery, so I moved them into a toolbar.
Building popups near the boundary fought the map's pan constraints and crashed
the page into a blank white screen, so I corrected the popup behavior and added
an error boundary to keep one component from destroying the application.

Building editing exposed another mismatch between software and reality. I
would drag a footprint into a parallelogram, click away, and watch it snap back
into a rectangle. The code was regenerating the shape from width, length, and
angle instead of preserving the vertices I had drawn. I changed the data model
to retain the actual polygon.

Trees received the same attention. A Move Trees mode added draggable center
handles. A radius editor regenerated the canopy polygon. A species menu allowed
manual reclassification. On Gunn, I labeled recognizable buildings such as the
Library, Bow Gym, Spangenberg, and Band/Orchestra Rooms. The clinical advisory
could then say that pollen was elevated “near the Library” rather than
reporting an anonymous coordinate.

The interface became part of the scientific method: a place to inspect,
challenge, and correct the model.

## Step 10: Replace convincing placeholders with relevant data

For a while, the local app always displayed a 3.5 m/s wind from 240 degrees—a
southwesterly wind. It looked precise, but it was only a fallback value used
when no OpenWeather key was present. The simulation could be internally correct
while being driven by weather that was not today's weather.

I replaced that fallback with **Open-Meteo**, a no-key live weather service.
CAM now retrieves current wind speed, direction, temperature, humidity, and
cloud cover for the selected campus. The fixed value remains only as an
emergency fallback if the live service fails.

The “Regional Pollen Forecast” created a similar problem. It listed tree,
grass, and weed indices even though CAM models mapped campus trees, not regional
grass and weed sources. I replaced it with a **Campus Bloom Outlook** generated
from CAM's own phenology. The sidebar now reports which modeled tree groups are
active, waning, or approaching peak bloom over the next five days.

These corrections produced one of the project's most important lessons: a real
number can still be irrelevant. Scientific software must explain not only where
a number came from, but whether it belongs to the question being asked.

## Step 11: Learn what “available” really means

During development, I repeatedly restarted `localhost:3000`. That address feels
like a website, but it exists only while the frontend and backend processes are
running on my computer. Closing a terminal—or the computer—makes it disappear.

The public CAM site is different. Vercel hosts the frontend, Render hosts the
backend, and GitHub connects the tested code to both services. I learned to
separate changes into focused commits: tree corrections, building corrections,
physics changes, and interface changes. Only after those commits were pushed
did deployment begin.

This made availability traceable. Instead of asking only, “Does it work on my
laptop?” I began asking, “Which commit is production running? Did both services
build it? Does the deployed frontend reach the deployed API?” Deployment became
part of engineering rather than a final button press.

## What the project taught me

CAM improved through a repeated cycle:

1. Build the simplest version that can answer the question.
2. Use it on a real campus.
3. Notice where reality breaks the assumption.
4. Investigate the cause rather than hiding the symptom.
5. Improve the model, interface, or data.
6. State the remaining limitation honestly.

The details changed—blurry imagery, unstable relaxation, rooftop trees,
rectangles that would not stay trapezoids, a wind arrow pointing southwest
every day—but the process remained the same. Each flaw became a test of what
the application actually knew.

CAM now combines reviewed campus inventories, satellite detection, live
weather, species phenology, a building-resolved 2D wind field, segmented
Gaussian plumes, named hotspot advisories, and an interactive map covering Gunn
and Stanford. It is much more capable than the first colored plume I drew over
Gunn, but it is not finished. The next essential step is validation: measuring
wind and pollen on campus and comparing those observations with the
predictions. Beyond that lies calibrated 3D rooftop flow.

The question that began the project was personal and simple: *Why does the air
feel so different only a hundred steps from here?* Building CAM taught me that
answering it requires more than one equation. It requires physics, data,
software, observation, skepticism, and the willingness to improve the model
each time the real campus proves it wrong.
