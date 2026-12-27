# East Showdown terrain build

The mod ships compiled textures, terrain and placements. No Python or network access is needed to play.

Use Python 3.12 with NumPy 2.3.5, SciPy 1.15.3 and Pillow 13.0.0. Keep the pre-relief map snapshot outside the game directory. Start from the unmodified snapshot for each rebuild to avoid accumulating vertical offsets.

## Height and ground textures

The input directory contains the old heightmap.bmp, world_normal.bmp, terrain.bmp, buildings.txt, unitstacks.txt and the six atlas DDS files under terrain/. Use a separate output directory and review the comparison before installing it. The lights placements in common/scripted_effects/ES_city_lights.txt determine the urban smoothing areas.

Supply a cache of 400 Terrarium tiles at zoom 8 with X in 140–164 and Y in 79–94. Name each file X_Y.png. The endpoint is `https://elevation-tiles-prod.s3.amazonaws.com/terrarium/8/{x}/{y}.png`. See [terrain credits](../../TERRAIN_CREDITS.md).

```text
python tools/map_fx/relief.py SOURCE CACHE OUTPUT
python tools/map_fx/ground.py SOURCE/terrain OUTPUT/terrain
```

The compiler matches the map's projection using control points and river valleys. It retains all water pixels and a five-pixel land margin, then softens changes towards the interior. It repacks the BMPs with their original headers. For each anchor the vertical delta is bilinearly sampled from the difference between the two heightmaps at X−0.5, Z−0.5 from the southwest. This preserves offsets of existing buildings and units. Copy the generated heightmap, normal map and both placement files together.

The ground generator only changes atlas cells 1, 4 and 5. All three quality levels have matching diffuse, gloss, normal and specular channels.

## Slagheap provinces

After the relief and ground passes, run `python tools/map_fx/slagheap.py SOURCE OUTPUT`. SOURCE is a complete map snapshot from immediately before the slagheap pass. Use the resulting heightmap, terrain, world normals, anchors and six atlas files together. Palette index 24 selects tile 12. The generator checks that the map does not already use that index or the older desert index 7 sharing that tile. It leaves river pixels and the height of neighbouring provinces unchanged.

## Forest meshes and lighting

`python tools/map_fx/woods.py` writes the forest clusters and canopy material into gfx/models/mapitems/trees. Indices 5 and 6 in trees.bmp select the mixed and conifer-dominant clusters respectively. Each of the four distance levels uses a subset of the same tree positions.

`python tools/map_fx/build.py` updates the province outlines, water colours and city light assets using the current map. If the city sites change, rerun the height compiler against the original snapshot to update the smoothing masks.
