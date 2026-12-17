#!/bin/sh
# Downloads the OpenStreetMap extract for Pakistan (Geofabrik, ~200 MB) and builds an OSRM car
# routing graph (MLD). Runs once; later starts reuse the prepared files in the osrmdata volume.
set -e
cd /data
if [ -f pakistan-latest.osrm.mldgr ]; then echo "OSRM data already prepared"; exit 0; fi
if [ ! -f pakistan-latest.osm.pbf ]; then
  echo "Downloading Pakistan OSM extract from download.geofabrik.de ..."
  wget -q -O pakistan-latest.osm.pbf https://download.geofabrik.de/asia/pakistan-latest.osm.pbf
fi
osrm-extract -p /opt/car.lua pakistan-latest.osm.pbf
osrm-partition pakistan-latest.osrm
osrm-customize pakistan-latest.osrm
echo "OSRM data ready"
