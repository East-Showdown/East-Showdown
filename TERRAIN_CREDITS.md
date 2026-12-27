# East Showdown terrain

Elevation is derived from [Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/), accessed on 27 December 2026. The mod reprojects the elevation grid into its game coordinates, compresses the vertical range and adjusts the result around shorelines, crossings and buildings. It uses the derived surface for geometry and normal mapping.

- The U.S. Geological Survey provided SRTM and GMTED2010 terrain data.
- European elevations include EU-DEM layers produced with Copernicus data and information funded by the European Union.
- ETOPO1 bathymetry comes from the U.S. National Oceanic and Atmospheric Administration. The mod retains its own shoreline and underwater elevations.

See the [Tilezen source list](https://github.com/tilezen/joerd/blob/master/docs/data-sources.md) and [attribution notes](https://github.com/tilezen/joerd/blob/master/docs/attribution.md).
