"""Film mode: a short film cut to music. The model chooses how it is told and who narrates (format.py: described
options), then writes one shot list in that structure's acts (plan.py). Code does everything else deterministically:
repairs, cutting each shot into 1-3 quick cuts and timing every cut to the beat (cutting.py), icons when there is no
media (icon_shots.py), matching the user's photos and clips, and scene assembly (assemble.py). graph.py runs it."""
